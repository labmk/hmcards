"""An invented card database behind the interface of hmcards/source.py: three cards, no network. It
counts what it is asked, and `down` makes it unreachable."""
import time

from hmcards import source

SETS = {"base1": ("Base Set", "Grundset", 102)}
CARDS = {"base1-4": ("4", {"en": "Flameling", "de": "Flammli", "fr": "Flamelin"}),
         "base1-58": ("58", {"en": "Sparkle", "de": "Funki"}),
         "base1-80": ("80", {"en": "Helper", "de": "Helfer"})}


def day(ago: int = 0) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() - ago * 86400))


class Fake:
    def __init__(self):
        self.down, self.asked, self.ago = False, [], 0
        self.trend = {"base1-4": 2340, "base1-58": 50}

    def _ask(self, *what):
        self.asked.append(what)
        if self.down:
            raise source.Unavailable("down")

    def digital(self):
        self._ask("digital")
        return set()

    def sets(self, lang):
        self._ask("sets", lang)
        return [{"id": k, "name": v[1] if lang == "de" else v[0], "official": v[2], "total": v[2]} for k, v in SETS.items()] \
            if self.cards(lang) else []

    def cards(self, lang):
        self._ask("cards", lang)
        return [{"id": i, "set_id": i.split("-")[0], "local": n, "name": names[lang], "image": f"{source.ASSETS}{lang}/{i}"}
                for i, (n, names) in CARDS.items() if lang in names]

    def card(self, lang, id_):
        self._ask("card", lang, id_)
        n, names = CARDS[id_]
        cents = self.trend.get(id_)
        prices = [{"variants": [], "plain": cents, "foil": None, "at": day(self.ago)}] if cents else []
        return {"id": id_, "name": names[lang], "local": n, "set_name": SETS["base1"][0], "official": 102, "rarity": None, "image": None,
                "category": "trainer" if id_ == "base1-80" else "pokemon", "variants": ["normal", "holo"], "dex": [4] if id_ != "base1-80" else [],
                "effect": None, "trainer_type": "Supporter" if id_ == "base1-80" else None, "energy_type": None, "prices": prices,
                "hp": 120, "retreat": 0, "illustrator": "A. Painter", "abilities": [], "resistances": [],
                "attacks": [{"name": {"en": "Fire Spin", "de": "Feuerwirbel"}.get(lang, "?"), "damage": "100", "cost": ["R", "R", "C"]}],
                "weaknesses": ["Water ×2"]}

    def picture(self, image, large=True):
        self._ask("picture", image, large)
        return b"RIFF0000WEBP"

    def species(self, key):
        self._ask("species", key)
        if key in ("25", "sparkle"):
            return {"id": 25, "names": {"en": "Sparkle", "de": "Funki"}, "height_dm": 4, "weight_hg": 60, "types": ["electric"], "colour": "yellow",
                    "habitat": "forest", "genus": {"en": "Mouse Pokémon", "de": "Maus-Pokémon"}, "generation": 1, "legendary": False,
                    "mythical": False, "before": [], "after": []}
        if key not in ("4", "flameling", "helper"):
            raise source.Missing(key)
        name = {"en": "Flameling", "de": "Flammli"}
        return {"id": 4, "names": name, "height_dm": 6, "weight_hg": 85, "types": ["fire"], "colour": "red", "habitat": "mountain",
                "genus": {"en": "Lizard Pokémon", "de": "Echse-Pokémon"}, "generation": 1, "legendary": False, "mythical": False,
                "before": [], "after": [{"en": "Flamedon", "de": "Flammodon"}]}
