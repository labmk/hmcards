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
            out[f"take_{sid}"] = row
    return out


def test_a_row_per_card_with_its_name_and_value(client, three):
    r = shoot(client)
    assert "/photos/" in str(r.url) and "3 cards in this photo" in r.text
    assert [sure for _, sure in ticks(r.text).values()] == [True, True, False]
    assert re.findall(r'<strong>(\w+)</strong>', r.text)[:3] == ["Flammli", "Flammli", "Sparkle"]
    assert r.text.count("€23.40") == 2 and "<select" not in r.text                                # the uncertain one has no value


def test_a_row_opens_the_card_and_back_leads_to_the_list(client, three):
    r = shoot(client)
    pid, sids = str(r.url).rsplit("/", 1)[1], list(ticks(r.text))
    for sid in sids:
        assert f'href="/scans/{sid}"' in r.text and f"/photos/{pid}" in client.get(f"/scans/{sid}").text
    left = client.post(f"/scans/{sids[0]}/end")                                                  # ended: the others are still there
    assert f"/photos/{pid}" in str(left.url) and list(ticks(left.text)) == sids[1:]
    client.post(f"/scans/{sids[1]}/end")
    assert str(client.post(f"/scans/{sids[2]}/end").url.path) == "/scans"


def test_late_facts_bring_the_value_later(client, three, monkeypatch):
    """The source is slower than the answer may take: the row waits for its value, and gets it without another press."""
    from hmcards import scans
    slow = scans.look_up
    monkeypatch.setattr(scans, "PATIENCE", 0)
    monkeypatch.setattr(scans, "look_up", lambda *a: (time.sleep(.3), slow(*a))[1])
    r = shoot(client)
    assert "data-late" in r.text
    for _ in range(50):
        page = client.get(r.url.path).text
        if "data-late" not in page:
            break
        time.sleep(.1)
    assert page.count("€23.40") == 2 and "data-late" not in page


def test_a_variant_chosen_on_the_card_is_kept_when_all_are_added(client, three):
    r = shoot(client)
    pid, sid = str(r.url).rsplit("/", 1)[1], list(ticks(r.text))[0]
    assert client.patch(f"/api/hm/items/scan/{sid}", json={"language": "English"}).status_code == 200
    client.post(f"/photos/{pid}/collect", data={"child": child(client), **sent(r.text)})
    assert sorted(c["language"] for c in client.get("/api/hm/cards").json()["items"]) == ["English", "German"]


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
    assert "To the cards" in client.get(f"/photos/{pid}").text


def test_nothing_ticked_and_a_wrong_choice_add_nothing(client, three):
    r = shoot(client)
    a, pid = child(client), str(r.url).rsplit("/", 1)[1]
    assert "Tick at least one card" in client.post(f"/photos/{pid}/collect", data={"child": a}).text
    bad = sent(r.text)
    bad[list(bad)[-1]] = "999999"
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
    assert s["state"] == "confirmed" and s["cents"] == 2340
    got = client.get("/api/hm/scans").json()["items"]
    assert got[0]["id"] == s["id"] and [x["state"] for x in got] == ["confirmed", "confirmed", "unsure"]
    assert {x["together"] for x in got} == {s["together"]} and s["together"]                     # one list of them
    assert [x["title"] for x in got] == ["Flammli", "Flammli", "Sparkle"] and "3 cards" in got[2]["message"]
    declared = {f["key"] for e in client.get("/api/hm/views").json()["entities"] if e["kind"] == "scan" for f in e["fields"]}
    assert set(s) - declared == {"id"}


def test_one_card_says_nothing_of_others(client):
    one = scan(client)
    assert "under Scans" not in one["message"] and one["together"] is None and "/scans/" in str(shoot(client).url)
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


def scattered(places, wide: int = 170):
    """Small cards on a wide table, `(drawing, x, y, degrees)` each: every one a fiftieth of the photo."""
    img = np.full((2000, 2600, 3), (90, 100, 170), np.uint8)
    for n, x, y, turn in places:
        a, b = wide / 2, wide * 337 / 245 / 2
        t = np.radians(turn)
        q = np.float32([[-a, -b], [a, -b], [a, b], [-a, b]]) @ np.float32([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]]) + (x, y)
        card = drawn(n)
        h, w = card.shape[:2]
        m = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), np.float32(q))
        cv2.warpPerspective(card, m, img.shape[1::-1], dst=img, flags=cv2.INTER_AREA, borderMode=cv2.BORDER_TRANSPARENT)
    return img


def test_small_cards_turned_every_way_are_found(index):  # noqa: F811
    cards = [(3, 500, 400, 10), (11, 1300, 420, 180), (7, 2100, 400, 95), (19, 520, 1300, 230), (7, 1300, 1350, 300), (5, 2100, 1300, 0)]
    assert sorted(found(index, scattered(cards))) == sorted(f"x-{n}" for n, *_ in cards)


def test_a_small_card_beside_something_else_is_never_certain(index, monkeypatch, tmp_path):  # noqa: F811
    img, seen = scattered([(7, 2300, 1000, 80)]), []
    (tmp_path / "index").symlink_to(index)
    monkeypatch.setattr(recognize.photo, "decode", lambda data: img)
    monkeypatch.setattr(recognize.catalogue, "of", lambda conn, id_: {"en": id_})
    monkeypatch.setattr(recognize, "_seen", lambda conn, img, hits, lines=None: seen.append(hits[0].id) or ([hits[0].id], True))
    assert recognize.cards(None, None, tmp_path / "pictures", b"") == [(["x-7"], False)] and seen == ["x-7"]


@pytest.mark.parametrize("left, sure", [(100, True), (-250, True), (-350, False)])
def test_a_card_mostly_outside_the_photo_is_never_certain(monkeypatch, tmp_path, left, sure):
    """It may be the neighbour of the card that was meant."""
    hit = pictures.Hit("a", 200, np.float32([[left, 0], [left + 630, 0], [left + 630, 880], [left, 880]]))
    monkeypatch.setattr(recognize.photo, "decode", lambda data: np.zeros((1000, 1000, 3), np.uint8))
    monkeypatch.setattr(recognize.pictures, "search", lambda index, img: [hit])
    monkeypatch.setattr(recognize.pictures, "spread", lambda *a: [])
    monkeypatch.setattr(recognize, "_seen", lambda conn, img, hits, lines=None: (["a"], True))
    assert recognize.cards(None, None, tmp_path / "pictures", b"") == [(["a"], sure)]


def test_a_neighbour_cut_off_at_the_edge_is_left_out(monkeypatch, tmp_path):
    def at(id_, score, left):
        return [pictures.Hit(id_, score, np.float32([[left, 0], [left + 630, 0], [left + 630, 880], [left, 880]]))]
    meant, cut = at("meant", 120, 300), at("cut", 200, -400)
    monkeypatch.setattr(recognize.photo, "decode", lambda data: np.zeros((1000, 1000, 3), np.uint8))
    monkeypatch.setattr(recognize.pictures, "search", lambda index, img: cut + meant)
    monkeypatch.setattr(recognize.pictures, "spread", lambda *a: [cut, meant])
    monkeypatch.setattr(recognize.catalogue, "of", lambda conn, id_: {"en": id_})
    monkeypatch.setattr(recognize, "_seen", lambda conn, img, hits, lines=None: ([hits[0].id], True))
    assert recognize.cards(None, None, tmp_path / "pictures", b"") == [(["meant"], True)]


def test_cards_that_share_a_picture_are_read_first(monkeypatch):
    read, clock = {}, [0.0]

    def ends(img, corners, settled):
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


def test_long_lines_are_read_only_while_the_language_is_open(monkeypatch):
    Line, read = recognize.reader.Line, []
    w, tall = recognize.photo.WIDTH + recognize.GAP, None

    def find(sheet):
        H, W = sheet.shape[:2]
        return [Line(None, (n * w + x * recognize.photo.WIDTH) / W, y, .06, width * recognize.photo.WIDTH / W, box=(n, name))
                for n in (0, 1) for name, x, y, width in (("name", .3, .1, .3), ("number", .2, .9, .15), ("story", .7, .9, .5))]

    def words(sheet, lines):
        for x in lines:
            if x.text is None:
                x.text = x.box[1]
                read.append(x.box)
    monkeypatch.setattr(recognize.reader, "find", find)
    monkeypatch.setattr(recognize.reader, "words", words)
    img, h = np.zeros((recognize.photo.HEIGHT, 2 * recognize.photo.WIDTH, 3), np.uint8), recognize.photo.HEIGHT
    at = [np.float32([[x, 0], [x + 734, 0], [x + 734, h], [x, h]]) for x in (0, 734)]
    first, second = recognize._ends(img, at, lambda n, lines: n == 0)
    assert [x.text for x in first] == ["name", "number"] and [x.text for x in second] == ["name", "number", "story"]
    assert read[-1] == (1, "story") and len(read) == 5


@pytest.mark.parametrize("lines, names, want", [
    ([("Shaofouine", .06), ("Faiblesse", .87), ("Resistance", .87)], {"en": "mienshao", "fr": "shaofouine", "de": "wieshu"}, "fr"),
    ([("Magmar", .06), ("BASIC", .04), ("resistanse", .87)], {"en": "magmar", "de": "magmar", "es": "magmar"}, "en"),
    ([("Schwiche", .87), ("Die brennt und das Feuer", .9)], {"en": "a", "de": "b"}, "de"),
    ([("Magmar", .06), ("020/103", .95)], {"en": "magmar", "de": "magmar"}, None)])
def test_the_language_comes_from_every_hint_together(lines, names, want):
    got = recognize._language([recognize.reader.Line(t, .3, y) for t, y in lines], names)
    assert got[0] == want and (want or not got[1])


def test_the_sign_of_a_set_is_not_part_of_the_number():
    def pair(text):
        return recognize._numbers([recognize.reader.Line(text, .2, .95)])[0]
    assert pair("E108/131") == pair("108/131") and pair("TG12/TG30") != pair("12/30")


def test_points_that_put_the_card_elsewhere_are_dropped():
    """Ten points of a card twice its size agree on its middle; five of chance do not."""
    r = np.random.default_rng(1)
    on = np.column_stack([r.uniform(20, 220, 15), r.uniform(20, 320, 15), np.full(15, 4.0), np.full(15, 30.0)]).astype(np.float32)
    seen = np.column_stack([on[:, 0] * 2 + 50, on[:, 1] * 2 + 80, np.full(15, 8.0), np.full(15, 30.0)]).astype(np.float32)
    seen[10:, :2] += [[900, 0], [0, 900], [-900, 0], [0, -900], [900, 900]]
    assert pictures._agree(seen, on, np.ones(15)).tolist() == [True] * 10 + [False] * 5


def test_a_line_belongs_to_the_card_it_stands_on(monkeypatch):
    """Three cards on a sheet of two rows: a dark mark in each card's foot is given back in the card's own measure."""
    w, h = recognize.photo.WIDTH, recognize.photo.HEIGHT
    img, corners = np.full((h, 3 * w, 3), 255, np.uint8), [np.float32([[x, 0], [x + w, 0], [x + w, h], [x, h]]) for x in (0, w, 2 * w)]
    for n in range(3):
        img[950:970, n * w + 100 * (n + 1):n * w + 100 * (n + 1) + 20] = 0

    def marks(sheet, **_):
        n, _, _, mid = cv2.connectedComponentsWithStats((sheet[..., 0] < 60).astype(np.uint8))
        return [recognize.reader.Line("x", x / sheet.shape[1], y / sheet.shape[0]) for x, y in mid[1:]]
    monkeypatch.setattr(recognize.reader, "find", marks)
    got = recognize._ends(img, corners)
    assert [len(x) for x in got] == [1, 1, 1]
    for n, (line,) in enumerate(got):
        assert abs(line.x * w - (100 * (n + 1) + 10)) < 4 and abs(line.y * h - 960) < 4
