"""The picture index on invented pictures: a card is found cut off, tilted, turned and out of focus."""
from __future__ import annotations

import sqlite3
import threading

import cv2
import numpy as np
import pytest

from hmcards import pictures, recognize, source


def drawn(seed: int):
    """An invented card: random shapes, no artwork."""
    r = np.random.default_rng(seed)
    img = np.full((pictures.HEIGHT, pictures.WIDTH, 3), 235, np.uint8)
    for _ in range(90):
        x, y, a, b = (int(v) for v in r.integers((8, 8, 5, 5), (237, 329, 30, 30)))
        colour = tuple(int(v) for v in r.integers(0, 255, 3))
        if r.random() < 0.5:
            cv2.rectangle(img, (x, y), (x + a, y + b), colour, -1)
        else:
            cv2.ellipse(img, (x, y), (a, b), int(r.integers(0, 180)), 0, 360, colour, -1)
    return img


def photo_of(card, corners, blur: float = 1.0):
    """The card laid on a table in perspective, 900 by 1200."""
    c = cv2.resize(card, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    h, w = c.shape[:2]
    m = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), np.float32(corners))
    out = np.full((1200, 900, 3), (60, 90, 120), np.uint8)
    cv2.warpPerspective(c, m, (900, 1200), dst=out, borderMode=cv2.BORDER_TRANSPARENT)
    return cv2.GaussianBlur(out, (0, 0), blur)


STRAIGHT = [[150, 150], [750, 150], [750, 1000], [150, 1000]]


class Pictures:
    def __init__(self, n: int = 24):
        self.asked, self.n = [], n

    def picture(self, image: str, large: bool = False) -> bytes:
        self.asked.append(image)
        i = int(image.split("-")[1])
        if i >= self.n:
            raise source.Missing(image)
        return cv2.imencode(".png", drawn(i))[1].tobytes()


def listed(n: int):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE cat_card (id TEXT, lang TEXT, image TEXT)")
    conn.executemany("INSERT INTO cat_card VALUES (?, ?, ?)", [(f"x-{i}", lang, f"{lang}-{i}") for i in range(n) for lang in ("de", "en")])
    return conn


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    folder = tmp_path_factory.mktemp("index")
    pictures.build(listed(24), Pictures(), folder, threading.Event())
    return folder


@pytest.mark.parametrize("corners, blur", [
    (STRAIGHT, 1),
    (STRAIGHT, 5),                                                     # out of focus
    ([[260, 220], [660, 260], [820, 1010], [90, 960]], 2),             # from an angle
    ([[750, 1000], [150, 1000], [150, 150], [750, 150]], 1),           # upside down
    ([[-250, 150], [450, 150], [450, 1140], [-250, 1140]], 1),         # a third of it outside
])
def test_a_card_is_found_as_it_was_photographed(index, corners, blur):
    hits = pictures.search(index, photo_of(drawn(7), corners, blur))
    assert hits[0].id == "x-7" and (len(hits) == 1 or hits[0].score > 3 * hits[1].score)
    assert np.abs(hits[0].corners - np.float32(corners)).max() < 40


def test_what_is_not_a_card_is_not_found(index):
    hits = pictures.search(index, photo_of(drawn(99), STRAIGHT))       # a card the catalogue does not have
    known = pictures.search(index, photo_of(drawn(7), STRAIGHT))[0].score
    assert not hits or hits[0].score < 0.2 * known
    assert pictures.search(index, np.full((600, 400, 3), 128, np.uint8)) == []


def test_the_index_takes_only_what_is_new(tmp_path):
    src, never = Pictures(4), threading.Event()
    assert pictures.search(tmp_path, drawn(1)) == [] and not pictures.ready(tmp_path)
    assert pictures.build(listed(3), src, tmp_path, never) == 3 and pictures.ready(tmp_path)
    assert set(src.asked) == {"en-0", "en-1", "en-2"}                  # one language is enough
    src.asked.clear()
    assert pictures.build(listed(5), src, tmp_path, never) == 2 and set(src.asked) == {"en-3", "en-4"}
    assert pictures.build(listed(5), src, tmp_path, never) == 0        # one the source lacks is not asked for each time
    assert pictures.search(tmp_path, photo_of(drawn(3), STRAIGHT))[0].id == "x-3"
    assert len([p for p in tmp_path.iterdir() if p.is_dir()]) == 1


def seen(monkeypatch, alike: dict, found: list[dict]):
    monkeypatch.setattr(recognize, "_ends", lambda img, corners, settled: [[] for _ in corners])
    monkeypatch.setattr(recognize, "_printed", lambda *_: (None, False))
    monkeypatch.setattr(recognize, "_candidates", lambda conn, lines, known=(), **k: found)
    return recognize._seen(None, None, [pictures.Hit(i, s, None) for i, s in alike.items()])


def card(id_: str, score: float = 0, exact: bool = False, name: float = 0) -> dict:
    return {"id": id_, "row": id_, "score": score, "exact": exact, "name": name, "alone": False}


def test_a_picture_is_certain_only_when_nothing_else_fits(monkeypatch):
    one, sure = seen(monkeypatch, {"a": 200, "b": 30}, [card("a"), card("b")])
    assert one[0]["id"] == "a" and sure
    # two printings of one picture: the number decides, and without it nothing is certain
    assert not seen(monkeypatch, {"a": 200, "b": 190}, [card("a"), card("b")])[1]
    one, sure = seen(monkeypatch, {"a": 200, "b": 190}, [card("a"), card("b", 45, exact=True)])
    assert one[0]["id"] == "b" and sure
    # the words name another card than the picture does
    assert not seen(monkeypatch, {"a": 200}, [card("a"), card("c", 40, exact=True, name=95)])[1]
