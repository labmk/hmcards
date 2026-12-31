"""A collection as a table a spreadsheet opens: one row per card, language and variant."""
from __future__ import annotations

import csv
import io

COLUMNS = ("title", "alongside", "set", "number", "language", "variant", "count", "value", "value_date", "added")


def _cell(v) -> str:
    """Text a spreadsheet shows and never runs as a formula."""
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def table(rows, t, day) -> bytes:
    """CSV in UTF-8 with its mark, which Excel needs to read names right. German and Russian spreadsheets take a comma as
    the decimal sign, so there a semicolon separates. `value` is one copy's, in euros, empty without a price."""
    comma = t.lang in ("de", "ru")
    out = io.StringIO()
    w = csv.writer(out, delimiter=";" if comma else ",")
    w.writerow([t(f"field.{c}") + (" (EUR)" if c == "value" else "") for c in COLUMNS])
    for r in rows:
        euro = "" if r["cents"] is None else f"{r['cents'] / 100:.2f}"
        w.writerow([_cell(r["name"]), _cell(r["alongside"]), _cell(r["set_name"]), _cell(r["number"]), t(f"lang.{r['language']}"),
                    t(f"variant.{r['variant']}"), r["count"], euro.replace(".", ",") if comma else euro, r["price_at"] or "", day(r["added"])])
    return out.getvalue().encode("utf-8-sig")
