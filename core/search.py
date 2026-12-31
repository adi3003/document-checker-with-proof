"""Find the lines that belong to a question, also when the scan has reading mistakes.

Every word is cut into parts of three letters: "invoice" -> ^in inv nvo voi oic ice ce$. A scan that says "lnvoice" still
shares most of the parts. The parts are weighted with BM25: a part that is in few lines says more than one that is everywhere."""
import math
import re
from collections import Counter

STOP_WORDS = set("""a an and any are as at be been by can could did do does for from had has have how i if in into is it its me my no not of on
or our please should so tell than that the their them then there these they this to was we were what when where which who whom whose why will
with would you your much many""".split())


def question_words(text: str) -> list[str]:
    words = re.findall(r"\w+", text.lower())
    return [word for word in words if word not in STOP_WORDS] or words


def parts(word: str) -> list[str]:
    whole = f"^{word}$"
    return [whole[place:place + 3] for place in range(len(whole) - 2)]


def line_parts(text: str) -> list[str]:
    return [part for word in re.findall(r"\w+", text.lower()) for part in parts(word)]


class LineSearch:
    def __init__(self, texts: list[str]):
        self.lines = [Counter(line_parts(text)) for text in texts]
        self.lengths = [max(sum(line.values()), 1) for line in self.lines]
        self.average = sum(self.lengths) / max(len(self.lengths), 1)
        self.seen_in = Counter(part for line in self.lines for part in line)

    def scores(self, question: str) -> list[float]:
        """The BM25 score of every line."""
        wanted = {part for word in question_words(question) for part in parts(word)}
        weight = {part: math.log(1 + (len(self.lines) - self.seen_in[part] + 0.5) / (self.seen_in[part] + 0.5)) for part in wanted}
        return [sum(weight[part] * line[part] * 2.2 / (line[part] + 1.2 * (0.25 + 0.75 * length / self.average)) for part in wanted & line.keys())
                for line, length in zip(self.lines, self.lengths)]

    def best(self, question: str, count: int) -> list[int]:
        """The numbers of the best lines, each with the line before and after it, in the order of the pages."""
        scores = self.scores(question)
        chosen = set()
        for place in sorted(range(len(scores)), key=lambda place: -scores[place]):
            if len(chosen) >= count or scores[place] <= 0:
                break
            chosen |= {near for near in (place - 1, place, place + 1) if 0 <= near < len(scores)}
        return sorted(chosen)


def covered(question: str, line: str) -> float:
    """Which part of the important words of a question is in the line? A word counts if most of its parts are there."""
    there, words = set(line_parts(line)), question_words(question)
    return sum(len(there & set(parts(word))) >= 0.6 * len(parts(word)) for word in words) / max(len(words), 1)
