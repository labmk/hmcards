"""What a card can do in the game, and whom its Pokémon fought and is friends with in the TV series.

The card's side is what the card database holds: names and numbers only, never the effect text of the card. The series'
side is `stories.json`, built by tools/build_stories.py from a list read off PokéWiki. A species without a story shows
none: nothing is made up. Several entries of one field are lines of one text.
"""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path

CARD = ("hp", "attacks", "ability", "weakness", "resistance", "retreat", "rarity", "artist")
SERIES = ("star", "fights", "friends")
ALL = CARD + SERIES
BRIEF = ("hp", "attacks")      # what tells two cards of a list apart
NOTHING = ("none", "keine", "aucune", "")


def _damage(a: dict, t) -> str:
    return t("attack.damage", n=a["damage"]) if a["damage"] else t("attack.no_damage")


def _cost(cost: list[str]) -> str:
    """'2 Fire, 1 Colorless', in the order printed."""
    return ", ".join(f"{cost.count(c)} {c}" for c in dict.fromkeys(cost))


def card(detail: dict | None, t) -> dict:
    """The game's values as printed, None for what this card has not."""
    if not detail or detail["category"] != "pokemon" or "attacks" not in detail:
        return dict.fromkeys(CARD)
    attacks = [f"{a['name']}: {_damage(a, t)}" + (f" ({t('attack.cost', cost=_cost(a['cost']))})" if a["cost"] else "") for a in detail["attacks"]]
    rarity = detail.get("rarity") or ""
    return {"hp": str(detail["hp"]) if detail["hp"] else None, "attacks": "\n".join(attacks) or None,
            "ability": "\n".join(detail["abilities"]) or None, "weakness": ", ".join(detail["weaknesses"]) or None,
            "resistance": ", ".join(detail["resistances"]) or None,
            "retreat": None if detail["retreat"] is None else t("retreat.free") if not detail["retreat"] else t("retreat.cost", n=detail["retreat"]),
            "rarity": None if rarity.lower() in NOTHING else rarity, "artist": detail.get("illustrator")}


def kind(species: dict | None, t) -> str | None:
    """'Mouse Pokémon · first seen in generation 1 · legendary'."""
    if not species or "genus" not in species:
        return None
    genus = species["genus"]
    says = [genus.get(t.lang, genus["en"]), t("kind.generation", n=species["generation"]) if species["generation"] else None,
            t("kind.legendary") if species["legendary"] else None, t("kind.mythical") if species["mythical"] else None]
    return " · ".join(x for x in says if x) or None


@cache
def _stories() -> dict:
    return json.loads(Path(__file__).with_name("stories.json").read_text(encoding="utf-8"))


def story(dex: int | None) -> dict | None:
    """The species' own story, else that of the form it grows into."""
    got = _stories().get(str(dex))
    return _stories()[got["as"]] if got and "as" in got else got


def series(species: dict | None, t) -> dict:
    got = story(species["id"]) if species else None
    if not got:
        return dict.fromkeys(SERIES)
    lang = t.lang if t.lang in got["who"] else "en"
    fights = [t("fight.won" if f["won"] else "fight.lost", foe=f["foe"][lang], episode=f["episode"][lang], year=f["year"]) for f in got["fights"]]
    return {"star": got["who"][lang], "fights": "\n".join(fights) or None, "friends": ", ".join(x[lang] for x in got["friends"]) or None}
