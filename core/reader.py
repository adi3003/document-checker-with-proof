"""Read new documents in the background, one after the other. An upload answers at once, and the page shows how far the reader is."""
import threading

from core.errors import Problem
from core.fields import guess_kind, read_fields
from core.items import read_items
from core.pages import read_file
from core.rules import KINDS
from core.store import find_document, lines_of, run_sql, save_page, save_values

wake, stop = threading.Event(), threading.Event()


def next_document() -> int | None:
    """The oldest document that waits. Finding and marking it is one command, so it is never read twice."""
    found = run_sql("UPDATE documents SET status = 'reading' WHERE id = (SELECT id FROM documents WHERE status = 'waiting' ORDER BY id LIMIT 1) RETURNING id")
    return found[0]["id"] if found else None


def read_document(document_id: int):
    """File -> pages with lines -> kind -> values. The result, good or bad, is saved at the document."""
    try:
        run_sql("DELETE FROM pages WHERE document_id = ?", document_id)
        found = run_sql("SELECT name, data FROM documents WHERE id = ?", document_id)
        hidden = 0
        for number, page in enumerate(read_file(found[0]["name"], found[0]["data"]), 1):
            save_page(document_id, number, page)
            hidden += page["hidden"]
            run_sql("UPDATE documents SET message = ?, hidden = ? WHERE id = ?", f"{number} pages read", hidden, document_id)
        read_values(document_id)
        run_sql("UPDATE documents SET status = 'done', message = '' WHERE id = ?", document_id)
    except Problem as problem:
        run_sql("UPDATE documents SET status = 'failed', message = ? WHERE id = ?", str(problem), document_id)
    except Exception as error:   # one strange file must not stop the reader
        print("Reader error:", repr(error))
        run_sql("UPDATE documents SET status = 'failed', message = 'This file could not be read.' WHERE id = ?", document_id)


def read_values(document_id: int, kind: str = ""):
    """The kind decides which values are wanted. Without a known kind the document can still be asked."""
    lines = lines_of(find_document(document_id))
    kind = kind or guess_kind(KINDS, lines)
    about = KINDS.get(kind, {"fields": {}})
    save_values(document_id, kind, read_fields(about, lines) if about["fields"] else {}, read_items(about["items"], lines) if "items" in about else [])


def work():
    while not stop.is_set():
        document_id = next_document()
        if document_id:
            read_document(document_id)
        else:
            wake.wait(2)
            wake.clear()


def start() -> threading.Thread:
    """Documents that were half read when the app was closed are read again."""
    stop.clear()
    run_sql("UPDATE documents SET status = 'waiting' WHERE status = 'reading'")
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    return worker


def finish(worker: threading.Thread):
    stop.set()
    wake.set()
    worker.join(5)
