"""The pages with scripts off: every step of the flow is a link or a form."""
import re

import pytest
from conftest import auth, child, png, saved
from hmcards import i18n


def post(client, path, **data):
    return client.post(path, data=data)


def shoot(client):
    return client.post("/scan", files={"photo": ("c.png", png(), "image/png")})


def test_the_whole_flow(client):
    r = shoot(client)
    sid = str(r.url).rsplit("/", 1)[1]
    row = re.search(r'name="row" value="(\d+)"', r.text)[1]
    assert r.status_code == 200 and '<option value="de" selected>' in r.text and '<option value="normal" selected>' in r.text and "€23.40" in r.text
    r = post(client, f"/scans/{sid}/confirm", row=row, language="de", variant="holo")
    assert '<option value="holo" selected>' in r.text
    assert '<p class="worth">€23.40</p>' in r.text and "Cardmarket" not in r.text and "selling price" not in r.text
    result = r.text[r.text.index('<div class="result">'):]
    price, about = (result.index(x) for x in ('class="worth"', "<summary>About this card"))
    assert result.index("card-img") < price < about < result.index('class="about"')        # the picture on top, the facts in a closed fold
    assert "<details open" not in result and "next card" not in r.text
    client.home.household = [p | {"display": f"<{p['display']}>"} for p in client.home.household]
    r = client.get(f"/scans/{sid}")
    assert "&lt;Anna&gt;" in r.text and "<Anna>" not in r.text
    kid = re.search(r'value="(\d+)">&lt;Anna', r.text)[1]
    assert "In a collection" in post(client, f"/scans/{sid}/collect", child=kid).text
    r = client.get(f"/collections?child={kid}")
    assert "Flammli" in r.text and "1 card, ~€23" in r.text and "1 card · about €23.40" in r.text


def test_a_card_that_is_not_certain_is_picked_with_one_press(client, reads):
    reads["sure"] = False
    r = shoot(client)
    sid, rows = str(r.url).rsplit("/", 1)[1], re.findall(r'name="row" value="(\d+)"', r.text)
    assert "Not sure" in r.text and len(rows) == 2 and "€" not in r.text
    assert "€0.50" in post(client, f"/scans/{sid}/confirm", row=rows[1]).text
    r = client.get(f"/scans/{sid}?other=1")
    assert f'href="/scans/{sid}"' in r.text                      # Back leads to the result
    assert "Which one is it?" in r.text and re.findall(r'name="row" value="(\d+)"', r.text) == rows


def test_the_children(client):
    def names(who):
        return re.findall(r'<a href="/\?child=[^>]*>(.*?)</a>', client.get("/", headers=auth(who)).text)
    saved(client, child(client))
    assert names("boss") == ["Anna", "Lena"] and names("ben") == []   # a child alone has no strip
    sid = str(client.post("/scan", files={"photo": ("c.png", png(), "image/png")}, headers=auth("ben")).url).rsplit("/", 1)[1]
    row = client.conn.execute("SELECT row FROM cat_card WHERE id = 'base1-4' AND lang = 'de'").fetchone()[0]
    r = client.post(f"/scans/{sid}/confirm", data={"row": row, "language": "de", "variant": "holo"}, headers=auth("ben"))
    assert "Add to my collection" in r.text and "Anna" not in r.text and "Lena" not in r.text


def test_where_a_photo_was_taken(client):
    def at(photo, **data):
        r = client.post("/scan", files={"photo": ("c.png", photo, "image/png")}, data=data)
        x = client.get(f"/api/hm/scans/{str(r.url).rsplit('/', 1)[1]}").json()
        return x["place"] and (x["place"]["lat"], x["place"]["lon"])
    assert at(png()) is None and at(png(), place="-12.5,45.25") == (-12.5, 45.25)
    assert at(png(gps=((10, 30, 0), "S", (20, 15, 0), "E")), place="1,2") == (-10.5, 20.25)     # the photo's own comes first
    assert "cannot be read" in client.post("/scan", files={"photo": ("c.png", png(), "image/png")}, data={"place": "91,0"}).text


def test_retake_and_end(client, reads):
    reads["reason"] = "glare"
    assert "Light reflects" in shoot(client).text
    reads["reason"] = None
    sid = str(shoot(client).url).rsplit("/", 1)[1]
    assert "nothing saved" in post(client, f"/scans/{sid}/end").text
    assert client.get(f"/scans/{sid}").status_code == 404
    assert "Use JPEG" in client.post("/scan", files={"photo": ("a.txt", b"hello", "text/plain")}).text


def test_search_in_a_scan(client):
    sid = str(shoot(client).url).rsplit("/", 1)[1]
    assert "Helfer" in client.get(f"/scans/{sid}?q=helfer").text
    assert "Nothing found" in client.get(f"/scans/{sid}?q=zzz").text


def test_manage(client):
    a, b = child(client), child(client, "Ben")
    x = saved(client, a)
    assert "Saved" in post(client, f"/cards/{x}/edit", language="en", variant="normal", count="3").text
    assert "1 to 999" in post(client, f"/cards/{x}/edit", language="en", variant="normal", count="0").text
    assert "Moved" in post(client, f"/cards/{x}/move", to=b).text
    assert "×3" in client.get(f"/collections?child={b}").text
    assert "Delete Flameling?" in client.get(f"/cards/{x}/delete").text
    assert "Card deleted" in post(client, f"/cards/{x}/delete").text


@pytest.mark.parametrize("lang,locale,word", [("de", "de", "Karten"), ("en", "en", "Cards"),
                                             ("ru-RU", "ru", "Карты"), ("fr", "en", "Cards")])
def test_languages(client, lang, locale, word):
    r = client.get("/", headers=auth(lang=lang))
    assert f'<html lang="{locale}">' in r.text
    assert f">{word}</a>" in r.text and r.headers["vary"] == "Accept-Language"


@pytest.mark.parametrize("lang", ["de", "ru"])
def test_the_tables_match(lang):
    t = i18n.tables()
    assert set(t[lang]) == set(t["en"])
    for k, v in t["en"].items():
        assert set(re.findall(r"\{(\w+)\}", v)) == set(re.findall(r"\{(\w+)\}", t[lang][k])), k


def test_another_site_cannot_post(client):
    assert client.post("/scan", data={"place": ""}, headers={"Origin": "https://evil.test"}).status_code == 403
    assert client.post("/api/hm/items/scan", content='{"photo":"x"}', headers={"Content-Type": "text/plain"}).status_code == 415
    x = saved(client, child(client))
    assert client.delete(f"/api/hm/items/card/{x}", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_both_sections_have_the_same_header_and_the_camera(client):
    x = saved(client, child(client))
    for path, on in (("/", "Cards"), ("/scans", "Scans")):
        page = client.get(path).text
        assert "<h1>HMCards</h1>" in page and f'aria-current="page">{on}</a>' in page and page.count("<h1") == 1
        assert 'class="b corner" href="/scan"' in page and 'id="quick"' in page
    for path in ("/scan", f"/cards/{x}", "/about", f"/cards/{x}/delete"):
        page = client.get(path).text
        assert 'class="b back"' in page and 'class="pill"' not in page and page.count("<h1") == 1, path
    page = client.get("/about").text  # CC BY-SA: source and licence as links
    assert 'href="https://www.pokewiki.de"' in page and 'by-sa/3.0/"' in page
    assert client.get("/collections?child=2", follow_redirects=False).headers["location"] == "/?child=2"


def test_the_child_opened_last_opens_again(client):
    saved(client, child(client)), saved(client, child(client, "Lena"))
    assert 'class="on" aria-current="page">Lena' in client.get(f"/?child={child(client, 'Lena')}").text
    assert 'class="on" aria-current="page">Lena' in client.get("/").text


def test_an_empty_collection_and_a_scan_that_is_gone_say_what_to_do(client):
    assert "Lena has no cards yet" in client.get(f"/?child={child(client, 'Lena')}").text
    r = client.get("/scans/nothing")
    assert r.status_code == 404 and "Scan card" in r.text and "To the cards" in r.text
    assert "No scans in the last day" in client.get("/scans").text


def test_scans_are_sorted_by_whether_they_were_added(client):
    saved(client, child(client))
    shoot(client)
    page = client.get("/scans").text
    assert "Not added yet: 1" in page and "Added: 1" in page and page.index("Not added yet") < page.index("Added: 1")


def test_several_cards_move_and_go_at_once(client):
    a, b = child(client), child(client, "Lena")
    x = saved(client, a)
    ben = auth("ben")
    assert client.post("/selection/delete", data={"ids": str(x), "from": b}, headers=ben).status_code == 200
    assert client.conn.execute("SELECT count(*) FROM card").fetchone()[0] == 1, "another child's cards stay"
    assert "Cards moved" in post(client, "/selection/move", ids=str(x), to=b, **{"from": a}).text
    assert client.conn.execute("SELECT child FROM card").fetchone()[0] == int(b)
    assert client.post("/selection/delete", data={"ids": "", "from": b}).status_code == 400
    assert "Cards removed" in post(client, "/selection/delete", ids=str(x), **{"from": b}).text
    assert client.conn.execute("SELECT count(*) FROM card").fetchone()[0] == 0


def test_search_finds_this_child_the_others_and_every_known_card(client):
    a = child(client)
    saved(client, a), saved(client, child(client, "Lena"))
    page = client.get("/search", params={"q": "flam", "child": a}).text
    assert page.index("Anna has") < page.index("Other children") < page.index("All known cards")
    known = re.search(r"/known/\d+", page)[0]
    assert "€" not in client.get(known).text and "Known card" in client.get(known).text
    alone = client.get("/search", params={"q": "flam"}, headers=auth("ben")).text
    assert "All known cards" in alone and "Other children" not in alone and "Lena" not in alone and "Anna" not in alone
    assert "Nothing found" in client.get("/search?q=zzzz").text


def test_order_and_type(client):
    a = child(client)
    saved(client, a)
    for order in ("newest", "value", "name", "number", "nonsense"):
        assert client.get(f"/?child={a}&order={order}").status_code == 200
    page = client.get(f"/?child={a}").text
    kinds = re.findall(r"type=(\w+)", page)
    for k in kinds:
        assert "/cards/" in client.get(f"/?child={a}&type={k}").text
    assert "Nothing found" in client.get(f"/?child={a}&type=nothing").text
