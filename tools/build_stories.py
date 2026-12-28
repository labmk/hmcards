#!/usr/bin/env python3
"""Builds hmcards/stories.json from tools/stories.txt: python3 tools/build_stories.py <cache folder>

Species numbers, names and families come from PokéAPI's tables; an episode's English title and year from its PokéWiki
article. Each fight is held against that article: both Pokémon (in any form of their family) and the opponent's trainer
have to appear in it, or nothing is written. Run by hand when the list changes; the app reads only the result.
"""
import csv
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIKI = "https://www.pokewiki.de/api.php"
CSV = "https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv/"
# a trainer's name in English, where it is another one than in German
PEOPLE = {"Pyro": "Blaine", "Richie": "Ritchie", "Rocko": "Brock", "Jens": "Morty", "Norbert": "Pryce", "Felizia": "Roxanne",
          "Diaz": "Trip", "Delion": "Leon", "Falk": "Falkner", "Lucia": "Dawn", "Maike": "May", "Lilly": "Lillie",
          "Gladio": "Gladion", "Tracy": "Lana", "Kai": "Bugsy", "Hartwig": "Chuck", "Kamillo": "Brawly", "Wibke": "Winona",
          "Flavia": "Flannery", "Kathie": "Katie", "Veit": "Roark", "Silvana": "Gardenia", "Marinus": "Crasher Wake",
          "Lamina": "Fantina", "Herbaro": "Aaron", "Benny": "Cilan", "Maik": "Chili", "Bell": "Bianca", "Carsten": "Cameron",
          "Kamilla": "Elesa", "Stefan": "Stephan", "Benson": "Marlon", "Géraldine": "Skyla", "Turner": "Clay", "Lilia": "Iris",
          "Lysander": "Drayden", "Georgina": "Georgia", "Artie": "Burgh", "Sandro": "Brycen", "Tramina": "Burgundy",
          "Lino": "Grant", "Amaro": "Ramos", "Citro": "Clemont", "Heureka": "Bonnie", "Maho": "Mallow", "Fabian": "Faba",
          "Mask Royale": "Masked Royal"}


def fetch(url: str, data: dict | None = None) -> str:
    body = urllib.parse.urlencode(data).encode() if data else None
    with urllib.request.urlopen(urllib.request.Request(url, body, {"User-Agent": "card-facts/1.0"}), timeout=60) as r:
        return r.read().decode()


def table(cache: Path, name: str) -> list[dict]:
    held = cache / name
    if not held.exists():
        held.write_text(fetch(CSV + name))
    return list(csv.DictReader(io.StringIO(held.read_text())))


def episodes(cache: Path, titles: list[str]) -> dict[str, str]:
    held = cache / "episodes.json"
    got = json.loads(held.read_text()) if held.exists() else {}
    want = [t for t in titles if t not in got]
    for i in range(0, len(want), 20):
        answer = json.loads(fetch(WIKI, {"action": "query", "format": "json", "formatversion": 2, "prop": "revisions", "rvslots": "main",
                                         "rvprop": "content", "titles": "|".join(want[i:i + 20])}))
        for p in answer["query"]["pages"]:
            if "revisions" in p:
                got[p["title"]] = p["revisions"][0]["slots"]["main"]["content"]
        time.sleep(1)
    held.write_text(json.dumps(got, ensure_ascii=False))
    return got


def main(cache: Path) -> int:
    cache.mkdir(parents=True, exist_ok=True)
    names: dict[int, dict] = {}
    for r in table(cache, "pokemon_species_names.csv"):
        if r["local_language_id"] in ("6", "9"):
            names.setdefault(int(r["pokemon_species_id"]), {})["de" if r["local_language_id"] == "6" else "en"] = r["name"]
    number = {n["de"]: i for i, n in names.items() if "de" in n}
    species = {int(r["id"]): r for r in table(cache, "pokemon_species.csv")}
    lines = [x for x in (HERE / "stories.txt").read_text().splitlines() if x and not x.startswith("#")]
    texts = episodes(cache, sorted({x.split(" @ ")[1] for x in lines if x[0] in "WL"}))
    wrong, out, now = [], [], None

    def who(word: str) -> dict:
        owner, kind = word.strip().split(":")
        n = names[number[kind]]
        if not owner:
            return {"en": n["en"], "de": n["de"]}
        en = PEOPLE.get(owner, owner)
        return {"en": f"{en}{'’' if en.endswith('s') else '’s'} {n['en']}",
                "de": f"{owner}{'’' if owner[-1] in 'sxzß' else 's'} {n['de']}"}

    def family(kind: str) -> list[str]:
        chain = species[number[kind]]["evolution_chain_id"]
        return [names[i]["de"] for i, r in species.items() if r["evolution_chain_id"] == chain]

    for x in lines:
        sign, rest = x.split(" ", 1)
        try:
            if sign == "=":
                now = {"dex": number[rest.split(":")[1]], "who": who(rest), "fights": [], "friends": [], "_kind": rest.split(":")[1]}
                out.append(now)
            elif sign == "F":
                now["friends"] = [who(w) for w in rest.split(",")]
            else:
                foe, title = rest.split(" @ ")
                text, (owner, kind) = texts[title], foe.split(":")
                if owner not in text or not any(k in text for k in family(kind)) or not any(k in text for k in family(now["_kind"])):
                    raise LookupError("the episode's article does not name them")
                en, year = re.search(r"\|Name_en=([^\n|<]+)", text)[1].strip(), int(re.search(r"\|Datum_ja=[^\n]*?((?:19|20)\d\d)", text)[1])
                now["fights"].append({"won": sign == "W", "foe": who(foe), "year": year,
                                      "episode": {"en": en, "de": re.sub(r" \(Staffel \d+\)$", "", title)}})
        except (KeyError, LookupError, TypeError) as e:
            wrong.append(f"{now and now['who']['de']}: {x}: {type(e).__name__} {e}")
    if wrong:
        print("\n".join(wrong), file=sys.stderr)
        return 1
    result: dict[str, dict] = {}
    for s in out:
        del s["_kind"]
        s["fights"].sort(key=lambda f: (not f["won"], f["year"]))
        result[str(s.pop("dex"))] = s
    # a species without a story of its own shows that of the form it grows into: it is the same Pokémon, younger
    for dex in sorted((int(d) for d in result), reverse=True):
        before = species[dex]["evolves_from_species_id"]
        while before:
            result.setdefault(before, {"as": str(dex)})
            before = species[int(before)]["evolves_from_species_id"]
    (HERE.parent / "hmcards" / "stories.json").write_text(json.dumps(result, ensure_ascii=False, indent=0, sort_keys=True) + "\n")
    print(f"{len(out)} Pokémon, {sum(len(s['fights']) for s in out)} fights, {len(result)} species")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
