"""Ctrl+K command palette: type to find any action by name."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QAction, QKeyEvent
from PySide6.QtWidgets import QDialog, QFrame, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget


def _matches(query: str, text: str) -> bool:
    """Every word typed must appear in the action text, in any order."""
    low = text.lower()
    return all(word in low for word in query.lower().split())


class CommandPalette(QDialog):
    def __init__(self, actions: list[QAction], parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.actions_list = [a for a in actions if a.text() and not a.isSeparator()]
        frame = QFrame(self)
        frame.setObjectName("CommandPalette")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Type a command...")
        self.search.textChanged.connect(self._filter)
        self.search.installEventFilter(self)
        self.list = QListWidget()
        self.list.itemActivated.connect(self._run)
        lay.addWidget(self.search)
        lay.addWidget(self.list)
        self.resize(520, 380)
        self._filter("")

    def show_centered(self) -> None:
        parent = self.parentWidget()
        if parent:
            geo = parent.geometry()
            w = min(520, int(geo.width() * 0.8))
            self.resize(w, min(380, int(geo.height() * 0.7)))
            self.move(geo.x() + (geo.width() - w) // 2, geo.y() + 80)
        self.search.clear()
        self.show()
        self.search.setFocus()

    def _filter(self, text: str) -> None:
        self.list.clear()
        for act in self.actions_list:
            label = act.text().replace("&", "")
            if act.isEnabled() and _matches(text, label):
                sc = act.shortcut().toString()
                item = QListWidgetItem(f"{label}    {sc}" if sc else label)
                item.setData(Qt.ItemDataRole.UserRole, act)
                self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if obj is self.search and isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                row = self.list.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, row)))
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                item = self.list.currentItem()
                if item:
                    self._run(item)
                return True
            if key == Qt.Key.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, event)

    def _run(self, item: QListWidgetItem) -> None:
        act = item.data(Qt.ItemDataRole.UserRole)
        self.close()
        if isinstance(act, QAction):
            act.trigger()
