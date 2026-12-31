"""Read the table of goods. The column titles show where a column is, so no model is needed."""
import re

from core.proof import ORDER_TO_AI, mark
from core.values import plain, to_amount

END = re.compile(r"\W*(sub ?total|net ?total|net ?amount|net\b|total|sum\b|tax\b|vat\b|signature|received ?by|please ?pay)", re.I)


def find_columns(line: dict, titles: dict[str, list[str]]) -> dict[str, tuple[float, float]]:
    """The columns of a title line: name -> left and right edge. Two titles at least, otherwise it is a normal line."""
    cells, columns = [], {}
    for word in line["words"]:            # "Unit price" is one title, so words without a wide gap belong together
        height = word["box"][3] - word["box"][1]
        if cells and word["box"][0] - cells[-1]["right"] < height:
            cells[-1]["text"] += word["text"]
            cells[-1]["right"] = word["box"][2]
        else:
            cells.append({"text": word["text"], "left": word["box"][0], "right": word["box"][2]})
    for number, cell in enumerate(cells):
        known = [name for name, wanted in titles.items() if name not in columns and plain(cell["text"]) in map(plain, wanted)]
        if known:
            columns[known[0]] = (cell["left"], cell["right"])
        elif "item" in columns:           # a column that is not needed must still keep its numbers away from the others
            columns[f"other {number}"] = (cell["left"], cell["right"])
    return columns if "item" in columns and any(name in columns for name in titles if name != "item") else {}


def read_row(line: dict, columns: dict[str, tuple[float, float]]) -> dict | None:
    """Every number goes to the column whose title is nearest. The words before the first number are the name."""
    numbers_start = min(left for name, (left, _) in columns.items() if name != "item")
    row, name_words = {}, []
    for place, word in enumerate(line["words"]):
        x1, _, x2, _ = word["box"]
        if to_amount(word["text"]) is None or (x1 + x2) / 2 < numbers_start - 0.5 * (x2 - x1) - 20:
            if not row:
                name_words.append(place)
            continue
        near = min((name for name in columns if name != "item"),
                   key=lambda name: min(abs(x1 - columns[name][0]), abs(x2 - columns[name][1]), abs((x1 + x2 - sum(columns[name])) / 2)))
        if near not in row:
            row[near] = {"value": to_amount(word["text"]), "page": line["page"], **mark(line, (place, 0), (place, len(word["text"]) - 1))}
    if not name_words or not row:
        return None
    last = name_words[-1]
    name = mark(line, (name_words[0], 0), (last, len(line["words"][last]["text"]) - 1))
    cells = {column: value for column, value in row.items() if not column.startswith("other")}
    return {"item": {"value": name["text"], "page": line["page"], **name}, **cells}


def read_items(titles: dict[str, list[str]], lines: list[dict]) -> list[dict]:
    """All rows between the title line and the sums. Every cell keeps its place on the page."""
    columns, items = {}, []
    for line in lines:
        found = find_columns(line, titles)
        if found:
            columns = found
        elif columns and END.match(line["text"]):
            columns = {}
        elif columns and not ORDER_TO_AI.search(line["text"]):
            row = read_row(line, columns)
            if row:
                items.append(row)
    return items
