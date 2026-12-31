"""One HTML file with all results and a cut-out of the page for each proof. It can be sent or printed without the app."""
import base64
import io
from datetime import datetime
from html import escape

from core.rules import RULES
from core.store import page_image

WORDS = {"ok": "OK", "broken": "Broken", "unclear": "Please check"}
STYLE = """body{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:40px auto;padding:0 20px;color:#1c2420}h1{margin-bottom:4px}
section{border-top:1px solid #dce1dc;padding:16px 0}h2{font-size:1.05rem;margin:0 0 4px}.soft{color:#5c6962}
b.ok{color:#0f6b4f}b.broken{color:#a5301f}b.unclear{color:#8a5a00}img{display:block;max-width:100%;border:1px solid #dce1dc;margin:4px 0 10px}
@media print{section{break-inside:avoid}}"""


def cut_out(image, box: list[float]) -> str:
    """The marked place with a little of what is around it, as a picture inside the HTML file."""
    x1, y1, x2, y2 = box
    part = image.crop((max(int(x1) - 260, 0), max(int(y1) - 24, 0), min(int(x2) + 160, image.width), min(int(y2) + 24, image.height)))
    out = io.BytesIO()
    part.save(out, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def make_report(case: dict, documents: list[dict], results: list[dict]) -> str:
    """Everything that comes from a document goes through `escape`, so a file cannot put its own code into the report."""
    images, parts = {}, []
    for result in results:
        proof = ""
        for item in result["proof"][:8]:
            if item["page"] not in images:
                images[item["page"]] = page_image(item["page"])
            picture = cut_out(images[item["page"]], item["box"])
            proof += f'<div class="soft">{escape(item["label"])}: {escape(item["text"])}</div><img alt="" src="{picture}">'
        parts.append(f'<section><h2><b class="{result["status"]}">{WORDS[result["status"]]}</b> &nbsp;{escape(result["text"])}</h2><p>{escape(result["why"])}</p>{proof}</section>')
    files = "".join(f"<li>{escape(document['title'])}: {escape(document['name'])}</li>" for document in documents)
    broken = sum(result["status"] == "broken" for result in results)
    unclear = sum(result["status"] == "unclear" for result in results)
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{escape(case["name"])}</title><style>{STYLE}</style>'
            f'<h1>{escape(case["name"])}</h1><p class="soft">{escape(RULES["name"])}, made on {datetime.now():%d %B %Y, %H:%M}</p><ul>{files}</ul>'
            f'<p><strong>{broken} broken, {unclear} to check by a person, {len(results) - broken - unclear} fine.</strong></p>{"".join(parts)}</html>')
