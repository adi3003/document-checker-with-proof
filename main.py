"""Document checker with proof: reads scans and PDFs, checks rules between them, answers questions and shows the place on the page."""
import argparse
import json
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from core.ask import ask_case
from core.errors import Problem
from core.fields import make_field
from core.invented import make_files, sample_facts
from core.llm import llm_ready
from core.reader import finish, read_values, start, wake
from core.report import make_report
from core.rules import KINDS, RULES, check_case
from core.settings import HERE, LLM_MODEL, MAX_BYTES, MAX_FILES, MAX_QUESTION
from core.store import (add_case, add_document, delete_case, delete_document, documents_of, find_case, find_document, find_page, lines_of, pages_of,
                        run_sql, save_values)
from core.values import read_value


@asynccontextmanager
async def lifespan(_: FastAPI):
    worker = start()
    yield
    finish(worker)


app = FastAPI(title="Document Checker with Proof", lifespan=lifespan)


@app.exception_handler(Problem)
async def explain(_: Request, problem: Problem):
    return JSONResponse({"detail": str(problem)}, problem.status)


class NewCase(BaseModel):
    name: str = "New case"


class Question(BaseModel):
    question: str


class Kind(BaseModel):
    kind: str


class Correction(BaseModel):
    value: str
    page: int | None = None          # the place that the person clicked
    box: list[float] | None = None


# ---------- Cases and files ----------

def show_case(case_id: int) -> dict:
    documents = documents_of(case_id)
    done = [document for document in documents if document["status"] == "done"]
    busy = any(document["status"] in ("waiting", "reading") for document in documents)
    return {**find_case(case_id), "busy": busy, "documents": [{**document, "pages": pages_of(document["id"])} for document in documents],
            "checks": check_case(done) if done and not busy else []}


@app.get("/api/cases")
def list_cases():
    return run_sql("SELECT cases.id, cases.name, created, COUNT(documents.id) AS documents FROM cases LEFT JOIN documents ON case_id = cases.id GROUP BY cases.id ORDER BY cases.id DESC")


@app.post("/api/cases")
def new_case(body: NewCase):
    return show_case(add_case(" ".join(body.name.split())[:80] or "New case"))


@app.post("/api/sample")
def new_sample():
    """Four invented scans. One price is wrong on purpose."""
    case_id = add_case("Sample: one purchase")
    for name, data in make_files(sample_facts()):
        add_document(case_id, name, data)
    wake.set()
    return show_case(case_id)


@app.get("/api/cases/{case_id}")
def one_case(case_id: int):
    return show_case(case_id)


@app.delete("/api/cases/{case_id}")
def remove_case(case_id: int):
    delete_case(case_id)
    return {"deleted": case_id}


@app.post("/api/cases/{case_id}/files")
def add_files(case_id: int, files: list[UploadFile] = File(...)):
    if len(documents_of(case_id)) + len(files) > MAX_FILES:
        raise Problem(f"A case can hold {MAX_FILES} files.")
    ready = []
    for file in files:   # look at all of them first, so that an upload is taken as a whole or not at all
        name, data = Path(file.filename or "file").name[:120], file.file.read(MAX_BYTES + 1)
        if not data:
            raise Problem(f"{name} is empty.")
        if len(data) > MAX_BYTES:
            raise Problem(f"{name} is larger than 15 MB.", 413)
        if not name.lower().endswith((".pdf", ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")):
            raise Problem(f"{name} is not a PDF or a picture.")
        ready.append((name, data))
    for name, data in ready:
        add_document(case_id, name, data)
    wake.set()
    return show_case(case_id)


@app.delete("/api/documents/{document_id}")
def remove_document(document_id: int):
    document = find_document(document_id)
    delete_document(document_id)
    return show_case(document["case_id"])


# ---------- Pages ----------

@app.get("/api/pages/{page_id}/image")
def page_picture(page_id: int):
    return Response(find_page(page_id, "image")["image"], media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@app.get("/api/pages/{page_id}/lines")
def page_lines(page_id: int):
    page = find_page(page_id, "lines")
    return {"width": page["width"], "height": page["height"], "lines": json.loads(page["lines"])}


# ---------- Corrections. What a person says always wins, and it needs a place on the page too. ----------

@app.put("/api/documents/{document_id}/kind")
def change_kind(document_id: int, body: Kind):
    document = find_document(document_id)
    if body.kind not in KINDS or document["status"] != "done":
        raise Problem("This kind does not exist, or the document is not read yet.")
    read_values(document_id, body.kind)
    return show_case(document["case_id"])


@app.put("/api/documents/{document_id}/fields/{name}")
def change_field(document_id: int, name: str, body: Correction):
    document = find_document(document_id)
    about = KINDS.get(document["kind"], {"fields": {}})["fields"].get(name)
    if not about:
        raise Problem("This document has no such value.", 404)
    written = " ".join(body.value.split())[:200]
    value = read_value(about["kind"], written)
    if value is None:
        raise Problem(f"\"{written}\" is not a value of the kind {about['kind']}.")
    lines = lines_of(document)
    if body.box and len(body.box) == 4 and body.page in [page["id"] for page in pages_of(document_id)]:
        field = {"value": value, "by": "person", "page": body.page, "text": written, "sure": 1.0, "box": body.box}
    else:
        found = next((field for line in lines if (field := make_field(about["kind"], line, written, "person"))), None)
        if not found:
            raise Problem("This value was not found on any page. Click the words on the page, so that the value has a proof.")
        field = {**found, "sure": 1.0}
    save_values(document_id, document["kind"], {**document["fields"], name: field}, document["items"])
    return show_case(document["case_id"])


# ---------- Questions and report ----------

@app.post("/api/cases/{case_id}/ask")
def ask(case_id: int, body: Question):
    question = " ".join(body.question.split())
    if not question or len(question) > MAX_QUESTION:
        raise Problem(f"Please ask a question with at most {MAX_QUESTION} letters.")
    done = [document for document in documents_of(case_id) if document["status"] == "done"]
    return {"question": question, **ask_case(question, [line for document in done for line in lines_of(document)])}


@app.get("/api/cases/{case_id}/report", response_class=HTMLResponse)
def report(case_id: int, save: bool = False):
    shown = show_case(case_id)
    if shown["busy"] or not shown["checks"]:
        raise Problem("The documents are not read yet.")
    headers = {"Content-Disposition": f"attachment; filename=case-{case_id}.html"} if save else {}
    return HTMLResponse(make_report(find_case(case_id), shown["documents"], shown["checks"]), headers=headers)


@app.get("/api/health")
def health():
    return {"status": "ok", "mode": "llm" if llm_ready() else "demo", "model": LLM_MODEL if llm_ready() else "", "rules": RULES["name"],
            "kinds": {name: {"title": kind["title"], "fields": {field: about["about"] for field, about in kind["fields"].items()}} for name, kind in KINDS.items()}}


@app.get("/")
def home():
    return FileResponse(HERE / "static" / "index.html")


app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=9301)
    parser.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 only inside a container")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    if not args.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    print(f"Open {url}  (press Ctrl+C to stop)")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
