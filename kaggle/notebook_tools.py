"""Helpers for run_on_kaggle.py: progress lines, starting and stopping servers, downloads and the final report."""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import requests

NAME = "document-checker-with-proof"
ROOT = Path(__file__).resolve().parent.parent
if not os.access(ROOT, os.W_OK):   # code added as a Kaggle dataset is read only, so work on a copy
    COPY = Path("/kaggle/working") / NAME
    shutil.copytree(ROOT, COPY, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".venv", "data"))
    ROOT = COPY
OUTPUT = ROOT / "kaggle_output"
LOGS = OUTPUT / "logs"
REPOSITORY = OUTPUT / "repository"   # files for the repository, in the right folders
WORK = Path("/kaggle/tmp" if Path("/kaggle").exists() else ROOT / "data") / f"{NAME}-test"   # downloads that are not kept

MODEL = os.getenv("KAGGLE_LLM", "qwen2.5:7b")   # Apache 2.0, 4.7 GB
MODEL_READY_BY = 13   # minutes; if the language model is not ready by then, the parts with a model are left out
ASK_UNTIL = 29        # minutes; no new questions after this, so that everything ends within 35 minutes

results, errors = {}, {}
llm_urls, processes = [], []
started_at = time.time()


# ---------- Progress ----------

def minutes() -> float:
    return round((time.time() - started_at) / 60, 1)


def say(text: str):
    print(f"[{minutes():>4} min] {text}", flush=True)


def record(name: str, values: dict):
    """Keep a result and print it at once, so it is not lost if a later part fails."""
    results[name] = values
    say(f"{name}: {json.dumps(values, ensure_ascii=False)}")


def show_wrong(rows: list[str], most: int = 40):
    """Print what went wrong with the input, what was expected and what came."""
    for row in rows[:most]:
        say(f"    not as expected: {row}")
    if len(rows) > most:
        say(f"    and {len(rows) - most} more")


def attempt(name: str, work, *args):
    """Run one part. If it fails, print the full reason and go on with the other parts."""
    say(f"START {name}")
    try:
        work(*args)
        say(f"END {name}")
    except Exception:
        logs = "".join(f"\n--- last lines of {log.name} ---\n{log.read_text(errors='replace')[-1500:]}" for log in sorted(LOGS.glob("*.log")))
        errors[name] = traceback.format_exc() + logs
        say(f"ERROR in {name}\n{errors[name]}")


def together(*lanes: list[tuple]):
    """Run several lists of parts at the same time. A part is (name, function, values...)."""
    def run(lane: list[tuple]):
        for part in lane:
            if minutes() > ASK_UNTIL:
                errors[part[0]] = f"Not started, because nothing new is started after {ASK_UNTIL} minutes."
                say(f"ERROR: {part[0]} was not started, because the time is over")
            else:
                attempt(*part)

    threads = [threading.Thread(target=run, args=(lane,)) for lane in lanes]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def ask_all(ask, items: list) -> list:
    """Call `ask` for every item. Near the time limit it stops early; the report shows how many were asked."""
    replies = []
    for item in items:
        if minutes() > ASK_UNTIL:
            if replies:
                break
            raise RuntimeError(f"no time left: questions stop after {ASK_UNTIL} minutes")
        replies.append(ask(item))
    return replies


# ---------- Programs ----------

def shell(command: str, **options):
    """Run a command quietly. If it fails, show its last lines."""
    done = subprocess.run(command, shell=True, capture_output=True, text=True, errors="replace", **options)
    if done.returncode:
        raise RuntimeError(f"command failed with code {done.returncode}: {command}\n{(done.stdout + done.stderr)[-2500:]}")


def clean_env(**extra) -> dict:
    """The environment without language model settings that were set by someone else."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("LLM_")}
    return {**env, "PYTHONUNBUFFERED": "1", **extra}


def wait_for(url: str, seconds: int, process: subprocess.Popen):
    end = time.time() + seconds
    while time.time() < end:
        if process.poll() is not None:
            raise RuntimeError(f"the server for {url} stopped with code {process.returncode}")
        try:
            if requests.get(url, timeout=5).ok:
                return
        except requests.RequestException:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"{url} did not answer within {seconds} seconds")


class Server:
    """Runs the app with `python main.py` and stops it at the end. Without an LLM address it is in demo mode.
    `data` is the name of the folder for its database, so two servers do not disturb each other."""

    def __init__(self, port: int, data: str, llm_url: str = "", **settings):
        self.port, self.url = port, f"http://127.0.0.1:{port}"
        self.env = clean_env(DATA_DIR=str(WORK / data), **settings, **({"LLM_BASE_URL": llm_url, "LLM_MODEL": MODEL} if llm_url else {}))

    def __enter__(self):
        self.log = open(LOGS / f"app-{self.port}.log", "a")
        self.process = subprocess.Popen([sys.executable, "main.py", "--no-browser", "--port", str(self.port)], cwd=ROOT, env=self.env,
                                        stdout=self.log, stderr=subprocess.STDOUT)
        try:
            wait_for(self.url + "/api/health", 90, self.process)
        except Exception:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        self.process.terminate()
        try:
            self.process.wait(15)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.log.close()

    def call(self, method: str, path: str, **options) -> dict:
        reply = requests.request(method, self.url + path, timeout=300, **options)
        if reply.status_code != 200:
            raise RuntimeError(f"{method} {path} answered {reply.status_code}: {reply.text[:500]}")
        return reply.json()

    def get(self, path: str) -> dict:
        return self.call("GET", path)

    def post(self, path: str, body: dict | None = None, **options) -> dict:
        return self.call("POST", path, json=body, **options)


def gpu_names() -> list[str]:
    try:
        done = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True)
        return done.stdout.strip().splitlines() if done.returncode == 0 else []
    except OSError:
        return []


def start_ollama(gpu_count: int):
    """Start one Ollama server per GPU (at most two) and add their addresses to `llm_urls`."""
    if not shutil.which("ollama"):
        shell("curl -fsSL https://ollama.com/install.sh | sh")
    for number in range(max(1, min(gpu_count, 2))):
        env = clean_env(OLLAMA_HOST=f"127.0.0.1:{11500 + number}", OLLAMA_CONTEXT_LENGTH="8192", OLLAMA_KEEP_ALIVE="60m", OLLAMA_NUM_PARALLEL="4")
        if gpu_count:
            env["CUDA_VISIBLE_DEVICES"] = str(number)
        process = subprocess.Popen(["ollama", "serve"], env=env, stdout=open(LOGS / "ollama.log", "a"), stderr=subprocess.STDOUT)
        processes.append(process)
        url = f"http://127.0.0.1:{11500 + number}/v1"
        wait_for(f"{url}/models", 60, process)
        if number == 0:
            shell(f"ollama pull {MODEL}", env=env)   # both servers share the downloaded file
        body = {"model": MODEL, "max_tokens": 5, "messages": [{"role": "user", "content": "Say OK"}]}
        requests.post(f"{url}/chat/completions", json=body, timeout=240).raise_for_status()   # loads the model
        llm_urls.append(url)
        say(f"language model {MODEL} is ready at {url}")


def install_browser():
    shell(f'"{sys.executable}" -m playwright install --with-deps chromium')


def run_tests():
    done = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT, env=clean_env(), capture_output=True, text=True, errors="replace", timeout=600)
    print(done.stdout[-9000:], done.stderr[-2000:], flush=True)
    record("tests", {"passed": done.returncode == 0, "summary": "; ".join(re.findall(r"\d+ (?:passed|failed|error)[^\n]*", done.stdout))})
    if done.returncode:
        raise RuntimeError("the tests failed, see the output above")


# ---------- Data and scores ----------

def get(url: str) -> requests.Response:
    reply = requests.get(url, timeout=120)
    reply.raise_for_status()
    return reply


def hf_table(repo: str, folder: str, start: str, columns: list[str]):
    """Read the parquet files of a public data set on Hugging Face whose names begin with `start`."""
    import pandas

    files = get(f"https://huggingface.co/api/datasets/{repo}/tree/main/{folder}").json()
    paths = sorted(f["path"] for f in files if Path(f["path"]).name.startswith(start) and f["path"].endswith(".parquet"))
    if not paths:
        raise RuntimeError(f"no file {start}*.parquet in {repo}/{folder}: {[f['path'] for f in files][:20]}")
    tables = []
    for path in paths:
        file = WORK / f"{repo.replace('/', '-')}-{Path(path).name}"
        if not file.exists():
            shell(f'curl -fsSL --retry 3 -o "{file}" "https://huggingface.co/datasets/{repo}/resolve/main/{path}"')
        tables.append(pandas.read_parquet(file, columns=columns))
    return pandas.concat(tables, ignore_index=True)


def share(values: list) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def median(values: list[float]) -> float | None:
    return round(sorted(values)[len(values) // 2], 2) if values else None


def safe_range(right: int, count: int) -> str:
    """The range in which the true share lies with 95% certainty (Wilson). With few questions this range is wide."""
    if not count:
        return "none"
    z, p = 1.96, right / count
    middle, half = p + z * z / (2 * count), z * ((p * (1 - p) + z * z / (4 * count)) / count) ** 0.5
    return f"{max((middle - half) / (1 + z * z / count), 0):.0%} to {min((middle + half) / (1 + z * z / count), 1):.0%}"


# ---------- Screenshots and the end ----------

def take_screenshots(url: str, use_page):
    """Use the page like a visitor and save it at computer width and at phone width."""
    from playwright.sync_api import sync_playwright

    folder = REPOSITORY / "results"
    folder.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as player:
        browser = player.chromium.launch()
        page = browser.new_page(viewport={"width": 1360, "height": 900}, color_scheme="light")
        page.set_default_timeout(90_000)
        script_errors = []
        page.on("pageerror", lambda error: script_errors.append(str(error)))
        try:
            page.goto(url)
            use_page(page)
            page.wait_for_timeout(500)
        finally:   # when something goes wrong, the picture shows what the page said
            page.screenshot(path=str(folder / "page.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(500)
        fits = page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.screenshot(path=str(folder / "page-phone.png"), full_page=True)
        record("page", {"works": True, "script errors": script_errors, "fits a phone": fits})
        browser.close()


def prepare(*packages: str) -> tuple[list[str], list[threading.Thread]]:
    """Make the folders, install the packages and start the two big downloads in the background."""
    for folder in (LOGS, REPOSITORY, WORK):
        folder.mkdir(parents=True, exist_ok=True)
    for old_log in LOGS.glob("*.log"):
        old_log.unlink()
    gpus = gpu_names()
    say(f"GPUs: {', '.join(gpus) or 'none'}. Installing packages.")
    shell(f'"{sys.executable}" -m pip install -q -r "{ROOT / "requirements.txt"}" playwright pandas pyarrow {" ".join(packages)}')
    attempt("system packages", shell, "apt-get update -qq && apt-get install -y -qq zstd")   # zstd is needed to unpack Ollama
    downloads = [threading.Thread(target=attempt, args=("ollama", start_ollama, len(gpus)), daemon=True),
                 threading.Thread(target=attempt, args=("browser", install_browser), daemon=True)]
    for thread in downloads:
        thread.start()
    return gpus, downloads


def wait_for_model(downloads: list[threading.Thread]) -> list[str]:
    for thread in downloads:
        thread.join(max(1, (MODEL_READY_BY - minutes()) * 60))
    if not llm_urls:
        errors.setdefault("ollama", f"The language model was not ready after {minutes()} minutes.")
        say("no language model, so only the parts without a model are tested")
    return list(llm_urls)


def finish(gpus: list[str]):
    for process in processes:
        process.terminate()
    report = {"machine": {"gpus": gpus, "cpu_cores": os.cpu_count(), "python": sys.version.split()[0]},
              "language_model": MODEL if llm_urls else "none (demo mode)", "minutes": minutes(), "results": dict(results), "errors": dict(errors)}
    print("\n##### Results")
    for name, values in report["results"].items():
        print(name)
        for key, value in values.items():
            print(f"    {key:<58}{value}")
    print(f"\n##### Errors: {len(report['errors'])}")
    for name, text in report["errors"].items():
        print(f"\n--- {name} ---\n{text}")
    print(f"\nMachine: {report['machine']}\nLanguage model: {report['language_model']}\nMinutes: {report['minutes']}", flush=True)
    (OUTPUT / "kaggle_results.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Saved:", shutil.make_archive(str(ROOT.parent / f"{NAME}-output"), "zip", OUTPUT))
    print("FINISHED WITH ERRORS" if report["errors"] else "ALL DONE", flush=True)
    sys.exit(1 if report["errors"] else 0)
