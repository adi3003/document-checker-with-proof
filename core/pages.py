"""File to pages. A page is a picture and its lines of text."""
import io
from collections.abc import Iterator

import numpy as np
from PIL import Image, ImageOps

from core.errors import Problem
from core.layout import make_lines, straighten
from core.ocr import read_scan
from core.settings import MAX_PAGES, MAX_PIXELS, PAGE_SIDE


def read_file(name: str, data: bytes) -> Iterator[dict]:
    """Give the pages one after the other, because a long file takes a while."""
    if data[:1024].find(b"%PDF") >= 0:
        yield from read_pdf(name, data)
    else:
        yield read_picture(open_picture(name, data))


def open_picture(name: str, data: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP", "BMP", "TIFF"])
        if image.width * image.height > MAX_PIXELS:
            raise Problem(f"{name} is larger than 40 megapixels.", 413)
        image = ImageOps.exif_transpose(image).convert("RGB")   # phones save the rotation as a note, apply it
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise Problem(f"{name} is not a picture that can be read. Use PDF, JPG, PNG, WebP, BMP or TIFF.")
    image.thumbnail((PAGE_SIDE, PAGE_SIDE))
    return image


def read_picture(image: Image.Image) -> dict:
    image, pieces = straighten(image, read_scan(image))
    return {"image": image, "lines": make_lines(pieces), "source": "scan", "hidden": 0}


def read_pdf(name: str, data: bytes) -> Iterator[dict]:
    import pypdfium2

    try:
        pdf = pypdfium2.PdfDocument(data)
        count = len(pdf)
    except pypdfium2.PdfiumError:
        raise Problem(f"{name} is damaged or protected by a password.")
    try:
        if count > MAX_PAGES:
            raise Problem(f"{name} has {count} pages. The limit is {MAX_PAGES}.")
        for number in range(count):
            page = pdf[number]
            scale = PAGE_SIDE / max(page.get_size())
            image = page.render(scale=scale).to_pil().convert("RGB")
            pieces = text_layer(page, scale) if page.get_rotation() == 0 else []
            shown = visible_only(image, pieces)
            if sum(len(piece["text"]) for piece in shown) >= 20:
                yield {"image": image, "lines": make_lines(shown), "source": "text", "hidden": len(pieces) - len(shown)}
            else:   # a scan inside a PDF has no text, or only a page number
                yield {**read_picture(image), "hidden": len(pieces) - len(shown)}
    finally:
        pdf.close()


def text_layer(page, scale: float) -> list[dict]:
    """The words that are stored in a PDF, with their place in the picture. This text has no reading mistakes."""
    import pypdfium2.raw as raw

    text_page = page.get_textpage()
    left, _, _, top = page.get_cropbox()
    pieces, word, box = [], "", None

    def finish():
        nonlocal word, box
        if word:
            x1, y1, x2, y2 = (box[0] - left) * scale, (top - box[3]) * scale, (box[2] - left) * scale, (top - box[1]) * scale
            pieces.append({"text": word, "corners": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]], "score": 1.0})
        word, box = "", None

    for number in range(text_page.count_chars()):
        letter = chr(raw.FPDFText_GetUnicode(text_page.raw, number))
        if letter.isspace() or not letter.isprintable():
            finish()
            continue
        x1, y1, x2, y2 = text_page.get_charbox(number, loose=True)   # a PDF counts from the bottom, so y2 is the upper side
        if box and (x1 - box[2] > 0.4 * (y2 - y1) or x1 < box[0] or abs(y1 - box[1]) > 0.5 * (y2 - y1)):
            finish()                                  # a jump: the next cell of a table or a new line
        word += letter
        box = [x1, y1, x2, y2] if box is None else [min(box[0], x1), min(box[1], y1), max(box[2], x2), max(box[3], y2)]
    finish()
    return pieces


def visible_only(image: Image.Image, pieces: list[dict]) -> list[dict]:
    """A PDF can hold text that nobody sees, for example white letters with an order to an AI.
    Only what a person can see on the page may count, so a word on an even area is left out."""
    grey, shown = np.asarray(image.convert("L")), []
    for piece in pieces:
        (x1, y1), _, (x2, y2), _ = piece["corners"]
        area = grey[max(int(y1), 0):int(y2) + 1, max(int(x1), 0):int(x2) + 1]
        if y2 - y1 >= 5 and area.size and int(area.max()) - int(area.min()) >= 40:
            shown.append(piece)
    return shown
