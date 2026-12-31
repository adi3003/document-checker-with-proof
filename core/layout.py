"""From loose pieces of text to straight lines of words. Every word knows its place on the page."""
import math
import re
import statistics

from PIL import Image


def tilt(pieces: list[dict]) -> float:
    """How many degrees the page is turned. Short pieces do not count, their angle is too unsure."""
    angles = []
    for piece in pieces:
        (x1, y1), (x2, y2) = piece["corners"][:2]
        if len(piece["text"]) >= 6 and x2 > x1:
            angles.append(math.degrees(math.atan2(y2 - y1, x2 - x1)))
    return statistics.median(angles) if angles else 0.0


def straighten(image: Image.Image, pieces: list[dict]) -> tuple[Image.Image, list[dict]]:
    """Turn the picture and all corners by the same angle. After that a line of text is really horizontal,
    so columns can be compared by their x position and a proof is a simple upright box."""
    angle = tilt(pieces)
    if not 0.2 < abs(angle) < 20:
        return image, pieces
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    middle_x, middle_y = image.width / 2, image.height / 2

    def turned(point: list[float]) -> list[float]:
        x, y = point[0] - middle_x, point[1] - middle_y
        return [middle_x + x * cos + y * sin, middle_y - x * sin + y * cos]

    straight = [{**piece, "corners": [turned(point) for point in piece["corners"]]} for piece in pieces]
    return image.rotate(angle, Image.Resampling.BICUBIC, fillcolor="white"), straight


def words_of(piece: dict) -> list[dict]:
    """The reader gives one box for a whole piece of text. Its letters share the width evenly.
    That is not exact to the pixel, but good enough to mark a word."""
    text, (top_left, top_right, low_right, low_left) = piece["text"], piece["corners"]

    def between(a: list[float], b: list[float], part: float) -> tuple[float, float]:
        return a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part

    words = []
    for found in re.finditer(r"\S+", text):
        points = [between(a, b, place / len(text)) for a, b in ((top_left, top_right), (low_left, low_right)) for place in found.span()]
        xs, ys = [x for x, _ in points], [y for _, y in points]
        words.append({"text": found[0], "box": [round(min(xs), 1), round(min(ys), 1), round(max(xs), 1), round(max(ys), 1)],
                      "sure": round(piece["score"], 3)})
    return words


def line_text(words: list[dict]) -> str:
    """The words of a line. A wide gap becomes " | ", so that the columns of a table can still be seen."""
    text = words[0]["text"] if words else ""
    for before, word in zip(words, words[1:]):
        wide = word["box"][0] - before["box"][2] > 1.5 * (word["box"][3] - word["box"][1])
        text += (" | " if wide else " ") + word["text"]
    return text


def make_lines(pieces: list[dict]) -> list[dict]:
    """Words whose middle is at the same height belong to one line, also if they stand in different columns."""
    rows = []
    for word in sorted((word for piece in pieces for word in words_of(piece)), key=lambda word: word["box"][1] + word["box"][3]):
        middle, height = (word["box"][1] + word["box"][3]) / 2, word["box"][3] - word["box"][1]
        if rows and abs(middle - rows[-1]["middle"]) < 0.5 * min(height, rows[-1]["height"]):
            row = rows[-1]
            row["words"].append(word)
            row["middle"] += (middle - row["middle"]) / len(row["words"])   # the average of all words so far
        else:
            rows.append({"words": [word], "middle": middle, "height": height})
    lines = [sorted(row["words"], key=lambda word: word["box"][0]) for row in rows]
    return [{"text": line_text(words), "words": words} for words in lines]
