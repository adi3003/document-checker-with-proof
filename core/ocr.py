"""Read the text of a scan."""
import threading

import numpy as np
from PIL import Image

from core.errors import Problem

loaded = {}
lock = threading.Lock()     # one page at a time, because the reader already uses all processor cores


def read_scan(image: Image.Image) -> list[dict]:
    """All pieces of text in a picture. A piece has its text, its four corners (from the top left, clockwise) and a score
    from 0 to 1 that says how sure the reader is."""
    with lock:
        if "engine" not in loaded:
            try:
                from rapidocr import RapidOCR

                loaded["engine"] = RapidOCR(params={"Global.log_level": "warning"})
            except Exception as error:
                print("OCR error:", repr(error))
                raise Problem("The text reader could not be loaded. The first use may need internet.", 503)
        found = loaded["engine"](np.ascontiguousarray(np.asarray(image)[..., ::-1]))   # it wants blue, green, red
    if found.txts is None:
        return []
    return [{"text": text, "corners": [[float(x), float(y)] for x, y in box], "score": float(score)}
            for text, box, score in zip(found.txts, found.boxes, found.scores) if text.strip()]
