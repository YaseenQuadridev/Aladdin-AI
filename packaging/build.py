"""Builds the Aladdin app: a folder with Aladdin.exe and everything it needs to run.

    D:\\Aladdin-desktop-venv\\Scripts\\python.exe packaging\\build.py      (from the project folder)

Uses only what is already here: the Python and the packages of this environment, and the C#
compiler of Windows. Nothing is downloaded. The models, SearXNG and the voice programs stay
where they are. ``install.cmd`` in the new folder adds the Start menu entry.
"""

from __future__ import annotations

import compileall
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).parents[1]
TARGET = Path(sys.argv[1] if len(sys.argv) > 1 else "D:/Aladdin")
BASE = Path(sys.base_prefix)
PACKAGES = Path(sys.prefix) / "Lib" / "site-packages"
COMPILER = Path(os.environ["SystemRoot"], "Microsoft.NET/Framework64/v4.0.30319/csc.exe")
_MARK = "python311._pth"  # only a folder that this script made has it beside Aladdin.exe

_NO_LIB = ("site-packages", "__pycache__", "test", "tests", "idlelib", "tkinter", "turtledemo",
           "ensurepip", "lib2to3", "venv", "pydoc_data", "turtle.py")
_NO_DLLS = ("_test*", "_ctypes_test*", "_tkinter*", "tcl*", "tk*", "_msi*")
_NO_PACKAGES = ("__pycache__", "pip", "pip-*", "setuptools", "setuptools-*", "pkg_resources",
                "_distutils_hack", "*.pth", "pytest", "pytest-*", "_pytest", "py.py", "pluggy*",
                "iniconfig*", "aladdin", "aladdin-*")
# Parts of Qt for developers, and styles that the window does not use.
_NO_QT = ("*.exe", "*.pyi", "*.lib", "*.qmltypes", "translations", "metatypes", "typesystems",
          "glue", "include", "doc", "scripts", "Qt6Designer*", "QtDesigner*", "Qt6Help*",
          "QtHelp*", "qmltooling", "designer")


def main() -> None:
    if TARGET.exists() and not ((TARGET / _MARK).is_file() and (TARGET / "Aladdin.exe").is_file()):
        raise SystemExit(f"{TARGET} exists and is not an Aladdin app. Nothing was changed.")
    new = TARGET.with_name(TARGET.name + ".new")
    if new.exists():
        shutil.rmtree(new)
    new.mkdir(parents=True)
    for name in ("pythonw.exe", "python311.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll",
                 "LICENSE.txt"):
        shutil.copy2(BASE / name, new / name.replace("LICENSE", "Python-license"))
    packages = new / "Lib" / "site-packages"
    leave = shutil.ignore_patterns
    shutil.copytree(BASE / "Lib", new / "Lib", ignore=leave(*_NO_LIB))
    shutil.copytree(BASE / "DLLs", new / "DLLs", ignore=leave(*_NO_DLLS))
    shutil.copytree(PACKAGES, packages, ignore=_leave_in_packages)
    shutil.copytree(PROJECT / "src" / "aladdin", packages / "aladdin",
                    ignore=leave("__pycache__", "frontend", "voice"))
    # With this file Python looks nowhere else: not in the project, the registry or PYTHONPATH.
    (new / _MARK).write_text("Lib\nDLLs\nLib\\site-packages\n", encoding="ascii")
    for name in ("install.cmd", "install.ps1"):
        shutil.copy2(PROJECT / "packaging" / name, new / name)
    _compile(new / "Aladdin.exe")
    compileall.compile_dir(new / "Lib", quiet=2, workers=4, stripdir=str(new))
    old = TARGET.with_name(TARGET.name + ".old")
    if old.exists():
        shutil.rmtree(old)
    if TARGET.exists():
        TARGET.rename(old)  # fails, and changes nothing, while the app is open
    new.rename(TARGET)
    if old.exists():
        shutil.rmtree(old)
    size = sum(file.stat().st_size for file in TARGET.rglob("*") if file.is_file())
    print(f"{TARGET / 'Aladdin.exe'} is ready. The folder has {size / 1e6:.0f} MB.")


def _leave_in_packages(folder: str, names: list[str]) -> set[str]:
    here = Path(folder)
    patterns = _NO_PACKAGES if here == PACKAGES else ("__pycache__",)
    if "PySide6" in here.parts or here.name == "shiboken6":
        patterns = (*patterns, *_NO_QT)
    return set(shutil.ignore_patterns(*patterns)(folder, names))


def _compile(exe: Path) -> None:
    here = PROJECT / "packaging"
    with tempfile.TemporaryDirectory() as work:
        made = Path(work) / exe.name
        done = subprocess.run(
            [str(COMPILER), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
             f"/win32icon:{PROJECT / 'src/aladdin/desktop/images/icon.ico'}",
             f"/win32manifest:{here / 'Aladdin.manifest'}", f"/out:{made}",
             str(here / "Aladdin.cs")],
            capture_output=True, text=True, check=False)
        if done.returncode:
            raise SystemExit(done.stdout + done.stderr)
        shutil.copy2(made, exe)


if __name__ == "__main__":
    main()
