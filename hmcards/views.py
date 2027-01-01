"""The views document (contract spec.md §13) and the items it describes, for the phone apps.

Four kinds: `scan` (the app's first screen, `custom:hmcards.scan` where a client has it), `match` (what a scan
found, or what a search over the catalogue finds), `card` (a card in a collection) and `child` (a collection). Free
text in an item is in the language the request asks for (`Accept-Language`); an enum's choices are plain
English words, since the contract gives them no labels, and the subtitle says the same translated.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from . import catalogue, collection, describe, errors, facts, i18n, mount, scans, value
from .collection import uri

LANGUAGES = {"en": "English", "de": "German", "it": "Italian", "fr": "French", "es": "Spanish", "pt": "Portuguese", "ja": "Japanese",
             "ko": "Korean", "zh-tw": "Chinese (traditional)", "zh-cn": "Chinese (simplified)", "th": "Thai", "id": "Indonesian"}
VARIANTS = {"normal": "normal", "holo": "holo", "reverse": "reverse holo", "first": "first edition"}
LAYOUT = f"custom:{mount.NAME}.scan"


def _w(key: str) -> dict:
    """A text in every language the interface has."""
    return {lang: i18n.translator(lang)(key) for lang in i18n.tables()}


def code(table: dict[str, str], word) -> str:
    """The stored code for a word of the wire."""
    for k, v in table.items():
        if v == word:
            return k
    raise errors.Invalid(f"one of: {', '.join(table.values())}", "scan.bad_choice")


def _field(key: str, type_: str, role: str | None = None, **more) -> dict:
    return {"key": key, "type": type_, "label": _w(f"field.{key}"), **({"role": role} if role else {}), **more}


def _result_fields(also: tuple = ()) -> list[dict]:
    return [_field("alongside", "text"), _field("set", "text"), _field("number", "text"),
            _field("language", "enum", choices=list(LANGUAGES.values())), _field("variant", "enum", choices=list(VARIANTS.values())),
            _field("shown_as", "text"), _field("value", "text"), _field("cents", "number"), _field("value_date", "date"),
            _field("outdated", "bool"), _field("value_note", "text"), _field("types", "text"), _field("height", "text"),
            _field("weight", "text"), _field("evolution", "text"), _field("description", "text"),
            _field("kind", "text"), *(_field(k, "text") for k in also)]


def _input(key: str, kind: str, text: str, **attributes) -> dict:
    labels = _w(text)
    return {"key": key, "type": kind, "label": labels["en"], "labels": labels, **attributes}


PICK = [_input("language", "enum", "field.language", choices=list(LANGUAGES.values())),
        _input("variant", "enum", "field.variant", choices=list(VARIANTS.values()))]


def _collection_input(key: str) -> dict:
    return _input(key, "item", "child", of="child")


def doc() -> dict:
    act = "api/hm/items/"
    return {"schema": "hm-views/1", "help": _w("help"), "entities": [
        {"kind": "scan", "title": _w("nav.scan"), "icon": "search",
         "list": {"path": "api/hm/scans", "page": "none", "preview": "picture"}, "detail": {"path": "api/hm/scans/{id}"},
         "fields": [_field("title", "text", "title"), _field("message", "text", "subtitle"), _field("thumb", "image", "thumb"), _field("picture", "image"),
                    _field("at", "datetime", "date"), _field("state", "enum", choices=list(scans.STATES)),
                    _field("reason", "enum", choices=list(scans.photo.REASONS)), *_result_fields(),
                    _field("variants", "enum", choices=list(VARIANTS.values()), many=True),
                    _field("place", "geo"), _field("card", "ref", of="card"), _field("together", "text")],
         "layouts": [LAYOUT, "list"],
         "actions": [
             {"id": "new", "method": "POST", "path": act + "scan", "label": _w("scan.new"),
              "form": [_input("photo", "file", "form.photo", accepts=list(scans.ACCEPTS), max_bytes=scans.MAX_BYTES),
                       _input("place", "string", "form.place")]},
             {"id": "change", "method": "PATCH", "path": act + "scan/{id}", "label": _w("scan.change"), "form": PICK, "when": {"state": ["confirmed"]}},
             {"id": "collect", "method": "POST", "path": act + "collect/{id}", "label": _w("scan.collect"),
              "form": [_collection_input("child")], "when": {"state": ["confirmed"]}},
             {"id": "delete", "method": "DELETE", "path": act + "scan/{id}", "label": _w("scan.end")}]},
        {"kind": "match", "title": _w("matches"), "icon": "check",
         "list": {"path": "api/hm/matches", "page": "none", "search": True, "preview": "picture", "filters": [{"key": "scan"}]},
         "detail": {"path": "api/hm/matches/{id}"},
         "fields": [_field("title", "text", "title"), _field("line", "text", "subtitle"), _field("thumb", "image", "thumb"), _field("picture", "image"),
                    _field("alongside", "text"), _field("set", "text"), _field("number", "text"),
                    _field("language", "enum", choices=list(LANGUAGES.values())), _field("scan", "ref", of="scan")],
         "layouts": ["list"],
         "actions": [{"id": "confirm", "method": "POST", "path": act + "match/{id}", "label": _w("scan.confirm"), "form": PICK}]},
        {"kind": "card", "title": _w("nav.collections"), "icon": "archive",
         "list": {"path": "api/hm/cards", "page": "cursor", "search": True, "preview": "picture", "filters": [
             {"key": "child", "label": _w("child"), "path": "api/hm/children", "of": "child", "default_label": _w("everyone")}]},
         "detail": {"path": "api/hm/cards/{id}"},
         "fields": [_field("title", "text", "title"), _field("line", "text", "subtitle"), _field("thumb", "image", "thumb"), _field("picture", "image"),
                    _field("count", "number"), _field("child", "ref", of="child", many=True), *_result_fields(facts.ALL),
                    _field("added", "datetime", "date"), _field("place", "geo")],
         "layouts": ["list", "gallery"], "gallery": {"tile": "whole", "columns": [3, 2, 4]},
         "actions": [
             {"id": "edit", "method": "PATCH", "path": act + "card/{id}", "label": _w("edit"),
              "form": [*PICK, _input("count", "int", "form.count")]},
             {"id": "move", "method": "POST", "path": act + "move/{id}", "label": _w("card.move"), "form": [_collection_input("to")]},
             {"id": "delete", "method": "DELETE", "path": act + "card/{id}", "label": _w("delete")}]},
        {"kind": "child", "title": _w("children"), "icon": "people",
         "list": {"path": "api/hm/items/child", "page": "none"}, "detail": {"path": "api/hm/items/child/{id}"},
         "fields": [_field("name", "text", "title"), _field("line", "text", "subtitle"), _field("cards", "number"),
                    _field("cents", "number"), _field("order", "number")],
         "layouts": ["list"]},
    ]}


def iso(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def pictures(card) -> dict:
    """The card's picture as a tile and large; both empty when the source holds none."""
    row = card["row"] if card is not None and card["image"] else None
    return {"thumb": f"api/pictures/{row}/low" if row else None, "picture": f"api/pictures/{row}/high" if row else None}


def value_parts(cents: int | None, at: str | None, notes: list[str], t) -> dict:
    if cents is None:
        return {"value": t("value.none"), "cents": None, "value_date": None, "outdated": False, "value_note": None}
    old = value.outdated(at)
    # the line is the price alone: that it is a trend and the same for every language stands in Help (about.help_2)
    says = ([t("value.outdated", date=day(at, t))] if old else []) + [t(f"value.no_{n}") for n in notes if n == value.NO_VARIANT]
    return {"value": value.euro(cents, t.lang), "cents": cents, "value_date": at,
            "outdated": old, "value_note": " ".join(says) or None}


def day(at: str, t) -> str:
    y, m, d = at.split("-")
    return f"{int(d)}.{int(m)}.{y}" if t.lang == "de" else at


def size(kind: dict | None, t) -> dict:
    return {k: describe.number(kind[f] / 10, t.lang) + unit if kind else None
            for k, f, unit in (("height", "height_dm", " m"), ("weight", "weight_hg", " kg"))}


def result(conn: sqlite3.Connection, row: int, language: str, variant: str | None, t) -> dict:
    """The card in full, from the held copies: a page never waits for the source. No variant before the card is chosen."""
    card = catalogue.one(conn, row)
    shown, exact = catalogue.closest(conn, card, language)
    detail = scans.english(conn, None, shown)
    kind = scans.facts(conn, None, shown, detail)
    return {"shown": shown, "alongside": collection.alongside(conn, shown), "set": shown["set_name"],
            "number": catalogue.printed_number(shown), "language": LANGUAGES[language], "variant": VARIANTS.get(variant),
            "shown_as": None if exact else t("lang.closest", wanted=t(f"lang.{language}"), shown=t(f"lang.{shown['lang']}")),
            "types": describe.types(kind, t.lang), **size(kind, t), "evolution": describe.stages(kind, t.lang),
            "description": describe.text(detail, kind, t.lang), "kind": facts.kind(kind, t),
            **facts.card(scans.played(conn, shown, t.lang), t), **facts.series(kind, t)}


def place(r) -> dict | None:
    return None if r["lat"] is None else {"lat": r["lat"], "lon": r["lon"]}


def _none_result() -> dict:
    return {f["key"]: None for f in _result_fields(facts.ALL)} | {"outdated": False}


def told(x: dict, names: tuple, t) -> str:
    """Facts as lines of one text: 'Attacks: ...'; several entries of one stand below their label."""
    return "\n".join(f"{t(f'field.{k}')}:{chr(10) if chr(10) in x[k] else ' '}{x[k]}" for k in names if x[k])


def scan_item(conn: sqlite3.Connection, r, t) -> dict:
    """A scan for the phones. Their scan page prints the description and no field it does not know, so the
    facts are part of that text and not fields beside it. A Pokémon that is no card goes out as `saved` without a card: the
    apps in use draw that as a finished result with nothing to confirm or collect, and an unknown state as bare text."""
    x = scan(conn, r, t)
    x["state"] = "saved" if x["state"] == "pokemon" else x["state"]
    worn = x.pop("wear")
    if worn and json.loads(r["wear"])["wear"]:      # they draw the note under the value
        x["value_note"] = " ".join(s for s in (x["value_note"], worn) if s)
    text = "\n\n".join(s for s in (x["description"], told(x, facts.CARD, t), told(x, facts.SERIES, t)) if s)
    return {k: v for k, v in x.items() if k not in facts.ALL} | {"description": text or None}


def wear(r, t) -> str | None:
    """What was seen on this copy, in one text; None before anyone asked."""
    if not r["wear"]:
        return None
    got = json.loads(r["wear"])
    if not got["wear"]:
        return t("wear.none_" + "_".join(got["sides"]))
    found = [t(f"wear.{s}", kinds=", ".join(t(f"wear.{k}") for at, k in got["wear"] if at == s)) for s in got["sides"]
             if any(at == s for at, _ in got["wear"])]
    return " ".join((*found, t("wear.value")))


def scan(conn: sqlite3.Connection, r, t) -> dict:
    out = {"id": r["id"], "at": iso(r["at"]), "state": r["state"], "reason": r["reason"], **_none_result(),
           "language": LANGUAGES[r["language"]] if r["language"] else None, "card": None, "place": place(r), "wear": wear(r, t),
           "variants": [], "together": r["together"]}
    out["message"] = t(f"reason.{r['reason']}") if r["reason"] else t(f"state.{r['state']}")
    if r["together"] and r["state"] in ("matches", "unsure"):      # for the phone apps that do not know `together`
        n = conn.execute("SELECT count(*) FROM scan WHERE together = ?", (r["together"],)).fetchone()[0]
        out["message"] += " " + t("photo.others", n=n) if n > 1 else ""
    if r["state"] in ("confirmed", "saved"):
        got = result(conn, r["row"], r["language"], r["variant"], t)
        shown = got.pop("shown")
        out["variants"] = [VARIANTS[v] for v in scans.variants(conn, shown)]
        price = scans.price(conn, r["row"], r["language"], r["variant"])
        out |= {**got, **value_parts(*((price["cents"], price["at"], price["notes"]) if price else (None, None, [])), t),
                "title": shown["name"], **pictures(shown)}
        if r["card"] and conn.execute("SELECT 1 FROM card WHERE id = ?", (r["card"],)).fetchone():
            out["card"] = uri("card", r["card"])
        return out
    if r["state"] == "pokemon":
        return out | pokemon(conn, scans.species(conn, r), t)
    first = catalogue.many(conn, json.loads(r["matches"])[:1])
    return out | {"title": first[0]["name"] if first and (r["state"] == "matches" or r["together"]) else t("scan.one"),
                  **pictures(first[0] if first else None)}


def called(kind: dict, t) -> str:
    return kind["names"].get(t.lang, kind["names"]["en"])


def pokemon(conn: sqlite3.Connection, kinds: list[dict], t) -> dict:
    """The result for a photo of a Pokémon that is no card: what a card's result says of its species, and no value."""
    first, others = kinds[0], [called(x, t) for x in kinds[1:]]
    names = [n for n in dict.fromkeys(first["names"].values()) if n != called(first, t)]
    return {"title": called(first, t), "alongside": " / ".join(names) or None, **size(first, t), "kind": facts.kind(first, t),
            "types": describe.types(first, t.lang), "evolution": describe.stages(first, t.lang),
            "description": describe.text(None, first, t.lang), **facts.series(first, t),
            **pictures(catalogue.picture_of(conn, first["names"]["en"])),
            "message": t("state.pokemon") + (" " + t("scan.also", names=", ".join(others)) if others else "")}


def match(conn: sqlite3.Connection, scan_row, card, t, names: tuple = ()) -> dict:
    """A card of the catalogue, offered for one scan. `language` is the one to begin with: the one read from
    the card, else the match's own. `names`: the facts its line tells, for the phones' list."""
    language = scan_row["language"] or card["lang"]
    shown, _ = catalogue.closest(conn, card, language)
    number = catalogue.printed_number(shown)
    says = told(result(conn, card["row"], language, None, t), names, t) if names else ""
    return {"id": f"{scan_row['id']}-{card['row']}", "title": shown["name"], "line": f"{shown['set_name']} · {number}" + (f"\n{says}" if says else ""),
            **pictures(shown if shown["image"] else card), "alongside": collection.alongside(conn, shown), "set": shown["set_name"],
            "number": number, "language": LANGUAGES[language], "scan": uri("scan", scan_row["id"])}


def matches(conn: sqlite3.Connection, scan_row, q: str | None, t, tell: bool = False) -> list[dict]:
    """`tell`: with the facts in the line, all of them for the best match, hit points and attacks for the others."""
    if q:
        first = (scan_row["language"], t.lang, "de", "en")
        found = catalogue.search(conn, q, languages=tuple(dict.fromkeys(x for x in first if x)))
    else:
        found = catalogue.many(conn, json.loads(scan_row["matches"]))
    return [match(conn, scan_row, c, t, () if not tell else facts.ALL if i == 0 and not q else facts.BRIEF) for i, c in enumerate(found)]


def child(r, t) -> dict:
    return {"id": str(r["id"]), "name": r["name"], "line": total(r, t), "cards": r["cards"], "cents": r["cents"], "order": r["pos"]}


def total(r, t) -> str:
    """'12 cards · about €23.40', and that some have no price when some have none."""
    n = t("cards.one") if r["cards"] == 1 else t("cards.many", n=r["cards"])
    if r["cents"] is None:
        return f"{n} · {t('value.none')}" if r["cards"] else n
    out = f"{n} · {t('value.about', euro=value.euro(r['cents'], t.lang))}"
    return f"{out} · {t('value.unpriced', n=r['unpriced'])}" if r["unpriced"] else out


def brief(r, t) -> str:
    """The same in the width a phone's header has beside its buttons, in whole euros: '12 cards, ~€23'."""
    n = t("cards.one") if r["cards"] == 1 else t("cards.many", n=r["cards"])
    whole = f"{round(r['cents'] / 100):,}" if r["cents"] is not None else None
    return n if whole is None else f"{n}, ~{whole.replace(',', ' ')} €" if t.lang == "de" else f"{n}, ~€{whole}"


def choice(r) -> dict:
    """A tab: the child's name, nothing else."""
    return {"id": str(r["id"]), "title": r["name"]}


def card(conn: sqlite3.Connection, r, t) -> dict:
    got = result(conn, r["card_row"], r["language"], r["variant"], t)
    shown = got.pop("shown")
    worth = value_parts(r["cents"], r["price_at"], r["price_note"].split(","), t)
    line = [r["set_name"], r["number"], t(f"lang.{r['language']}"), t(f"variant.{r['variant']}")] + ([f"×{r['count']}"] if r["count"] > 1 else [])
    return {"id": str(r["id"]), "title": r["name"], "line": " · ".join(line), **pictures(shown), "count": r["count"],
            "child": [uri("child", r["child"])], **got, "alongside": r["alongside"], **worth, "added": iso(r["added"]), "place": place(r)}


def some(conn: sqlite3.Connection, kind: str, ids: list[int], lang: str, only: int | None = None) -> list[dict]:
    """The carried items of a kind among `ids`; one that is gone, or not the asker's to see (collection.py), is left out."""
    t, want = i18n.translator(lang), json.dumps(ids)
    if kind == "child":
        return [child(r, t) for r in conn.execute(collection.CHILD + "WHERE h.id IN (SELECT value FROM json_each(?1)) AND (?2 IS NULL OR h.id = ?2) GROUP BY h.id", (want, only))]
    if kind == "card":
        return [card(conn, r, t) for r in conn.execute("SELECT * FROM card WHERE id IN (SELECT value FROM json_each(?1)) AND (?2 IS NULL OR child = ?2) ORDER BY id DESC", (want, only))]
    return []
