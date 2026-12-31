"""The children and their cards. Who a child is comes from HMC (people.py). `only` is what the asker may see: None
for an admin, else the one child whose collection it is; anything beyond it is not found.

A card is held once per child, language and variant, with a count, so a second copy raises the number.
Its name, set and last known price are kept with it, so a collection reads without the source.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time

from . import catalogue, errors, mount
from .db import tx

COUNT_MAX = 999


def uri(kind: str, id_) -> str:
    return f"hm://{mount.NAME}/{kind}/{id_}"


# --- children -------------------------------------------------------------------------------------

CHILD = ("SELECT h.*, COALESCE(SUM(c.count), 0) AS cards, SUM(c.cents * c.count) AS cents, "
         "COALESCE(SUM(c.count) FILTER (WHERE c.cents IS NULL), 0) AS unpriced, MIN(c.price_at) AS price_at "
         "FROM child h LEFT JOIN card c ON c.child = h.id ")


def children(conn: sqlite3.Connection, only: int | None = None, empty: bool = True) -> list[sqlite3.Row]:
    """`empty` False, for the tabs: without the persons who sign in themselves and have no card yet."""
    return conn.execute(CHILD + "WHERE ?1 IS NULL OR h.id = ?1 GROUP BY h.id "
                        "HAVING ?2 OR h.id = ?1 OR NOT h.signs_in OR COUNT(c.id) ORDER BY h.pos, h.id", (only, empty)).fetchall()


def whole(conn: sqlite3.Connection, id_: int, only: int | None = None) -> list[sqlite3.Row]:
    """Every card of one collection, by set and number, for the export."""
    child(conn, id_, only)
    return conn.execute("SELECT * FROM card WHERE child = ? ORDER BY set_name, CAST(number AS INTEGER), number, id", (id_,)).fetchall()


def child(conn: sqlite3.Connection, id_: int, only: int | None = None) -> sqlite3.Row:
    r = conn.execute(CHILD + "WHERE h.id = ? GROUP BY h.id", (id_,)).fetchone()
    if r is None or only not in (None, id_):
        raise errors.NotFound("no such collection")
    return r


# --- cards ----------------------------------------------------------------------------------------

def card(conn: sqlite3.Connection, id_: int, only: int | None = None) -> sqlite3.Row:
    r = conn.execute("SELECT * FROM card WHERE id = ?", (id_,)).fetchone()
    if r is None or only not in (None, r["child"]):
        raise errors.NotFound("no such card")
    return r


def _count(n) -> int:
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= COUNT_MAX:
        raise errors.Invalid(f"a number from 1 to {COUNT_MAX}", "card.bad_count", n=COUNT_MAX)
    return n


def add(conn: sqlite3.Connection, child_id: int, row: int, language: str, variant: str, count: int, price: dict | None,
        place: tuple = (None, None)) -> int:
    child(conn, child_id)
    count = _count(count)
    source_id = catalogue.one(conn, row)["id"]
    with tx(conn):
        held = conn.execute("SELECT id, count FROM card WHERE child = ? AND source_id = ? AND language = ? AND variant = ?",
                            (child_id, source_id, language, variant)).fetchone()
        if held:
            conn.execute("UPDATE card SET count = MIN(count + ?, ?) WHERE id = ?", (count, COUNT_MAX, held["id"]))
            return held["id"]
        id_ = conn.execute("INSERT INTO card (child, card_row, source_id, language, variant, count, added, lat, lon, name, set_name, number) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '')",
                           (child_id, row, source_id, language, variant, count, int(time.time()), *place)).lastrowid
        _labels(conn, id_)
        reprice(conn, id_, price)
        return id_


def _labels(conn: sqlite3.Connection, id_: int) -> None:
    c = card(conn, id_)
    shown, _ = catalogue.closest(conn, catalogue.one(conn, c["card_row"]), c["language"])
    conn.execute("UPDATE card SET card_row = ?, name = ?, alongside = ?, set_name = ?, number = ? WHERE id = ?",
                 (shown["row"], shown["name"], alongside(conn, shown), shown["set_name"], catalogue.printed_number(shown), id_))


def alongside(conn: sqlite3.Connection, shown) -> str | None:
    """The card's German and English names, without the one that is printed on it."""
    held = catalogue.of(conn, shown["id"])
    names = [held[x]["name"] for x in ("de", "en") if x in held]
    if not names:                     # a Japanese card: the species' names, when they are known by now
        for r in conn.execute("SELECT s.body FROM species s JOIN detail d ON d.id = ? AND s.key = json_extract(d.body, '$.dex[0]')",
                              (shown["id"],)):
            names = list(json.loads(r["body"])["names"].values())[::-1]
    return " / ".join(n for n in dict.fromkeys(names) if n != shown["name"]) or None


def reprice(conn: sqlite3.Connection, id_: int, price: dict | None) -> None:
    """The last known price stays when there is no newer one."""
    if price is None:
        return
    conn.execute("UPDATE card SET cents = ?, price_at = ?, price_note = ? WHERE id = ? AND (cents IS NOT ? OR price_at IS NOT ? OR price_note IS NOT ?)",
                 (price["cents"], price["at"], ",".join(price["notes"]), id_, price["cents"], price["at"], ",".join(price["notes"])))


def edit(conn: sqlite3.Connection, id_: int, language: str, variant: str, count, price) -> None:
    """`price(conn, row, language, variant)` answers the value of the card as it is now."""
    with tx(conn):
        c, count = card(conn, id_), _count(count)
        if (language, variant) != (c["language"], c["variant"]):
            count = min(count + _absorb(conn, c["child"], c["source_id"], language, variant, id_), COUNT_MAX)
            conn.execute("UPDATE card SET language = ?, variant = ?, cents = NULL, price_at = NULL, price_note = '' WHERE id = ?",
                         (language, variant, id_))
            _labels(conn, id_)
            reprice(conn, id_, price(conn, c["card_row"], language, variant))
        conn.execute("UPDATE card SET count = ? WHERE id = ? AND count != ?", (count, id_, count))


def move(conn: sqlite3.Connection, id_: int, to: int, only: int | None = None) -> None:
    with tx(conn):
        c = card(conn, id_, only)
        child(conn, to, only)
        if c["child"] == to:
            return
        more = _absorb(conn, to, c["source_id"], c["language"], c["variant"], id_)
        conn.execute("UPDATE card SET child = ?, count = ? WHERE id = ?", (to, min(c["count"] + more, COUNT_MAX), id_))


def _absorb(conn, child_id: int, source_id: str, language: str, variant: str, but: int) -> int:
    """The copies the same card already has there: this row takes them over, so its id lives on."""
    r = conn.execute("SELECT id, count FROM card WHERE child = ? AND source_id = ? AND language = ? AND variant = ? AND id != ?",
                     (child_id, source_id, language, variant, but)).fetchone()
    if r is None:
        return 0
    conn.execute("DELETE FROM card WHERE id = ?", (r["id"],))
    return r["count"]


def remove(conn: sqlite3.Connection, id_: int) -> None:
    card(conn, id_)
    conn.execute("DELETE FROM card WHERE id = ?", (id_,))


def cards(conn: sqlite3.Connection, child_id: int | None, q: str | None = None, after: str | None = None, limit: int = 60,
          only: int | None = None) -> tuple[list, str | None]:
    """Newest first, a page at a time; `q` finds in names, set and number."""
    where, args = ["1"], []
    if child_id is None:
        child_id = only
    if child_id is not None:
        child(conn, child_id, only)
        where.append("child = ?")
        args.append(child_id)
    if after:
        if not (after.isascii() and after.isdigit() and len(after) < 19):
            raise errors.Invalid("after is not a cursor of this list")
        where.append("id < ?")
        args.append(int(after))
    rows = conn.execute(f"SELECT * FROM card WHERE {' AND '.join(where)} ORDER BY id DESC", args)
    words, out = [catalogue.norm(w) for w in (q or "").split()], []
    for r in rows:
        hay = catalogue.norm(" ".join(str(r[k] or "") for k in ("name", "alongside", "set_name", "number")))
        if all(w in hay for w in words):
            if len(out) == limit:
                return out, str(out[-1]["id"])
            out.append(r)
    return out, None


def shelf(conn: sqlite3.Connection, child_id: int, order: str = "newest", type_: str = "", after: int = 0,
          limit: int = 60) -> tuple[list, list[str], int | None]:
    """A page of one child's cards for the web: (rows, the types the collection holds, where the next page begins).
    The type is the species', as far as it is known by now."""
    rows = conn.execute("SELECT c.*, (SELECT s.body FROM detail d JOIN species s ON s.key = json_extract(d.body, '$.dex[0]') "
                        "WHERE d.id = c.source_id LIMIT 1) AS kind FROM card c WHERE c.child = ? ORDER BY c.id DESC", (child_id,)).fetchall()
    of = {r["id"]: json.loads(r["kind"]).get("types") or [] if r["kind"] else [] for r in rows}
    if type_:
        rows = [r for r in rows if type_ in of[r["id"]]]
    if order == "value":
        rows.sort(key=lambda r: -(r["cents"] if r["cents"] is not None else -1))
    elif order == "name":
        rows.sort(key=lambda r: catalogue.norm(r["name"]))
    elif order == "number":
        rows.sort(key=lambda r: (r["set_name"], [int(x) if x.isdigit() else x for x in re.findall(r"\d+", r["number"])] or [0], r["number"]))
    return rows[after:after + limit], sorted({x for v in of.values() for x in v}), after + limit if len(rows) > after + limit else None
