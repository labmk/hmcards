"""Two or three sentences about a card for a child, in German or English, made from facts alone.

The sentences are this app's own, so nothing official is copied, no model writes them and they are the same
every time. A Trainer or an Energy card says what such a card does in the game instead.
"""
from __future__ import annotations

TYPES = {"normal": "Normal", "fighting": "Kampf", "flying": "Flug", "poison": "Gift", "ground": "Boden", "rock": "Gestein",
         "bug": "Käfer", "ghost": "Geist", "steel": "Stahl", "fire": "Feuer", "water": "Wasser", "grass": "Pflanze",
         "electric": "Elektro", "psychic": "Psycho", "ice": "Eis", "dragon": "Drache", "dark": "Unlicht", "fairy": "Fee"}
COLOURS = {"black": "schwarz", "blue": "blau", "brown": "braun", "gray": "grau", "green": "grün", "pink": "rosa",
           "purple": "lila", "red": "rot", "white": "weiß", "yellow": "gelb"}
HABITATS = {"cave": ("in caves", "in Höhlen"), "forest": ("in forests", "in Wäldern"),
            "grassland": ("on grassland", "auf Wiesen"), "mountain": ("in the mountains", "in den Bergen"),
            "rough-terrain": ("on rough, rocky ground", "in rauem, felsigem Gelände"), "sea": ("in the sea", "im Meer"),
            "urban": ("near people and towns", "in der Nähe von Menschen und Städten"),
            "waters-edge": ("at the water's edge", "am Ufer von Gewässern")}
# up to this many decimetres: what it is as tall as
TALL = ((2, "small enough to sit in your hand", "so klein, dass es in deine Hand passt"),
        (4, "about as tall as a cat", "etwa so groß wie eine Katze"),
        (7, "about as tall as a table", "etwa so hoch wie ein Tisch"),
        (12, "about as tall as a child starting school", "etwa so groß wie ein Kind, das in die Schule kommt"),
        (18, "about as tall as a grown-up", "etwa so groß wie ein Erwachsener"),
        (30, "taller than a door", "höher als eine Tür"),
        (60, "about as tall as a giraffe", "etwa so groß wie eine Giraffe"),
        (10 ** 6, "taller than a house", "höher als ein Haus"))
TRAINER = {
    "supporter": ("This is a Supporter card, a kind of Trainer card. It shows a person who helps you. You may play only one of them in each of your turns.",
                  "Das ist eine Unterstützerkarte, eine Art Trainerkarte. Sie zeigt eine Person, die dir hilft. Du darfst nur eine davon pro Zug spielen."),
    "stadium": ("This is a Stadium card, a kind of Trainer card. It shows a place and stays on the table. What it says counts for both players.",
                "Das ist eine Stadionkarte, eine Art Trainerkarte. Sie zeigt einen Ort und bleibt auf dem Tisch liegen. Was auf ihr steht, gilt für beide Spieler."),
    "tool": ("This is a Tool card, a kind of Trainer card. You attach it to one of your Pokémon and it helps that Pokémon for as long as it stays there.",
             "Das ist eine Ausrüstungskarte, eine Art Trainerkarte. Du legst sie an eines deiner Pokémon an, und sie hilft ihm, solange sie dort liegt."),
    "item": ("This is an Item card, a kind of Trainer card. It shows a thing you can use. You may play as many Items in your turn as you like.",
             "Das ist eine Itemkarte, eine Art Trainerkarte. Sie zeigt einen Gegenstand, den du benutzt. In deinem Zug darfst du beliebig viele Items spielen."),
    "": ("This is a Trainer card. It is not a Pokémon. You play it in your turn, do what it says, and put it away.",
         "Das ist eine Trainerkarte. Sie ist kein Pokémon. Du spielst sie in deinem Zug, machst, was auf ihr steht, und legst sie dann ab."),
}
ENERGY = ("This is an Energy card. You attach it to a Pokémon, and the Pokémon needs it to use its attacks. You may attach one from your hand in each turn.",
          "Das ist eine Energiekarte. Du legst sie an ein Pokémon an, und das Pokémon braucht sie für seine Angriffe. Pro Zug darfst du eine aus deiner Hand anlegen.")
KINDS = {"supporter": "supporter", "stadium": "stadium", "tool": "tool", "item": "item", "ace spec": "item",
         "goldenrod game corner": "item", "rocket's secret machine": "item", "technical machine": "tool"}


def types(species: dict | None, lang: str) -> str | None:
    if not species or not species["types"]:
        return None
    return ", ".join(TYPES.get(t, t.title()) if lang == "de" else t.title() for t in species["types"])


def stages(species: dict | None, lang: str) -> str | None:
    """Its whole line, 'Sentret → Furret'; None for one that never evolves."""
    if not species or not (species["before"] or species["after"]):
        return None
    lang = lang if lang in species["names"] else "en"
    line = [n[lang] for n in species["before"]] + [species["names"][lang]]
    after = " / ".join(n[lang] for n in species["after"][:8])
    return " → ".join(line + ([after] if after else []))


def number(v: float, lang: str) -> str:
    s = f"{v:.1f}".removesuffix(".0")
    return s.replace(".", ",") if lang == "de" else s


def text(detail: dict | None, species: dict | None, lang: str) -> str | None:
    """None when neither the card nor its species is known: nothing is made up."""
    de = lang == "de"
    lang = "de" if de else "en"
    if detail and detail["category"] == "energy":
        return ENERGY[de]
    if detail and detail["category"] == "trainer":
        return TRAINER[KINDS.get((detail.get("trainer_type") or "").lower(), "")][de]
    if not species:
        return None
    name, kind = species["names"][lang], types(species, lang).replace(", ", " und " if de else " and ")
    m, kg = number(species["height_dm"] / 10, lang), number(species["weight_hg"] / 10, lang)
    like = next(x for x in TALL if species["height_dm"] <= x[0])[1 + de]
    colour, home = species.get("colour"), HABITATS.get(species.get("habitat") or "")
    if de:
        first = f"{name} ist ein " + (f"überwiegend {COLOURS[colour]}es " if colour in COLOURS and colour not in ("pink", "purple") else "") \
            + f"Pokémon vom Typ {kind}" + (f" und lebt {home[1]}." if home else ".")
        second = f"Es ist {m} m groß, {like}, und wiegt {kg} kg."
    else:
        first = f"{name} is " + (f"a mostly {colour} " if colour in COLOURS else "a ") + f"Pokémon of the {kind} type" \
            + (f" and lives {home[0]}." if home else ".")
        second = f"It is {m} m tall, {like}, and weighs {kg} kg."
    before, after = species["before"], species["after"]
    if before and after:
        third = (f"Es entwickelt sich aus {before[-1][lang]} und wird später zu {_or(after, lang)}." if de
                 else f"It evolves from {before[-1][lang]} and can become {_or(after, lang)}.")
    elif before:
        third = f"Es entwickelt sich aus {before[-1][lang]}." if de else f"It evolves from {before[-1][lang]}."
    elif after:
        third = f"Es kann sich zu {_or(after, lang)} entwickeln." if de else f"It can evolve into {_or(after, lang)}."
    else:
        third = "Es entwickelt sich nicht weiter." if de else "It does not evolve."
    return f"{first} {second} {third}"


def _or(names: list[dict], lang: str) -> str:
    n = [x[lang] for x in names[:3]]
    word = " oder " if lang == "de" else " or "
    if len(names) > 3:
        return f"{n[0]}, {n[1]}{word}{'einem von mehreren anderen' if lang == 'de' else 'one of several others'}"
    return n[0] if len(n) == 1 else ", ".join(n[:-1]) + word + n[-1]
