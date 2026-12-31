"""The mirrored catalogue: every printed card's name, number and set, per language, in this app's own
database, so recognition and search ask nobody and work without the internet.

Refreshed once a day by the worker thread (worker.py), a language at a time. A row's number (`row`) is
what the phone names a card by, so a refresh updates rows in place and never renumbers them; a card the
source dropped stays, since somebody may own it.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
import unicodedata

from . import source
from .db import tx

EVERY = 24 * 3600
DETAIL_AGE = 20 * 3600     # a detail older than this is asked again, so a price is under a day old
WESTERN = ("en", "de", "it", "fr", "es", "pt")   # one numbering for all of them; Japanese has its own
SHORT = re.compile(r"[^\w]+", re.UNICODE)


def norm(name: str) -> str:
    """A name as it is compared: no accents, case, spaces or marks. Kana keep their marks, which are letters."""
    s = unicodedata.normalize("NFKC", name).lower()
    if not any(ord(ch) > 0x2E80 for ch in s):
        s = "".join(ch for ch in unicodedata.normalize("NFD", s) if not unicodedata.combining(ch))
    return SHORT.sub("", s.replace("ß", "ss").replace("_", ""))


def number(local: str) -> str:
    """A collector number as it is compared: '058' and '58' are one, 'TG05' and 'TG5' too."""
    m = re.fullmatch(r"([a-z]*)0*(\d+)([a-z]*)", local.lower())
    return f"{m[1]}{m[2]}{m[3]}" if m else local.lower()


def refresh(conn: sqlite3.Connection, src, lang: str, digital: set[str] | None = None) -> int:
    """Bring one language up to the source. The network first, then one write."""
    sets, cards = src.sets(lang), src.cards(lang)
    if not cards:
        raise source.Unavailable("an empty card list")
    digital = src.digital() if digital is None else digital
    now = int(time.time())
    with tx(conn):
        conn.executemany("INSERT INTO cat_set (lang, id, name, official, total) VALUES (?, ?, ?, ?, ?) ON CONFLICT (lang, id) "
                         "DO UPDATE SET name = excluded.name, official = excluded.official, total = excluded.total",
                         [(lang, s["id"], s["name"], s["official"], s["total"]) for s in sets if s["id"] not in digital])
        conn.executemany(
            "INSERT INTO cat_card (lang, id, set_id, local, num, name, norm, image, seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (lang, id) DO UPDATE SET name = excluded.name, norm = excluded.norm, image = excluded.image, "
            "seen = excluded.seen",
            [(lang, c["id"], c["set_id"], c["local"], number(c["local"]), c["name"], norm(c["name"]), c["image"], now)
             for c in cards if c["set_id"] not in digital])
        conn.execute("INSERT INTO cat_state (lang, at) VALUES (?, ?) ON CONFLICT (lang) DO UPDATE SET at = excluded.at",
                     (lang, now))
    return len(cards)


def due(conn: sqlite3.Connection) -> list[str]:
    held = {r["lang"]: r["at"] for r in conn.execute("SELECT * FROM cat_state")}
    return [lang for lang in source.LANGUAGES if held.get(lang, 0) < time.time() - EVERY]


def ready(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM cat_state LIMIT 1").fetchone() is not None


ROW = ("SELECT c.*, COALESCE(s.name, c.set_id) AS set_name, COALESCE(s.official, 0) AS official FROM cat_card c "
       "LEFT JOIN cat_set s ON s.lang = c.lang AND s.id = c.set_id ")


def one(conn: sqlite3.Connection, row: int) -> sqlite3.Row | None:
    return conn.execute(ROW + "WHERE c.row = ?", (row,)).fetchone()


def many(conn: sqlite3.Connection, rows: list[int]) -> list[sqlite3.Row]:
    held = {r["row"]: r for r in conn.execute(ROW + "WHERE c.row IN (SELECT value FROM json_each(?))", (json.dumps(rows),))}
    return [held[r] for r in rows if r in held]


def of(conn: sqlite3.Connection, id_: str) -> dict[str, sqlite3.Row]:
    """The card in every language the catalogue has it in."""
    return {r["lang"]: r for r in conn.execute(ROW + "WHERE c.id = ?", (id_,))}


def closest(conn: sqlite3.Connection, card: sqlite3.Row, language: str) -> tuple[sqlite3.Row, bool]:
    """The card as printed in `language`, or the closest the catalogue has: English, German, then the
    one that was matched. The flag says whether it is the real one."""
    held = of(conn, card["id"])
    if language in held:
        return held[language], True
    return held.get("en") or held.get("de") or card, False


def printed_number(card) -> str:
    return f"{card['local']}/{card['official']}" if card["official"] else card["local"]


def search(conn: sqlite3.Connection, q: str, limit: int = 30, languages: tuple[str, ...] = ("de", "en")) -> list[sqlite3.Row]:
    """Cards by name or collector number, '136/189', '136' or 'Furret 136'. A card printed in several languages
    is one hit, in the first language that has the words."""
    names, nums, official = [], [], None
    for word in q.replace("/", " / ").split():
        nums.append(word) if re.fullmatch(r"[A-Za-z]{0,4}\d{1,4}[a-z]?", word) else names.append(word)
    if "/" in names:
        names.remove("/")
        if len(nums) == 2 and nums[1].isdigit():
            official = int(nums.pop())
    if names and nums and not official and norm("".join(names)).isascii() is False and len(nums) > 1:
        nums = nums[:1]
    where, args = [], []
    text = norm("".join(names))
    if text:
        where.append("instr(c.norm, ?) > 0")
        args.append(text)
    if nums:
        where.append("c.num = ?")
        args.append(number(nums[0]))
    if official:
        where.append("s.official = ?")
        args.append(official)
    if not where:
        return []
    order = [*languages, *(x for x in source.LANGUAGES if x not in languages)]
    rank = "CASE c.lang " + " ".join(f"WHEN '{x}' THEN {i}" for i, x in enumerate(order)) + " END"
    out: dict[str, sqlite3.Row] = {}
    for r in conn.execute(f"{ROW} WHERE {' AND '.join(where)} ORDER BY length(c.norm) != ?, {rank}, c.row DESC LIMIT ?",
                          (*args, len(text), limit * 7)):
        out.setdefault(r["id"], r)
        if len(out) >= limit:
            break
    return list(out.values())


def detail(conn: sqlite3.Connection, src, lang: str, id_: str, fresh: bool = True) -> dict | None:
    """The card in full, asked again when the held copy is older than DETAIL_AGE; the held copy when the
    source does not answer, and None when there is none either."""
    held = conn.execute("SELECT body, at FROM detail WHERE lang = ? AND id = ?", (lang, id_)).fetchone()
    if held and (not fresh or held["at"] > time.time() - DETAIL_AGE):
        return json.loads(held["body"])
    if src is None:
        return None
    try:
        got = src.card(lang, id_)
    except (source.Unavailable, KeyError, TypeError):
        return json.loads(held["body"]) if held else None
    conn.execute("INSERT INTO detail (lang, id, body, at) VALUES (?, ?, ?, ?) ON CONFLICT (lang, id) DO UPDATE SET "
                 "body = excluded.body, at = excluded.at", (lang, id_, json.dumps(got), int(time.time())))
    return got


SUFFIX = re.compile(r"\s*(-?\s*(ex|gx|v|vmax|vstar|v-union|lv\.? ?x|break|star|prime|legend|δ|☆|◇))+\s*$", re.I)
PREFIX = re.compile(r"^(dark|light|shining|radiant|mega|m|alolan|galarian|hisuian|paldean|team \w+'s|\w+(\.|\s\w+)?'s)\s+", re.I)


def species(conn: sqlite3.Connection, src, card: dict | None, english: str | None) -> dict | None:
    """The facts of the card's species, by its dex number, else by the English name without the card's own
    additions ('Dark', 'VMAX'). Kept for good: heights do not change."""
    key = str(card["dex"][0]) if card and card["dex"] else None
    if key is None and english:
        name = SUFFIX.sub("", english.split("&")[0].strip())
        for _ in range(2):
            name = PREFIX.sub("", name)
        name = name.replace("♀", "-f").replace("♂", "-m").replace("é", "e")
        key = re.sub(r"[^a-z0-9-]", "", name.lower().replace(" ", "-")).strip("-") or None
    if key is None:
        return None
    held = conn.execute("SELECT body FROM species WHERE key = ?", (key,)).fetchone()
    body = json.loads(held["body"]) if held else None
    # one stored before the kind was asked for is asked once more
    if src is None or (body and "genus" in body):
        return body
    try:
        got = src.species(key)
    except (source.Unavailable, KeyError, TypeError):
        return body
    conn.execute("INSERT OR REPLACE INTO species (key, body, at) VALUES (?, ?, ?)", (key, json.dumps(got), int(time.time())))
    return got


def named(conn: sqlite3.Connection, src, name: str, dex: int | None) -> dict | None:
    """The species somebody named, held under its number from then on; None when the source knows none of that name. The
    name decides: `dex` only saves a question when it agrees."""
    body = species(conn, src, {"dex": [dex]}, None) if dex else None
    if body and norm(SUFFIX.sub("", name)) in {norm(x) for x in body["names"].values()}:
        return body
    form = body if body and norm(body["names"]["en"]) in norm(name) else None      # 'Mega Charizard X', no name of its own
    body = species(conn, src, None, name) or form
    if body:
        conn.execute("INSERT OR IGNORE INTO species (key, body, at) VALUES (?, ?, ?)", (str(body["id"]), json.dumps(body), int(time.time())))
    return body


def picture_of(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    """A card with exactly this English name and a picture, to stand for the species."""
    return conn.execute(ROW + "WHERE c.norm = ? AND c.lang = 'en' AND c.image IS NOT NULL ORDER BY c.row LIMIT 1", (norm(name),)).fetchone()
