"""The carried copy (contract spec.md §16): a phone keeps the children and their cards, so the collections
open and can be edited without a connection. Scans are not carried: they need the server and end after a day.

One revision log (`sync_log`), a row per item, written by triggers, so the worker's price changes are
seen like a person's edits. A row says that an item moved, never how: the walk reads it as it is then,
and one that is gone is a tombstone. What a person may not see is a tombstone too,
so a card moved to another child leaves the first one's phone; a changed level is a new scope.
A cursor this database never handed out (after a restore) is 410, and every start moves the counter to the
clock, so a revision number is never used twice.
"""
from __future__ import annotations

import hashlib
import sqlite3
import time

from fastapi.responses import JSONResponse

from . import errors, views
from .collection import uri
from .db import tx

KINDS = ["child", "card"]
SYNC_MAX = 500


def declaration() -> dict:
    """hm-app.json `sync`."""
    return {"url": "api/hm/sync", "kinds": KINDS, "stage": "api/hm/stage"}


def _bump(kind: str, ids: str) -> str:
    """The next revision for the items `ids` selects. Delete and insert, never INSERT OR REPLACE: inside a
    trigger the conflict clause of the statement that fired it wins."""
    return (f"DELETE FROM sync_log WHERE uri IN (SELECT '{kind}/' || id FROM ({ids})); "
            f"INSERT INTO sync_log (uri, at) SELECT DISTINCT '{kind}/' || id, CAST(strftime('%s', 'now') AS INTEGER) FROM ({ids});")


TRIGGERS = {
    "sync_child_ai": f"AFTER INSERT ON child BEGIN {_bump('child', 'SELECT NEW.id AS id')} END",
    "sync_child_au": f"AFTER UPDATE ON child BEGIN {_bump('child', 'SELECT NEW.id AS id')} END",
    "sync_child_ad": f"AFTER DELETE ON child BEGIN {_bump('child', 'SELECT OLD.id AS id')} END",
    # a card changes its child's count and total too
    "sync_card_ai": f"AFTER INSERT ON card BEGIN {_bump('card', 'SELECT NEW.id AS id')}{_bump('child', 'SELECT NEW.child AS id')} END",
    "sync_card_au": f"AFTER UPDATE ON card BEGIN {_bump('card', 'SELECT NEW.id AS id')}"
                    f"{_bump('child', 'SELECT NEW.child AS id UNION SELECT OLD.child')} END",
    "sync_card_ad": f"AFTER DELETE ON card BEGIN {_bump('card', 'SELECT OLD.id AS id')}{_bump('child', 'SELECT OLD.child AS id')} END",
}


def install(conn: sqlite3.Connection) -> None:
    """(Re)create the triggers, at every start."""
    with tx(conn):
        now = int(time.time() * 1000)
        if not conn.execute("UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = 'sync_log'", (now,)).rowcount:
            conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('sync_log', ?)", (now,))
        for name, body in TRIGGERS.items():
            conn.execute(f"DROP TRIGGER IF EXISTS {name}")
            conn.execute(f"CREATE TRIGGER {name} {body}")


def scope(sub: str, only: int | None) -> str:
    return hashlib.sha256(f"{'all' if only is None else 'own'}:{sub}".encode()).hexdigest()[:32]


def _num(v: str | None, name: str) -> int | None:
    if v is None:
        return None
    if not (v.isascii() and v.isdigit() and len(v) < 19):
        raise ValueError(f"malformed {name}")
    return int(v)


def _cursor(v: str) -> tuple[int, int, int | None]:
    parts = v.split(".")
    if len(parts) != 3 or not parts[0] or not parts[1]:
        raise ValueError("malformed after")
    return _num(parts[0], "after"), _num(parts[1], "after"), _num(parts[2] or None, "after")


def walk(conn: sqlite3.Connection, sub: str, lang: str, since: str | None, after: str | None, limit: str,
         only: int | None = None) -> tuple[int, dict]:
    """(status, body) of `GET <sync>` (§16), on a connection of the caller's own. The cursor carries the
    walk's `as_of`, the last revision read and `since`."""
    try:
        n = _num(limit, "limit")
        if not 1 <= n <= SYNC_MAX:
            raise ValueError(f"limit: 1 to {SYNC_MAX}")
        as_of, last, since_n = _cursor(after) if after is not None else (None, 0, _num(since, "since"))
    except ValueError as e:
        return 400, {"error": str(e)}
    if after is None:
        conn.execute("INSERT OR IGNORE INTO sync_cursor SELECT COALESCE(MAX(rev), 0) FROM sync_log")
    conn.execute("BEGIN")   # the log and the items it names are read from one moment
    try:
        if as_of is None:
            as_of = conn.execute("SELECT MAX(as_of) FROM sync_cursor").fetchone()[0]
        for c in (as_of, since_n):
            if c and not conn.execute("SELECT 1 FROM sync_cursor WHERE as_of = ?", (c,)).fetchone():
                return 410, {"error": "a cursor this log never handed out: walk a snapshot"}
        rows = conn.execute("SELECT rev, uri FROM sync_log WHERE rev <= ? AND rev > ? ORDER BY rev LIMIT ?",
                            (as_of, max(last, since_n or 0), n + 1)).fetchall()
        more, rows = len(rows) > n, rows[:n]
        ids: dict[str, list[int]] = {}
        for r in rows:
            kind, id_ = r["uri"].split("/")
            ids.setdefault(kind, []).append(int(id_))
        items = {f"{kind}/{i['id']}": i for kind, want in ids.items() for i in views.some(conn, kind, want, lang, only)}
        changes = []
        for r in rows:
            head = {"uri": uri(*r["uri"].split("/")), "rev": r["rev"]}
            if r["uri"] in items:
                changes.append({**head, "item": items[r["uri"]], "resources": []})
            elif since_n is not None:
                changes.append({**head, "deleted": True})
    finally:
        conn.execute("COMMIT")
    return 200, {"as_of": as_of, "scope": scope(sub, only), "changes": changes,
                 "next": f"{as_of}.{rows[-1]['rev']}.{'' if since_n is None else since_n}" if more else None}


def rev(conn: sqlite3.Connection, kind: str, id_) -> int | None:
    r = conn.execute("SELECT rev FROM sync_log WHERE uri = ?", (f"{kind}/{id_}",)).fetchone()
    return r["rev"] if r else None


def etag(conn: sqlite3.Connection, kind: str, id_) -> dict:
    return {"ETag": f'"{rev(conn, kind, id_)}"'}


def guard(conn: sqlite3.Connection, header: str | None, kind: str, id_: str, lang: str, only: int | None = None) -> JSONResponse | None:
    """`If-Match` of an edit or a delete (§16 Writes): None to go on, else the refusal, nothing written."""
    if not (id_.isascii() and id_.isdigit() and len(id_) < 19):
        raise errors.NotFound(f"no such {kind}")
    want = None
    if header is not None:
        v = header.strip()
        if not (len(v) > 2 and v[0] == v[-1] == '"' and v[1:-1].isascii() and v[1:-1].isdigit()):
            return JSONResponse({"error": 'If-Match: a quoted revision, "<rev>"'}, status_code=400)
        want = int(v[1:-1])
    at, now = rev(conn, kind, id_), views.some(conn, kind, [int(id_)], lang, only)
    if not now:
        if want is None or at is None:
            raise errors.NotFound(f"no such {kind}")
        return JSONResponse({"error": "deleted since it was read", "tombstone": {"uri": uri(kind, id_), "rev": at, "deleted": True}},
                            status_code=410)
    if want is None or want == at:
        return None
    return JSONResponse({"error": "changed since it was read", "rev": at, "current": now[0]}, status_code=412,
                        headers={"ETag": f'"{at}"'})
