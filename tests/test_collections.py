"""The children's collections: counted copies, totals, moving, removing, and the walk a phone carries."""
from conftest import auth, child, saved


def tabs(client):
    return client.get("/api/hm/items/child").json()["items"]


def cards(client, **q):
    return client.get("/api/hm/cards", params=q).json()["items"]


def test_two_children(client):
    a, b = child(client), child(client, "Ben")
    saved(client, a)
    saved(client, a)                                     # the same card, language and variant is counted
    saved(client, a, variant="normal")
    saved(client, b)
    assert [(c["count"], c["variant"]) for c in cards(client, child=a)] == [(1, "normal"), (2, "holo")]
    assert [x["cents"] for x in tabs(client)] == [3 * 2340, 2340, None]
    assert tabs(client)[0]["line"].startswith("3 cards · about")
    assert len(cards(client)) == 3
    assert client.get("/api/hm/children").json()["items"][1]["title"] == "Ben"


def test_children_are_hmcs_people(client):
    assert [x["name"] for x in tabs(client)] == ["Anna", "Ben", "Lena"]      # not the admin, nor who may not open the app
    shown = [c["id"] for c in client.get("/api/hm/children").json()["items"]]
    assert shown == [child(client, "Lena")]              # who signs in gets a tab with the first card
    saved(client, child(client))
    client.home.household = [p | {"display": p["display"].replace("Anna", "Anna Maria")} for p in client.home.household if p["handle"] != "lena"] + [{"handle": "tom", "display": "Tom", "sign_in": False}]
    client.home.version = "2"
    assert [x["name"] for x in tabs(client)] == ["Anna Maria", "Ben", "Tom"]
    client.home.household = []
    client.home.version = "3"
    assert [x["name"] for x in tabs(client)] == ["Anna Maria"]               # it holds a card


def test_a_child_sees_only_their_own(client):
    a, b = child(client), child(client, "Ben")
    x = saved(client, b)
    ben, anna = auth("ben"), auth("anna")
    assert [i["id"] for i in client.get("/api/hm/items/child", headers=anna).json()["items"]] == [a]
    assert [c["id"] for c in client.get("/api/hm/children", headers=ben).json()["items"]] == [b]
    assert client.get("/api/hm/cards", headers=anna).json()["items"] == []
    assert client.get("/api/hm/cards", params={"child": b}, headers=anna).status_code == 404
    assert client.get("/api/hm/search", params={"q": "flammli"}, headers=anna).json()["rows"] == []
    uri = f"hm://hmcards/card/{x}"
    assert client.get("/api/hm/resolve", params={"uri": uri}, headers=anna).status_code != 200 \
        or not client.get("/api/hm/resolve", params={"uri": uri}, headers=anna).json().get("label")
    for method, path, body in (("PATCH", f"card/{x}", {"count": 9}), ("DELETE", f"card/{x}", None), ("POST", f"move/{x}", {"to": a})):
        r = client.request(method, f"/api/hm/items/{path}", json=body, headers=anna) if body else client.delete(f"/api/hm/items/{path}", headers=anna)
        assert r.status_code == 404, path
        assert client.get(f"/cards/{x}", headers=anna).status_code == 404
    for path, data in ((f"/cards/{x}/edit", {"language": "de", "variant": "holo", "count": 5}), (f"/cards/{x}/move", {"to": a}), (f"/cards/{x}/delete", {})):
        client.post(path, data=data, headers=anna)
    assert cards(client)[0]["count"] == 1 and cards(client, child=b)
    assert client.post(f"/api/hm/items/move/{x}", json={"to": a}, headers=ben).status_code == 404      # not into another's


def test_the_walk_of_a_child(client):
    a, b = child(client), child(client, "Ben")
    x = saved(client, b)
    body = client.get("/api/hm/sync", headers=auth("ben")).json()
    assert {c["uri"] for c in body["changes"] if "item" in c and c["item"]} == {f"hm://hmcards/child/{b}", f"hm://hmcards/card/{x}"}
    client.post(f"/api/hm/items/move/{x}", json={"to": a})
    gone = client.get("/api/hm/sync", params={"since": body["as_of"]}, headers=auth("ben")).json()["changes"]
    assert next(c for c in gone if c["uri"].endswith(f"card/{x}")).get("deleted") is True


def test_edit_move_delete(client):
    a, b = child(client), child(client, "Ben")
    x, y = saved(client, a), saved(client, a, variant="normal")
    r = client.patch(f"/api/hm/items/card/{x}", json={"count": 4}).json()
    assert r["count"] == 4 and r["variant"] == "holo"
    r = client.patch(f"/api/hm/items/card/{y}", json={"language": "German", "variant": "holo", "count": 1}).json()
    assert r["count"] == 5 and len(cards(client)) == 1   # it became the same card: one row, both counts
    assert client.patch(f"/api/hm/items/card/{y}", json={"count": 0}).status_code == 400
    assert client.post(f"/api/hm/items/move/{y}", json={"to": b}).json()["child"] == [f"hm://hmcards/child/{b}"]
    assert cards(client, child=a) == [] and client.delete(f"/api/hm/items/card/{y}").status_code == 204
    assert client.delete(f"/api/hm/items/card/{y}").status_code == 404


def test_search_and_pages(client):
    a = child(client)
    saved(client, a)
    saved(client, a, variant="normal")
    assert len(cards(client, q="flameling")) == 2 and cards(client, q="4/102") and not cards(client, q="funki")
    first = client.get("/api/hm/cards", params={"limit": 1}).json()
    second = client.get("/api/hm/cards", params={"limit": 1, "after": first["next"]}).json()
    assert first["items"][0]["id"] != second["items"][0]["id"] and second["next"] is None
    r = client.get("/api/hm/search", params={"q": "flammli"}).json()
    assert len(r["rows"]) == 2 and r["rows"][0]["snippet"].startswith("Anna · ")
    uri = r["rows"][0]["from"]["uri"]
    assert client.get("/api/hm/resolve", params={"uri": uri}).json()["label"] == "Flammli"


def test_the_walk_and_the_lists_agree(client):
    a = child(client)
    x = saved(client, a)
    body = client.get("/api/hm/sync").json()
    assert {c["uri"].split("/")[3] for c in body["changes"]} == {"child", "card"}
    assert next(c["item"] for c in body["changes"] if "/card/" in c["uri"]) == cards(client)[0]
    etag = client.patch(f"/api/hm/items/card/{x}", json={"count": 3}).headers["etag"]
    changes = client.get("/api/hm/sync", params={"since": body["as_of"]}).json()["changes"]
    assert {c["uri"].split("/")[3] for c in changes} == {"child", "card"}       # the tab's total moved with it
    r = client.patch(f"/api/hm/items/card/{x}", json={"count": 4}, headers={"If-Match": '"0"'})
    assert r.status_code == 412
    assert client.patch(f"/api/hm/items/card/{x}", json={"count": 4}, headers={"If-Match": etag}).status_code == 200
