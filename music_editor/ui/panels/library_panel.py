"""Sound library dock: search, filter, preview, rate and drag the user's sounds."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from music_editor.core.library import KINDS, Library, Sound

COLUMNS = ("★", "Name", "Kind", "BPM", "Key", "Length")


def _length(seconds: float) -> str:
    if not seconds:
        return ""
    if seconds < 10:
        return f"{seconds:.1f} s"
    m, sec = divmod(int(round(seconds)), 60)
    return f"{m}:{sec:02d}"


class SoundTable(QTableWidget):
    """A table whose rows drag out as files, so sounds drop onto pads, the timeline or other apps."""

    def __init__(self) -> None:
        super().__init__(0, len(COLUMNS))
        self.setHorizontalHeaderLabels(COLUMNS)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.verticalHeader().hide()
        self.setAlternatingRowColors(True)
        h = self.horizontalHeader()
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrap(False)
        for c in (0, 2, 3, 4, 5):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)

    def paths(self) -> list[Path]:
        rows = sorted({i.row() for i in self.selectedIndexes()})
        out = []
        for r in rows:
            item = self.item(r, 1)
            if item is not None:
                out.append(Path(str(item.data(Qt.ItemDataRole.UserRole + 1))))
        return out

    def mimeData(self, items: object) -> QMimeData:  # noqa: N802 - Qt override
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in self.paths()])
        return mime


class LibraryPanel(QWidget):
    openSound = Signal(Path)
    previewSound = Signal(Path, float, bool)  # path, the sound's BPM (0 = unknown), match tempo
    stopPreview = Signal()
    sendToPad = Signal(Path)
    sendToTimeline = Signal(Path)
    addFolder = Signal()
    rescan = Signal()

    def __init__(self, library: Library | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.library = library
        self.sounds: list[Sound] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name, tag or key")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        lay.addWidget(self.search)

        filters = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItem("Any kind", "")
        for k in KINDS:
            self.kind.addItem(k.capitalize(), k)
        self.kind.currentIndexChanged.connect(self.refresh)
        self.bpm_lo = QDoubleSpinBox()
        self.bpm_hi = QDoubleSpinBox()
        for w, v in ((self.bpm_lo, 0), (self.bpm_hi, 300)):
            w.setRange(0, 300)
            w.setDecimals(0)
            w.setValue(v)
            w.setToolTip("BPM range")
            w.valueChanged.connect(self.refresh)
        self.favs = QCheckBox("★ only")
        self.favs.toggled.connect(self.refresh)
        filters.addWidget(self.kind, 1)
        filters.addWidget(self.bpm_lo)
        filters.addWidget(QLabel("to"))
        filters.addWidget(self.bpm_hi)
        filters.addWidget(self.favs)
        lay.addLayout(filters)

        self.table = SoundTable()
        self.table.cellClicked.connect(self._clicked)
        self.table.cellDoubleClicked.connect(self._double_clicked)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.table, 1)

        self.sync = QCheckBox("Preview at project tempo")
        self.sync.setToolTip("Stretch loops to the project BPM while previewing, without changing pitch")
        lay.addWidget(self.sync)

        buttons = QHBoxLayout()
        add = QPushButton("Add folder...")
        add.clicked.connect(self.addFolder)
        scan = QPushButton("Rescan")
        scan.clicked.connect(self.rescan)
        pad = QPushButton("To pad")
        pad.setToolTip("Load the selected sound onto the current pad")
        pad.clicked.connect(lambda: [self.sendToPad.emit(p) for p in self.table.paths()[:1]])
        for b in (add, scan, pad):
            buttons.addWidget(b)
        lay.addLayout(buttons)
        self.count = QLabel("")
        self.count.setProperty("role", "muted")
        self.count.setWordWrap(True)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setProperty("variant", "ghost")
        self.clear_btn.setToolTip("Empty the library and forget its folders. Your audio files are kept.")
        self.clear_btn.clicked.connect(self.clear_library)
        footer = QHBoxLayout()
        footer.addWidget(self.count, 1)
        footer.addWidget(self.clear_btn)
        lay.addLayout(footer)
        self.refresh()

    def set_library(self, library: Library) -> None:
        self.library = library
        self.refresh()

    def refresh(self) -> None:
        if self.library is None:
            self.sounds = []
        else:
            lo, hi = self.bpm_lo.value(), self.bpm_hi.value()
            bpm = (lo, hi) if lo > 0 or hi < 300 else None
            self.sounds = self.library.search(
                self.search.text(), str(self.kind.currentData()), bpm, "", self.favs.isChecked()
            )
        t = self.table
        t.setRowCount(len(self.sounds))
        for r, s in enumerate(self.sounds):
            cells = (
                "★" if s.favourite else "",
                s.name,
                s.kind,
                f"{s.bpm:g}" if s.bpm else "",
                s.key,
                _length(s.duration),
            )
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, s.id)
                item.setData(Qt.ItemDataRole.UserRole + 1, str(s.path))
                if c == 1:
                    stars = f"Rating {'●' * s.rating}\n" if s.rating else ""
                    item.setToolTip(f"{stars}{s.path}\n{', '.join(s.tags)}".strip())
                t.setItem(r, c, item)
        total = self.library.count() if self.library else 0
        if total == 0:
            self.count.setText(
                "No sounds yet. Add a folder, or download and export sounds to fill the library."
            )
        else:
            self.count.setText(f"{len(self.sounds)} of {total} sounds")

    def clear_library(self) -> None:
        if self.library is None or not (self.library.count() or self.library.folders()):
            return
        answer = QMessageBox.question(
            self,
            "Clear library",
            "Remove every sound and folder from the library? Ratings, favourites and tags are lost. "
            "Your audio files are kept.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.stopPreview.emit()
        self.library.clear()
        self.refresh()

    def selected(self) -> Sound | None:
        row = self.table.currentRow()
        return self.sounds[row] if 0 <= row < len(self.sounds) else None

    def _clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self.sounds):
            s = self.sounds[row]
            self.previewSound.emit(s.path, float(s.bpm or 0), self.sync.isChecked())

    def _double_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self.sounds):
            self.openSound.emit(self.sounds[row].path)

    def _menu(self, pos: QPoint) -> None:
        s = self.selected()
        if s is None or self.library is None:
            return
        lib = self.library
        menu = QMenu(self)
        menu.addAction("Open in editor", lambda: self.openSound.emit(s.path))
        menu.addAction("Load onto current pad", lambda: self.sendToPad.emit(s.path))
        menu.addAction("Add to timeline", lambda: self.sendToTimeline.emit(s.path))
        menu.addSeparator()
        menu.addAction(
            "Remove from favourites" if s.favourite else "Add to favourites",
            lambda: (lib.set_favourite(s.id, not s.favourite), self.refresh()),
        )
        rate = menu.addMenu("Rating")
        for n in range(6):
            rate.addAction(
                "None" if n == 0 else "●" * n, lambda n=n: (lib.set_rating(s.id, n), self.refresh())
            )
        kind = menu.addMenu("Kind")
        for k in KINDS:
            kind.addAction(k.capitalize(), lambda k=k: (lib.set_kind(s.id, k), self.refresh()))
        menu.addAction("Edit tags...", lambda: self._edit_tags(s))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _edit_tags(self, s: Sound) -> None:
        from PySide6.QtWidgets import QInputDialog

        text, ok = QInputDialog.getText(self, "Tags", "Tags, separated by commas:", text=", ".join(s.tags))
        if ok and self.library is not None:
            self.library.set_tags(s.id, text.split(","))
            self.refresh()
