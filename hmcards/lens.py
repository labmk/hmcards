"""The lens: one frame of a phone's camera in, the cards in it out. Nothing is stored, no words are read and no model is
asked, so an answer takes as long as one search of the picture index.

A phone sends frames faster than they are searched. The newest one of a person wins: a frame still waiting when that
person's next one arrives is let go unread (`None`). So a person has at most one frame waiting, however many phones.

A picture says which card it is, not the language it is printed in, and reprints share one: then `sure` is false. No
value either: a person has not confirmed the card yet (docs/architecture.md, Rules).
"""
from __future__ import annotations

import io
import sqlite3
import threading
from pathlib import Path

from . import catalogue, errors, photo, pictures

MAX_BYTES = 1024 * 1024
MAX_PIXELS = 4_000_000     # the search looks at 450 px; a photo in full size would only cost memory
CLEAR = 0.5                # another picture on the same card this strong, and the first is not sure


class Lens:
    def __init__(self):
        self._newest: dict[str, int] = {}
        self._count, self._turn = threading.Lock(), threading.Lock()

    def look(self, own, folder: Path, sub: str, data: bytes, lang: str) -> list[dict] | None:
        """The cards in the frame, strongest first; None when a newer frame of the same person took its place."""
        with self._count:
            mine = self._newest[sub] = self._newest.get(sub, 0) + 1
        with self._turn:
            if self._newest[sub] != mine:
                return None
            img = frame(data)
            on_cards = pictures.lying(pictures.search(folder, img))
        with own() as conn:
            if not catalogue.ready(conn) or not pictures.ready(folder):
                raise errors.Conflict("the card list is still being fetched, try again in a minute", "scan.not_ready")
            return [x for hits in on_cards if (x := label(conn, hits, img.shape, lang))]


def frame(data: bytes):
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > MAX_PIXELS:
                raise errors.Invalid("a frame has at most 4 megapixels")
        return photo.decode(data)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise errors.Invalid("not a picture this app can open", "scan.not_picture") from None


def label(conn: sqlite3.Connection, hits: list, shape: tuple, lang: str) -> dict | None:
    """What the label says. `corners`: of the card, from its own top left, clockwise, as shares of the frame's width and
    height, so they hold at any size the phone draws it."""
    held = catalogue.of(conn, hits[0].id)
    if not held:
        return None
    card, _ = catalogue.closest(conn, next(iter(held.values())), lang)
    high, wide = shape[:2]
    return {"card": card["id"], "name": card["name"], "set": card["set_name"], "number": catalogue.printed_number(card),
            "sure": all(h.score < CLEAR * hits[0].score for h in hits[1:]), "score": round(hits[0].score),
            "corners": [[round(float(x) / wide, 4), round(float(y) / high, 4)] for x, y in hits[0].corners]}
