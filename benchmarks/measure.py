"""Measures what Aladdin costs in time and memory, with made-up text only.

Run it from a scratch folder, with a scratch profile, against any version of the code:

    set PYTHONPATH=<folder>\\src
    python measure.py startup|chat|task|log|overhead [label]

It prints one JSON line per measurement. ``chat`` and ``task`` need Ollama on this computer.
Every answer is checked, so that a faster but worse version shows up.
"""

import ctypes
import inspect
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

OLLAMA = "http://127.0.0.1:11434"
MODEL = os.environ.get("BENCH_MODEL", "qwen3:1.7b")
# The owner's own settings, so that the numbers match what they see.
SETTINGS = {"name": "ollama", "base_url": OLLAMA, "model": MODEL, "timeout": "30",
            "max_retries": "2"}
# One conversation. The words in each tuple are the accepted answers.
CHAT = [
    ("In one short sentence, why is the sky blue?", ("scatter",)),
    ("What is the capital of France? Answer with one word.", ("paris",)),
    ("What is 17 + 26? Answer with the number only.", ("43",)),
    ("My cat is called Pixel. Reply only: noted.", ("noted",)),
    ("What is my cat called? One word.", ("pixel",)),
    ("Write a haiku about rain.", ("rain", "drop", "sky", "cloud")),
]
TASK = "Name two made-up fruits and give each a colour, in two short lines."


class _Memory(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
        (name, ctypes.c_size_t)
        for name in ("peak", "now", "a", "b", "c", "d", "pagefile", "peak_pagefile")
    ]


def own_memory_mb() -> float:
    memory = _Memory(cb=ctypes.sizeof(_Memory))
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
    kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(memory), memory.cb)
    return round(memory.now / 1e6, 1)


def ollama(path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(OLLAMA + path, data, {"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as reply:
        return json.load(reply)


def model_memory_mb() -> list[int]:
    return [round(m["size"] / 1e6) for m in ollama("/api/ps")["models"] if m["name"] == MODEL]


def model_processor_seconds() -> float:
    """Processor time used by Ollama since its programs started, over all cores."""
    command = "(Get-Process ollama*, llama* -ErrorAction SilentlyContinue | " \
              "Measure-Object CPU -Sum).Sum"
    done = subprocess.run(["powershell", "-NoProfile", "-Command", command],
                          capture_output=True, text=True, check=False)
    return float(done.stdout.strip() or 0)


def unload() -> None:
    ollama("/api/generate", {"model": MODEL, "keep_alive": 0})
    time.sleep(2)


def show(**facts) -> None:
    print(json.dumps({"version": sys.argv[2] if len(sys.argv) > 2 else "", **facts}), flush=True)


def core():
    from aladdin.config import Config
    from aladdin.core import AladdinCore

    config = Config()
    config.providers.primary = type(config.providers.primary)(**SETTINGS)
    made = AladdinCore(config=config)
    made.initialize()
    return made


def startup() -> None:
    code = "import time; t = time.perf_counter(); import aladdin.__main__; " \
           "print(time.perf_counter() - t)"
    times = [float(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                                  check=True).stdout) for _ in range(7)]
    import aladdin.__main__  # noqa: F401

    show(what="import", median_ms=round(statistics.median(times) * 1000),
         best_ms=round(min(times) * 1000), own_memory_mb=own_memory_mb(), modules=len(sys.modules))


def chat() -> None:
    unload()
    used = model_processor_seconds()
    aladdin, total, right = core(), 0.0, 0
    if "warm" in sys.argv:  # what the program does while the first message is being typed
        aladdin.prepare_model()
        time.sleep(8)
    live = "on_text" in inspect.signature(aladdin.process_message).parameters
    for question, accepted in CHAT:
        first: list[float] = []
        options = {"on_text": lambda piece: first.append(time.perf_counter())} if live else {}
        start = time.perf_counter()
        try:
            text = aladdin.process_message(question, **options).text
        except Exception as error:
            text = f"[{type(error).__name__}]"
        spent = time.perf_counter() - start
        good = any(word in text.lower() for word in accepted)
        total, right = total + spent, right + good
        first_word = round(first[0] - start, 2) if first else round(spent, 2)
        show(what="chat", seconds=round(spent, 2), first_word=first_word, right=good, characters=len(text),
             text=text[:90])
    show(what="chat total", seconds=round(total, 1), right=f"{right}/{len(CHAT)}",
         model_memory_mb=model_memory_mb(), own_memory_mb=own_memory_mb(),
         model_processor_seconds=round(model_processor_seconds() - used))


def task() -> None:
    unload()
    aladdin, start = core(), time.perf_counter()
    result = aladdin.run_task(TASK)
    show(what="task", seconds=round(time.perf_counter() - start, 1), state=result.state.value,
         reason=result.reason, model_calls=result.model_calls,
         text=(result.answer or result.draft or "")[:160], model_memory_mb=model_memory_mb())


def log() -> None:
    from aladdin.runtime import AuditWriter

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "audit.jsonl"
        writer = AuditWriter(path)
        for size in (0, 1_000, 10_000):
            line = path.read_text("utf-8").splitlines()[0] + "\n" if path.exists() else ""
            if size:
                path.write_text(line * size, encoding="utf-8")
            writer.record("synthetic", step=1)
            start = time.perf_counter()
            for _ in range(10):
                writer.record("synthetic", step=1)
            show(what="log", records=size,
                 ms_each=round((time.perf_counter() - start) * 100, 2))


def overhead() -> None:
    """Aladdin's own share of one message: a made-up server answers at once."""
    import httpx

    from aladdin.runtime import OutboundGate

    done = {"message": {"content": "ok"}, "done": True, "choices": [{"message": {"content": "ok"}}]}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=done))
    aladdin = core()
    provider = type(aladdin.provider)(SETTINGS, gate=OutboundGate(transport=transport))
    aladdin.set_provider(provider)
    times = []
    for number in range(200):
        start = time.perf_counter()
        aladdin.process_message(f"question {number} " + "word " * 50)
        times.append(time.perf_counter() - start)
    show(what="overhead", median_ms=round(statistics.median(times) * 1000, 2),
         slowest_ms=round(max(times) * 1000, 2))


if __name__ == "__main__":
    {"startup": startup, "chat": chat, "task": task, "log": log, "overhead": overhead}[sys.argv[1]]()
