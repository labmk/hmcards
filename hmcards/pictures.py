"""The picture index: which card's picture is somewhere in a photo, without finding the card's edges first.

Every catalogue picture gives up to 300 points (SIFT). A point is filed under one of 16,384 words of a
fixed vocabulary (`vocabulary.npz`, cluster centres only, no artwork) with a 64-bit signature. A photo's
points vote for the cards that have the same words with a near signature; the best cards are then laid
over the photo in perspective, and only points that fit one plane count. So a card may be cut off, turned
or photographed at an angle, and the plane gives its corners (`Hit.corners`) for the reader.

On disk under `<data>/index`: `points.db`, a row per picture, and `<n>/*.npy`, the same points by word,
read through the page cache. All of it is built from the source by the worker (`build`) and can be thrown
away; `ready` is False until the first build is whole.
"""
from __future__ import annotations

import shutil
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from . import source

WIDTH, HEIGHT = 245, 337       # a catalogue picture, and the plane `corners` maps from
POINTS, ASKED = 300, 1200      # points kept per picture, and taken from a photo
EDGE = 450                     # the photo's long edge while searched: small enough that blur is gone
SOFT = 3                       # words tried per point of the photo
NEAR = 22                      # of 64 signature bits that may differ
LIKELY = 2000                  # cards whose points are asked whether they agree on one turn and size
SHORT = 60                     # cards laid over the photo
AGAIN = 7 * 24 * 3600          # a picture the source did not have is asked for again after this
FETCH, BATCH = 4, 64           # requests at once, pictures per write
GOOD = 60.0                    # a score from here on is that picture; chance stays under 40
WEAK = 30.0                    # a card that cannot score this is not laid over the photo
ASTRAY = 0.45                  # of a card's width: how far apart its points may put its middle
ALONE = 0.2                    # a card that fills this share of the photo is taken for the only one
SAME = 0.3                     # two hits that share this much of the smaller one lie on one card
WINDOW = 1.7                   # a second look covers this many card heights, so a whole card is in one of them
MOST = 20                      # cards taken from one photo
SHAPE = 1100                   # the photo's long edge while cards are looked for by their outlines
FEW, MORE = 500, 900            # points taken from an outline, and from a window, which holds parts of others
FIRST, CLEAR = 12, 150.0       # cards laid over a piece at first, and the score that makes the others needless
ABREAST = 3                    # pieces searched at once
EMPTY = 6                      # windows without a new card, one after the other, that end the second look

_file = Path(__file__).parent / "vocabulary.npz"
_load = threading.Lock()
_search = threading.Lock()     # one photo at a time: the arrays of one search take about 100 MB, of a piece 30
_pool = ThreadPoolExecutor(ABREAST, thread_name_prefix="hmcards-pieces")
_words = None                  # (coarse centres, fine centres, projection)
_held: dict = {"at": None, "index": None}


class Hit:
    """One card found: its catalogue id, how strongly, and its corners in the photo, from the card's own
    top left, clockwise."""
    __slots__ = ("id", "score", "corners")

    def __init__(self, id_: str, score: float, corners):
        self.id, self.score, self.corners = id_, score, corners


def _vocabulary():
    global _words
    import cv2
    import numpy as np
    with _load:
        if _words is None:
            cv2.setNumThreads(1)        # OpenCV's own threads fight the build's and OpenBLAS's for the pod's share
            with np.load(_file) as z:
                _words = z["coarse"].astype(np.float32) / 255, z["fine"].astype(np.float32) / 255, z["plane"]
        return _words


def _points(grey, n: int):
    """`(x, y, size, angle)` and the RootSIFT descriptor of up to `n` points."""
    import cv2
    import numpy as np
    k, d = cv2.SIFT_create(n, contrastThreshold=0.02).detectAndCompute(grey, None)
    if d is None:
        return np.zeros((0, 4), np.float32), np.zeros((0, 128), np.float32)
    d = np.sqrt(d[:n] / np.maximum(d[:n].sum(1, keepdims=True), 1e-6)).astype(np.float32)
    return np.float32([(p.pt[0], p.pt[1], p.size, p.angle) for p in k[:n]]), d


def _assign(d, soft: int):
    """The nearest `soft` words of each descriptor, over its two nearest coarse centres."""
    import numpy as np
    coarse, fine, _ = _vocabulary()
    near = np.argsort(-(2 * d @ coarse.T - (coarse ** 2).sum(1)), 1)[:, :2]
    words, close = [], []
    for col in near.T:
        w, c = np.zeros((len(d), soft), np.int64), np.zeros((len(d), soft), np.float32)
        for j in np.unique(col):
            at = np.nonzero(col == j)[0]
            s = 2 * d[at] @ fine[j].T - (fine[j] ** 2).sum(1)
            o = np.argsort(-s, 1)[:, :soft]
            w[at], c[at] = j * fine.shape[1] + o, np.take_along_axis(s, o, 1)
        words.append(w)
        close.append(c)
    words, close = np.concatenate(words, 1), np.concatenate(close, 1)
    return np.take_along_axis(words, np.argsort(-close, 1)[:, :soft], 1)


def _sign(d, words):
    import numpy as np
    _, fine, plane = _vocabulary()
    return np.packbits((d - fine.reshape(-1, 128)[words]) @ plane.T > 0, axis=1).view(np.uint64)[:, 0]


def _record():
    import numpy as np
    return np.dtype([("sig", "<u8"), ("word", "<u2"), ("x", "<f2"), ("y", "<f2"), ("size", "<f2"), ("angle", "<f2")])


def describe(data: bytes) -> bytes:
    """A catalogue picture as its row in points.db; empty when it is not a picture or has no points."""
    import cv2
    import numpy as np
    grey = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE) if data else None
    if grey is None:
        return b""
    if grey.shape != (HEIGHT, WIDTH):
        grey = cv2.resize(grey, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA)
    k, d = _points(grey, POINTS)
    if not len(d):
        return b""
    out, words = np.zeros(len(d), _record()), _assign(d, 1)[:, 0]
    out["word"], out["sig"] = words, _sign(d, words)
    for i, name in enumerate(("x", "y", "size", "angle")):
        out[name] = k[:, i]
    return out.tobytes()


# --- building --------------------------------------------------------------------------------------

def _points_db(folder: Path) -> sqlite3.Connection:
    folder.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(folder / "points.db", isolation_level=None, timeout=30)
    c.execute("PRAGMA journal_mode = WAL")
    c.execute("CREATE TABLE IF NOT EXISTS picture (id TEXT PRIMARY KEY, image TEXT NOT NULL, at INTEGER NOT NULL, points BLOB NOT NULL)")
    return c


def _wanted(conn: sqlite3.Connection) -> dict[str, str]:
    """One picture per card id: the English one where there is one."""
    order = ",".join(f"('{x}', {n})" for n, x in enumerate(source.LANGUAGES))
    return {r[0]: r[1] for r in conn.execute(
        f"WITH o (lang, n) AS (VALUES {order}) SELECT id, image FROM (SELECT c.id, c.image, ROW_NUMBER() OVER "
        "(PARTITION BY c.id ORDER BY o.n) AS first FROM cat_card c JOIN o ON o.lang = c.lang WHERE c.image IS NOT NULL) WHERE first = 1")}


def build(conn: sqlite3.Connection, src, folder: Path, stopped: threading.Event, pause: float = 0.0) -> int:
    """Take in the pictures the catalogue has and the index does not. The number taken; what was done stays
    when it is interrupted. A small picture is about 15 KB, and none is kept."""
    want, now = _wanted(conn), int(time.time())
    if not want:
        return 0

    def one(item):
        id_, image = item
        try:
            return id_, image, describe(src.picture(image, large=False))
        except source.Missing:
            return id_, image, b""

    with closing(_points_db(folder)) as db, ThreadPoolExecutor(FETCH, thread_name_prefix="hmcards-index") as pool:
        held = {r[0]: r[1:] for r in db.execute("SELECT id, image, at, length(points) FROM picture")}
        todo = [(i, im) for i, im in want.items()
                if i not in held or held[i][0] != im or (not held[i][2] and held[i][1] < now - AGAIN)]
        done = 0
        for at in range(0, len(todo), BATCH):
            if stopped.is_set():
                return done
            rows = list(pool.map(one, todo[at:at + BATCH]))
            db.execute("BEGIN")
            db.executemany("INSERT OR REPLACE INTO picture (id, image, at, points) VALUES (?, ?, ?, ?)",
                           [(i, im, now, p) for i, im, p in rows])
            db.execute("COMMIT")
            done += len(rows)
            stopped.wait(pause)
        if done or not ready(folder):
            _file_by_word(db, folder)
    return done


def _file_by_word(db: sqlite3.Connection, folder: Path) -> None:
    """The points of points.db by word, written beside the arrays in use and then made the ones in use."""
    import numpy as np
    coarse, fine, _ = _vocabulary()
    size, rec = len(coarse) * fine.shape[1], _record()
    ids = [r[0] for r in db.execute("SELECT id FROM picture WHERE length(points) > 0 ORDER BY id")]
    counts = np.zeros(size + 1, np.int64)

    def chunks():
        for at in range(0, len(ids), 500):
            rows = {r[0]: r[1] for r in db.execute("SELECT id, points FROM picture WHERE id >= ? AND id <= ? AND length(points) > 0",
                                                   (ids[at], ids[min(at + 500, len(ids)) - 1]))}
            for n, id_ in enumerate(ids[at:at + 500], at):
                yield n, np.frombuffer(rows[id_], rec)
    for _, p in chunks():
        counts[1:] += np.bincount(p["word"], minlength=size)
    if not counts.any():
        return
    start, new = np.cumsum(counts), folder / f"{time.time_ns()}"
    new.mkdir()
    n = int(start[-1])
    out = {"card": np.lib.format.open_memmap(new / "card.npy", "w+", np.uint16, (n,)),
           "sig": np.lib.format.open_memmap(new / "sig.npy", "w+", np.uint64, (n,)),
           "at": np.lib.format.open_memmap(new / "at.npy", "w+", np.float16, (n, 4))}
    free = start[:-1].copy()
    for card, p in chunks():
        o = np.argsort(p["word"], kind="stable")
        w = p["word"][o].astype(np.int64)
        first = np.r_[0, np.nonzero(np.diff(w))[0] + 1]
        to = free[w] + np.arange(len(w)) - np.repeat(first, np.diff(np.r_[first, len(w)]))
        out["card"][to], out["sig"][to] = card, p["sig"][o]
        out["at"][to] = np.stack([p[x][o] for x in ("x", "y", "size", "angle")], 1)
        np.add.at(free, w, 1)
    for a in out.values():
        a.flush()
    np.save(new / "start.npy", start)
    np.save(new / "ids.npy", np.array(ids))
    tmp = folder / "current.tmp"
    tmp.write_text(new.name)
    tmp.replace(folder / "current")
    for old in folder.iterdir():          # a search that still reads the old files keeps them open
        if old.is_dir() and old != new:
            shutil.rmtree(old, ignore_errors=True)


# --- searching -------------------------------------------------------------------------------------

def ready(folder: Path) -> bool:
    return (folder / "current").is_file()


def _index(folder: Path) -> dict | None:
    import numpy as np
    try:
        now = (folder / "current").read_text()
        with _load:
            if _held["at"] != (folder, now):
                z = {k: np.load(folder / now / f"{k}.npy", mmap_mode="r") for k in ("card", "sig", "at")}
                z |= {k: np.load(folder / now / f"{k}.npy") for k in ("start", "ids")}
                z["rare"] = np.log(len(z["ids"]) / np.maximum(np.diff(z["start"]), 1)).clip(0) ** 2
                _held.update(at=(folder, now), index=z)
            return _held["index"]
    except OSError:
        return None


def search(folder: Path, img) -> list[Hit]:
    """The cards whose pictures lie in the photo, strongest first; [] without an index."""
    with _search:
        return _find(folder, img)


def _find(folder: Path, img, points: int = ASKED, first: int = SHORT) -> list[Hit]:
    import cv2
    z = _index(folder)
    if z is None:
        return []
    scale = EDGE / max(img.shape[:2])
    small = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    hits = _vote(z, *_points(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), points), small.shape[0] * small.shape[1], first)
    for h in hits:
        h.corners = h.corners / scale
    return hits


def outlines(img) -> list:
    """Four corners each of what may be a card lying in the photo, the likeliest size first. A card in a photo of many
    is too small to be known at the size the whole photo is searched at, but its edge still stands out."""
    import cv2
    import numpy as np
    k = min(SHAPE / max(img.shape[:2]), 1.0)
    soft = cv2.GaussianBlur(cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), (5, 5), 0)
    room = soft.shape[0] * soft.shape[1]
    lab = cv2.cvtColor(soft, cv2.COLOR_BGR2LAB)
    # the ground is the commonest color; how light it is counts less, since a shadow is still the ground
    few = lab[::4, ::4].reshape(-1, 3) // (32, 8, 8)
    kinds, count = np.unique(few, axis=0, return_counts=True)
    away = (lab.astype(np.float32) - (kinds[count.argmax()] * (32, 8, 8) + (16, 4, 4)).astype(np.float32)) * np.float32([0.35, 1, 1])
    away = np.clip(np.linalg.norm(away, axis=2) * 3, 0, 255).astype(np.uint8)
    cut = cv2.threshold(away, 0, 255, cv2.THRESH_OTSU)[0]
    masks = [cv2.morphologyEx((away > cut * x).astype(np.uint8) * 255, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)) for x in (0.7, 1, 1.4)]
    masks += [cv2.dilate(cv2.Canny(soft, a, b), np.ones((n, n), np.uint8)) for a, b, n in ((30, 90, 3), (60, 180, 3), (60, 180, 5))]
    found = []
    for m in masks:
        for c in cv2.findContours(m, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
            hull = cv2.convexHull(c)
            area = cv2.contourArea(hull)
            if not 0.004 * room < area < 0.25 * room:
                continue
            q = cv2.boxPoints(cv2.minAreaRect(hull))
            a, b = sorted((np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[2] - q[1])))
            if area > 0.85 * a * b and 0.56 < a / b < 0.86:
                found.append((area, q))
    out: list = []
    for area, q in sorted(found, key=lambda x: -x[0]):
        if all(cv2.intersectConvexConvex(q, o)[0] < SAME * area for _, o in out):
            out.append((area, q))
    usual = float(np.median([a for a, _ in out])) if out else 1.0
    return [q / k for _, q in sorted(out, key=lambda x: abs(np.log(x[0] / usual)))]


def spread(folder: Path, img, hits: list[Hit], until: float) -> list[list[Hit]]:
    """The cards of a photo, each as its own hits, strongest first; [] when one card fills it or none is certain.
    `hits`: what `search` gave for the whole photo. Each outline is searched alone. What is then left uncovered is
    searched in windows a little larger than a card, most detail first, until `time.monotonic()` passes `until`.
    A found card is painted over, so a second copy of it is found too."""
    import cv2
    import numpy as np
    H, W = img.shape[:2]
    cards = _apart(hits, [])
    if len(cards) == 1 and _area(cards[0][0]) >= ALONE * H * W or not ready(folder):
        return []
    rest, bare = img.copy(), np.full((H, W), 255, np.uint8)

    def cover(some):
        for c in some:
            q = np.int32(np.round(c[0].corners))
            cv2.fillConvexPoly(rest, q, (128, 128, 128))
            cv2.fillConvexPoly(bare, q, 0)
    cover(cards)

    def look(parts, points: int, shapes=None) -> list[list[Hit]]:
        """The cards not known yet in these pieces of the photo, `(x, y, x2, y2)`. Few points can give skewed corners,
        which leave a part of the card free to be found as another: the outline the piece was cut by is taken then."""
        with _search:
            found = list(_pool.map(lambda p: _find(folder, rest[p[1]:p[3], p[0]:p[2]], points, FIRST), parts))
        new = []
        for n, (p, hits) in enumerate(zip(parts, found)):
            for h in hits:
                h.corners = h.corners + np.float32(p[:2])
                if shapes and _skewed(h.corners):
                    h.corners = min((np.roll(shapes[n], i, 0) for i in range(4)), key=lambda q: np.linalg.norm(q - h.corners))
            new += _apart([h for h in hits if not _skewed(h.corners)], cards + new)
        return new

    def known(q) -> bool:
        return any(cv2.intersectConvexConvex(q, c[0].corners)[0] > SAME * min(cv2.contourArea(q), _area(c[0])) for c in cards)
    shapes = outlines(img)
    while shapes and len(cards) < MOST and time.monotonic() < until:
        parts, shapes = shapes[:ABREAST], shapes[ABREAST:]
        parts = [q for q in parts if not known(q)]
        wide = [q.mean(0) + (q - q.mean(0)) * 1.15 for q in parts]
        new = look([(*np.maximum(q.min(0), 0).astype(int), *q.max(0).astype(int)) for q in wide], FEW, parts)
        cover(new)
        cards += new
    if not cards:
        return []
    tall = float(np.median([_height(c[0]) for c in cards]))
    room = 0.6 * float(np.median([_area(c[0]) for c in cards]))      # less uncovered than this holds no card
    side = int(min(WINDOW * tall, max(H, W)))
    step = max(int(side - tall), 1)               # so close that every card lies whole in one window
    grid = [(x, y) for y in _starts(H, side, step) for x in _starts(W, side, step)]
    # detail is counted at the size a window is searched at, where blur is gone
    k = min(EDGE / side, 1.0)
    edges = cv2.Canny(cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), None, fx=k, fy=k, interpolation=cv2.INTER_AREA), 40, 120)

    def left(x: int, y: int) -> float:
        a, b, c, d = (int(v * k) for v in (y, y + side, x, x + side))
        seen = cv2.resize(bare, edges.shape[::-1], interpolation=cv2.INTER_NEAREST)[a:b, c:d]
        if cv2.countNonZero(bare[y:y + side, x:x + side]) < room:
            return 0.0
        return cv2.countNonZero(cv2.bitwise_and(edges[a:b, c:d], seen)) / max(seen.size, 1)
    empty = 0
    while grid and len(cards) < MOST and empty < EMPTY and time.monotonic() < until:
        detail = {g: d for g in grid if (d := left(*g)) >= 0.01}
        at: list = []                              # those searched together lie apart, or all three show one hard card
        for g in sorted(detail, key=detail.get, reverse=True):
            if len(at) < ABREAST and all(max(abs(g[0] - o[0]), abs(g[1] - o[1])) >= tall / 2 for o in at):
                at.append(g)
        grid = [g for g in detail if g not in at]
        new = [c for c in look([(x, y, x + side, y + side) for x, y in at], MORE) if 0.3 < _height(c[0]) / tall < 3]
        cover(new)
        cards += new
        empty = 0 if new else empty + len(at)
        if new:
            grid += at                             # one held a card, and may hold a second copy
        elif not at:
            break
    return cards[:MOST]


def _starts(length: int, side: int, step: int) -> list[int]:
    return sorted({min(a, max(length - side, 0)) for a in range(0, max(length - side, 0) + step, step)})


def _area(h: Hit) -> float:
    import cv2
    return float(cv2.contourArea(h.corners))


def _skewed(q) -> bool:
    """No card photographed by hand has one side this much longer than the one across."""
    import numpy as np
    side = [float(np.linalg.norm(q[i] - q[i - 1])) for i in range(4)]
    return any(max(a, b) > 1.6 * max(min(a, b), 1.0) for a, b in ((side[0], side[2]), (side[1], side[3])))


def _height(h: Hit) -> float:
    import numpy as np
    q = h.corners
    return float(np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2


def _apart(hits: list[Hit], held: list[list[Hit]]) -> list[list[Hit]]:
    """Hits by the card they lie on, without those on a card of `held`. Only a certain picture opens a card; weaker
    hits on it stay beside it, since cards can share a picture."""
    import cv2

    def on(h, c) -> bool:
        both = cv2.intersectConvexConvex(h.corners, c[0].corners)[0]
        # a card's own rest, found once more beside it, overlaps it a little; a second copy lies clear of it
        return both > (0.02 if h.id == c[0].id else SAME) * min(_area(h), _area(c[0]))
    out: list[list[Hit]] = []
    for h in hits:                                # strongest first
        if any(on(h, c) for c in held):
            continue
        c = next((c for c in out if on(h, c)), None)
        if c is not None:
            c.append(h)
        elif h.score >= GOOD:
            out.append([h])
    return out


def _vote(z: dict, k, d, area: int, first: int = SHORT) -> list[Hit]:
    """`first`: so many cards are laid over the photo, and the rest of SHORT only when none of them is clear."""
    import numpy as np
    if len(d) < 8:
        return []
    words = _assign(d, SOFT)
    asked, word = np.repeat(np.arange(len(d)), SOFT), words.ravel()
    signs = np.stack([_sign(d, w) for w in words.T], 1).ravel()
    # every filed point of each word, as one run of places
    first_at = z["start"][word]
    many = z["start"][word + 1] - first_at
    of = np.repeat(np.arange(len(word)), many)
    at = np.arange(len(of)) + np.repeat(first_at - np.cumsum(many) + many, many)
    off = np.bitwise_count(z["sig"][at] ^ signs[of])
    m = np.nonzero(off <= NEAR)[0]
    if not len(m):
        return []
    of, at = of[m], at[m]
    asked, weight = asked[of], np.exp(-(off[m] / 14.0) ** 2) * z["rare"][word[of]]
    card, there = z["card"][at].astype(np.int64), z["at"][at].astype(np.float32)
    # points of one card agree on how much it is turned and how large it is
    turn = ((k[asked, 3] - there[:, 3]) % 360 / 30).astype(int) % 12
    size = np.clip(np.round(np.log2(k[asked, 2] / np.maximum(there[:, 2], 0.1))).astype(int) + 3, 0, 6)
    # that is asked only of the cards with the most points in common
    some = np.argsort(-np.bincount(card, weight, len(z["ids"])))[:LIKELY]
    place = np.full(len(z["ids"]), -1)
    place[some] = np.arange(len(some))
    m = np.nonzero(place[card] >= 0)[0]
    asked, weight, card, there, turn, size = asked[m], weight[m], card[m], there[m], turn[m], size[m]
    v = np.bincount(place[card] * 84 + turn * 7 + size, weight, len(some) * 84).reshape(-1, 12, 7)
    v += np.roll(v, 1, 1)
    v = (v[:, :, :-1] + v[:, :, 1:]).reshape(len(v), -1)
    way, v = v.argmax(1), v.max(1)
    hits, weak = [], []

    def lay(c, m) -> None:
        got = _lay(there[m, :2], k[asked[m], :2], asked[m], weight[m], area)
        if got:
            hits.append(Hit(str(z["ids"][c]), *got))
    for n, i in enumerate(np.argsort(-v)[:SHORT]):
        if n >= first and any(h.score >= CLEAR for h in hits):
            break
        # only points near the turn and size most of them agree on: the rest are chance, and cost most of the fit's time
        c = some[i]
        m = np.nonzero(card == c)[0]
        m = m[((turn[m] - way[i] // 6 + 2) % 12 <= 3) & (np.abs(size[m] - way[i] % 6 - 0.5) < 2)]
        m = m[_agree(k[asked[m]], there[m], weight[m])]
        most = _most(asked[m], weight[m])
        if most >= GOOD:
            lay(c, m)
        elif most >= WEAK:
            weak.append((c, m))
    if first == SHORT or any(h.score >= GOOD for h in hits):      # in a piece, weak ones matter only beside a certain one
        for c, m in weak:
            lay(c, m)
    return sorted(hits, key=lambda h: -h.score)


def _agree(seen, on, weight):
    """Which points put the card's middle at the same place. One point, with its size and angle, says already where the
    whole card lies; chance scatters that place over the photo."""
    import numpy as np
    if not len(on):
        return np.zeros(0, bool)
    grow = seen[:, 2] / np.maximum(on[:, 2], 0.1)
    a = np.radians(seen[:, 3] - on[:, 3])
    to = (np.float32([WIDTH / 2, HEIGHT / 2]) - on[:, :2]) * grow[:, None]
    mid = seen[:, :2] + np.stack([to[:, 0] * np.cos(a) - to[:, 1] * np.sin(a), to[:, 0] * np.sin(a) + to[:, 1] * np.cos(a)], 1)
    near = np.linalg.norm(mid[:, None] - mid[None], axis=2) < ASTRAY * WIDTH * np.sqrt(grow[:, None] * grow[None])
    return near[(near @ weight).argmax()]


def _most(asked, weight) -> float:
    """The score if every point fitted."""
    import numpy as np
    best = np.zeros(ASKED + 1)
    np.maximum.at(best, asked, weight)
    return float(best.sum())


def _lay(on, seen, asked, weight, area: int):
    """Lay the card over the photo in perspective: `(score, corners)` or None. Each point counts once on
    either side, so a pattern that repeats cannot add up."""
    import cv2
    import numpy as np
    if len(on) < 6:
        return None
    _, fit = cv2.estimateAffine2D(on, seen, method=cv2.RANSAC, ransacReprojThreshold=14, maxIters=300)
    if fit is None or fit.sum() < 6:
        return None
    plane, fit = cv2.findHomography(on, seen, cv2.RANSAC, 6, maxIters=1000)
    if plane is None:
        return None
    q = cv2.perspectiveTransform(np.float32([[[0, 0], [WIDTH, 0], [WIDTH, HEIGHT], [0, HEIGHT]]]), plane)[0]
    if not np.isfinite(q).all() or not cv2.isContourConvex(q) or cv2.contourArea(q) < 0.02 * area:
        return None
    fit = fit.ravel() > 0
    a, b, w = asked[fit], np.round(on[fit] / 3).astype(int), weight[fit]
    used, score = set(), 0.0
    for i in np.argsort(-w):
        one, two = int(a[i]), (int(b[i, 0]), int(b[i, 1]))
        if one not in used and two not in used:
            used |= {one, two}
            score += float(w[i])
    return score, q
