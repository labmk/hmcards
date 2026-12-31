"""A photo of several cards: a scan of each, and one press that adds the ticked ones to a collection."""
import re
import time

import cv2
import numpy as np
import pytest
from conftest import auth, child, png, saved, scan
from test_pictures import drawn, index, photo_of  # noqa: F401  (index: a fixture)

from hmcards import pictures, recognize


@pytest.fixture
def three(reads):
    """Two certain cards, the same one twice, and one that is not certain."""
    reads["more"] = [([("base1-4", "de")], True), ([("base1-58", "en")], False)]


def shoot(client):
    return client.post("/scan", files={"photo": ("c.png", png(), "image/png")})


def ticks(page: str) -> dict:
    return {k: (v, "checked" in more) for k, v, more in re.findall(r'name="take_(\w+)" value="(\d+)"([^>]*)>', page)}


def sent(page: str, only=None) -> dict:
    out = {}
    for sid, (row, sure) in ticks(page).items():
        if sure if only is None else sid in only:
            out |= {f"take_{sid}": row, f"language_{sid}": "de", f"variant_{sid}": "holo"}
    return out


def test_a_row_per_card(client, three):
    r = shoot(client)
    assert "/photos/" in str(r.url) and "3 cards in this photo" in r.text and "€" not in r.text
    assert [sure for _, sure in ticks(r.text).values()] == [True, True, False]
    assert re.findall(r'<strong>(\w+)</strong>', r.text)[:3] == ["Flammli", "Flammli", "Sparkle"]


def test_the_ticked_ones_go_into_one_collection(client, three):
    r = shoot(client)
    a, pid = child(client), str(r.url).rsplit("/", 1)[1]
    done = client.post(f"/photos/{pid}/collect", data={"child": a, **sent(r.text)}).text
    held = client.get("/api/hm/cards").json()["items"]
    assert [(c["title"], c["count"]) for c in held] == [("Flammli", 2)] and "€23.40" in done     # two copies of one card
    assert len(ticks(done)) == 1                                                                 # the third still waits
    assert "already in a collection" in client.post(f"/photos/{pid}/collect", data={"child": a, **sent(r.text)}).text
    assert client.get("/api/hm/cards").json()["items"][0]["count"] == 2
    client.post(f"/photos/{pid}/collect", data={"child": a, **sent(done, ticks(done))})
    assert "Scan the next card" in client.get(f"/photos/{pid}").text


def test_nothing_ticked_and_a_wrong_choice_add_nothing(client, three):
    r = shoot(client)
    a, pid = child(client), str(r.url).rsplit("/", 1)[1]
    assert "Tick at least one card" in client.post(f"/photos/{pid}/collect", data={"child": a}).text
    bad = sent(r.text)
    bad[[k for k in bad if k.startswith("variant_")][-1]] = "gold"
    client.post(f"/photos/{pid}/collect", data={"child": a, **bad})
    client.post(f"/photos/{pid}/collect", data={"child": "999", **sent(r.text)})
    assert client.get("/api/hm/cards").json()["items"] == []


def test_a_child_adds_to_its_own_only(client, three):
    ben = child(client, "Ben")
    r = client.post("/scan", files={"photo": ("c.png", png(), "image/png")}, headers=auth("anna"))
    pid = str(r.url).rsplit("/", 1)[1]
    client.post(f"/photos/{pid}/collect", data={"child": ben, **sent(r.text)}, headers=auth("anna"))
    assert client.get("/api/hm/cards").json()["items"] == []
    assert not ticks(client.get(f"/photos/{pid}").text)                                          # another person's photo


def test_another_card_is_chosen_on_its_own_page(client, three):
    r = shoot(client)
    pid, sid = str(r.url).rsplit("/", 1)[1], list(ticks(r.text))[2]
    page = client.get(f"/scans/{sid}").text
    assert f"/photos/{pid}" in page                                                              # Back leads to the photo
    row = client.conn.execute("SELECT row FROM cat_card WHERE id = 'base1-4' AND lang = 'en'").fetchone()[0]
    client.post(f"/scans/{sid}/confirm", data={"row": row, "language": "en", "variant": "holo"})
    assert ticks(client.get(f"/photos/{pid}").text)[sid] == (str(row), True)


def test_the_phones_get_a_scan_of_each(client, three):
    s = scan(client)
    assert s["state"] == "matches" and "3 cards" in s["message"]
    got = client.get("/api/hm/scans").json()["items"]
    assert got[0]["id"] == s["id"] and [x["state"] for x in got] == ["matches", "matches", "unsure"]
    declared = {f["key"] for e in client.get("/api/hm/views").json()["entities"] if e["kind"] == "scan" for f in e["fields"]}
    assert set(s) - declared == {"id"}


def test_one_card_says_nothing_of_others(client):
    assert "Under Scans" not in scan(client)["message"] and "/scans/" in str(shoot(client).url)
    saved(client, child(client))


# --- finding them ----------------------------------------------------------------------------------

def table(*cards, blur: float = 2.0):
    """Cards on one table, two in a row, each given as the number of its drawing."""
    rows = [np.hstack([photo_of(drawn(n), [[100, 100], [800, 120], [790, 1090], [90, 1070]], blur) for n in cards[i:i + 2]]) for i in range(0, len(cards), 2)]
    return np.vstack(rows)


def found(index, img, seconds: float = 20) -> list[str]:  # noqa: F811
    several = pictures.spread(index, img, pictures.search(index, img), time.monotonic() + seconds)
    return [g[0].id for g in recognize._in_rows(several)]


def test_each_card_is_found_in_the_order_it_lies(index):  # noqa: F811
    assert found(index, table(3, 11, 7, 19)) == ["x-3", "x-11", "x-7", "x-19"]


def test_a_second_copy_is_found(index):  # noqa: F811
    assert found(index, table(3, 7, 7, 7)) == ["x-3", "x-7", "x-7", "x-7"]


def test_a_card_the_catalogue_lacks_is_left_out(index):  # noqa: F811
    assert found(index, table(3, 99, 7, 98)) == ["x-3", "x-7"]


def test_one_card_is_not_several(index):  # noqa: F811
    assert found(index, table(3, 99)) == [] and found(index, photo_of(drawn(7), [[150, 150], [750, 150], [750, 1000], [150, 1000]])) == []


def test_cards_that_share_a_picture_are_read_first(monkeypatch):
    read, clock = {}, [0.0]

    def ends(img, corners):
        clock[0] = 10.0
        return [["words"] for _ in corners]
    monkeypatch.setattr(recognize, "SHEET", 1)
    monkeypatch.setattr(recognize, "_ends", ends)
    monkeypatch.setattr(recognize, "_seen", lambda conn, img, g, lines: read.update({g[0].id: lines}) or ([g[0].id], True))
    monkeypatch.setattr(recognize.time, "monotonic", lambda: clock[0])
    at = [np.float32([[x, 0], [x + 60, 0], [x + 60, 90], [x, 90]]) for x in (0, 100)]
    several = [[pictures.Hit("alone", 200, at[0])], [pictures.Hit("a", 200, at[1]), pictures.Hit("b", 190, at[1])]]
    assert [x[0] for x in recognize._each(None, None, several, 5.0)] == [["alone"], ["a"]]
    assert read == {"a": ["words"], "alone": []}


def test_a_line_belongs_to_the_card_it_stands_on(monkeypatch):
    """Three cards on a sheet of two rows: a dark mark in each card's foot is given back in the card's own measure."""
    w, h = recognize.photo.WIDTH, recognize.photo.HEIGHT
    img, corners = np.full((h, 3 * w, 3), 255, np.uint8), [np.float32([[x, 0], [x + w, 0], [x + w, h], [x, h]]) for x in (0, w, 2 * w)]
    for n in range(3):
        img[950:970, n * w + 100 * (n + 1):n * w + 100 * (n + 1) + 20] = 0

    def marks(sheet):
        n, _, _, mid = cv2.connectedComponentsWithStats((sheet[..., 0] < 60).astype(np.uint8))
        return [recognize.reader.Line("x", x / sheet.shape[1], y / sheet.shape[0]) for x, y in mid[1:]]
    monkeypatch.setattr(recognize.reader, "lines", marks)
    got = recognize._ends(img, corners)
    assert [len(x) for x in got] == [1, 1, 1]
    for n, (line,) in enumerate(got):
        assert abs(line.x * w - (100 * (n + 1) + 10)) < 4 and abs(line.y * h - 960) < 4
