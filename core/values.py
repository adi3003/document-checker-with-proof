"""Make written values comparable: 1,250.00 and 1250, 3 March 2026 and 03/03/2026, Oak & Pine Ltd. and OAK AND PINE LIMITED."""
import re
from datetime import date
from difflib import SequenceMatcher

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATE = re.compile(rf"\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{4}}|\d{{1,2}}(?:st|nd|rd|th)?\.?\s*{MONTH},?\s*\d{{4}}|{MONTH}\s*\d{{1,2}},?\s*\d{{4}}", re.I)
AMOUNT = re.compile(r"\d[\d.,]*\d|\d")
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9/._-]*\d[A-Za-z0-9/._-]*|\d")   # letters and at least one digit
COMPANY = re.compile(r"\b(ltd|limited|llc|inc|gmbh|co|company|corp|plc)\b", re.I)
LOOKS_ALIKE = str.maketrans("oilsbz", "011582")      # what a text reader mixes up most often


def plain(text: str) -> str:
    """Only small letters and digits. The space between two words is the thing that is most often lost in a scan."""
    return "".join(letter.lower()[0] for letter in text if letter.isalnum())


def fold(text: str) -> str:
    """O and 0 become the same, also l and 1, S and 5, B and 8, Z and 2."""
    return text.translate(LOOKS_ALIKE)


def to_amount(text: str) -> float | None:
    """The last sign before one or two digits at the end is the decimal sign, all others only group the thousands."""
    found = AMOUNT.search(text)
    if not found:
        return None
    number = found[0]
    parts = re.fullmatch(r"(.*)[.,](\d{1,2})", number)
    whole, cents = (parts[1], parts[2]) if parts else (number, "0")
    return round(float(re.sub(r"\D", "", whole) + "." + cents), 2)


def to_date(text: str) -> str | None:
    """Returns 2026-03-05. In 05/03/2026 the day comes first, unless that is impossible."""
    found = DATE.search(text)
    if not found:
        return None
    numbers = [int(number) for number in re.findall(r"\d+", found[0])]
    word = re.search(r"[a-z]{3}", re.sub(r"(?<=\d)(st|nd|rd|th)", " ", found[0].lower()))
    if word:
        day, month, year = numbers[0], MONTHS.index(word[0]) + 1, numbers[1]
    elif len(str(numbers[0])) == 4:
        year, month, day = numbers
    else:
        day, month, year = numbers
        if month > 12:
            day, month = month, day
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def read_value(kind: str, text: str):
    """One written value in the form in which values of this kind are compared and saved."""
    text = text.strip(" |:#")
    if kind == "amount":
        return to_amount(text)
    if kind == "date":
        return to_date(text)
    if kind == "count":
        amount = to_amount(text)
        return int(amount) if amount is not None and amount == int(amount) else None
    if kind == "code":
        found = CODE.search(text)
        return found[0].strip("./-").upper() if found else None
    return text or None


def name_letters(text: str) -> str:
    return plain(COMPANY.sub(" ", text.replace("&", " and ")))


def alike(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def same(kind: str, a, b, tolerance: float = 0) -> bool:
    """Do two values mean the same?"""
    if kind in ("amount", "count"):
        return abs(a - b) <= tolerance + 0.001
    if kind == "code":
        return fold(plain(a)) == fold(plain(b))
    if kind == "text":
        a, b = name_letters(a), name_letters(b)
        return a == b or (min(len(a), len(b)) >= 6 and alike(a, b) >= 0.88)   # one wrong letter in a longer name is a reading mistake
    return a == b


def show(kind: str, value) -> str:
    return f"{value:,.2f}" if kind == "amount" else str(value)
