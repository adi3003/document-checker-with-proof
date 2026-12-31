"""Check the rules between the documents of a case. The rules stand in a JSON file, this file knows how each kind of check works.

There are three results. "ok" and "broken" are only given when all values were found and read well.
Everything else is "unclear": a person has to look, because a guess would be worse than no answer."""
import json
from datetime import date

from core.settings import RULES_FILE, SURE
from core.values import alike, name_letters, same, show

RULES = json.loads(RULES_FILE.read_text(encoding="utf-8"))
KINDS = RULES["kinds"]


class Unclear(Exception):
    """The check cannot be done. The text says why."""


def only(papers: list[dict], kind: str) -> dict:
    """The one document of a kind. With two invoices nobody knows which one is meant."""
    found = [paper for paper in papers if paper["kind"] == kind]
    title = KINDS[kind]["title"].lower()
    if len(found) != 1:
        raise Unclear(f"There is no {title} in this case." if not found else f"There are {len(found)} documents of the kind {title}. Put each one into its own case.")
    return found[0]


def get(papers: list[dict], address: str) -> dict:
    """The value for an address like invoice.total, together with its proof."""
    kind, _, name = address.partition(".")
    paper = only(papers, kind)
    field = paper["fields"].get(name)
    if not field:
        raise Unclear(f"{KINDS[kind]['fields'][name]['about'].capitalize()} was not found in {paper['name']}.")
    return {**field, "kind": KINDS[kind]["fields"][name]["kind"], "label": f"{KINDS[kind]['title']}, {name.replace('_', ' ')}"}


def rows(papers: list[dict], kind: str, *columns: str) -> list[dict]:
    paper = only(papers, kind)
    complete = [row for row in paper["items"] if all(column in row for column in columns)]
    if not complete or len(complete) < len(paper["items"]):
        raise Unclear(f"The table of goods in {paper['name']} could not be read completely.")
    return complete


def pair_up(papers: list[dict], check: dict) -> list[tuple[dict, dict | None]]:
    """For each row of the left document the row with the most similar name in the right document."""
    left, right = rows(papers, check["left"], check["column"]), rows(papers, check["right"], check["column"])
    pairs = []
    for row in left:
        wanted = name_letters(row["item"]["value"])
        best = max(right, key=lambda other: alike(wanted, name_letters(other["item"]["value"])))
        pairs.append((row, best if alike(wanted, name_letters(best["item"]["value"])) >= 0.8 else None))
    return pairs


def cell(row: dict, column: str, kind: str) -> dict:
    """A cell of a table as a value with a proof, like the ones that `get` returns."""
    return {**row[column], "kind": "amount" if column in ("price", "amount") else "count", "label": f"{KINDS[kind]['title']}, {column} of {row['item']['value']}"}


def number(value: float) -> str:
    return f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"


# ---------- One function for each kind of check. It returns: is it fine, a sentence, and the values that prove it. ----------

def check_same(papers, check):
    values = [get(papers, address) for address in check["values"]]
    first = values[0]
    other = [value for value in values[1:] if not same(first["kind"], first["value"], value["value"])]
    if not other:
        return True, f"All say {show(first['kind'], first['value'])}.", values
    return False, f"{first['label']}: {show(first['kind'], first['value'])}. " + " ".join(f"{v['label']}: {show(v['kind'], v['value'])}." for v in other), [first, *other]


def check_sum(papers, check):
    parts, total = [get(papers, address) for address in check["parts"]], get(papers, check["total"])
    right = round(sum(part["value"] for part in parts), 2)
    good = abs(right - total["value"]) <= check.get("tolerance", 0.02)
    text = " + ".join(show("amount", part["value"]) for part in parts) + f" = {show('amount', right)}"
    return good, text + ("." if good else f", but the document says {show('amount', total['value'])}."), [*parts, total]


def check_items_sum(papers, check):
    items, total = rows(papers, check["document"], "amount"), get(papers, check["total"])
    right = round(sum(row["amount"]["value"] for row in items), 2)
    good = abs(right - total["value"]) <= check.get("tolerance", 0.02)
    text = f"The {len(items)} rows add up to {show('amount', right)}"
    return good, text + ("." if good else f", but the document says {show('amount', total['value'])}."), [*(cell(row, "amount", check["document"]) for row in items), total]


def check_rows_add_up(papers, check):
    items = rows(papers, check["document"], "count", "price", "amount")
    wrong = [row for row in items if abs(row["count"]["value"] * row["price"]["value"] - row["amount"]["value"]) > check.get("tolerance", 0.02)]
    if not wrong:
        return True, f"All {len(items)} rows are right.", [cell(row, "amount", check["document"]) for row in items]
    text = " ".join(f"{row['item']['value']}: {number(row['count']['value'])} x {show('amount', row['price']['value'])} is "
                    f"{show('amount', row['count']['value'] * row['price']['value'])}, not {show('amount', row['amount']['value'])}." for row in wrong)
    return False, text, [cell(row, column, check["document"]) for row in wrong for column in ("count", "price", "amount")]


def compare_items(papers, check, fits, wrong_text):
    """Shared by the next two checks: go through the pairs and collect what does not fit."""
    column, texts, proof = check["column"], [], []
    pairs = pair_up(papers, check)
    for row, other in pairs:
        if other is None:
            texts.append(f"{row['item']['value']} is not in the {KINDS[check['right']]['title'].lower()}.")
            proof.append({**row["item"], "kind": "text", "label": f"{KINDS[check['left']]['title']}, item"})
        elif not fits(row[column]["value"], other[column]["value"]):
            texts.append(wrong_text(row["item"]["value"], number(row[column]["value"]), number(other[column]["value"])))
            proof += [cell(row, column, check["left"]), cell(other, column, check["right"])]
    if texts:
        return False, " ".join(texts), proof
    return True, f"All {len(pairs)} rows fit.", [cell(row, column, check["left"]) for row, _ in pairs]


def check_items_same(papers, check):
    left, right = KINDS[check["left"]]["title"].lower(), KINDS[check["right"]]["title"].lower()
    return compare_items(papers, check, lambda a, b: abs(a - b) <= check.get("tolerance", 0.001),
                         lambda name, a, b: f"{name}: {a} in the {left}, {b} in the {right}.")


def check_items_at_most(papers, check):
    left, right = KINDS[check["left"]]["title"].lower(), KINDS[check["right"]]["title"].lower()
    return compare_items(papers, check, lambda a, b: a <= b, lambda name, a, b: f"{name}: {a} in the {left}, but only {b} in the {right}.")


def check_in_time(papers, check):
    dates = [get(papers, address) for address in check["dates"]]
    for early, late in zip(dates, dates[1:]):
        if early["value"] > late["value"]:
            return False, f"{late['label']} is {late['value']}, but {early['label'].lower()} is {early['value']}.", [early, late]
    return True, " then ".join(day["value"] for day in dates) + ".", dates


def check_days_between(papers, check):
    first, then, promised = (get(papers, check[key]) for key in ("first", "then", "at_least"))
    days = (date.fromisoformat(then["value"]) - date.fromisoformat(first["value"])).days
    return days >= promised["value"], f"There are {days} days between {first['value']} and {then['value']}, and {promised['value']} are promised.", [first, then, promised]


CHECKS = {"same": check_same, "sum": check_sum, "items_sum": check_items_sum, "rows_add_up": check_rows_add_up, "items_same": check_items_same,
          "items_at_most": check_items_at_most, "in_time": check_in_time, "days_between": check_days_between}


def check_case(papers: list[dict]) -> list[dict]:
    """Run all checks. `papers` are the finished documents with their fields and items."""
    results = []
    for check in RULES["checks"]:
        try:
            good, why, proof = CHECKS[check["check"]](papers, check)
            status = "ok" if good else "broken"
            badly_read = [value for value in proof if value["sure"] < SURE]
            if not good and badly_read:      # a reading mistake can break a rule, but it hardly ever makes two numbers equal by chance
                status, why = "unclear", f"{why} But \"{badly_read[0]['text']}\" was hard to read, so please look at it."
        except Unclear as problem:
            status, why, proof = "unclear", str(problem), []
        results.append({"id": check["id"], "text": check["text"], "status": status, "why": why,
                        "proof": [{key: value[key] for key in ("label", "text", "page", "box", "sure")} for value in proof]})
    return results
