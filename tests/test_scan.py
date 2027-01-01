"""A scan from photo to result over the phone's routes, and that nothing lasts unless a person says so."""
import time

import pytest
from conftest import Home, auth, child, confirmed, png, saved, scan, staged
from hmcards import scans, value


def matches(client, sid, **q):
    return client.get("/api/hm/matches", params={"scan": sid, **q}).json()["items"]


def test_a_certain_card_asks_nothing(client):
    """Language and variant are the likely ones; either is changed on the result, until the card is in a collection."""
    s = scan(client)
    assert (s["state"], s["title"], s["language"], s["variant"]) == ("confirmed", "Flammli", "German", "normal") and s["cents"] == 2340
    assert s["variants"] == ["normal", "holo"] and client.get("/api/hm/cards").json()["items"] == []

    def change(**body):
        return client.patch(f"/api/hm/items/scan/{s['id']}", json=body)
    x = change(variant="holo").json()
    assert (x["variant"], x["language"], x["state"]) == ("holo", "German", "confirmed")
    x = change(language="English").json()
    assert (x["variant"], x["title"]) == ("holo", "Flameling")
    assert change(variant="gold").status_code == 400 and change(count=2).status_code == 400
    # another card after all: its matches are still there, and choosing one needs no more than the choice
    m = matches(client, s["id"])[1]
    assert client.post(f"/api/hm/items/match/{m['id']}", json={}).status_code == 200
    x = client.get(f"/api/hm/scans/{s['id']}").json()
    assert (x["title"], x["variant"], x["cents"]) == ("Sparkle", "normal", 50)
    client.post(f"/api/hm/items/collect/{s['id']}", json={"child": child(client)})
    assert change(variant="holo").status_code == 409


def test_a_certain_card_without_facts_is_asked_about(client):
    client.src.down = True
    s = scan(client)
    assert (s["state"], s["value"], s["variants"]) == ("matches", None, [])
    assert client.patch(f"/api/hm/items/scan/{s['id']}", json={"variant": "holo"}).status_code == 409


def test_the_variants_offered():
    known = scans.VARIANTS
    plain = {"variants": ["normal"], "plain": 2, "foil": 14, "at": "2026-12-31"}
    assert value.variants({"variants": ["normal"], "prices": [plain]}, known) == ["normal", "reverse"]
    assert value.variants({"variants": ["normal"], "prices": [plain | {"foil": None}]}, known) == ["normal"]
    assert value.variants({"variants": ["holo"], "prices": [plain | {"variants": ["holo"]}]}, known) == ["holo"]
    assert value.variants({"variants": [], "prices": []}, known) == value.variants(None, known) == list(known)


def test_photo_to_result(client, reads):
    reads["sure"] = False
    s = scan(client)
    assert (s["state"], s["value"], s["description"]) == ("unsure", None, None)       # no value before the card is known
    found = matches(client, s["id"])
    assert [(m["title"], m["alongside"], m["set"], m["number"]) for m in found] == [
        ("Flammli", "Flameling", "Grundset", "4/102"), ("Funki", "Sparkle", "Grundset", "58/102")]
    r = client.post(f"/api/hm/items/match/{found[0]['id']}", json={"language": "German", "variant": "holo"})
    assert r.status_code == 200
    s = client.get(f"/api/hm/scans/{s['id']}", headers=auth(lang="de")).json()
    assert s["state"] == "confirmed" and s["cents"] == 2340 and s["value_date"]
    assert s["value"].split() == ["23,40", "€"] and s["value_note"] == "Der Preis unterscheidet diese Variante nicht."
    assert s["types"] == "Feuer" and s["height"] == "0,6 m" and s["weight"] == "8,5 kg" and s["evolution"] == "Flammli → Flammodon"
    assert s["description"].split("\n")[0].count(". ") == 2
    assert client.get("/api/hm/cards").json()["items"] == []                          # never saved by itself


def test_the_price_says_what_it_does_not_tell_apart(client):
    note = confirmed(client, variant="first edition")["value_note"]
    assert "this variant" in note and "language" not in note


def test_no_price(client):
    client.src.trend.clear()
    s = confirmed(client)
    assert s["value"] == "No price available" and s["cents"] is None and s["description"]


def test_outdated_price(client):
    client.src.ago = 5
    s = confirmed(client)
    assert s["outdated"] and "Outdated" in s["value_note"]


def test_source_down(client):
    client.src.down = True
    s = confirmed(client)
    assert s["state"] == "confirmed" and s["title"] == "Flammli" and s["value"] == "No price available"


def test_language_without_data(client):
    s = confirmed(client, language="Italian")
    assert "Italian" in s["shown_as"] and "English" in s["shown_as"] and s["title"] == "Flameling"


def test_trainer_is_explained(client, reads):
    reads["found"] = [("base1-80", "en")]
    s = confirmed(client)
    assert "Supporter card" in s["description"] and s["height"] is None


@pytest.mark.parametrize("reason", ["no_card", "cropped", "blurred", "glare", "unreadable"])
def test_retake_says_why(client, reads, reason):
    reads["reason"] = reason
    s = scan(client)
    assert s["state"] == "retake" and s["reason"] == reason and s["message"]


def test_unsure_and_none(client, reads):
    reads["sure"] = False
    s = scan(client)
    assert s["state"] == "unsure" and "Not sure" in s["message"] and s["title"] == "Scanned card"
    reads["found"] = []
    s = scan(client)
    assert s["state"] == "none" and matches(client, s["id"]) == []
    assert [m["title"] for m in matches(client, s["id"], q="funki")] == ["Funki"]          # by name, and by number
    assert matches(client, s["id"], q="58/102")[0]["number"] == "58/102"


def test_collect_once(client):
    a = child(client)
    s = confirmed(client)
    assert client.post(f"/api/hm/items/collect/{s['id']}", json={"child": a}).json()["state"] == "saved"
    assert client.post(f"/api/hm/items/collect/{s['id']}", json={"child": a}).status_code == 409
    assert client.get("/api/hm/cards").json()["items"][0]["count"] == 1


def test_collect_needs_the_card(client, reads):
    reads["sure"] = False
    a, s = child(client), scan(client)
    assert client.post(f"/api/hm/items/collect/{s['id']}", json={"child": a}).status_code == 409


def test_a_scan_is_its_owners(client):
    s = scan(client)
    assert client.get(f"/api/hm/scans/{s['id']}", headers=auth("ben")).status_code == 404
    assert client.get("/api/hm/scans", headers=auth("ben")).json()["items"] == []


def test_a_scan_ends(client):
    s = scan(client)
    assert client.delete(f"/api/hm/items/scan/{s['id']}").status_code == 204
    s = scan(client)
    client.conn.execute("UPDATE scan SET at = ?", (int(time.time()) - 90000,))
    assert client.get(f"/api/hm/scans/{s['id']}").status_code == 404
    client.work.turn()
    assert client.conn.execute("SELECT COUNT(*) FROM scan").fetchone()[0] == 0


def test_the_photo_is_not_kept(client, tmp_path):
    scan(client)
    data = png()
    assert not [p for p in tmp_path.rglob("*") if p.is_file() and p.read_bytes()[:8] == data[:8]]


def test_not_a_photo(client):
    uid = staged(client, b"plain text", kind="image/png")
    assert client.post("/api/hm/items/scan", json={"photo": uid}).status_code == 400


def test_before_the_catalogue(tmp_path, src, reads):
    from fastapi.testclient import TestClient

    from hmcards.main import create_app
    with TestClient(create_app(tmp_path, base_path="", src=src, worker=False, state=Home()), headers=auth()) as c:
        assert c.post("/api/hm/items/scan", json={"photo": staged(c)}).status_code == 409
        assert "still being fetched" in c.get("/scan").text


def test_a_picture_is_fetched_once(client):
    row = client.conn.execute("SELECT row FROM cat_card LIMIT 1").fetchone()[0]
    for _ in range(2):
        r = client.get(f"/api/pictures/{row}/low")
        assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert sum(a[0] == "picture" for a in client.src.asked) == 1


def test_prices_follow_every_day(client):
    saved(client, child(client))
    client.src.trend["base1-4"] = 3000
    client.conn.execute("UPDATE detail SET at = at - 90000")
    client.work.turn()
    assert client.get("/api/hm/cards").json()["items"][0]["cents"] == 3000
    client.src.down = True                                                      # the last known price stays
    client.conn.execute("UPDATE detail SET at = at - 90000")
    client.work.turn()
    assert client.get("/api/hm/cards").json()["items"][0]["cents"] == 3000


def test_items_hold_what_their_fields_declare(client):
    """A phone refuses an item whose value is not of the declared type: a picture is one path, not a pair."""
    s = confirmed(client)
    ids = {"scan": s["id"], "match": matches(client, s["id"])[0]["id"], "child": child(client)}
    ids["card"] = client.post(f"/api/hm/items/collect/{s['id']}", json={"child": ids["child"]}).json()["card"].rsplit("/", 1)[1]
    is_ = {"text": str, "image": str, "date": str, "datetime": str, "ref": str, "enum": str, "number": (int, float), "bool": bool, "geo": dict}
    for entity in client.get("/api/hm/views").json()["entities"]:
        item = client.get("/" + entity["detail"]["path"].replace("{id}", ids[entity["kind"]])).json()
        for f in entity["fields"]:
            values = item[f["key"]] if f.get("many") else [item[f["key"]]]
            for v in values:
                assert v is None or isinstance(v, is_[f["type"]]) and v in f.get("choices", [v]), (entity["kind"], f["key"], v)
        if entity["kind"] != "child":
            assert client.get("/" + item["thumb"]).status_code == client.get("/" + item["picture"]).status_code == 200
