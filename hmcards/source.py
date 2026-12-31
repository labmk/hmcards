"""Where card data, prices and species facts come from, behind one small interface.

Cardmarket gives its API to nobody new, so the price arrives through a card database that carries it,
and that database may have to be exchanged one day. Everything the rest of the app knows of it is
the four methods and the shapes below; a second source is a second class and one line in `make`.

- `cards(lang)`: every card of a language, `{id, set_id, local, name, image}`; `sets(lang)`: `{id, name, official, total}`.
- `card(lang, id)`: one card in full, normalised by `_detail`, with `prices`.
- `species(key)`: height, weight, types, kind, colour, habitat and the line of evolution of one species.
- `picture(url)`: the bytes of a card picture.

Only card and species ids are sent. No name of a person, no collection leaves the house.
"""
from __future__ import annotations

import re

import httpx

LANGUAGES = ("en", "de", "it", "fr", "es", "pt", "ja", "ko", "zh-tw", "zh-cn", "th", "id")     # Dutch, Polish and Russian: TCGdex lists no card
ASIAN = ("ja", "ko", "zh-tw", "zh-cn", "th", "id")       # printed in the Japanese sets, not in the western ones
TCGDEX = "https://api.tcgdex.net/v2"
ASSETS = "https://assets.tcgdex.net/"
POKEAPI = "https://pokeapi.co/api/v2"
SOURCE_NAME = "Cardmarket"
MAX_PICTURE = 3 * 1024 * 1024


class Unavailable(Exception):
    """The source did not answer, or not with what it promises."""


class Missing(Unavailable):
    """The source answers that it has no such thing."""


class Tcgdex:
    def __init__(self, agent: str, client: httpx.Client | None = None):
        self.http = client or httpx.Client(timeout=httpx.Timeout(20, connect=5), headers={"User-Agent": agent},
                                           follow_redirects=False, limits=httpx.Limits(max_connections=8))

    def _get(self, url: str) -> httpx.Response:
        try:
            r = self.http.get(url)
        except httpx.HTTPError as e:
            raise Unavailable(type(e).__name__) from e
        if r.status_code == 404:
            raise Missing(url)
        if r.status_code != 200:
            raise Unavailable(f"status {r.status_code}")
        return r

    def _json(self, url: str):
        try:
            return self._get(url).json()
        except ValueError as e:
            raise Unavailable("not JSON") from e

    def digital(self) -> set[str]:
        """The sets of the phone game: they were never printed, so no photo shows one."""
        try:
            return {s["id"] for s in self._json(f"{TCGDEX}/en/series/tcgp").get("sets", [])}
        except Missing:
            return set()

    def sets(self, lang: str) -> list[dict]:
        out = []
        for s in self._json(f"{TCGDEX}/{lang}/sets"):
            n = s.get("cardCount") or {}
            out.append({"id": s["id"], "name": s.get("name") or s["id"], "official": int(n.get("official") or 0),
                        "total": int(n.get("total") or 0)})
        return out

    def cards(self, lang: str) -> list[dict]:
        out = []
        for c in self._json(f"{TCGDEX}/{lang}/cards"):
            if not c.get("name") or not c.get("id") or "-" not in c["id"]:
                continue
            image = c.get("image")
            out.append({"id": c["id"], "set_id": c["id"].rsplit("-", 1)[0], "local": str(c.get("localId") or ""),
                        "name": c["name"], "image": image if image and image.startswith(ASSETS) else None})
        return out

    def card(self, lang: str, id_: str) -> dict:
        return _detail(self._json(f"{TCGDEX}/{lang}/cards/{id_}"))

    def picture(self, image: str, large: bool = True) -> bytes:
        if not image.startswith(ASSETS):
            raise Unavailable("not a picture of this source")
        r = self._get(f"{image}/{'high' if large else 'low'}.webp")
        if len(r.content) > MAX_PICTURE or not r.headers.get("content-type", "").startswith("image/"):
            raise Unavailable("not a picture")
        return r.content

    def species(self, key: str) -> dict:
        """`key` is a national dex number or an English name as PokeAPI writes it."""
        s = self._json(f"{POKEAPI}/pokemon-species/{key}")
        p = self._json(f"{POKEAPI}/pokemon/{s['id']}")
        chain = self._json(s["evolution_chain"]["url"]) if (s.get("evolution_chain") or {}).get(
            "url", "").startswith(POKEAPI + "/") else None
        line = _line(chain["chain"], s["name"]) if chain else {"before": [], "after": []}
        return {"id": s["id"], "names": _names(s), "height_dm": p["height"], "weight_hg": p["weight"],
                "types": [t["type"]["name"] for t in p["types"]], "colour": (s.get("color") or {}).get("name"),
                "habitat": (s.get("habitat") or {}).get("name"), "genus": _genus(s),
                "generation": GENERATIONS.get((s.get("generation") or {}).get("name")),
                "legendary": bool(s.get("is_legendary")), "mythical": bool(s.get("is_mythical")),
                "before": [self._name(n) for n in line["before"]], "after": [self._name(n) for n in line["after"]]}

    def _name(self, slug: str) -> dict:
        return _names(self._json(f"{POKEAPI}/pokemon-species/{slug}"))


GENERATIONS = {f"generation-{r}": n for n, r in enumerate(("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"), 1)}


def _genus(s: dict) -> dict:
    got = {g["language"]["name"]: g["genus"] for g in s.get("genera", [])}
    return {"en": got.get("en"), "de": got.get("de") or got.get("en")}


def _names(s: dict) -> dict:
    got = {n["language"]["name"]: n["name"] for n in s.get("names", []) if n["language"]["name"] in ("en", "de")}
    return {"en": got.get("en") or s["name"].title(), "de": got.get("de") or got.get("en") or s["name"].title()}


def _line(node: dict, name: str, before: tuple = ()) -> dict | None:
    """The species before `name` in its evolution chain, first form first, and the ones right after it."""
    if node["species"]["name"] == name:
        return {"before": list(before), "after": [n["species"]["name"] for n in node["evolves_to"]]}
    for n in node["evolves_to"]:
        got = _line(n, name, (*before, node["species"]["name"]))
        if got and (got["before"] or got["after"]):
            return got
    return {"before": [], "after": []} if not before else None


VARIANTS = {"normal": "normal", "holo": "holo", "reverse": "reverse", "firstEdition": "first"}


def _detail(c: dict) -> dict:
    """The card in this app's own words. `prices` is a list, one per product the source tells apart:
    `{variants, plain, foil, at}` in euro, `variants` the ones it names, [] for the card as a whole."""
    s, n = c.get("set") or {}, (c.get("set") or {}).get("cardCount") or {}
    category = str(c.get("category") or "").lower().replace("é", "e")
    prices = [p for p in (_price(v, _variants(v)) for v in c.get("variants_detailed") or []) if p]
    whole = _price(c, [])
    return {"id": c["id"], "name": c["name"], "local": str(c.get("localId") or ""), "set_name": s.get("name") or "",
            "official": n.get("official") or 0, "rarity": c.get("rarity"), "image": c.get("image"),
            "category": "trainer" if category.startswith(("trainer", "dresseur", "entrenador", "allenatore", "treinador"))
            else "energy" if category.startswith(("ener", "énergie")) else "pokemon",
            "variants": [v for k, v in VARIANTS.items() if (c.get("variants") or {}).get(k)],
            "dex": [d for d in c.get("dexId") or [] if isinstance(d, int)], "effect": c.get("effect"),
            "hp": _whole(c.get("hp")), "retreat": _whole(c.get("retreat")), "illustrator": c.get("illustrator"),
            "attacks": [{"name": a["name"], "damage": str(a.get("damage") or ""), "cost": [str(x) for x in a.get("cost") or []]}
                        for a in c.get("attacks") or [] if a.get("name")],
            "abilities": [a["name"] for a in c.get("abilities") or [] if a.get("name")],
            "weaknesses": _against(c.get("weaknesses")), "resistances": _against(c.get("resistances")),
            "trainer_type": c.get("trainerType"), "energy_type": c.get("energyType"),
            "prices": prices + ([whole] if whole else [])}


def _whole(v) -> int | None:
    return int(v) if str(v).isascii() and str(v).isdigit() else None


def _against(rows) -> list[str]:
    """'Water ×2'."""
    return [f"{r['type']} {r.get('value') or ''}".strip() for r in rows or [] if r.get("type")]


def _variants(v: dict) -> list[str]:
    kind = VARIANTS.get(str(v.get("type") or "").lower())
    if any("1st" in str(x) for x in v.get("stamp") or []):
        return ["first"]
    # a stamp or a special foil is another product than the plain card a person holds
    if v.get("stamp") or v.get("foil") or not kind or str(v.get("size") or "standard").lower() != "standard":
        return ["other"]
    return [kind]


def _price(v: dict, variants: list[str]) -> dict | None:
    m = (v.get("pricing") or {}).get("cardmarket") or {}
    if m.get("unit") not in (None, "EUR"):
        return None
    plain, foil = _money(m.get("trend")), _money(m.get("trend-holo"))
    at = str(m.get("updated") or "")[:10]
    if (plain is None and foil is None) or not re.fullmatch(r"\d{4}-\d\d-\d\d", at):
        return None
    return {"variants": variants, "plain": plain, "foil": foil, "at": at}


def _money(v) -> int | None:
    """Cents; 0 is the source's way to say that it has none."""
    return round(v * 100) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def make(agent: str) -> Tcgdex:
    return Tcgdex(agent)
