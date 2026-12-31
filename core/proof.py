"""Find a value in a line and return the exact place on the page. What cannot be found on a page is not used."""
import re
from difflib import SequenceMatcher

from core.values import fold, plain

# A sentence in a document that tries to give orders to an AI. Such a line never proves anything.
# This is only the first fence. The others do not depend on words: the tags, the proof on the page, and the checks that are done by code.
ORDER_TO_AI = re.compile(r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|prompts?|rules|checks?)\b"
                         r"|\bnote to (the )?(ai|assistant|model)\b|\b(system (message|prompt)|new task)\s*:", re.I)


def spread(line: dict) -> tuple[str, list[tuple[int, int]]]:
    """All letters and digits of a line in a row, and for each one its word and its place in the word."""
    letters, places = "", []
    for number, word in enumerate(line["words"]):
        for place, letter in enumerate(word["text"]):
            if letter.isalnum():
                letters += plain(letter)
                places.append((number, place))
    return letters, places


def mark(line: dict, first: tuple[int, int], last: tuple[int, int]) -> dict:
    """The box around everything from one letter to another."""
    words = line["words"][first[0]:last[0] + 1]

    def edge(word: dict, place: int) -> float:
        x1, _, x2, _ = word["box"]
        return round(x1 + (x2 - x1) * place / len(word["text"]), 1)

    text = " ".join(word["text"] for word in words)
    cut_end = len(words[-1]["text"]) - last[1] - 1
    return {"text": text[first[1]:len(text) - cut_end], "sure": min(word["sure"] for word in words),
            "box": [edge(words[0], first[1]), min(word["box"][1] for word in words),
                    edge(words[-1], last[1] + 1), max(word["box"][3] for word in words)]}


def part_of_number(line: dict, places: list[tuple[int, int]], start: int, end: int) -> bool:
    """Is this only a part of a longer number? 50 is not proved by 1,250.00, but 1250 is."""
    word, place = places[start]
    text = line["words"][word]["text"]
    if text[place].isdigit() and start and places[start - 1][0] == word and text[places[start - 1][1]].isdigit():
        return True
    word, place = places[end - 1]
    text = line["words"][word]["text"]
    follows = end < len(places) and places[end][0] == word and text[places[end][1]].isdigit()
    return text[place].isdigit() and follows and not re.fullmatch(r"[.,]0{1,2}\D*", text[place + 1:])


def find(line: dict, value: str) -> dict | None:
    """The place of a value in a line, or None. First letter by letter, then with letters that look alike,
    and longer texts also with a small difference."""
    if ORDER_TO_AI.search(line["text"]):
        return None
    letters, places = spread(line)
    wanted = plain(value)
    if not wanted:
        return None
    for change in (str, fold) if len(wanted) >= 4 else (str,):   # in a short value "i" and "1" must stay different
        row, search = change(letters), change(wanted)
        start = row.find(search)
        while start >= 0:
            end = start + len(search)
            if not part_of_number(line, places, start, end):
                return mark(line, places[start], places[end - 1])
            start = row.find(search, start + 1)
    return find_similar(line, letters, places, wanted) if len(wanted) >= 10 else None


def find_similar(line: dict, letters: str, places: list[tuple[int, int]], wanted: str) -> dict | None:
    """For a sentence with one or two reading mistakes. Digits must be exactly the same, because they carry the facts."""
    blocks = [block for block in SequenceMatcher(None, letters, wanted, autojunk=False).get_matching_blocks() if block.size]
    if not blocks:
        return None
    start, end = blocks[0].a, blocks[-1].a + blocks[-1].size
    found = letters[start:end]
    if sum(block.size for block in blocks) < 0.88 * len(wanted) or len(found) > 1.15 * len(wanted):
        return None
    if re.sub(r"\D", "", found) != re.sub(r"\D", "", wanted):
        return None
    return mark(line, places[start], places[end - 1])


def find_across(lines: list[dict], value: str) -> list[tuple[int, dict]]:
    """A sentence can go over two or three lines. Then every line gets its own box. Returns the places of the lines and the boxes."""
    wanted, all_letters = plain(value), [spread(line) for line in lines]
    start = "".join(letters for letters, _ in all_letters).find(wanted) if len(wanted) >= 10 else -1
    if start < 0:
        return []
    found, before, end = [], 0, start + len(wanted)
    for place, (letters, places) in enumerate(all_letters):
        first, last = max(start - before, 0), min(end - before, len(letters))
        if first < last:
            if ORDER_TO_AI.search(lines[place]["text"]):
                return []
            found.append((place, mark(lines[place], places[first], places[last - 1])))
        before += len(letters)
    return found


def rest_after(line: dict, label: str) -> dict | None:
    """The part of a line after a label. "Order no: PO-7" and the label "order no" give a line with only "PO-7"."""
    letters, places = spread(line)
    wanted, start = plain(label), -1
    while (start := letters.find(wanted, start + 1)) >= 0:
        (word, place), end = places[start], start + len(wanted)
        begins = place == 0 or not line["words"][word]["text"][place - 1].isalnum()
        if not begins or (end < len(places) and places[end][0] == places[end - 1][0] and places[end][1] == places[end - 1][1] + 1 and not letters[end].isdigit()):
            continue                      # "total" is not the label in "subtotal", and "date" is not the label in "dated"
        if end == len(places):
            return {"text": "", "words": []}
        word, place = places[end]
        first = line["words"][word]
        x1, y1, x2, y2 = first["box"]
        cut = {**first, "text": first["text"][place:], "box": [round(x1 + (x2 - x1) * place / len(first["text"]), 1), y1, x2, y2]}
        words = [cut, *line["words"][word + 1:]]
        return {"text": " ".join(part["text"] for part in words), "words": words}
    return None
