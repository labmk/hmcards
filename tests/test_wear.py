"""The look for wear: asked by a person, a warning beside the value and never another value."""
import pytest
from conftest import auth, confirmed, png, scan

from hmcards import eye, hmai


@pytest.fixture
def model(client):
    client.home.settings["ai_vision"] = {"backend": "openai", "model": "invented"}
    return client.app.state.model


def seen(*wear, card=True):
    return {"card": card, "wear": [{"side": s, "kind": k} for s, k in wear]}


def check(client, s, *sides, data=None, **kw):
    return client.post(f"/scans/{s['id']}/wear", files={x: ("a.png", data or png(), "image/png") for x in sides}, **kw)


def again(client, s, lang="en"):
    return client.get(f"/api/hm/scans/{s['id']}", headers=auth(lang=lang)).json()


def test_a_warning_and_the_same_value(client, model):
    s = confirmed(client)
    assert model.asked == []            # a certain card is not sent by itself
    model.says = seen(("back", "edges"), ("front", "scratches"), ("back", "crease"))
    page = check(client, s, "front", "back").text
    assert "Wear on the front: scratches. Wear on the back: worn edges, a crease." in page
    (_, sent, job), = model.asked
    assert len(sent["images"]) == 2 and "second its back" in sent["prompt"] and job.startswith("wear-")
    now = again(client, s)
    assert (now["value"], now["cents"]) == (s["value"], s["cents"]) and now["cents"]
    assert now["value_note"] == s["value_note"] + " Wear on the front: scratches. Wear on the back: worn edges, a crease. The value does not take wear into account."
    assert set(now) == set(s) and "abgenutzte Kanten" in again(client, s, "de")["value_note"]


def test_the_back_alone(client, model):
    s = confirmed(client)
    model.says = seen(("front", "tear"), ("back", "stain"), ("back", "haunted"))
    page = check(client, s, "back").text
    assert "Wear on the back: a stain." in page and "tear" not in page and "shows its back" in model.asked[0][1]["prompt"]


def test_nothing_seen_promises_nothing(client, model):
    s = confirmed(client)
    model.says = seen()
    assert "No wear seen on the front or the back. A photo does not show everything." in check(client, s, "front", "back").text
    assert again(client, s)["value_note"] == s["value_note"]


@pytest.mark.parametrize("says", [seen(card=False), {"wear": []}, "not json", "[]", {"card": True, "wear": "x"}, hmai.Unavailable("away")])
def test_not_judged(client, model, says):
    s = confirmed(client)
    model.says = seen(("back", "tear"))
    check(client, s, "back")
    model.says = says
    page = check(client, s, "back").text
    assert "could not be judged" in page and "a tear" in page       # the earlier look stands


def test_refused(client, model, reads):
    reads["sure"] = False
    s = scan(client)
    assert "Condition" not in client.get(f"/scans/{s['id']}").text
    check(client, s, "back")
    reads["sure"] = True
    s, model.asked = confirmed(client), []
    assert "Choose a photo" in client.post(f"/scans/{s['id']}/wear", files={"front": ("", b"", "image/png")}).text
    assert "not a photo the app can read" in check(client, s, "back", data=b"text").text and model.asked == []
    assert check(client, s, "back", headers=auth("anna")).status_code == 404


def test_off_is_not_offered(client):
    s = confirmed(client)
    assert "Condition" not in client.get(f"/scans/{s['id']}").text
    check(client, s, "back")
    assert client.app.state.model.asked == []


def test_sent_larger_than_a_scan():
    import io
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (3200, 2000), "#7ab").save(out, "JPEG")
    assert Image.open(io.BytesIO(eye.small(out.getvalue(), eye.CLOSE))).size == (1600, 1000)
