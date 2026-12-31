"""The lens: a camera frame answered with the cards in it, and nothing kept of it."""
import threading
import time

import cv2
import numpy as np
import pytest
from conftest import auth
from test_pictures import STRAIGHT, drawn, photo_of

from hmcards import errors, lens, pictures


def sent(client, img=None, **headers):
    data = cv2.imencode(".jpg", np.zeros((120, 90, 3), np.uint8) if img is None else img)[1].tobytes()
    return client.post("/api/hm/lens", content=data, headers={"Content-Type": "image/jpeg", **headers})


@pytest.fixture
def sees(monkeypatch):
    """What the index finds, as (id, score, left edge), on a frame of 90 by 120."""
    says = [("base1-4", 200, 9)]
    monkeypatch.setattr(pictures, "ready", lambda folder: True)
    monkeypatch.setattr(pictures, "search", lambda folder, img: [
        pictures.Hit(i, s, np.float32([[x, 12], [x + 27, 12], [x + 27, 60], [x, 60]])) for i, s, x in says])
    return says


def test_a_frame_names_the_card_and_where_it_lies(client, sees):
    r = sent(client, **{"Accept-Language": "de"})
    assert r.status_code == 200 and r.json() == {"cards": [{
        "card": "base1-4", "name": "Flammli", "set": "Grundset", "number": "4/102", "sure": True, "score": 200,
        "corners": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.5], [0.1, 0.5]]}]}
    assert sent(client, **{"Accept-Language": "en"}).json()["cards"][0]["name"] == "Flameling"


def test_nothing_is_stored(client, sees):
    sent(client)
    assert client.get("/api/hm/scans").json()["items"] == []


def test_two_cards_and_a_shared_picture(client, sees):
    sees[:] = [("base1-4", 200, 5), ("base1-58", 190, 50), ("base1-80", 150, 50)]
    assert [(c["card"], c["sure"]) for c in sent(client).json()["cards"]] == [("base1-4", True), ("base1-58", False)]


def test_no_card_is_an_empty_answer(client, sees):
    sees[:] = [("base1-4", pictures.GOOD - 1, 9)]
    assert sent(client).json() == {"cards": []}


def test_what_is_refused(client, sees):
    post = lambda data, kind="image/jpeg", **h: client.post("/api/hm/lens", content=data, headers={"Content-Type": kind, **h}).status_code  # noqa: E731
    assert post(b"no picture") == 400 and post(b"x", "text/plain") == 415
    assert post(b"\0" * (lens.MAX_BYTES + 1)) == 413
    assert sent(client, np.zeros((2100, 2000, 3), np.uint8)).status_code == 400
    assert sent(client, **auth("stranger")).status_code == 403


def test_the_newest_frame_of_a_person_wins(monkeypatch):
    started, go, seen = threading.Event(), threading.Event(), []

    def frame(data):
        seen.append(data)
        started.set()
        go.wait(5)
        raise errors.Invalid("enough")
    monkeypatch.setattr(lens, "frame", frame)
    eye, out = lens.Lens(), {}

    def look(sub, data):
        try:
            out[data] = eye.look(None, None, sub, data, "en")
        except errors.Invalid:
            out[data] = "searched"
    jobs = []
    for sub, data in (("anna", b"1"), ("anna", b"2"), ("ben", b"3"), ("anna", b"4")):
        jobs.append(threading.Thread(target=look, args=(sub, data)))
        jobs[-1].start()
        started.wait(5)
        until = time.time() + 5
        while sum(eye._newest.values()) < len(jobs) and time.time() < until:
            time.sleep(0.005)
    go.set()
    [j.join(5) for j in jobs]
    assert out == {b"1": "searched", b"2": None, b"3": "searched", b"4": "searched"}     # another person's is not in the way


def test_on_real_points(tmp_path):
    from test_pictures import Pictures, listed
    pictures.build(listed(8), Pictures(), tmp_path, threading.Event())
    (hits,) = pictures.lying(pictures.search(tmp_path, cv2.resize(photo_of(drawn(7), STRAIGHT), (338, 450))))
    assert hits[0].id == "x-7"
