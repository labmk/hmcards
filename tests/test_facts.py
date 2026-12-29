"""What a result says beyond the value: the card in the game, its Pokémon in the series."""
import json
import re
import time

from conftest import auth, child, confirmed, png, saved, scan
from hmcards import facts, i18n, scans, source
from test_scan import matches

FIGHT = "Won against Blaine’s Magmar: “Volcanic Panic” (1998)"


def test_a_card_names_attacks_fights_and_friends(client):
    cid = saved(client, child(client))
    c = client.get(f"/api/hm/cards/{cid}").json()
    assert c["attacks"] == "Fire Spin: 100 damage (costs 2 R, 1 C)" and c["hp"] == "120" and c["weakness"] == "Water ×2"
    assert c["retreat"] == "free" and c["ability"] is None and c["kind"] == "Lizard Pokémon · generation 1"
    assert c["star"] == "Ash’s Charizard" and FIGHT in c["fights"].split("\n")
    de = client.get(f"/api/hm/cards/{cid}", headers=auth(lang="de")).json()
    assert de["attacks"].startswith("Feuerwirbel: 100 Schaden") and "Gewonnen gegen Pyros Magmar" in de["fights"]
    ru = client.get(f"/api/hm/cards/{cid}", headers=auth(lang="ru")).json()
    assert ru["star"] == c["star"] and ru["description"] == c["description"]
    assert "поколение 1" in ru["kind"] and "Победа над" in ru["fights"]


def test_the_scan_page_tells_the_facts_before_the_value(client):
    r = client.post("/scan", files={"photo": ("c.png", png(), "image/png")})
    assert "Fire Spin: 100 damage" in r.text and FIGHT in r.text and "€" not in r.text
    href = re.search(r"/scans/\w+/card/\d+", r.text)[0]
    assert FIGHT in client.get(href).text


def test_a_phone_reads_the_facts_in_the_texts_it_prints(client):
    """Its scan page prints a match's line and a scan's description, and no field it does not know."""
    line = matches(client, scan(client)["id"])[0]["line"].split("\n")
    assert "Attacks: Fire Spin: 100 damage (costs 2 R, 1 C)" in line and FIGHT in line
    s = confirmed(client)
    assert FIGHT in s["description"].split("\n") and "attacks" not in s


def test_a_slow_source_does_not_hold_the_scan(client, monkeypatch):
    monkeypatch.setattr(scans, "PATIENCE", 0.05)
    slow = client.src.card
    monkeypatch.setattr(client.src, "card", lambda *a: (time.sleep(1), slow(*a))[1])
    began = time.time()
    s = scan(client)
    assert time.time() - began < 0.9 and matches(client, s["id"])[0]["title"]


def test_facts_stored_before_attacks_were_asked_for_show_nothing():
    t = i18n.translator("en")
    assert not any(facts.card({"category": "pokemon"}, t).values()) and not any(facts.card(None, t).values())
    assert facts.kind({"id": 4, "names": {}}, t) is None and not any(facts.series(None, t).values())


def test_every_story_reads_in_each_interface_language():
    for dex in facts._stories():
        for lang in i18n.tables():
            got = facts.series({"id": int(dex)}, i18n.translator(lang))
            assert got["star"] and (got["fights"] or got["friends"])


def test_the_source_gives_the_card_in_this_apps_words():
    got = source._detail({"id": "a-1", "name": "X", "hp": 90, "retreat": 2, "attacks": [{"name": "Hit", "damage": "30+", "cost": ["Fire"]}, {"cost": []}],
                          "weaknesses": [{"type": "Water", "value": "×2"}], "abilities": [{"name": "Glow", "effect": "long"}]})
    assert got["attacks"] == [{"name": "Hit", "damage": "30+", "cost": ["Fire"]}] and got["abilities"] == ["Glow"]
    assert (got["hp"], got["retreat"], got["weaknesses"], got["resistances"]) == (90, 2, ["Water ×2"], []) and "long" not in json.dumps(got)
