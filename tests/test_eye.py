"""A photo the card index does not settle: the picture model names a Pokémon that is no card, or reads the card again."""
import io

import pytest
from conftest import auth, child, png, scan
from PIL import Image

from hmcards import eye, hmai


@pytest.fixture
def model(client, reads):
    """The purpose on, and a photo in which the card index finds nothing."""
    client.home.settings["ai_vision"] = {"backend": "openai", "model": "invented"}
    reads["found"] = []
    return client.app.state.model


def toy(*named):
    return {"subject": "pokemon", "card": None, "pokemon": [{"name": n, "dex": d} for n, d in named]}


def paper(name="Funki", number="58", size=102, language="de"):
    return {"subject": "card", "card": {"name": name, "number": number, "set_size": size, "language": language}, "pokemon": []}


def matches(client, s):
    return client.get("/api/hm/matches", params={"scan": s["id"]}).json()["items"]


def test_a_toy_is_a_result_without_a_value(client, model):
    model.says = toy(("Sparkle", 25))
    s = scan(client)
    # the phones in use draw `saved` without a card as a finished result
    assert (s["state"], s["title"], s["alongside"], s["card"]) == ("saved", "Sparkle", "Funki", None)
    assert (s["value"], s["cents"], s["set"], s["language"]) == (None, None, None, None)
    assert "0.4 m" in s["description"] and s["types"] == "Electric" and "no value" in s["message"] and s["picture"]
    assert "Fights:" in s["description"] and matches(client, s) == []
    de = client.get(f"/api/hm/scans/{s['id']}", headers=auth(lang="de")).json()
    assert de["title"] == "Funki" and "ohne Wert" in de["message"]
    assert client.get(f"/api/hm/scans/{s['id']}", headers=auth(lang="ru")).json()["title"] == "Sparkle"


def test_it_goes_into_no_collection(client, model):
    model.says = toy(("Sparkle", 25))
    r = client.post(f"/api/hm/items/collect/{scan(client)['id']}", json={"child": child(client)})
    assert r.status_code == 409 and client.get("/api/hm/cards").json()["items"] == []


def test_the_name_decides_and_an_unknown_one_is_dropped(client, model):
    model.says = toy(("Inventimon", 9), ("Sparkle", 4))
    assert scan(client)["title"] == "Sparkle"
    model.says = toy(("Mega Flameling X", 4))
    assert scan(client)["title"] == "Flameling"
    model.says = toy(("Inventimon", 9))
    assert scan(client)["state"] == "none"


def test_another_one_on_the_page(client, model):
    model.says = toy(("Sparkle", 25), ("Flameling", 4))
    s = scan(client)
    assert "Flameling" in s["message"]
    page = client.get(f"/scans/{s['id']}").text
    assert "Sparkle</h2>" in page and "Is it another one?" in page and "€" not in page
    client.post(f"/scans/{s['id']}/species", data={"dex": "4"})
    assert client.get(f"/api/hm/scans/{s['id']}").json()["title"] == "Flameling"
    assert client.post(f"/scans/{s['id']}/species", data={"dex": "7"}).status_code == 404
    assert "Pokémon seen: 1" in client.get("/scans").text
    # it was a card after all: search, then confirm as ever
    found = client.get(f"/scans/{s['id']}", params={"q": "Flameling"}).text
    assert f"/scans/{s['id']}/card/" in found


@pytest.mark.parametrize("reason", [None, "blurred"])
def test_a_card_read_by_the_model(client, model, reads, reason):
    reads["reason"], model.says = reason, paper()
    s = scan(client)
    assert (s["state"], s["title"], s["reason"], s["language"]) == ("matches", "Funki", None, "German")
    assert [m["number"] for m in matches(client, s)] == ["58/102"]


def test_the_model_adds_to_what_was_found(client, model, reads):
    reads.update(found=[("base1-4", "de")], sure=False)
    model.says = paper(number="")
    s = scan(client)
    assert s["state"] == "unsure" and [m["title"] for m in matches(client, s)] == ["Flammli", "Funki"]
    model.says = paper(name="Nowhere", number="999", size=999)
    assert [m["title"] for m in matches(client, scan(client))] == ["Flammli"]


def test_a_certain_card_asks_nobody(client, model, reads):
    reads["found"] = [("base1-4", "de")]
    assert scan(client)["state"] == "matches" and model.asked == []


def test_off_asks_nobody(client, model):
    for value in ({"backend": "none"}, None):
        client.home.settings["ai_vision"] = value
        assert scan(client)["state"] == "none" and model.asked == []


@pytest.mark.parametrize("says", [hmai.NoModel("off"), hmai.Unavailable("away"), "not json", "[]", {"subject": "pokemon", "pokemon": "x"},
                                  {"subject": "card", "card": {"name": None}}, {"subject": "none", "pokemon": []}])
def test_no_answer_changes_nothing(client, model, says):
    model.says = says
    assert scan(client)["state"] == "none"


def test_the_place_stays_at_home(client, model):
    model.says = toy(("Sparkle", 25))
    photo = png()
    client.post("/scan", files={"photo": ("a.png", photo, "image/png")}, data={"place": "48.1,11.5"})
    (purpose, sent, _), = model.asked
    assert purpose == "vision.extract" and "48.1" not in sent["prompt"]


def test_what_is_sent_is_small_and_bare():
    out, exif = io.BytesIO(), Image.Exif()
    exif[0x8825] = {1: "N", 2: (48.0, 8.0, 0.0), 3: "E", 4: (11.0, 34.0, 0.0)}
    Image.new("RGB", (3000, 2000), "#7ab").save(out, "JPEG", exif=exif)
    sent = Image.open(io.BytesIO(eye.small(out.getvalue())))
    assert sent.size == (1280, 853) and not dict(sent.getexif())


def test_the_pages_say_where_photos_go(client):
    assert "Photos stay on this server" in client.get("/about").text and "soft toy" not in client.get("/scan").text
    client.home.settings["ai_vision"] = {"backend": "openai", "model": "invented"}
    assert "cloud service" in client.get("/about").text and "soft toy" in client.get("/scan").text


def test_declared(client):
    doc = client.get("/.well-known/hm-app.json").json()
    assert doc["ai"] == {"purposes": ["vision.extract"], "gateway": True} and doc["settings"][0]["ref"] == "ai/vision.extract"
