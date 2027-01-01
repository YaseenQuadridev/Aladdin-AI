"""Every fixed check of this project in one go. The same files always give the same result.

    python check.py          run everything
    python check.py --quick  without the tests
    python check.py --accept take today's findings in old files as the new limit

It needs ruff and mypy. They live in D:\\Aladdin-lint-venv, so that nothing is added to the
packages of Aladdin itself. Findings that were there on 2027-01-01 are counted in
``check-limits.json``. One more finding than that is a failure, and so is any in ``control/``.

Exit code 0: all passed. 1: something was found. 2: a check could not run, which is no pass.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIMITS = ROOT / "check-limits.json"
LINT = Path(os.environ.get("ALADDIN_LINT", "D:/Aladdin-lint-venv")) / "Scripts"
# A library of fixed checks that the owner keeps on this computer only. Used if it is there.
LIBRARY = ROOT.parent / "Aladdin-task-checks"
STRICT = ("src/aladdin/control/", "tests/unit/test_control_", "check.py")
FOLDERS = ("src", "tests", "check.py")
TIME_LIMIT = 600


def run(command: list[object], **more: str) -> tuple[int, str]:
    env = {**os.environ, "PYTHONPATH": "src", "PYTHONUTF8": "1", **more}
    try:
        done = subprocess.run(
            [str(part) for part in command], cwd=ROOT, env=env, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=TIME_LIMIT, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 2, str(error)
    return done.returncode, done.stdout + done.stderr


def ruff() -> tuple[Counter[str], list[str]] | str:
    code, text = run([LINT / "ruff.exe", "check", *FOLDERS, "--output-format", "json",
                      "--no-cache"])
    if code not in (0, 1):
        return text
    found = json.loads(text[text.index("["):text.rindex("]") + 1])
    rows = [(_name(one["filename"]), one["location"]["row"], one["code"], one["message"])
            for one in found]
    return _counted("ruff", rows)


def mypy() -> tuple[Counter[str], list[str]] | str:
    code, text = run([LINT / "mypy.exe", "src/aladdin", "check.py", "--no-error-summary",
                      "--show-error-codes", "--output", "json"])
    if code not in (0, 1):
        return text
    found = [json.loads(line) for line in text.splitlines() if line.startswith("{")]
    return _counted("mypy", [(_name(one["file"]), one["line"], one["code"], one["message"])
                             for one in found if one["severity"] == "error"])


def _name(file: str) -> str:
    path = Path(file)
    return (path.relative_to(ROOT) if path.is_absolute() else path).as_posix()


def _counted(tool: str, rows: list[tuple[str, int, str, str]]) -> tuple[Counter[str], list[str]]:
    counts = Counter(f"{tool} {file} {code}" for file, _, code, _ in rows)
    return counts, [f"{tool} {file} {code}|{file}:{row}: {code} {message}"
                    for file, row, code, message in sorted(rows)]


def over_the_limit(result: tuple[Counter[str], list[str]], limits: dict[str, int]) -> list[str]:
    counts, lines = result
    return [line.partition("|")[2] for line in lines
            if counts[key := line.partition("|")[0]] > limits.get(key, 0)
            or key.split()[1].startswith(STRICT)]


def tests(names: list[str]) -> tuple[int, str]:
    return run([sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider",
                *names])


def library(kind: str) -> tuple[int, str]:
    files = [*sorted(ROOT.glob("src/aladdin/control/*.py")), ROOT / "check.py"]
    return run([sys.executable, "-m", "quality", "run", kind,
                *(file.relative_to(ROOT).as_posix() for file in files)],
               PYTHONPATH=str(LIBRARY))


def main() -> int:
    quick = "--quick" in sys.argv
    limits = json.loads(LIMITS.read_text("utf-8")) if LIMITS.exists() else {}
    worst = 0

    def show(name: str, code: int, lines: list[str]) -> None:
        nonlocal worst
        worst = max(worst, code)
        print(f"{('PASS', 'FAIL', 'NO RESULT')[min(code, 2)]}  {name}", flush=True)
        for line in lines if code else []:
            print(f"      {line}")

    units = sorted(path.relative_to(ROOT).as_posix() for path in ROOT.glob("tests/unit/test_*.py"))
    parts = {
        "tests a to j": [u for u in units if Path(u).name[5] < "k"],
        "tests k to r": [u for u in units if "k" <= Path(u).name[5] < "s"],
        "tests s to z and together": [u for u in units if Path(u).name[5] >= "s"]
        + ["tests/integration"],
    }
    with ThreadPoolExecutor(3) as pool:
        linters = {"lint (ruff)": pool.submit(ruff), "types (mypy)": pool.submit(mypy)}
        kinds = ("code", "security", "async-code") if LIBRARY.is_dir() else ()
        others = {f"library: {kind}": pool.submit(library, kind) for kind in kinds}
        others |= {name: pool.submit(tests, files) for name, files in parts.items() if not quick}

        new: Counter[str] = Counter()
        for name, job in linters.items():
            result = job.result()
            if isinstance(result, str):
                show(name, 2, result.splitlines()[-5:])
                continue
            new += result[0]
            lines = over_the_limit(result, limits)
            show(name, int(bool(lines)), lines)
        for name, other in others.items():
            code, text = other.result()
            show(name, min(code, 2), text.splitlines()[-25:])
    if not LIBRARY.is_dir():
        print("SKIPPED  library: it is not on this computer")
    if "--accept" in sys.argv:
        old = {key: count for key, count in sorted(new.items())
               if not key.split()[1].startswith(STRICT)}
        LIMITS.write_text(json.dumps(old, indent=1) + "\n", "utf-8")
        print(f"{sum(old.values())} old findings are now the limit.")
    return worst


if __name__ == "__main__":
    sys.exit(main())
