"""Every route authenticates itself, and the documents are what HMC and the phones check."""
import json

import hmc
import pytest
from conftest import ROOT, auth, make
from fastapi.testclient import TestClient
from hmcontract import views_errors

OPEN = {"/healthz", "/.well-known/hm-app.json"}


def test_every_route_asks_for_a_token(client):
    client.headers.pop("Authorization")
    seen = 0
    for path, ops in client.app.openapi()["paths"].items():
        for method in ops:
            r = client.request(method, path.replace("{", "").replace("}", ""), follow_redirects=False)
            assert (r.status_code == 200) if path in OPEN else r.status_code == 401, (method, path, r.status_code)
            seen += 1
    assert seen > 30


def test_who_is_refused(client):
    assert client.get("/api/hm/cards", headers=auth("stranger")).status_code == 403
    assert client.get("/api/hm/cards", headers=auth("hmc")).status_code == 403
    client.headers.pop("Authorization")
    r = client.get("/collections", headers={"Accept": "text/html"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/_hmc/login?next=/collections"
    hmc.sign_in(client, "anna", "user")
    assert client.get("/collections").status_code == 200


def test_app_settings_are_for_admins(client):
    assert "App settings" not in client.get("/", headers=auth("anna")).text
    assert "App settings" in client.get("/", headers=auth("boss")).text


def test_the_views_document(client):
    doc = client.get("/api/hm/views").json()
    assert not views_errors(doc)
    entities = doc["entities"]
    card = next(entity for entity in entities if entity["kind"] == "card")
    labels = {field["key"]: field["label"]["ru"] for field in card["fields"]}
    assert {key: labels[key] for key in ("language", "variant", "child")} == {
        "language": "Язык", "variant": "Вариант", "child": "Коллекция",
    }
    assert card["list"]["filters"][0]["label"]["ru"] == "Коллекция"
    assert all("ru" in entity["title"] for entity in entities)
    assert all("ru" in field["label"] for entity in entities for field in entity["fields"])
    assert all("ru" in action["label"] for entity in entities for action in entity.get("actions", []))
    forms = [item for entity in entities for action in entity.get("actions", [])
             for item in action.get("form", [])]
    assert all(item["labels"]["en"] == item["label"] for item in forms)
    assert {item["label"]: item["labels"]["ru"] for item in forms} == {
        "Language": "Язык", "Variant": "Вариант", "Collection": "Коллекция",
        "Photo": "Фото", "Place": "Место", "Number of copies": "Количество экземпляров",
    }
    assert {item["key"]: item["choices"] for item in forms if item["type"] == "enum"} == {
        "language": [
            "English", "German", "Italian", "French", "Spanish", "Portuguese", "Japanese",
            "Korean", "Chinese (traditional)", "Chinese (simplified)", "Thai", "Indonesian",
        ],
        "variant": ["normal", "holo", "reverse holo", "first edition"],
    }
    keys = {e["kind"]: [f["key"] for f in e["fields"]] for e in doc["entities"]}
    for kind, path in (("card", "/api/hm/cards"), ("child", "/api/hm/items/child"), ("scan", "/api/hm/scans")):
        assert set(keys[kind]) >= {k for i in client.get(path).json()["items"] for k in i} - {"id"}


@pytest.mark.parametrize("base", ["", "/hmcards"])
def test_mounted(tmp_path, src, reads, base):
    with TestClient(make(tmp_path, src, base), headers=auth()) as c:
        d = c.get(f"{base}/.well-known/hm-app.json").json()
        assert d["base_path"] == (base or "/") and d["version"] == (ROOT / "VERSION").read_text().strip()
        page = c.get(f"{base}/").text
        assert f'action="{base}/scan"' in page and (not base or 'href="/collections' not in page)


def test_the_deploy_label():
    label = json.loads((ROOT / "hm-deploy.json").read_text())
    assert label["run_as"] == 10154 and label["readonly_root"] is True
