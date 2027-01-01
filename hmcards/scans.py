"""A scan: one card in a photo, up to three matches, one chosen card. Temporary by design. A photo of several
cards makes one scan of each, which share `together` (`several`).

It belongs to the person who took it, is never saved by itself and is gone after a day. The photo is
read and dropped: no file of it stays. Only *add to a collection* writes something that lasts.

A certain card is chosen at once (`settle`), in the language read from it and its usual variant; the person changes
either on the result. So nobody is asked what most often needs no answer.

States: `matches` (the first match is certain, but the photo shows several cards or the source gave no facts yet),
`unsure` (matches, none certain), `none` (nothing found),
`retake` (the photo cannot be used, `reason` says why), `confirmed`, `saved`, and `pokemon`: the photo shows a Pokémon
that is no card. That one has a species instead of matches, never a value, and goes into no collection.
"""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from . import catalogue, collection, errors, i18n, photo, reader, recognize, source, value
from .db import tx

STATES = ("matches", "unsure", "none", "retake", "confirmed", "saved")     # what the phones are told (views.scan_item)
ACCEPTS = ("image/jpeg", "image/png", "image/webp")
MAX_BYTES = 15 * 1024 * 1024
KEEP = 24 * 3600
PATIENCE = 3              # seconds a scan waits for the best match's facts
VARIANTS = ("normal", "holo", "reverse", "first")


def new(conn: sqlite3.Connection, src, data_dir: Path, sub: str, data: bytes, record=None, place: tuple | None = None, eye=None) -> str:
    """Read the photo and store what was found: the scan, the first one of a photo that shows several cards. `place`: where it was taken, `(lat, lon)`, when that is known. `record(uri)` runs inside the write (stage.attach).
    `eye`: asked when the card index is not certain (eye.py)."""
    if not catalogue.ready(conn):
        raise errors.Conflict("the card list is still being fetched, try again in a minute", "scan.not_ready")
    found, kinds, reason, spoken = [], [], None, None
    try:
        got = recognize.cards(conn, src, data_dir / "pictures", data)
        if len(got) > 1:
            return _store_all(conn, sub, got, place, record)
        found, sure = got[0]
        state, spoken = "matches" if sure else "unsure", found[0]["lang"]
    except photo.Unusable as e:
        state, reason = "retake", e.reason
    except recognize.NoMatch:
        state = "none"
    except ValueError:
        raise errors.Invalid("not a picture this app can open", "scan.not_picture") from None
    except reader.Off as e:
        raise errors.Conflict(f"recognition is off: {e}", "scan.off") from None
    seen = eye.look(data) if eye and state != "matches" else None
    if seen and "card" in seen:
        more, sure = recognize.told(conn, seen["card"], found)
        if more:
            found, state, reason, spoken = more, "matches" if sure else "unsure", None, more[0]["lang"] or spoken
    elif seen:
        named = [catalogue.named(conn, src, x["name"], x["dex"]) for x in seen["pokemon"]]
        kinds = list(dict.fromkeys(x["id"] for x in named if x))
        if kinds:
            found, state, reason, spoken = [], "pokemon", None, None
    id_ = secrets.token_hex(8)
    with tx(conn):
        conn.execute("INSERT INTO scan (id, sub, at, state, reason, matches, language, species, lat, lon) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (id_, sub, int(time.time()), state, reason, json.dumps([c["row"] for c in found]), spoken,
                      json.dumps(kinds) if kinds else None, *(place or (None, None))))
        if record:
            record(collection.uri("scan", id_))
    return id_


def _store_all(conn: sqlite3.Connection, sub: str, got: list, place: tuple | None, record) -> str:
    """One scan per card, the first card's newest, so the list shows them in the order they lay. The picture model is
    not asked: it answers for one card, and a card that was missed is photographed again alone."""
    ids, together, now = [secrets.token_hex(8) for _ in got], secrets.token_hex(8), int(time.time())
    with tx(conn):
        for id_, (found, sure) in reversed(list(zip(ids, got))):
            conn.execute("INSERT INTO scan (id, sub, at, state, matches, language, lat, lon, together) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (id_, sub, now, "matches" if sure else "unsure", json.dumps([c["row"] for c in found]), found[0]["lang"],
                          *(place or (None, None)), together))
        if record:
            record(collection.uri("scan", ids[0]))
    return ids[0]


def several(conn: sqlite3.Connection, sub: str, together: str) -> list[sqlite3.Row]:
    """The scans of one photo, in the order the cards lay."""
    got = conn.execute("SELECT * FROM scan WHERE together = ? AND sub = ? AND at > ? ORDER BY rowid DESC",
                       (together, sub, int(time.time()) - KEEP)).fetchall()
    if not got:
        raise errors.NotFound("no such photo")
    return got


def place(text) -> tuple[float, float] | None:
    """`<lat>,<lon>` in decimal degrees, as the contract writes a place; None for none given."""
    if not text:
        return None
    m = re.fullmatch(r"(-?\d{1,2}(?:\.\d+)?),(-?\d{1,3}(?:\.\d+)?)", text, re.ASCII)
    if m is None or abs(float(m[1])) > 90 or abs(float(m[2])) > 180:
        raise errors.Invalid("place: <lat>,<lon> in decimal degrees", "scan.bad_place")
    return float(m[1]), float(m[2])


def one(conn: sqlite3.Connection, sub: str, id_: str) -> sqlite3.Row:
    r = conn.execute("SELECT * FROM scan WHERE id = ? AND sub = ? AND at > ?", (id_, sub, int(time.time()) - KEEP)).fetchone()
    if r is None:
        raise errors.NotFound("no such scan")
    return r


def recent(conn: sqlite3.Connection, sub: str) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM scan WHERE sub = ? AND at > ? ORDER BY at DESC, rowid DESC LIMIT 50",
                        (sub, int(time.time()) - KEEP)).fetchall()


def look_up(conn: sqlite3.Connection, src, row: int, language: str) -> tuple[sqlite3.Row, bool, dict | None, dict | None]:
    """Everything the result shows, asked from the source where the held copy is old: the card as printed in
    `language` or the closest there is, whether it is that, its detail and its species."""
    card = catalogue.one(conn, row)
    if card is None:
        raise errors.NotFound("no such card")
    shown, exact = catalogue.closest(conn, card, language)
    detail = english(conn, src, shown, fresh=True)
    editions(conn, src, shown)
    return shown, exact, detail, facts(conn, src, shown, detail)


def english(conn: sqlite3.Connection, src, card, fresh: bool = False) -> dict | None:
    """The card's detail, the English one where there is one: its prices are the same and its kinds are in
    words describe.py knows."""
    lang = "en" if "en" in catalogue.of(conn, card["id"]) else card["lang"]
    got = catalogue.detail(conn, src, lang, card["id"], fresh)
    return got or (catalogue.detail(conn, src, card["lang"], card["id"], fresh) if lang != card["lang"] else None)


def editions(conn: sqlite3.Connection, src, card) -> None:
    """The card in the interface's languages, for the names of its attacks."""
    for lang in set(i18n.tables()) & set(catalogue.of(conn, card["id"])):
        catalogue.detail(conn, src, lang, card["id"])


def played(conn: sqlite3.Connection, card, lang: str) -> dict | None:
    """The held detail whose attacks are named in `lang`, else in English, else as printed."""
    for x in dict.fromkeys((lang, "en", card["lang"])):
        got = catalogue.detail(conn, None, x, card["id"], fresh=False)
        if got and (got.get("attacks") or got.get("abilities")):
            return got
    return None


def facts(conn: sqlite3.Connection, src, card, detail: dict | None) -> dict | None:
    if detail and detail["category"] != "pokemon":
        return None
    en = catalogue.of(conn, card["id"]).get("en")
    return catalogue.species(conn, src, detail, en["name"] if en else None)


def species(conn: sqlite3.Connection, scan) -> list[dict]:
    """The species of a photo that is no card, the likeliest first, from the held copies."""
    got = [catalogue.species(conn, None, {"dex": [n]}, None) for n in json.loads(scan["species"] or "[]")]
    return [x for x in got if x]


def choose(conn: sqlite3.Connection, sub: str, id_: str, dex: int) -> None:
    """Another of the named species is the right one: it goes first."""
    scan = one(conn, sub, id_)
    held = json.loads(scan["species"] or "[]")
    if scan["state"] != "pokemon" or dex not in held:
        raise errors.NotFound("no such Pokémon in this scan")
    conn.execute("UPDATE scan SET species = ? WHERE id = ?", (json.dumps([dex, *(x for x in held if x != dex)]), id_))


def variants(conn: sqlite3.Connection, card) -> list[str]:
    """The variants this card was printed in, the usual one first, from the held copy."""
    return value.variants(english(conn, None, card), VARIANTS)


def settle(conn: sqlite3.Connection, scan) -> None:
    """A certain card needs no question. Without its facts the usual variant is not known, so then the person is asked."""
    if scan["state"] != "matches":
        return
    card = catalogue.one(conn, json.loads(scan["matches"])[0])
    language = scan["language"] or card["lang"]
    shown, _ = catalogue.closest(conn, card, language)
    if english(conn, None, shown):
        conn.execute("UPDATE scan SET state = 'confirmed', row = ?, language = ?, variant = ? WHERE id = ? AND state = 'matches'",
                     (card["row"], language, variants(conn, shown)[0], scan["id"]))


def change(conn: sqlite3.Connection, src, sub: str, id_: str, language: str | None, variant: str | None) -> None:
    """Another language or variant of the chosen card."""
    scan = one(conn, sub, id_)
    if scan["state"] not in ("confirmed", "saved"):
        raise errors.Conflict("confirm the card first", "scan.confirm_first")
    confirm(conn, src, sub, id_, scan["row"], language or scan["language"], variant or scan["variant"])


def confirm(conn: sqlite3.Connection, src, sub: str, id_: str, row: int, language: str | None = None, variant: str | None = None) -> None:
    """The person says which card it is. Without a language it is the one read from the card, without a variant the usual one."""
    scan = one(conn, sub, id_)
    if scan["state"] == "saved":
        raise errors.Conflict("this card is already in a collection", "scan.saved_already")
    card = catalogue.one(conn, row)
    if card is None:
        raise errors.NotFound("no such card")
    language = language or scan["language"] or card["lang"]
    if language not in source.LANGUAGES or variant not in (None, *VARIANTS):
        raise errors.Invalid("not a language or variant of this app", "scan.bad_choice")
    shown = look_up(conn, src, row, language)[0]
    variant = variant or variants(conn, shown)[0]
    conn.execute("UPDATE scan SET state = 'confirmed', row = ?, language = ?, variant = ?, reason = NULL WHERE id = ? AND state != 'saved'",
                 (row, language, variant, id_))


def inspect(conn: sqlite3.Connection, sub: str, id_: str, eye, front: bytes, back: bytes) -> None:
    """Look at the card for wear, because the person asked: a warning beside the value, never another value. It stays
    with the scan and is not taken into the collection, where one row counts all copies of a card."""
    if one(conn, sub, id_)["state"] not in ("confirmed", "saved"):
        raise errors.Conflict("confirm the card first", "scan.confirm_first")
    sides = {k: v for k, v in (("front", front), ("back", back)) if v}
    if not sides:
        raise errors.Invalid("a photo of the front or the back", "wear.no_photo")
    try:
        got = eye.wear(sides)
    except ValueError:
        raise errors.Invalid("not a picture this app can open", "scan.not_picture") from None
    if got is None:
        raise errors.Conflict("the photos could not be judged", "wear.failed")
    conn.execute("UPDATE scan SET wear = ? WHERE id = ?", (json.dumps({"sides": list(sides), "wear": got}), id_))


def collect(conn: sqlite3.Connection, src, sub: str, id_: str, child: int, count: int = 1, only: int | None = None) -> int:
    """Add the confirmed card to a child's collection, once: the scan is `saved` in the same write."""
    scan = one(conn, sub, id_)
    if scan["state"] == "saved":
        raise errors.Conflict("this card is already in a collection", "scan.saved_already")
    if scan["state"] != "confirmed":
        raise errors.Conflict("confirm the card first", "scan.confirm_first")
    with tx(conn):
        collection.child(conn, child, only)
        card = collection.add(conn, child, scan["row"], scan["language"], scan["variant"], count,
                              price(conn, scan["row"], scan["language"], scan["variant"]), (scan["lat"], scan["lon"]))
        if not conn.execute("UPDATE scan SET state = 'saved', card = ? WHERE id = ? AND state = 'confirmed'", (card, id_)).rowcount:
            raise errors.Conflict("this card is already in a collection", "scan.saved_already")
    return card


def collect_all(conn: sqlite3.Connection, src, sub: str, together: str, child: int, picks: dict[str, int],
                only: int | None = None) -> int:
    """Confirm the ticked cards of one photo, `picks` as scan: row, and add them to one collection, all or none. A card keeps the
    language and variant it has on its own page. The number added."""
    held = {r["id"]: r for r in several(conn, sub, together) if r["id"] in picks}
    picks = {id_: picks[id_] for id_ in held}
    if not picks:
        raise errors.Invalid("tick at least one card", "photo.none_ticked")
    collection.child(conn, child, only)
    for id_, row in picks.items():
        if held[id_]["state"] != "confirmed" or held[id_]["row"] != row:
            confirm(conn, src, sub, id_, row)
    with tx(conn):
        for id_ in picks:
            collect(conn, src, sub, id_, child, only=only)
    return len(picks)


def price(conn: sqlite3.Connection, row: int, language: str, variant: str) -> dict | None:
    """From the held copy only: a page never waits for the source."""
    shown, _ = catalogue.closest(conn, catalogue.one(conn, row), language)
    return value.of(english(conn, None, shown), language, variant)


def drop(conn: sqlite3.Connection, sub: str, id_: str) -> None:
    one(conn, sub, id_)
    conn.execute("DELETE FROM scan WHERE id = ? AND sub = ?", (id_, sub))


def sweep(conn: sqlite3.Connection) -> int:
    return conn.execute("DELETE FROM scan WHERE at <= ?", (int(time.time()) - KEEP,)).rowcount


_ahead = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hmcards-ahead")


def ahead(own, src, scan, others: list = ()) -> None:
    """Ask the matches' details: the best one's before the scan is answered, since its page shows them, but no
    longer than PATIENCE; the others' while the person is looking, so choosing one answers at once. Then the certain card is
    chosen (`settle`). `others`: the scans of the same photo, whose page shows the name and value of each; one whose facts come
    after PATIENCE is chosen when they are there."""
    def run(row: int, language: str | None, of=None):
        try:
            with own() as conn:
                look_up(conn, src, row, language or catalogue.one(conn, row)["lang"])
                if of is not None:
                    settle(conn, of)
        except Exception as e:      # a head start that failed costs a moment when it is chosen, nothing else
            print(f"[scan] ahead: {type(e).__name__}", flush=True)
    first = [(json.loads(s["matches"])[:1], s["language"], s if others else None) for s in others or [scan]]
    rest = [(json.loads(s["matches"])[1:], s["language"], None) for s in others or [scan]]
    jobs = [[_ahead.submit(run, row, language, of) for rows, language, of in x for row in rows] for x in (first, rest)]
    wait(jobs[0], timeout=PATIENCE)
    with own() as conn:
        for s in others or [scan]:
            settle(conn, s)
