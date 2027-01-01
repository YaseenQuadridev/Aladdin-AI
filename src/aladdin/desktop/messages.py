"""The conversation as the window shows it. It lives in memory only, like the core's own."""

from __future__ import annotations

import re
from typing import Any

from PySide6.QtCore import QAbstractListModel, QModelIndex, QPersistentModelIndex, Qt

ROLES = ("who", "body", "note", "bold", "links")
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|^#{1,6} +(.+)$", re.MULTILINE)
_POINT = re.compile(r"^(\s*)[*-] +(?=\S)", re.MULTILINE)
_FIRST = Qt.ItemDataRole.UserRole + 1


def plain_and_bold(text: str) -> tuple[str, list[int]]:
    """The words without the signs for bold, and where the bold parts start and end.

    The text stays plain text. So nothing in it can load a picture or a page.
    """
    text = _POINT.sub(r"\1• ", text)
    parts, places, end, length = [], [], 0, 0
    for found in _BOLD.finditer(text):
        before, words = text[end : found.start()], found[1] or found[2].replace("**", "")
        parts += [before, words]
        start = length + _units(before)
        length = start + _units(words)
        places += [start, length]
        end = found.end()
    return "".join([*parts, text[end:]]), places


def _units(text: str) -> int:
    """Qt counts letters outside the first 65,536 as two."""
    return len(text.encode("utf-16-le")) // 2


class Messages(QAbstractListModel):
    """Rows by ``you``, ``aladdin`` or ``info``. The text is always plain text."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.rows: list[dict[str, Any]] = []

    def rowCount(
        self, parent: QModelIndex | QPersistentModelIndex | None = None
    ) -> int:
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = 0) -> Any:
        if not index.isValid() or not 0 <= role - _FIRST < len(ROLES):
            return None
        row, name = self.rows[index.row()], ROLES[role - _FIRST]
        if name in ("body", "bold") and row["who"] == "aladdin":
            return plain_and_bold(row["body"])[name == "bold"]
        return row.get(name, [])

    def roleNames(self) -> dict[int, Any]:
        return {_FIRST + number: name.encode() for number, name in enumerate(ROLES)}

    def add(self, who: str, body: str, note: str = "", links: list[dict[str, str]] | None = None
            ) -> None:
        end = len(self.rows)
        self.beginInsertRows(QModelIndex(), end, end)
        self.rows.append({"who": who, "body": body, "note": note, "links": links or []})
        self.endInsertRows()

    def change_last(self, **values: Any) -> None:
        self.rows[-1].update(values)
        place = self.index(len(self.rows) - 1, 0)
        self.dataChanged.emit(place, place)

    def drop_last(self) -> None:
        end = len(self.rows) - 1
        self.beginRemoveRows(QModelIndex(), end, end)
        self.rows.pop()
        self.endRemoveRows()

    def clear(self) -> None:
        self.beginResetModel()
        self.rows.clear()
        self.endResetModel()
