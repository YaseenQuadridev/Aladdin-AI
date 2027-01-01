"""Opens the window, and closes everything in order."""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication, QIcon, QWindow
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from aladdin.desktop.bridge import Bridge
from aladdin.desktop.only_one import ALREADY_OPEN, OnlyOne

FOLDER = Path(__file__).parent


def main(make_core: Callable | None = None, mark: OnlyOne | None = None) -> int:
    mark = mark or OnlyOne()
    if not mark.take():
        _say(ALREADY_OPEN)
        return 1
    try:
        return _run(make_core or _core)
    finally:
        mark.release()


def _run(make_core: Callable) -> int:
    if os.name == "nt":  # its own place and icon on the taskbar, not those of Python
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Aladdin.Desktop")
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("Aladdin")
    app.setWindowIcon(QIcon(str(FOLDER / "images" / "icon.ico")))
    QQuickStyle.setStyle("Basic")
    bridge = Bridge(make_core, _animations())
    engine = QQmlApplicationEngine()
    if not open_window(engine, bridge):
        _say("Aladdin's window could not be opened.")
        return 1
    bridge.start()
    code = int(app.exec())
    ended = bridge.close()
    del engine  # before the bridge, which the screens still read
    if not ended:
        # A thread still waits for the model. The core is shut down, so its answer is thrown
        # away, and ending now is better than a hidden program that stays for minutes.
        sys.stdout and sys.stdout.flush()
        os._exit(code)
    return code


def open_window(engine: QQmlApplicationEngine, bridge: Bridge) -> QWindow | None:
    engine.rootContext().setContextProperty("aladdin", bridge)
    engine.load(QUrl.fromLocalFile(str(FOLDER / "qml" / "Main.qml")))
    roots = engine.rootObjects()
    if not roots or not isinstance(roots[0], QWindow):
        return None
    _dark_frame(roots[0])
    roots[0].setVisible(True)
    return roots[0]


def _core():
    from aladdin.core import create_core

    return create_core(require_model=False)


def _dark_frame(window: QWindow) -> None:
    """Windows keeps its own title bar, with snapping, in the colours of the app."""
    if os.name != "nt" or QGuiApplication.platformName() != "windows":
        return
    # dark buttons, then the colours of the bar, its text and the border, as 0xBBGGRR
    for kind, value in ((20, 1), (35, 0x1E110B), (36, 0xC5B3AA), (34, 0x4D3327)):
        number = ctypes.c_int(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(window.winId())), kind, ctypes.byref(number), 4)


def _animations() -> bool:
    if os.name != "nt":
        return True
    shown = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(shown), 0)
    return bool(shown.value)


def _say(text: str) -> None:
    """A small Windows message, because there may be no terminal."""
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, text, "Aladdin", 0x40)
    else:
        print(text)
