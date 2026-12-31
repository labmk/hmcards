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
SHORT = 60                     # cards laid over the photo
AGAIN = 7 * 24 * 3600          # a picture the source did not have is asked for again after this
FETCH, BATCH = 4, 64           # requests at once, pictures per write
GOOD = 60.0                    # a score from here on is that picture; chance stays under 40
ALONE = 0.2                    # a card that fills this share of the photo is taken for the only one
SAME = 0.3                     # two hits that share this much of the smaller one lie on one card
WINDOW = 1.7                   # a second look covers this many card heights, so a whole card is in one of them
MOST = 20                      # cards taken from one photo
EMPTY = 3                      # windows without a new card, one after the other, that end the second look

_file = Path(__file__).parent / "vocabulary.npz"
_load = threading.Lock()
_search = threading.Lock()     # one search at a time: the arrays of one take about 100 MB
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


def search(folder: Path, img, edge: int = EDGE) -> list[Hit]:
    """The cards whose pictures lie in the photo, strongest first; [] without an index."""
    import cv2
    z = _index(folder)
    if z is None:
        return []
    scale = edge / max(img.shape[:2])
    small = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    with _search:
        hits = _vote(z, *_points(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), ASKED), small.shape[0] * small.shape[1])
    for h in hits:
        h.corners = h.corners / scale
    return hits


def spread(folder: Path, img, hits: list[Hit], until: float) -> list[list[Hit]]:
    """The cards of a photo that shows several, each as its own hits, strongest first; [] when it shows one or none.
    `hits`: what `search` gave for the whole photo. More points at once cost far more than they find, so what is
    left uncovered is searched again in windows a little larger than a card, most detail first, until
    `time.monotonic()` passes `until`. A found card is painted over, so a second copy of it is found too."""
    import cv2
    import numpy as np
    H, W = img.shape[:2]
    cards = _apart(hits, [])
    if not cards or (len(cards) == 1 and _area(cards[0][0]) >= ALONE * H * W):
        return []
    rest, bare = img.copy(), np.full((H, W), 255, np.uint8)

    def cover(some):
        for c in some:
            q = np.int32(np.round(c[0].corners))
            cv2.fillConvexPoly(rest, q, (128, 128, 128))
            cv2.fillConvexPoly(bare, q, 0)
    cover(cards)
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
        detail = [left(x, y) for x, y in grid]
        n = int(np.argmax(detail))
        x, y = grid.pop(n)
        if detail[n] < 0.01:
            break
        more = search(folder, rest[y:y + side, x:x + side])
        for h in more:
            h.corners = h.corners + np.float32([x, y])
        new = [c for c in _apart(more, cards) if 0.3 < _height(c[0]) / tall < 3]
        cover(new)
        cards += new
        empty = 0 if new else empty + 1
        if new:
            grid.append((x, y))                    # it held one, and may hold a second copy
    return cards[:MOST] if len(cards) > 1 else []


def _starts(length: int, side: int, step: int) -> list[int]:
    return sorted({min(a, max(length - side, 0)) for a in range(0, max(length - side, 0) + step, step)})


def _area(h: Hit) -> float:
    import cv2
    return float(cv2.contourArea(h.corners))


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
        return both > SAME * min(_area(h), _area(c[0]))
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


def _vote(z: dict, k, d, area: int) -> list[Hit]:
    import numpy as np
    if len(d) < 8:
        return []
    asked, at, weight = [], [], []
    for words in _assign(d, SOFT).T:
        signs = _sign(d, words)
        for i, (w, s) in enumerate(zip(words, signs)):
            a, b = z["start"][w], z["start"][w + 1]
            off = np.bitwise_count(z["sig"][a:b] ^ s)
            m = np.nonzero(off <= NEAR)[0]
            if len(m):
                asked.append(np.full(len(m), i))
                at.append(a + m)
                weight.append(np.exp(-(off[m] / 14.0) ** 2) * z["rare"][w])
    if not at:
        return []
    asked, at, weight = np.concatenate(asked), np.concatenate(at), np.concatenate(weight)
    card, there = z["card"][at].astype(np.int64), z["at"][at].astype(np.float32)
    # points of one card agree on how much it is turned and how large it is
    turn = ((k[asked, 3] - there[:, 3]) % 360 / 30).astype(int) % 12
    size = np.clip(np.round(np.log2(k[asked, 2] / np.maximum(there[:, 2], 0.1))).astype(int) + 3, 0, 6)
    v = np.bincount(card * 84 + turn * 7 + size, weight, len(z["ids"]) * 84).reshape(-1, 12, 7)
    v += np.roll(v, 1, 1)
    v = (v[:, :, :-1] + v[:, :, 1:]).max((1, 2))
    hits = []
    for c in np.argsort(-v)[:SHORT]:
        m = card == c
        got = _lay(there[m, :2], k[asked[m], :2], asked[m], weight[m], area)
        if got:
            hits.append(Hit(str(z["ids"][c]), *got))
    return sorted(hits, key=lambda h: -h.score)


def _lay(on, seen, asked, weight, area: int):
    """Lay the card over the photo in perspective: `(score, corners)` or None. Each point counts once on
    either side, so a pattern that repeats cannot add up."""
    import cv2
    import numpy as np
    if len(on) < 6:
        return None
    _, fit = cv2.estimateAffine2D(on, seen, method=cv2.RANSAC, ransacReprojThreshold=14, maxIters=800)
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
