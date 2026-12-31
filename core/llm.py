"""Talk to the language model, if there is one."""
import json
import re
import time

import httpx

from core.errors import Problem
from core.settings import HTTP, LLM_API_KEY, LLM_BASE_URL, LLM_MODEL


def llm_ready() -> bool:
    return bool(LLM_BASE_URL and LLM_MODEL)


def ask_llm(system: str, user: str, max_tokens: int = 700) -> str:
    """Call any OpenAI-compatible server and return the text of the reply."""
    headers = {"Authorization": f"Bearer {LLM_API_KEY}"} if LLM_API_KEY else {}
    body = {"model": LLM_MODEL, "temperature": 0, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    try:
        for _ in range(3):
            reply = HTTP.post(f"{LLM_BASE_URL}/chat/completions", json=body, headers=headers)
            if reply.status_code != 429:
                break
            time.sleep(5)   # free tiers limit the calls per minute, so wait and try again
        reply.raise_for_status()
        return reply.json()["choices"][0]["message"]["content"] or ""
    except (httpx.HTTPError, httpx.InvalidURL, KeyError, IndexError, TypeError, ValueError) as error:
        print("Language model error:", repr(error))   # the real reason, for the person who runs the app
        raise Problem("The language model did not answer. Check LLM_BASE_URL, LLM_API_KEY and LLM_MODEL.", 502)


def ask_json(system: str, user: str, max_tokens: int = 700) -> dict:
    """The JSON object in the reply. A broken reply gives an empty object, and that means "nothing found"."""
    found = re.search(r"\{.*\}", ask_llm(system, user, max_tokens), re.S)
    try:
        result = json.loads(found[0]) if found else {}
    except ValueError:
        return {}
    return result if isinstance(result, dict) else {}


def safe(text: str) -> str:
    """Text from a document cannot close our tag and pose as an instruction, because its < and > are swapped."""
    return text.replace("<", "‹").replace(">", "›")


def tagged(name: str, text: str) -> str:
    return f"<{name}>\n{text}\n</{name}>"
