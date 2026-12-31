"""Cases, documents, pages and values in SQLite. The original files are kept, so a document can be read again."""
import io
import json
import sqlite3

from PIL import Image

from core.errors import Problem
from core.rules import KINDS
from core.settings import DB_FILE

TABLES = [
    "CREATE TABLE IF NOT EXISTS cases(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)",
    "CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY AUTOINCREMENT, case_id INTEGER, name TEXT, kind TEXT DEFAULT '', "
    "status TEXT DEFAULT 'waiting', message TEXT DEFAULT '', hidden INTEGER DEFAULT 0, fields TEXT DEFAULT '{}', items TEXT DEFAULT '[]', data BLOB)",
    "CREATE TABLE IF NOT EXISTS pages(id INTEGER PRIMARY KEY AUTOINCREMENT, document_id INTEGER, number INTEGER, width INTEGER, height INTEGER, "
    "source TEXT, lines TEXT, image BLOB)",
    "CREATE INDEX IF NOT EXISTS pages_of_document ON pages(document_id)",
]


def run_sql(sql: str, *values) -> list[dict]:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_FILE, timeout=30)
    db.row_factory = sqlite3.Row
    try:
        with db:   # saves at the end, or undoes everything after an error
            for table in TABLES:
                db.execute(table)
            return [dict(row) for row in db.execute(sql, values)]
    finally:
        db.close()


def add_case(name: str) -> int:
    return run_sql("INSERT INTO cases(name) VALUES(?) RETURNING id", name)[0]["id"]


def find_case(case_id: int) -> dict:
    found = run_sql("SELECT * FROM cases WHERE id = ?", case_id)
    if not found:
        raise Problem("There is no case with this number.", 404)
    return found[0]


def add_document(case_id: int, name: str, data: bytes) -> int:
    return run_sql("INSERT INTO documents(case_id, name, data) VALUES(?, ?, ?) RETURNING id", case_id, name, data)[0]["id"]


def find_document(document_id: int) -> dict:
    found = run_sql("SELECT id, case_id, name, kind, status, message, hidden, fields, items FROM documents WHERE id = ?", document_id)
    if not found:
        raise Problem("There is no document with this number.", 404)
    return unpack(found[0])


def unpack(document: dict) -> dict:
    return {**document, "fields": json.loads(document["fields"]), "items": json.loads(document["items"]),
            "title": KINDS[document["kind"]]["title"] if document["kind"] in KINDS else "Other document"}


def documents_of(case_id: int) -> list[dict]:
    find_case(case_id)
    return [unpack(row) for row in run_sql(
        "SELECT id, case_id, name, kind, status, message, hidden, fields, items FROM documents WHERE case_id = ? ORDER BY id", case_id)]


def save_page(document_id: int, number: int, page: dict) -> int:
    out = io.BytesIO()
    page["image"].save(out, "JPEG", quality=85)
    return run_sql("INSERT INTO pages(document_id, number, width, height, source, lines, image) VALUES(?, ?, ?, ?, ?, ?, ?) RETURNING id",
                   document_id, number, *page["image"].size, page["source"], json.dumps(page["lines"], ensure_ascii=False), out.getvalue())[0]["id"]


def save_values(document_id: int, kind: str, fields: dict, items: list[dict]):
    run_sql("UPDATE documents SET kind = ?, fields = ?, items = ? WHERE id = ?", kind, json.dumps(fields, ensure_ascii=False),
            json.dumps(items, ensure_ascii=False), document_id)


def pages_of(document_id: int) -> list[dict]:
    return run_sql("SELECT id, number, width, height, source FROM pages WHERE document_id = ? ORDER BY number", document_id)


def find_page(page_id: int, column: str) -> dict:
    """One page with its image or its lines."""
    found = run_sql(f"SELECT id, document_id, width, height, {'image' if column == 'image' else 'lines'} FROM pages WHERE id = ?", page_id)
    if not found:
        raise Problem("There is no page with this number.", 404)
    return found[0]


def lines_of(document: dict) -> list[dict]:
    """All lines of a document. Every line knows its page, and a name that a person understands."""
    result = []
    for page in run_sql("SELECT id, number, lines FROM pages WHERE document_id = ? ORDER BY number", document["id"]):
        paper = f"{document['title']} ({document['name']}), page {page['number']}"
        result += [{**line, "page": page["id"], "paper": paper} for line in json.loads(page["lines"])]
    return result


def page_image(page_id: int) -> Image.Image:
    return Image.open(io.BytesIO(find_page(page_id, "image")["image"])).convert("RGB")


def delete_document(document_id: int):
    run_sql("DELETE FROM pages WHERE document_id = ?", document_id)
    run_sql("DELETE FROM documents WHERE id = ?", document_id)


def delete_case(case_id: int):
    for document in documents_of(case_id):
        delete_document(document["id"])
    run_sql("DELETE FROM cases WHERE id = ?", case_id)
