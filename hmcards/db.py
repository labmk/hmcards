"""The one SQLite file (docs/architecture.md, "Data"): the mirrored card catalogue, the temporary scans and
the children's collections. WAL, one writer at a time, each request on a connection of its own."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = [
    """
    -- the catalogue: a copy of the card source's lists, rebuilt from it at any time
    CREATE TABLE cat_set (lang TEXT NOT NULL, id TEXT NOT NULL, name TEXT NOT NULL, official INTEGER NOT NULL,
        total INTEGER NOT NULL, PRIMARY KEY (lang, id));
    CREATE TABLE cat_card (row INTEGER PRIMARY KEY AUTOINCREMENT, lang TEXT NOT NULL, id TEXT NOT NULL,
        set_id TEXT NOT NULL, local TEXT NOT NULL, num TEXT NOT NULL, name TEXT NOT NULL, norm TEXT NOT NULL,
        image TEXT, seen INTEGER NOT NULL, UNIQUE (lang, id));
    CREATE INDEX cat_card_num ON cat_card (num, lang);
    CREATE INDEX cat_card_norm ON cat_card (norm);
    CREATE INDEX cat_card_id ON cat_card (id);
    CREATE TABLE cat_state (lang TEXT PRIMARY KEY, at INTEGER NOT NULL);
    -- a confirmed card in full, prices included, and the facts of a species
    CREATE TABLE detail (lang TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL, at INTEGER NOT NULL,
        PRIMARY KEY (lang, id));
    CREATE TABLE species (key TEXT PRIMARY KEY, body TEXT NOT NULL, at INTEGER NOT NULL);

    CREATE TABLE scan (id TEXT PRIMARY KEY, sub TEXT NOT NULL, at INTEGER NOT NULL, state TEXT NOT NULL,
        reason TEXT, matches TEXT NOT NULL DEFAULT '[]', row INTEGER, language TEXT, variant TEXT,
        card INTEGER);
    CREATE INDEX scan_sub ON scan (sub, at);

    CREATE TABLE child (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, pos INTEGER NOT NULL);
    CREATE TABLE card (id INTEGER PRIMARY KEY AUTOINCREMENT, child INTEGER NOT NULL REFERENCES child(id),
        card_row INTEGER NOT NULL, source_id TEXT NOT NULL, language TEXT NOT NULL, variant TEXT NOT NULL,
        count INTEGER NOT NULL DEFAULT 1, added INTEGER NOT NULL, name TEXT NOT NULL, alongside TEXT,
        set_name TEXT NOT NULL, number TEXT NOT NULL, cents INTEGER, price_at TEXT, price_note TEXT NOT NULL DEFAULT '',
        UNIQUE (child, source_id, language, variant));

    CREATE TABLE sync_log (rev INTEGER PRIMARY KEY AUTOINCREMENT, uri TEXT NOT NULL UNIQUE, at INTEGER NOT NULL);
    CREATE TABLE sync_cursor (as_of INTEGER PRIMARY KEY);
    CREATE TABLE idempotent_op (sub TEXT NOT NULL, op TEXT NOT NULL, asked TEXT NOT NULL, status INTEGER NOT NULL,
        headers TEXT NOT NULL, body BLOB NOT NULL, at INTEGER NOT NULL, PRIMARY KEY (sub, op));
    CREATE TABLE stage (sub TEXT NOT NULL, id TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER NOT NULL,
        mime TEXT NOT NULL, name TEXT NOT NULL, put_at INTEGER NOT NULL, attached TEXT, PRIMARY KEY (sub, id));
    """,
    """
    -- a child is a person of HMC's household (people.py); a scan and its card know where the photo was taken
    ALTER TABLE child ADD COLUMN handle TEXT;
    ALTER TABLE child ADD COLUMN signs_in INTEGER NOT NULL DEFAULT 1;
    CREATE UNIQUE INDEX child_handle ON child (handle);
    ALTER TABLE scan ADD COLUMN lat REAL;
    ALTER TABLE scan ADD COLUMN lon REAL;
    ALTER TABLE card ADD COLUMN lat REAL;
    ALTER TABLE card ADD COLUMN lon REAL;
    """,
    """
    -- a held detail has no attacks yet: every one counts as old and is asked again
    UPDATE detail SET at = 0;
    """,
    """
    -- a photo of a Pokémon that is no card: the species' numbers, the likeliest first
    ALTER TABLE scan ADD COLUMN species TEXT;
    """,
    """
    -- the wear seen on this copy: {"sides": [...], "wear": [[side, kind], ...]}
    ALTER TABLE scan ADD COLUMN wear TEXT;
    """,
    """
    -- the scans of one photo that showed several cards share this
    ALTER TABLE scan ADD COLUMN together TEXT;
    """,
]


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    at = conn.execute("PRAGMA user_version").fetchone()[0]
    for n, script in enumerate(MIGRATIONS[at:], start=at + 1):
        conn.executescript(f"BEGIN IMMEDIATE; {script}; PRAGMA user_version = {n}; COMMIT;")


@contextmanager
def tx(conn: sqlite3.Connection):
    """A write that happens whole or not at all. Inside another one it is part of that one."""
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
