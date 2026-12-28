"""What runs by itself, on threads in the app's process: the catalogue once a day, the prices of the cards
in the collections once a day, and the removal of old scans, stages and pictures; on a thread of its own the
index of the card pictures, because the first one takes long and nothing else may wait for it.

No scheduler and no second process: every job is due by a time in the database, so a restart continues
where it was, and a job that failed is asked again on the next turn.
"""
from __future__ import annotations

import threading
import time
import traceback

from . import catalogue, collection, pictures, scans, source, stage, value
from .db import tx

TURN = 600                # seconds between two looks at what is due
AT_ONCE = 200             # cards priced in one turn: a few requests a second, never a burst
PICTURES = 1024 ** 3      # bytes of candidate pictures kept


class Worker:
    def __init__(self, own, src, data_dir, warm=None):
        self.own, self.src, self.data_dir, self.warm = own, src, data_dir, warm
        self.stopped = threading.Event()
        self.threads = [threading.Thread(target=self._run, name="hmcards-worker", daemon=True),
                        threading.Thread(target=self._index, name="hmcards-index", daemon=True)]

    def start(self) -> None:
        for t in self.threads:
            t.start()

    def stop(self) -> None:
        self.stopped.set()

    def _run(self) -> None:
        if self.warm:
            self._try("reader", self.warm)
        while not self.stopped.is_set():
            self.turn()
            self.stopped.wait(TURN)

    def turn(self) -> None:
        self._try("catalogue", self._catalogue)
        self._try("prices", self._prices)
        self._try("sweep", self._sweep)

    def _try(self, name: str, job) -> None:
        try:
            job()
        except source.Unavailable as e:
            print(f"[{name}] the source is not reachable: {e}", flush=True)
        except Exception:      # one job's fault never ends the thread
            print(f"[{name}] failed\n{traceback.format_exc()}", flush=True)

    def _catalogue(self) -> None:
        with self.own() as conn:
            due = catalogue.due(conn)
            digital = self.src.digital() if due else set()
            for lang in due:
                if self.stopped.is_set():
                    return
                # one language the source does not give today keeps its held list; the others still come
                self._try(f"catalogue {lang}", lambda: print(
                    f"[catalogue] {lang}: {catalogue.refresh(conn, self.src, lang, digital)} cards", flush=True))

    def _prices(self) -> None:
        """Ask again for each collected card whose detail is older than DETAIL_AGE, oldest first."""
        with self.own() as conn:
            rows = conn.execute(
                "SELECT c.source_id, MIN(c.card_row) AS row, MIN(d.at) AS at FROM card c LEFT JOIN detail d ON d.id = c.source_id "
                "GROUP BY c.source_id HAVING MAX(d.at) IS NULL OR MAX(d.at) < ? ORDER BY at LIMIT ?",
                (int(time.time()) - catalogue.DETAIL_AGE, AT_ONCE)).fetchall()
            missed = 0
            for r in rows:
                if missed == 3:
                    raise source.Unavailable("three cards in a row got no answer")
                if self.stopped.wait(0.3):
                    return
                card = catalogue.one(conn, r["row"])
                detail = scans.english(conn, self.src, card, fresh=True)
                scans.facts(conn, self.src, card, detail)
                scans.editions(conn, self.src, card)
                at = conn.execute("SELECT MAX(at) FROM detail WHERE id = ?", (r["source_id"],)).fetchone()[0]
                missed = 0 if at and at > time.time() - catalogue.DETAIL_AGE else missed + 1
                with tx(conn):
                    for c in conn.execute("SELECT id, language, variant FROM card WHERE source_id = ?", (r["source_id"],)).fetchall():
                        collection.reprice(conn, c["id"], value.of(detail, c["language"], c["variant"]))
                        # the phones carry the facts too: a refresh is a change, whatever the price did
                        conn.execute("UPDATE card SET count = count WHERE id = ?", (c["id"],))

    def pictures(self) -> None:
        """Every card picture the index lacks: hours the first time, minutes for a new set."""
        with self.own() as conn:
            if n := pictures.build(conn, self.src, self.data_dir / "index", self.stopped):
                print(f"[pictures] {n} more cards are found by their picture", flush=True)

    def _index(self) -> None:
        while not self.stopped.is_set():
            self._try("pictures", self.pictures)
            self.stopped.wait(TURN if pictures.ready(self.data_dir / "index") else 60)     # the card list comes first

    def _sweep(self) -> None:
        with self.own() as conn:
            scans.sweep(conn)
            stage.sweep(conn, self.data_dir)
        folder = self.data_dir / "pictures"
        held = sorted((p for p in folder.glob("*.webp")), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []
        size = sum(p.stat().st_size for p in held)
        for p in held:
            if size <= PICTURES:
                break
            size -= p.stat().st_size
            p.unlink(missing_ok=True)
