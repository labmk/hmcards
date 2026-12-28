"""Whose collection is whose. HMC knows the household; a child here is a person there, never a typed name.

A child is a person who is not an admin of this app and who never signs in, or signs in at level `user`.
An admin, in effect a parent, sees every child's collection; a child sees their own and nothing of the others.
`Household.enter` answers that on every request: None for an admin, else the child's own row. It copies names
from HMC when HMC's copy changed, so a renamed person is a renamed tab. A person who left the household keeps
their row while cards are in it.
"""
from __future__ import annotations

import sqlite3
import threading

from .db import tx

NEW = ("INSERT INTO child (name, pos, handle, signs_in) SELECT ?, COALESCE(MAX(pos), 0) + 1, ?, ? FROM child WHERE true "
       "ON CONFLICT (handle) DO NOTHING")


class Household:
    def __init__(self, state):
        self.state, self._held, self._lock = state, None, threading.Lock()

    def enter(self, own, sub: str, admin: bool) -> int | None:
        with own() as conn:
            now = (self.state.people, self.state.household)
            if self.state.version and now != self._held:       # nothing is held before HMC's first answer
                with self._lock:
                    follow(conn, *now)
                    self._held = now
            return None if admin else mine(conn, sub)


def follow(conn: sqlite3.Connection, people: list[dict], household: list[dict]) -> None:
    level = {p["handle"]: p["level"] for p in people}
    kids = {p["handle"]: p for p in household if level.get(p["handle"], None if p["sign_in"] else "user") == "user"}
    with tx(conn):
        for handle, p in kids.items():
            name, signs_in = p.get("display") or handle, int(bool(p["sign_in"]))
            conn.execute(NEW, (name, handle, signs_in))
            conn.execute("UPDATE child SET name = ?1, signs_in = ?2 WHERE handle = ?3 AND (name != ?1 OR signs_in != ?2)",
                         (name, signs_in, handle))
        for r in conn.execute("SELECT id, handle FROM child WHERE id NOT IN (SELECT child FROM card)").fetchall():
            if r["handle"] not in kids:
                conn.execute("DELETE FROM child WHERE id = ?", (r["id"],))


def mine(conn: sqlite3.Connection, sub: str) -> int:
    """The person's own row, made on their first visit when HMC's list has not arrived yet."""
    r = conn.execute("SELECT id FROM child WHERE handle = ?", (sub,)).fetchone()
    if r is None:
        conn.execute(NEW, (sub, sub, 1))
        r = conn.execute("SELECT id FROM child WHERE handle = ?", (sub,)).fetchone()
    return r["id"]
