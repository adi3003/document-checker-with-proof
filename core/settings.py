"""Settings and limits. The most important ones can be set from outside with environment variables."""
import os
from pathlib import Path

import httpx

HERE = Path(__file__).parent.parent
DB_FILE = Path(os.getenv("DATA_DIR", HERE / "data")) / "cases.db"
RULES_FILE = Path(os.getenv("RULES_FILE", HERE / "rules" / "purchase.json"))   # the kinds of documents and the checks between them

MAX_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 40_000_000      # stops a small file that opens into a huge image
MAX_FILES = 20               # in one case
MAX_PAGES = 40               # in one file
PAGE_SIDE = 2000             # longest side of a page image in pixels; enough for small print, and still fast
MAX_QUESTION = 400
LINES_FOR_MODEL = 150        # a small case is given to the model as a whole, of a large one only the best lines
SURE = 0.75                  # a value that was read with less certainty is shown to a person

# The language model is optional. Any server with the OpenAI chat format works, for example Ollama.
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "").rstrip("/")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "")
HTTP = httpx.Client(timeout=120)
