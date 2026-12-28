"""The photo check: is there one whole card in the picture, and can it be read?

`rectify` finds the card's four edges, checks the picture and turns the card upright in one plane, so a
slight angle or a card lying sideways is read like a straight one. A photo it cannot use is `Unusable`
with one of `REASONS`, which the person is told in words.
"""
from __future__ import annotations

import io

REASONS = ("no_card", "cropped", "blurred", "glare", "unreadable")
WIDTH, HEIGHT = 734, 1024          # the upright card, 63 by 88 mm
WORK = 1600                        # the photo's long edge while it is searched
BLUR = 8.0                         # variance of the Laplacian under this is not readable
SOFT = 22.0                        # under this, words that did not read are the blur's doing
GLARE = 0.06                       # share of the card in one blown-out patch
MAX_PIXELS = 60_000_000


class Unusable(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def decode(data: bytes):
    """The photo as a BGR array, turned as the camera was held. ValueError when it is not a picture."""
    import cv2
    import numpy as np
    from PIL import Image, ImageOps
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > MAX_PIXELS:
                raise ValueError("a picture this large is not taken")
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((WORK * 2, WORK * 2))
            return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)
    except (OSError, SyntaxError, Image.DecompressionBombError) as e:
        raise ValueError("not a picture") from e


def _order(q):
    """Corners from the top left, clockwise."""
    import numpy as np
    s, d = q.sum(1), np.diff(q, axis=1)[:, 0]
    return np.float32([q[s.argmin()], q[d.argmin()], q[s.argmax()], q[d.argmax()]])


def _quads(img):
    """Four-cornered shapes with a card's proportions, largest first."""
    import cv2
    import numpy as np
    H, W = img.shape[:2]
    blur = cv2.GaussianBlur(img, (5, 5), 0)
    masks = [cv2.dilate(cv2.Canny(blur, lo, hi), np.ones((k, k), np.uint8)) for lo, hi, k in ((30, 90, 5), (60, 180, 7), (15, 45, 3))]
    lab = cv2.cvtColor(blur, cv2.COLOR_BGR2LAB).astype(np.float32)
    edge = np.concatenate([lab[:12].reshape(-1, 3), lab[-12:].reshape(-1, 3), lab[:, :12].reshape(-1, 3), lab[:, -12:].reshape(-1, 3)])
    away = np.linalg.norm(lab - np.median(edge, axis=0), axis=2)     # how unlike the table a pixel is
    away = np.clip(away * 3, 0, 255).astype(np.uint8)
    masks.append(cv2.morphologyEx(cv2.threshold(away, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1],
                                  cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8)))
    out = []
    for m in masks:
        for c in cv2.findContours(m, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
            hull = cv2.convexHull(c)
            area = cv2.contourArea(hull)
            if area < 0.08 * H * W:
                continue
            for eps in (0.02, 0.035, 0.05):
                q = cv2.approxPolyDP(hull, eps * cv2.arcLength(hull, True), True)
                if len(q) == 4:
                    q = q[:, 0].astype(np.float32)
                    break
            else:
                q = cv2.boxPoints(cv2.minAreaRect(hull))
            qa = cv2.contourArea(q)
            if qa <= 0 or area / qa < 0.88 or area / qa > 1.12:
                continue
            q = _order(q)
            w = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2
            h = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
            if min(w, h) < 1 or not 0.60 < min(w, h) / max(w, h) < 0.84:
                continue
            out.append((qa, q, w > h))
    return sorted(out, key=lambda x: -x[0])


def place(data: bytes) -> tuple[float, float] | None:
    """Where the photo says it was taken, from its EXIF."""
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as im:
            gps = im.getexif().get_ifd(0x8825)
        out = []
        for ref, at, minus, most in ((1, 2, "S", 90), (3, 4, "W", 180)):
            d, m, s = (float(x) for x in gps[at])
            v = d + m / 60 + s / 3600
            if not 0 <= v <= most:              # a camera without a fix writes nothing usable
                return None
            out.append(round(-v if str(gps[ref]).startswith(minus) else v, 6))
        return (out[0], out[1]) if any(out) else None
    except Exception:                           # none written, or not readable: the photo is as good without
        return None


def flat(img, corners):
    """The card upright, WIDTH by HEIGHT, from its corners: its own top left first, clockwise."""
    import cv2
    import numpy as np
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(
        np.float32(corners), np.float32([[0, 0], [WIDTH, 0], [WIDTH, HEIGHT], [0, HEIGHT]])), (WIDTH, HEIGHT), flags=cv2.INTER_AREA)


def smaller(img):
    """The whole photo at the size it is searched at."""
    import cv2
    scale = min(1.0, WORK / max(img.shape[:2]))
    return cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else img


def rectify(img):
    """The card upright, WIDTH by HEIGHT (possibly upside down: the reader tries both), or `Unusable`."""
    import cv2
    import numpy as np
    scale = min(1.0, WORK / max(img.shape[:2]))
    small = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else img
    H, W = small.shape[:2]
    quads = _quads(small)
    filled = 0.66 < min(H, W) / max(H, W) < 0.78        # a picture cut to the card itself: a scan
    if not quads:
        if not filled:
            raise Unusable("no_card" if sharpness(small) > BLUR else "blurred")
        q, wide = np.float32([[0, 0], [W, 0], [W, H], [0, H]]), W > H
    else:
        _, q, wide = quads[0]
        out = ((q[:, 0] < 3) | (q[:, 1] < 3) | (q[:, 0] > W - 4) | (q[:, 1] > H - 4)).sum()
        if out >= 2 and not (filled and quads[0][0] > 0.9 * H * W):
            raise Unusable("cropped")
    if wide:
        q = np.roll(q, 1, axis=0)                       # lying sideways: its long edge goes upright
    card = flat(img, q / scale)
    if sharpness(card) < BLUR:
        raise Unusable("blurred")
    hsv = cv2.cvtColor(card, cv2.COLOR_BGR2HSV)
    white = ((hsv[..., 2] > 250) & (hsv[..., 1] < 12)).astype(np.uint8)
    white = cv2.morphologyEx(white, cv2.MORPH_OPEN, np.ones((21, 21), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(white)
    if n > 1 and stats[1:, cv2.CC_STAT_AREA].max() > GLARE * WIDTH * HEIGHT:
        raise Unusable("glare")
    return card


def sharpness(img) -> float:
    import cv2
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    s = 734 / min(grey.shape[:2])
    if s < 1:
        grey = cv2.resize(grey, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(cv2.GaussianBlur(grey, (3, 3), 0), cv2.CV_64F).var())
