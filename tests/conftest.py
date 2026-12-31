import hashlib
import io
import json
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "vendor" / "hmkit" / "tools")]

import hmc  # noqa: E402

hmc.install_env()   # the environment HMC sets on the pod: create_app() reads its keys from it
from fake_source import Fake  # noqa: E402
from hmcards import catalogue, photo, recognize  # noqa: E402
from hmcards.main import create_app  # noqa: E402

LEVELS = {"boss": "admin", "stranger": None, "hmc": None}


def auth(sub: str = "boss", lang: str = "en") -> dict:
    return {"Authorization": "Bearer " + hmc.token(sub, LEVELS.get(sub, "user")), "Accept-Language": lang}


class Home:
    """What HMC answers on app/state (hmstate.AppState): an invented household. Lena never signs in."""
    def __init__(self):
        self.version = "1"
        self.people = [{"handle": h, "display": h.title(), "email": None, "level": LEVELS.get(h, "user")} for h in ("boss", "anna", "ben")]
        self.household = [{"handle": h, "display": h.title(), "sign_in": h != "lena"} for h in ("boss", "anna", "ben", "lena", "guest")]

        self.settings = {}

    def get(self, key, default=None):
        return self.settings.get(key, default)

    def start(self):
        pass

    stop = start


@pytest.fixture
def src():
    return Fake()


@pytest.fixture
def reads(monkeypatch):
    """What recognition says about the next photo: a list of (card id, language), first best, and whether
    it is sure; `more`: the same for the other cards in it; or a reason to take it again. The reading itself needs its models: tests/test_photo.py."""
    says = {"found": [("base1-4", "de"), ("base1-58", "de")], "sure": True, "reason": None, "more": []}

    def cards(conn, _src, _folder, data):
        if data[:4] != b"\x89PNG":
            raise ValueError("not a picture")
        if says["reason"]:
            raise photo.Unusable(says["reason"])
        if not says["found"]:
            raise recognize.NoMatch()
        return [([dict(catalogue.of(conn, i)[lang]) for i, lang in found], sure)
                for found, sure in ((says["found"], says["sure"]), *says["more"])]
    monkeypatch.setattr(recognize, "cards", cards)
    return says


class Model:
    """HMC's gateway with a picture model that answers `says`, or raises it."""
    def __init__(self):
        self.says, self.asked = {"subject": "none", "card": None, "pokemon": []}, []

    def run(self, purpose, input, job, rung="basic"):
        self.asked.append((purpose, input, job))
        if isinstance(self.says, Exception):
            raise self.says
        return {"output": self.says if isinstance(self.says, str) else json.dumps(self.says), "model": "invented/model"}


def make(tmp_path, src, base=""):
    home, model = Home(), Model()
    app = create_app(tmp_path, base_path=base, src=src, worker=False, state=home, ai=model)
    app.state.home, app.state.model = home, model
    app.state.worker.turn()       # the catalogue, as the thread would fetch it
    return app


@pytest.fixture
def client(tmp_path, src, reads):
    with TestClient(make(tmp_path, src), headers=auth()) as c:
        c.conn, c.work, c.src, c.home = c.app.state.conn, c.app.state.worker, src, c.app.state.home
        yield c


def png(gps=None) -> bytes:
    from PIL import Image
    out, exif = io.BytesIO(), Image.Exif()
    if gps:
        exif[0x8825] = {1: gps[1], 2: tuple(map(float, gps[0])), 3: gps[3], 4: tuple(map(float, gps[2]))}
    Image.new("RGB", (40, 56), "#7ab").save(out, "PNG", exif=exif)
    return out.getvalue()


def staged(client, data: bytes | None = None, who: str = "boss", kind: str = "image/png") -> str:
    data, uid = data or png(), str(uuid.uuid4())
    r = client.put(f"/api/hm/stage/{uid}", files={"file": ("card.png", data, kind)},
                   data={"sha256": hashlib.sha256(data).hexdigest(), "filename": "card.png"}, headers=auth(who))
    assert r.status_code in (200, 201), r.text
    return uid


def scan(client, who: str = "boss") -> dict:
    r = client.post("/api/hm/items/scan", json={"photo": staged(client, who=who)}, headers=auth(who))
    assert r.status_code == 201, r.text
    return r.json()


def confirmed(client, language="German", variant="holo") -> dict:
    s = scan(client)
    m = client.get("/api/hm/matches", params={"scan": s["id"]}).json()["items"][0]
    r = client.post(f"/api/hm/items/match/{m['id']}", json={"language": language, "variant": variant})
    assert r.status_code == 200, r.text
    return client.get(f"/api/hm/scans/{s['id']}").json()


def child(client, name="Anna") -> str:
    """The collection of a person of the household; its id."""
    return next(x["id"] for x in client.get("/api/hm/items/child").json()["items"] if x["name"] == name)


def saved(client, to: str, **kw) -> str:
    """A card in collection `to`; its id."""
    s = confirmed(client, **kw)
    r = client.post(f"/api/hm/items/collect/{s['id']}", json={"child": to})
    assert r.status_code == 200, r.text
    return r.json()["card"].rsplit("/", 1)[1]
