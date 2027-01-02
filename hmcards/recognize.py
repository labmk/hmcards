"""From a photo to up to three cards of the catalogue, and whether the first of them is certain.

1. `pictures.search`: whose picture is in the photo. It needs no edges, so a cut-off, turned or slanted
   card is found, and it gives the card's corners.
2. The card is laid flat, by those corners or else by its edges (`photo.rectify`), and `reader.lines` reads it: only its
   head and foot (`_ends`) when the picture is known.
3. `_candidates`: cards whose collector number, set size and name agree with the words, over every language.
   Reprints share one picture, so there the number and the language decide.
4. When the index knows no picture (it is still being built, or the source has none), `_look` compares the
   best few with their pictures instead.
5. The first match is `sure` only when picture, or number and name, point to it and nothing else comes near.

A photo is refused only when all of this gives nothing. One that shows several cards gives each its own answer
(`cards`); there step 3 is left out, since words without a picture could belong to any of them.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from rapidfuzz import fuzz, process

from . import catalogue, photo, pictures, reader, source

LOOK = 14                 # candidates compared by picture
LOOK_WIDE = 48            # when no number was read, a common name alone has this many cards and more
LOOK_FOR = 3.0            # seconds given to fetching their pictures
SPREAD, READ = 5.0, 7.0   # seconds after which a photo of several cards is searched, and read, no further
MIDDLE = 0.2, 0.78        # of a card whose picture is known, not read: attacks take most of the time and tell cards apart least
SURE = 1.0                # so far ahead, a language needs no more words read
LEAST, SHORT = 0.06, 0.3  # of a card's width: a line of its foot that says something, and is quick to read
SHEET, GAP = 4, 40        # cards read at once, and the pixels between them
NUMBER = re.compile(r"(?<![\d/])([A-Z]{0,3}\d{1,3}[a-z]?)\s*/\s*([A-Z]{0,3})(\d{2,3})(?!\d)")
PROMO = re.compile(r"\b(SWSH|SM|XY|BW|HGSS|DP|SVP?|MEP)\s?-?(\d{2,3})\b")
LONE = re.compile(r"^\D{0,6}?(\d{3})\D{0,2}$")
LANG_CODE = re.compile(r"\b(EN|DE|IT|FR|ES|PT)\b")
# words every card of a language carries, as they read without accents
SAYS = {
    "en": ("weakness", "resistance", "retreat", "damage", "your", "opponent", "energy", "evolves", "discard", "stage"),
    "de": ("schwache", "resistenz", "ruckzug", "schaden", "deine", "gegner", "energie", "entwickelt", "karte"),
    "it": ("debolezza", "resistenza", "ritirata", "danni", "tuo", "avversario", "energia", "evolve", "carta"),
    "fr": ("faiblesse", "retraite", "degats", "votre", "adversaire", "energie", "evolution", "carte", "resistance", "niveau"),
    "es": ("debilidad", "resistencia", "retirada", "dano", "rival", "energia", "evoluciona", "carta", "ilus"),
    "pt": ("fraqueza", "resistencia", "recuo", "dano", "oponente", "energia", "evolui", "carta", "baralho"),
}
# short words, which read well even where long ones do not, and what stands beside a card's name
SMALL = {
    "en": "the of to and is it from your this in you basic stage hp trainer item supporter stadium",
    "de": "der die das und ein eine du wenn den von im auf dein basis phase kp trainer unterstutzer stadion",
    "it": "il di un una che del della puoi tuo questo base fase ps pv allenatore aiuto stadio",
    "fr": "le la les des et un une ce est sur de du votre base niveau pv dresseur objet stade",
    "es": "el los de un una tu que en del este basico fase ps entrenador objeto estadio",
    "pt": "o os de um uma seu que em do da este basico estagio ps treinador apoiador estadio",
}
SMALL = {k: frozenset(v.split()) for k, v in SMALL.items()}
# the same common words of a card in simplified and in traditional characters
SIMPLE, FULL = set("宝梦进伤击对战张阶这场选择将"), set("寶夢進傷擊對戰張階這場選擇將")
STAGE = re.compile(r"^(basic|basis|base|basico|stage ?[12]|phase ?[12]|fase ?[12]|stufe ?[12]|niveau ?[12]|estagio ?[12]|trainer|"
                   r"dresseur|entrenador|allenatore|treinador|item|supporter|vmax|vstar)\s*", re.I)
POINTS = re.compile(r"\b(hp|kp|pv|ps)\s*\d{2,3}\b|\b\d{2,3}\s*(hp|kp|pv|ps)\b|\d{2,3}$|\d", re.I)

_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="hmcards-pictures")
_names_lock = threading.Lock()
_names: dict = {"at": None, "list": []}


def _all_names(conn: sqlite3.Connection) -> list[str]:
    """Every distinct name as compared, held between scans and read again after a refresh."""
    at = tuple(tuple(r) for r in conn.execute("SELECT lang, at FROM cat_state ORDER BY lang"))
    with _names_lock:
        if _names["at"] != at:
            _names["list"] = [r[0] for r in conn.execute("SELECT DISTINCT norm FROM cat_card WHERE length(norm) > 1")]
            _names["at"] = at
        return _names["list"]


def language(lines) -> str | None:
    """The language the card is printed in, by its script, then by the words every card carries."""
    return _language(lines)[0]


def _language(lines, names: dict | None = None) -> tuple[str | None, bool]:
    """The language, and whether it is beyond doubt. `names`: what the card, known by its picture, is called in each
    language. A title that is its name in some of them only speaks for those."""
    text = " ".join(x.text for x in lines)
    kana = sum(1 for ch in text if "぀" <= ch <= "ヿ")
    if kana > 8:
        return "ja", True
    if sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff") > 20:      # Chinese: characters and no kana
        return ("zh-cn" if sum(ch in SIMPLE for ch in text) > sum(ch in FULL for ch in text) else "zh-tw"), True
    words = unicodedata.normalize("NFD", text.lower())
    words = re.findall(r"[a-z]+", "".join(ch for ch in words if not unicodedata.combining(ch)))
    long, held = [w for w in words if len(w) > 5], set(words)
    score = {k: sum(any(w in x for x in words) or process.extractOne(w, long, scorer=fuzz.ratio, score_cutoff=82) is not None
                    for w in v if len(w) > 3) + 0.5 * len(held & SMALL[k]) for k, v in SAYS.items()}
    for x in lines:                       # recent cards print the language beside the set's sign
        if x.y > 0.88 and (m := LANG_CODE.search(x.text)):
            score[m[1].lower()] += 3
    near = {k: max((fuzz.ratio(t, n) for t in _titles(lines)), default=0) for k, n in (names or {}).items() if k in score}
    top = max(near.values(), default=0)
    if top >= 85:
        for k, v in near.items():
            score[k] += 2 * (v > top - 8)
    best = sorted(score, key=score.get, reverse=True)
    lead = score[best[0]] - score[best[1]]
    return (best[0] if lead > 0 else None), lead >= SURE


def _numbers(lines, anywhere: bool = False) -> tuple[list[tuple[str, int]], list[str]]:
    """`(number, set size)` pairs, then numbers that stand alone: promos and old Japanese cards."""
    pairs, lone = [], []
    for x in lines:
        if anywhere or x.y > 0.85 or x.y < 0.2:
            for m in NUMBER.finditer(x.text.replace("|", "/")):
                # letters before the number only are the set's sign, read as one word with it: E108/131, but TG12/TG30
                pairs.append((catalogue.number(m[1] if m[2] else m[1].lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")), int(m[3])))
        if anywhere or x.y > 0.85:
            for m in PROMO.finditer(x.text):
                lone += [catalogue.number(m[1] + m[2]), catalogue.number(m[2])]
            if not anywhere and (m := LONE.match(x.text.strip())):
                lone.append(catalogue.number(m[1]))
    return pairs, lone


def _titles(lines, anywhere: bool = False) -> list[str]:
    """What may be the name: the lines of the card's head, without stage and hit points."""
    out = []
    for x in lines:
        if anywhere or x.y < 0.2:
            t = POINTS.sub(" ", STAGE.sub("", x.text)).strip(" .:-")
            if len(catalogue.norm(t)) >= 2:
                out.append(catalogue.norm(t))
    head = [x for x in lines if x.y < 0.12]
    if len(head) > 1 and not anywhere:
        out.append(catalogue.norm(POINTS.sub(" ", "".join(STAGE.sub("", x.text) for x in sorted(head, key=lambda x: x.x)))))
    return list(dict.fromkeys(t for t in out if t))


def _printed(conn: sqlite3.Connection, id_: str, lines) -> tuple[str | None, bool]:
    """`_language` of a card whose picture is known."""
    return _language(lines, {k: r["norm"] for k, r in catalogue.of(conn, id_).items()})


def _candidates(conn: sqlite3.Connection, lines, seen: tuple = (), anywhere: bool = False, lang: str | None = None) -> list[dict]:
    """Cards the words agree with, and those of `seen` (ids found by picture) whatever the words say.
    `anywhere`: the lines are of the whole photo, so where one stands says nothing."""
    pairs, lone = _numbers(lines, anywhere)
    titles, lang = _titles(lines, anywhere), lang or language(lines)
    near: dict[str, float] = {}
    names = _all_names(conn)
    for t in titles:
        for name, score, _ in process.extract(t, names, scorer=fuzz.ratio, limit=12, score_cutoff=62):
            near[name] = max(near.get(name, 0), score)
        if len(t) > 5:                       # the name inside a line that has more on it
            for name, score, _ in process.extract(t, [n for n in names if 4 < len(n) < len(t)], scorer=fuzz.partial_ratio,
                                                  limit=12, score_cutoff=88):
                near[name] = max(near.get(name, 0), score - 100 * 0.35 * (1 - len(name) / len(t)))
    nums = list({n for n, _ in pairs} | set(lone))
    rows = conn.execute(catalogue.ROW + "WHERE c.num IN (SELECT value FROM json_each(?)) OR c.norm IN (SELECT value FROM json_each(?)) "
                        "OR c.id IN (SELECT value FROM json_each(?))",
                        (json.dumps(nums), json.dumps(list(near)), json.dumps(list(seen)))).fetchall()
    held: dict[str, dict] = {}
    for r in rows:
        name = near.get(r["norm"], 0)
        if not name and titles:
            name = max(fuzz.ratio(t, r["norm"]) for t in titles) * 0.8
        exact = any(r["num"] == n and r["official"] == of for n, of in pairs)
        alone = not exact and (r["num"] in lone or any(r["num"] == n for n, _ in pairs))
        score = name * 0.5 + (45 if exact else 14 if alone else 0) + (4 if r["lang"] == lang else 0)
        if lang and (r["lang"] in source.ASIAN) != (lang in source.ASIAN):
            score -= 25
        old = held.get(r["id"])
        if old is None or score > old["score"]:
            held[r["id"]] = {"id": r["id"], "row": r["row"], "score": score, "name": name, "exact": exact, "alone": alone,
                             "image": r["image"] or (old and old["image"]), "lang": lang}
        elif not old["image"]:
            old["image"] = r["image"]
    best = sorted(held.values(), key=lambda c: -c["score"])
    return [c for n, c in enumerate(best) if c["id"] in seen or (n < LOOK_WIDE and c["score"] >= 26)]


def picture(src, folder: Path, image: str, large: bool = False) -> Path | None:
    """The card's picture from the source, kept on disk; None when the source does not give it."""
    path = folder / (re.sub(r"[^A-Za-z0-9]+", "_", image.removeprefix(source.ASSETS)) + (".high.webp" if large else ".low.webp"))
    if path.is_file():
        return path
    try:
        data = src.picture(image, large=large)
    except source.Unavailable:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


def _look(card, found: list[dict], src, folder: Path) -> None:
    """Adds `alike`, the number of points where the photo and the candidate's picture agree."""
    import cv2
    import numpy as np
    wide = LOOK if any(c["exact"] and c["name"] > 70 for c in found[:3]) else LOOK_WIDE
    jobs = {_pool.submit(picture, src, folder, c["image"]): c for c in found[:wide] if c["image"]}
    if not jobs:
        return
    orb = cv2.ORB_create(1200, fastThreshold=8)
    grey = cv2.cvtColor(cv2.resize(card, (367, 512), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    kp, des = orb.detectAndCompute(grey, None)
    if des is None:
        return
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    for job in wait(jobs, timeout=LOOK_FOR).done:
        file = job.result()
        pic = cv2.imdecode(np.frombuffer(file.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE) if file else None
        if pic is None:
            continue
        k2, d2 = orb.detectAndCompute(cv2.resize(pic, (367, 512), interpolation=cv2.INTER_CUBIC), None)
        if d2 is None:
            continue
        good = 0
        for pair in matcher.knnMatch(des, d2, k=2):
            if len(pair) == 2 and pair[0].distance < 0.8 * pair[1].distance:
                a, b = kp[pair[0].queryIdx].pt, k2[pair[0].trainIdx].pt
                good += abs(a[0] - b[0]) < 14 and abs(a[1] - b[1]) < 14    # both are the flat card: same place
        jobs[job]["alike"] = good


def _words(lines) -> float:
    """How much reads as text: used to tell upright from upside down."""
    return sum(sum(ch.isalpha() for ch in x.text) for x in lines if len(x.text) > 2)


def cards(conn: sqlite3.Connection, src, folder: Path, data: bytes) -> list[tuple[list[dict], bool]]:
    """For each card in the photo up to three `{row, score}` and whether the first is certain. Raises photo.Unusable,
    NoMatch, ValueError, reader.Off."""
    img, index, start = photo.decode(data), folder.with_name("index"), time.monotonic()
    hits = pictures.search(index, img)
    several = [g for g in pictures.spread(index, img, hits, start + SPREAD) if catalogue.of(conn, g[0].id)]
    several = [g for g in several if _inside(img, g[0].corners)] or several      # a neighbour cut off at the edge was not meant
    if len(several) > 1:
        return _each(conn, img, several, start + READ)
    strong = {h.id for h in hits if h.score >= pictures.GOOD}
    if several and several[0][0].id in strong:
        hits = several[0]
    elif several:
        # one card, too small for the first look: it may lie beside what the photo is of, so it is never certain
        return [(_seen(conn, img, several[0])[0], False)]
    if strong:
        found, sure = _seen(conn, img, hits)
        return [(found, sure and _inside(img, hits[0].corners))]
    return [_read(conn, src, folder, img, hits)]


def _inside(img, corners) -> bool:
    """Whether the card's middle is in the photo. One that is mostly cut off may be the neighbour of the card that was
    meant, and a certain card is taken without asking."""
    x, y = corners.mean(axis=0)
    return bool(0 <= x < img.shape[1] and 0 <= y < img.shape[0])


def _each(conn: sqlite3.Connection, img, several: list, until: float) -> list[tuple[list[dict], bool]]:
    """The answers in the order the cards lie, row by row. Cards that share a picture are read first: they are not
    certain without their words. Past `until` the others go unread, and the person picks the language."""
    order, lines = sorted(several, key=lambda g: -(g[1].score / g[0].score if len(g) > 1 else 0)), []
    while len(lines) < len(order) and time.monotonic() < until:
        some = order[len(lines):len(lines) + SHEET]
        lines += _ends(img, [g[0].corners for g in some], lambda n, x, some=some: _printed(conn, some[n][0].id, x)[1])
    out = {id(g): _seen(conn, img, g, x) for g, x in zip(order, lines + [[]] * len(order))}
    return [out[id(g)] for g in _in_rows(several)]


def _telling(lines) -> list:
    """The lines worth reading first: the name, and the short ones of the foot (number, weakness, retreat). Most of the
    reading time goes into the long ones, and they only add to what tells the language."""
    head = [x for x in lines if x.y < MIDDLE[0] and x.x < 0.75]
    tall = max((x.height for x in head), default=0)
    return [x for x in head if x.height > 0.8 * tall] + [x for x in lines if x.y > MIDDLE[1] and LEAST < x.width < SHORT]


def _ends(img, corners: list, settled=lambda n, lines: False) -> list[list]:
    """The lines of each card's head and foot: name, number, and enough of the rest to tell the language. All stand
    on one sheet, two in a row, since finding the text costs about the same for one card as for all. Read are the
    `_telling` lines, and the others of a card only when `settled(n, lines)` says those did not do."""
    import numpy as np
    a, b = (int(x * photo.HEIGHT) for x in MIDDLE)
    wide, tall = photo.WIDTH + GAP, a + GAP + photo.HEIGHT - b + GAP
    sheet = np.full((tall * -(-len(corners) // 2), wide * min(len(corners), 2), 3), 128, np.uint8)
    for n, q in enumerate(corners):
        card, x, y = photo.flat(img, q), n % 2 * wide, n // 2 * tall
        sheet[y:y + a, x:x + photo.WIDTH] = card[:a]
        sheet[y + a + GAP:y + tall - GAP, x:x + photo.WIDTH] = card[b:]
    out = [[] for _ in corners]
    for line in reader.find(sheet):
        x, y = line.x * sheet.shape[1], line.y * sheet.shape[0]
        n = int(y // tall) * 2 + int(x // wide)
        if n < len(out):
            at = y % tall
            out[n].append(reader.Line(line.text, x % wide / photo.WIDTH, (at if at < a + GAP / 2 else at - a - GAP + b) / photo.HEIGHT,
                                      line.height * sheet.shape[0] / photo.HEIGHT, line.width * sheet.shape[1] / photo.WIDTH, line.box))
    reader.words(sheet, [x for lines in out for x in _telling(lines)])
    reader.words(sheet, [x for n, lines in enumerate(out) if not settled(n, [x for x in lines if x.text]) for x in lines])
    return [[x for x in lines if x.text] for lines in out]


def _in_rows(several: list) -> list:
    """Top to bottom, and left to right within a row: cards whose middles are less than half a card apart."""
    left, out = sorted(several, key=lambda g: g[0].corners[:, 1].mean()), []
    while left:
        q = left[0][0].corners
        line = q[:, 1].mean() + (q[:, 1].max() - q[:, 1].min()) / 2
        row = [g for g in left if g[0].corners[:, 1].mean() < line]
        out += sorted(row, key=lambda g: g[0].corners[:, 0].mean())
        left = left[len(row):]
    return out


def _seen(conn: sqlite3.Connection, img, hits, lines: list | None = None) -> tuple[list[dict], bool]:
    """The picture is known. The words choose between cards that share it; `lines`: they were read already."""
    top = hits[0].score
    alike = {h.id: h.score for h in hits if h.score >= 0.15 * top}
    if lines is None:
        lines = _ends(img, [hits[0].corners], lambda n, x: _printed(conn, hits[0].id, x)[1])[0]
    found = _candidates(conn, lines, tuple(alike), lang=_printed(conn, hits[0].id, lines)[0])
    for c in found:
        c["alike"] = alike.get(c["id"], 0)
        c["total"] = c["score"] + 90 * c["alike"] / top
    found.sort(key=lambda c: -c["total"])
    first, rest = found[0], max((c["alike"] for c in found[1:]), default=0)
    sure = first["alike"] >= pictures.GOOD and (first["alike"] >= 2 * rest or (
        first["exact"] and first["alike"] >= 0.5 * top and not any(c["exact"] and c["alike"] >= 0.3 * top for c in found[1:])))
    if any(c["exact"] and c["name"] > 80 for c in found[1:]) and not first["exact"]:
        sure = False                              # the words name another card
    return found[:3], sure


def _read(conn: sqlite3.Connection, src, folder: Path, img, hits) -> tuple[list[dict], bool]:
    """No picture stands out: the words first, of the card where its edges are found, else of the whole photo."""
    refused, whole = None, False
    try:
        card = photo.rectify(img)
        lines = reader.lines(card)
        found = _candidates(conn, lines)
        if not found or not any(c["exact"] and c["name"] > 70 for c in found[:3]):
            turned = card[::-1, ::-1].copy()
            again = reader.lines(turned)
            other = _candidates(conn, again)
            if (other[0]["score"] if other else 0, _words(again)) > (found[0]["score"] if found else 0, _words(lines)):
                card, lines, found = turned, again, other
    except photo.Unusable as e:
        refused, card, lines, found = e, None, [], []
    if not any(c["exact"] or c["name"] > 85 for c in found[:3]):
        all_ = reader.lines(photo.smaller(img))
        other = _candidates(conn, all_, anywhere=True)
        if (other[0]["score"] if other else 0) > (found[0]["score"] if found else 0):
            whole, lines, found = True, all_, other
    if not found:
        if refused:
            raise refused
        if photo.sharpness(card) < photo.SOFT:
            raise photo.Unusable("blurred")
        raise photo.Unusable("unreadable") if _words(lines) < 25 else NoMatch()
    alike = {h.id: h.score for h in hits}
    if card is not None and not whole:
        _look(card, found, src, folder)
    for c in found:
        c["alike"] = max(c.get("alike", 0), alike.get(c["id"], 0))
        c["total"] = c["score"] + min(c["alike"], 160) * 0.4
    found.sort(key=lambda c: -c["total"])
    top, second = found[0], found[1]["total"] if len(found) > 1 else 0
    sure = not whole and top["total"] - second >= 10 and (
        (top["exact"] and top["name"] >= 80) or (top["alike"] >= 40 and (top["exact"] or top["name"] >= 80)))
    return found[:3], sure


def told(conn: sqlite3.Connection, card: dict, found: list[dict]) -> tuple[list[dict], bool]:
    """The matches when the household's picture model has read the card too (eye.py). Its words are looked up like the
    ones read here, so a card the catalogue does not hold is never shown. An agreeing number and name go first and are
    certain when one card alone has them; a name alone only adds to what was found."""
    lines = [reader.Line(card["name"], 0.4, 0.05)]
    if card["number"]:
        lines.append(reader.Line(f"{card['number']}/{card['size']:03}" if card["size"] else card["number"], 0.1, 0.95))
    said = [c for c in _candidates(conn, lines) if c["name"] >= 80 or c["exact"]]
    for c in said:                        # the edition in the language the model read
        c["row"] = held["row"] if (held := catalogue.of(conn, c["id"]).get(card["language"])) else c["row"]
        c["lang"] = card["language"] if card["language"] in source.LANGUAGES else None
    both = [c for c in said if c["exact"] and c["name"] >= 80]
    order = [*both, *found, *said]
    return list({c["id"]: c for c in reversed(order)}[i] for i in dict.fromkeys(c["id"] for c in order))[:3], len(both) == 1


class NoMatch(Exception):
    """A readable card that agrees with nothing in the catalogue."""
