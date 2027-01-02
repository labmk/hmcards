"""The words on a card, read on this server: PP-OCRv5 through RapidOCR (Apache-2.0, onnxruntime). Nothing
is sent anywhere for it. One recogniser reads the Latin and the Japanese script. The three model files are in the
image, fetched at build by hash (Dockerfile), never at run time.

`rapidocr` is imported inside the loader, so the app and its tests run without it (`use`).
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

MODELS = Path(os.environ.get("HMCARDS_MODELS", "/app/models"))
THREADS = 2                    # onnxruntime counts the host's cores, not the container's share
FIND = 0.6                     # of a flat card's size: its smallest words are still found
_lock = threading.Lock()       # one reading at a time: a few hundred MB each
_engine = None


class Off(Exception):
    """The reader cannot run: its model files are missing or do not load."""


class Line:
    """One line of text: its words, and where its middle is, 0 to 1 from the card's top left. `text` is None while the
    line is found and not read; `box` is where it stands in the picture it was found in."""
    __slots__ = ("text", "x", "y", "height", "width", "box")

    def __init__(self, text: str | None, x: float, y: float, height: float = 0.03, width: float = 0.2, box=None):
        self.text, self.x, self.y, self.height, self.width, self.box = text, x, y, height, width, box


def _load():
    missing = [f for f in ("det.onnx", "rec.onnx", "cls.onnx") if not (MODELS / f).is_file()]
    if missing:
        raise Off(f"{', '.join(missing)} missing in {MODELS}")
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"      # onnxruntime reports to Microsoft unless told before its import
    from rapidocr import LangRec, RapidOCR
    return RapidOCR(params={
        "Det.model_path": str(MODELS / "det.onnx"), "Rec.model_path": str(MODELS / "rec.onnx"),
        "Cls.model_path": str(MODELS / "cls.onnx"), "Rec.lang_type": LangRec.CH,
        "Rec.rec_img_shape": [3, 48, 160],         # a line is padded to this at least: 320 makes a short word cost three
        "Global.use_cls": False,
        "Global.log_level": "warning",
        "EngineConfig.onnxruntime.intra_op_num_threads": THREADS, "EngineConfig.onnxruntime.inter_op_num_threads": 1})


def warm() -> None:
    """Load the models ahead of the first photo, which would wait a second for them."""
    global _engine
    with _lock:
        if _engine is None:
            _engine = _load()


def use(engine) -> None:
    """Tests only: `engine(img)` returns the lines."""
    global _engine
    _engine = engine


def find(img) -> list[Line]:
    """Where the lines of a flat, sharp picture stand, without reading them. Reading costs far more than finding, and
    grows with a line's length, so the caller says which it needs (`words`). Found at FIND of the size, read at full."""
    import cv2
    warm()
    if not hasattr(_engine, "text_det"):
        return _engine(img)
    with _lock:
        _engine.text_det.limit_type = "max"
        boxes = _engine.text_det(cv2.resize(img, None, fx=FIND, fy=FIND, interpolation=cv2.INTER_AREA)).boxes
    H, W = img.shape[:2]
    out = []
    for b in [] if boxes is None else boxes / FIND:
        (x, y), (x2, y2) = b.min(0), b.max(0)
        out.append(Line(None, float(x + x2) / 2 / W, float(y + y2) / 2 / H, float(y2 - y) / H, float(x2 - x) / W, b))
    return out


def words(img, found: list[Line]) -> None:
    """Reads these lines of `find`; what does not read gets an empty text."""
    found = [x for x in found if x.text is None]
    if not found:
        return
    from rapidocr.ch_ppocr_rec.typings import TextRecInput
    with _lock:
        r = _engine.text_rec(TextRecInput(img=_engine.crop_text_regions(img, [x.box for x in found])))
    for x, text, score in zip(found, r.txts or [""] * len(found), r.scores):
        x.text = text if score > 0.5 else ""


def lines(img, as_is: bool = False) -> list[Line]:
    """`as_is`: the picture is not enlarged first. RapidOCR brings the shorter side to 736 pixels, which a strip of one
    flat card does not need: reading it took 1.2 s enlarged and 0.6 s as it is, with the same words found."""
    warm()
    if not hasattr(_engine, "text_det"):
        return _engine(img)
    with _lock:
        _engine.text_det.limit_type = "max" if as_is else "min"
        r = _engine(img, use_cls=False)
    if r.boxes is None:
        return []
    H, W = img.shape[:2]
    return [Line(t, float(b[:, 0].mean()) / W, float(b[:, 1].mean()) / H, float(b[:, 1].max() - b[:, 1].min()) / H)
            for t, b, s in zip(r.txts, r.boxes, r.scores) if s > 0.5]
