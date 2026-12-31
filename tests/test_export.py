"""A collection as a CSV file, and the languages of Asia."""
import csv
import io

import pytest
from conftest import auth, child, saved

from hmcards import recognize, source, views
from hmcards.reader import Line


def test_export(client):
    a = child(client)
    saved(client, a)
    saved(client, a)
    client.conn.execute("UPDATE card SET set_name = '=1+1'")
    r = client.get("/export", params={"child": a})
    assert r.headers["content-type"].startswith("text/csv") and "Anna.csv" in r.headers["content-disposition"]
    head, row = csv.reader(io.StringIO(r.content.decode("utf-8-sig")))
    assert head[0] == "Name" and row[:8] == ["Flammli", "Flameling", "'=1+1", "4/102", "German", "Holo", "2", "23.40"]
    de = client.get("/export", params={"child": a}, headers=auth(lang="de")).content.decode("utf-8-sig")
    assert ";23,40;" in de
    assert f"/export?child={a}" in client.get("/", params={"child": a}).text


def test_a_child_exports_only_their_own(client):
    b = child(client, "Ben")
    saved(client, b)
    assert client.get("/export", params={"child": b}, headers=auth("anna")).status_code == 404
    assert client.get("/export", params={"child": b}, headers=auth("ben")).status_code == 200
    assert client.get("/export", params={"child": "x"}).status_code == 404


def test_every_language_has_its_words(client):
    assert set(views.LANGUAGES) == set(source.LANGUAGES)
    page = client.get("/about")
    assert page.status_code == 200


@pytest.mark.parametrize("text, lang", [("この宝可夢 ワザのダメージ ポケモン カード", "ja"),
                                        ("寶可夢進化對戰場上的這隻寶可夢受到傷害選擇對手的", "zh-tw"),
                                        ("宝可梦进化对战场上的这只宝可梦受到伤害选择对手的", "zh-cn")])
def test_the_script_tells_the_language(text, lang):
    assert recognize.language([Line(text, 0.5, 0.5)]) == lang
