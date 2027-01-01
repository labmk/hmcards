"""What a card is worth, in words that promise nothing: the trend price of the source with its date, or
no price at all. Never an estimate, never a discount for damage.
"""
from __future__ import annotations

import datetime as dt

NO_LANGUAGE = "language"     # the price is the same for every printed language
NO_VARIANT = "variant"       # the source has no price of its own for this variant


def of(detail: dict | None, language: str, variant: str) -> dict | None:
    """`{cents, at, notes}` for the card as confirmed, or None: no price is available.

    A source product has a plain and a foil price. The reverse holo is the foil side of the plain
    product; a holo card is a product of its own, and so is a first edition."""
    if not detail:
        return None
    prices = detail["prices"]
    own = [p for p in prices if variant in p["variants"]]
    # A plain card's product carries its reverse holo too, whether or not the source lists that variant.
    if variant == "reverse":
        own += [p for p in prices if p["variants"] in (["normal"], [])]
    whole = [p for p in prices if not p["variants"]]
    side = "foil" if variant == "reverse" else "plain"
    found = next((p for p in own if p[side] is not None), None)
    notes = []
    if found is None:
        found, side = next((p for p in whole if p["plain"] is not None), None), "plain"
        if found is None:
            return None
        notes.append(NO_VARIANT)
    if language != "ja":            # one product for every western language; Japanese cards have their own
        notes.append(NO_LANGUAGE)
    return {"cents": found[side], "at": found["at"], "notes": notes}


def variants(detail: dict | None, known: tuple) -> list[str]:
    """Those of `known` the card was printed in, the usual one first; all of them when the source names none."""
    have = [v for v in (detail or {}).get("variants", []) if v in known]
    if "normal" in have and "reverse" not in have and of(detail, "ja", "reverse") and NO_VARIANT not in of(detail, "ja", "reverse")["notes"]:
        have.append("reverse")          # priced on the plain card's product, though the source does not list it
    return have or list(known)


def outdated(at: str, today: dt.date | None = None) -> bool:
    """Older than a day. The source dates a price by the day."""
    return (today or dt.datetime.now(dt.timezone.utc).date()) - dt.date.fromisoformat(at) > dt.timedelta(days=1)


def euro(cents: int, lang: str) -> str:
    s = f"{cents / 100:,.2f}"
    return s.replace(",", " ").replace(".", ",") + " €" if lang == "de" else f"€{s}"
