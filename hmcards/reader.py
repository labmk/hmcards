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
_lock = threading.Lock()       # one reading at a time: a few hundred MB each
_engine = None


class Off(Exception):
    """The reader cannot run: its model files are missing or do not load."""


class Line:
    """One line of text: its words, and where its middle is, 0 to 1 from the card's top left."""
    __slots__ = ("text", "x", "y", "height")

    def __init__(self, text: str, x: float, y: float, height: float = 0.03):
        self.text, self.x, self.y, self.height = text, x, y, height


def _load():
    missing = [f for f in ("det.onnx", "rec.onnx", "cls.onnx") if not (MODELS / f).is_file()]
    if missing:
        raise Off(f"{', '.join(missing)} missing in {MODELS}")
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"      # onnxruntime reports to Microsoft unless told before its import
    from rapidocr import LangRec, RapidOCR
    return RapidOCR(params={
        "Det.model_path": str(MODELS / "det.onnx"), "Rec.model_path": str(MODELS / "rec.onnx"),
        "Cls.model_path": str(MODELS / "cls.onnx"), "Rec.lang_type": LangRec.CH, "Global.use_cls": False,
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
