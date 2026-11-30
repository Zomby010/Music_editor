"""Multi-track timeline: track headers, a bars and beats ruler, and clips you can move, trim and split."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter, QPaintEvent, QPen, QWheelEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from music_editor.core.project import Clip, Project
from music_editor.ui.widgets.waveform import qcolor

HEADER_W = 150
RULER_H = 24
TRACK_H = 66
EDGE = 6


class TimelineView(QWidget):
    changed = Signal()  # after an edit is finished (for undo and redraw)
    aboutToEdit = Signal()  # before an edit starts (take an undo snapshot)
    selectionChanged = Signal()
    cursorMoved = Signal(int)
    clipActivated = Signal(str)  # double click on a clip

    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.tokens: dict[str, str] = {}
        self.frames_per_px = 2000.0
        self.view_start = 0.0
        self.cursor = 0
        self.playhead: int | None = None
        self.snap = True
        self.selected_clip: str | None = None
        self.selected_track = 0
        self._drag: tuple[str, str, float, int, int, int] | None = None  # mode, clip, x0, start, offset, end
        self._peaks: dict[str, np.ndarray] = {}
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(RULER_H + TRACK_H)

    # ----- geometry -----
    def frame_to_x(self, f: float) -> float:
        return HEADER_W + (f - self.view_start) / self.frames_per_px

    def x_to_frame(self, x: float) -> int:
        return int(max(0.0, self.view_start + (x - HEADER_W) * self.frames_per_px))

    def track_at(self, y: float) -> int:
        return int((y - RULER_H) // TRACK_H)

    def clip_rect(self, track_index: int, clip: Clip) -> QRectF:
        x0, x1 = self.frame_to_x(clip.start), self.frame_to_x(clip.end)
        y = RULER_H + track_index * TRACK_H
        return QRectF(x0, y + 3, max(2.0, x1 - x0), TRACK_H - 6)

    def clip_at(self, pos: QPointF) -> tuple[int, Clip] | None:
        ti = self.track_at(pos.y())
        if 0 <= ti < len(self.project.tracks) and pos.x() >= HEADER_W:
            for c in reversed(self.project.tracks[ti].clips):
                if self.clip_rect(ti, c).contains(pos):
                    return ti, c
        return None

    def zoom_fit(self) -> None:
        length = max(self.project.length, self.project.sample_rate * 8)
        self.frames_per_px = length / max(100, self.width() - HEADER_W - 20)
        self.view_start = 0
        self.update()

    def zoom(self, factor: float, anchor_x: float | None = None) -> None:
        ax = anchor_x if anchor_x is not None else (self.width() + HEADER_W) / 2
        anchor = self.view_start + (ax - HEADER_W) * self.frames_per_px
        self.frames_per_px = float(np.clip(self.frames_per_px * factor, 20, 200_000))
        self.view_start = max(0.0, anchor - (ax - HEADER_W) * self.frames_per_px)
        self.update()

    def _snap(self, frame: int) -> int:
        return self.project.snap(frame, 4) if self.snap else frame

    def set_project(self, project: Project) -> None:
        self.project = project
        self.selected_clip = None
        self.selected_track = 0
        self._peaks.clear()
        self.zoom_fit()

    def update_height(self) -> None:
        self.setMinimumHeight(RULER_H + max(1, len(self.project.tracks)) * TRACK_H + 4)

    # ----- input -----
    def mousePressEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        pos = e.position()
        self.setFocus()
        if pos.y() < RULER_H:
            self.cursor = self._snap(self.x_to_frame(pos.x()))
            self.cursorMoved.emit(self.cursor)
            self.update()
            return
        ti = self.track_at(pos.y())
        if not 0 <= ti < len(self.project.tracks):
            return
        track = self.project.tracks[ti]
        self.selected_track = ti
        if pos.x() < HEADER_W:
            y = pos.y() - RULER_H - ti * TRACK_H
            if 36 <= y <= 56 and 8 <= pos.x() <= 30:
                self.aboutToEdit.emit()
                track.mute = not track.mute
                self.changed.emit()
            elif 36 <= y <= 56 and 34 <= pos.x() <= 56:
                self.aboutToEdit.emit()
                track.solo = not track.solo
                self.changed.emit()
            self.selectionChanged.emit()
            self.update()
            return
        hit = self.clip_at(pos)
        if hit is None:
            self.selected_clip = None
            self.cursor = self._snap(self.x_to_frame(pos.x()))
            self.cursorMoved.emit(self.cursor)
        else:
            _ti, clip = hit
            self.selected_clip = clip.id
            r = self.clip_rect(ti, clip)
            mode = "left" if pos.x() - r.left() < EDGE else "right" if r.right() - pos.x() < EDGE else "move"
            self.aboutToEdit.emit()
            self._drag = (mode, clip.id, pos.x(), clip.start, clip.offset, clip.end)
        self.selectionChanged.emit()
        self.update()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        pos = e.position()
        if self._drag is None:
            hit = self.clip_at(pos)
            if hit:
                r = self.clip_rect(*hit)
                near = pos.x() - r.left() < EDGE or r.right() - pos.x() < EDGE
                self.setCursor(Qt.CursorShape.SizeHorCursor if near else Qt.CursorShape.OpenHandCursor)
            else:
                self.unsetCursor()
            return
        mode, cid, x0, start, _offset, end = self._drag
        delta = int((pos.x() - x0) * self.frames_per_px)
        if mode == "move":
            ti = self.track_at(pos.y())
            self.project.move_clip(
                cid, self._snap(max(0, start + delta)), ti if 0 <= ti < len(self.project.tracks) else None
            )
            if 0 <= ti < len(self.project.tracks):
                self.selected_track = ti
        elif mode == "left":
            self.project.trim_clip(cid, left=self._snap(start + delta))
        else:
            self.project.trim_clip(cid, right=self._snap(end + delta))
        self.update()

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:  # noqa: N802
        if self._drag is not None:
            self._drag = None
            self.changed.emit()

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        hit = self.clip_at(e.position())
        if hit:
            self.clipActivated.emit(hit[1].id)

    def wheelEvent(self, e: QWheelEvent) -> None:  # noqa: N802
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier or e.angleDelta().x():
            d = e.angleDelta().x() or e.angleDelta().y()
            self.view_start = max(0.0, self.view_start - d / 2 * self.frames_per_px)
            self.update()
        else:
            self.zoom(0.85 ** (e.angleDelta().y() / 120), e.position().x())
        e.accept()

    def keyPressEvent(self, e: QKeyEvent) -> None:  # noqa: N802
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.selected_clip:
            self.aboutToEdit.emit()
            self.project.delete_clip(self.selected_clip)
            self.selected_clip = None
            self.changed.emit()
            self.update()
            return
        super().keyPressEvent(e)

    # ----- painting -----
    def _tok(self, name: str, fallback: str):  # noqa: ANN202
        return qcolor(self.tokens.get(name, fallback))

    def _asset_peaks(self, asset_id: str) -> np.ndarray:
        if asset_id not in self._peaks:
            a = self.project.assets[asset_id].audio
            block = 256
            n = a.frames // block
            mono = np.abs(a.samples[: n * block]).max(axis=1)
            self._peaks[asset_id] = mono.reshape(n, block).max(axis=1) if n else np.zeros(1)
        return self._peaks[asset_id]

    def paintEvent(self, _e: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), self._tok("bg", "#121418"))
        proj = self.project
        beat = proj.beat_frames()
        per_bar = proj.time_signature[0]
        # ruler and grid
        p.fillRect(QRectF(0, 0, w, RULER_H), self._tok("surface", "#1a1d23"))
        bar_px = beat * per_bar / self.frames_per_px
        every = max(1, int(np.ceil(60 / max(bar_px, 1e-6))))
        first_bar = int(self.view_start // (beat * per_bar))
        grid = self._tok("beat_grid", "rgba(255,255,255,0.08)")
        bar_i = first_bar
        while True:
            f = bar_i * beat * per_bar
            x = self.frame_to_x(f)
            if x > w:
                break
            if x >= HEADER_W:
                p.setPen(QPen(grid, 1))
                p.drawLine(QPointF(x, RULER_H), QPointF(x, h))
                if bar_i % every == 0:
                    p.setPen(self._tok("text_muted", "#9aa3b2"))
                    p.drawText(QPointF(x + 3, RULER_H - 7), str(bar_i + 1))
                if beat / self.frames_per_px > 12:
                    for k in range(1, per_bar):
                        bx = self.frame_to_x(f + k * beat)
                        p.setPen(QPen(grid, 1, Qt.PenStyle.DotLine))
                        p.drawLine(QPointF(bx, RULER_H), QPointF(bx, h))
            bar_i += 1
        # tracks
        for ti, track in enumerate(proj.tracks):
            y = RULER_H + ti * TRACK_H
            lane = QRectF(HEADER_W, y, w - HEADER_W, TRACK_H)
            if ti == self.selected_track:
                sel = self._tok("selection", "rgba(124,92,255,0.12)")
                sel.setAlpha(min(sel.alpha(), 40))
                p.fillRect(lane, sel)
            p.setPen(self._tok("border", "#323844"))
            p.drawLine(QPointF(0, y + TRACK_H), QPointF(w, y + TRACK_H))
            for clip in track.clips:
                self._paint_clip(p, ti, clip, track.color)
            head = QRectF(0, y, HEADER_W, TRACK_H)
            p.fillRect(head, self._tok("surface", "#1a1d23"))
            p.fillRect(QRectF(0, y + 4, 4, TRACK_H - 8), qcolor(track.color))
            p.setPen(self._tok("text", "#e6e8ec"))
            p.drawText(QRectF(10, y + 6, HEADER_W - 16, 20), Qt.AlignmentFlag.AlignVCenter, track.name)
            for label, on, x, tok in (("M", track.mute, 8, "warning"), ("S", track.solo, 34, "success")):
                box = QRectF(x, y + 36, 22, 20)
                p.setPen(self._tok("border", "#323844"))
                p.setBrush(self._tok(tok, "#ffb547") if on else self._tok("surface_alt", "#22262e"))
                p.drawRoundedRect(box, 4, 4)
                p.setPen(self._tok("bg" if on else "text", "#e6e8ec"))
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)
            p.setPen(self._tok("text_muted", "#9aa3b2"))
            p.drawText(
                QRectF(62, y + 36, HEADER_W - 66, 20),
                Qt.AlignmentFlag.AlignVCenter,
                f"{track.volume_db:+.0f} dB",
            )
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(self._tok("border", "#323844"))
        p.drawLine(QPointF(HEADER_W, 0), QPointF(HEADER_W, h))
        # cursor and playhead
        x = self.frame_to_x(self.cursor)
        if x >= HEADER_W:
            p.setPen(QPen(self._tok("text", "#e6e8ec"), 1))
            p.drawLine(QPointF(x, 0), QPointF(x, h))
        if self.playhead is not None:
            x = self.frame_to_x(self.playhead)
            if x >= HEADER_W:
                p.setPen(QPen(self._tok("playhead", "#ffde59"), 2))
                p.drawLine(QPointF(x, 0), QPointF(x, h))
        if not proj.tracks:
            p.setPen(self._tok("text_muted", "#9aa3b2"))
            p.drawText(
                QRectF(HEADER_W, RULER_H, w - HEADER_W, h - RULER_H),
                Qt.AlignmentFlag.AlignCenter,
                "Add a track, then add the editor's audio or a file to it. "
                "Drag clips to move them, drag their edges to trim.",
            )
        p.end()

    def _paint_clip(self, p: QPainter, ti: int, clip: Clip, color: str) -> None:
        r = self.clip_rect(ti, clip)
        if r.right() < HEADER_W or r.left() > self.width():
            return
        base = qcolor(color)
        fill = qcolor(color)
        fill.setAlpha(70)
        p.setPen(
            QPen(
                self._tok("accent", "#7c5cff") if clip.id == self.selected_clip else base,
                2 if clip.id == self.selected_clip else 1,
            )
        )
        p.setBrush(fill)
        p.drawRoundedRect(r, 4, 4)
        peaks = self._asset_peaks(clip.asset)
        x0 = max(r.left(), HEADER_W)
        x1 = min(r.right(), self.width())
        mid = r.center().y()
        half = r.height() / 2 - 4
        p.setPen(base)
        step = 2
        xi = x0
        while xi < x1:
            f = clip.offset + (self.x_to_frame(xi) - clip.start)
            i = int(f // 256)
            if 0 <= i < peaks.size:
                v = float(peaks[i]) * half
                p.drawLine(QPointF(xi, mid - v), QPointF(xi, mid + v))
            xi += step
        p.setPen(self._tok("text", "#e6e8ec"))
        name = self.project.assets[clip.asset].name
        p.drawText(
            QRectF(max(r.left(), HEADER_W) + 4, r.top() + 2, max(0.0, r.width() - 8), 16),
            Qt.AlignmentFlag.AlignLeft,
            name,
        )
        p.setBrush(Qt.BrushStyle.NoBrush)
