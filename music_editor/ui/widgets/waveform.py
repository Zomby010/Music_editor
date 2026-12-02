"""Waveform and spectrogram editor view, plus the overview mini map."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QImage,
    QMouseEvent,
    QNativeGestureEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QWheelEvent,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from music_editor.core import edits
from music_editor.core.analysis import PeakCache, spectrogram_db
from music_editor.core.document import Document

RULER_H = 22


def qcolor(value: str) -> QColor:
    """Parse '#rrggbb' or 'rgba(r, g, b, a)' tokens."""
    value = value.strip()
    if value.startswith("rgba"):
        parts = [p.strip() for p in value[value.index("(") + 1 : value.rindex(")")].split(",")]
        r, g, b = (int(float(x)) for x in parts[:3])
        a = float(parts[3]) if len(parts) > 3 else 1.0
        return QColor(r, g, b, int(a * 255 if a <= 1 else a))
    return QColor(value)


def format_time(seconds: float, precise: bool = True) -> str:
    seconds = max(0.0, seconds)
    m, s = divmod(seconds, 60)
    h, m = divmod(int(m), 60)
    text = f"{h}:{m:02d}:{s:06.3f}" if h else f"{m:02d}:{s:06.3f}"
    return text if precise else text.split(".")[0]


def blank_layer(widget: QWidget) -> QPixmap:
    """A transparent pixmap the size of `widget`, sharp on high DPI screens."""
    ratio = widget.devicePixelRatioF()
    layer = QPixmap(widget.size() * ratio)
    layer.setDevicePixelRatio(ratio)
    layer.fill(Qt.GlobalColor.transparent)
    return layer


def nice_step(seconds_per_px: float, min_px: int = 80) -> float:
    target = seconds_per_px * min_px
    for step in (
        0.001,
        0.002,
        0.005,
        0.01,
        0.02,
        0.05,
        0.1,
        0.2,
        0.5,
        1,
        2,
        5,
        10,
        15,
        30,
        60,
        120,
        300,
        600,
    ):
        if step >= target:
            return step
    return 1200.0


class WaveformView(QWidget):
    selectionChanged = Signal()
    cursorMoved = Signal(int)
    viewChanged = Signal()
    slicesChanged = Signal()
    sliceClicked = Signal(int)  # index of the slice under a click while slicing

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WaveformView")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(140)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        self.grabGesture(Qt.GestureType.PinchGesture)
        self.doc: Document | None = None
        self.tokens: dict[str, str] = {}
        self.cache: PeakCache | None = None
        # The drawn waveform is kept, because redrawing it on every playhead tick starves audio playback.
        self._wave_layer: QPixmap | None = None
        self._wave_key: tuple[object, ...] = ()
        self.view_start = 0.0  # first visible frame
        self.frames_per_px = 512.0
        self.playhead: int | None = None
        self.spectrogram = False
        self.snap_zero = False
        self.bpm: float | None = None
        self.beats: list[int] = []  # beat grid (frames)
        self.downbeats: set[int] = set()
        self.snap_beats = False
        self.slices: list[int] = []  # slice start frames while the slicer is open
        self.slice_edit = False
        self._drag_slice: int | None = None
        self._spec_img: QImage | None = None
        self._spec_for: int | None = None
        self._drag_anchor: int | None = None
        self._hover_x: float | None = None
        self._fitted = True  # keep the whole file in view while resizing until the user zooms

    # ----- data -----
    def set_tokens(self, tokens: dict[str, str]) -> None:
        self.tokens = tokens
        self._spec_img = None
        self.update()

    def set_document(self, doc: Document | None) -> None:
        self.doc = doc
        self.audio_changed()
        self.zoom_fit()

    def audio_changed(self) -> None:
        self.cache = PeakCache(self.doc.audio) if self.doc else None
        self._spec_img = None
        self._clamp_view()
        self.update()

    def set_spectrogram(self, on: bool) -> None:
        self.spectrogram = on
        self.update()

    # ----- geometry -----
    @property
    def total_frames(self) -> int:
        return self.doc.audio.frames if self.doc else 0

    def frame_to_x(self, frame: float) -> float:
        return (frame - self.view_start) / self.frames_per_px

    def x_to_frame(self, x: float) -> int:
        return int(max(0, min(self.total_frames, self.view_start + x * self.frames_per_px)))

    def visible_range(self) -> tuple[float, float]:
        return self.view_start, self.view_start + self.width() * self.frames_per_px

    def _max_fpp(self) -> float:
        return max(1.0, self.total_frames / max(1, self.width()))

    def _clamp_view(self) -> None:
        self.frames_per_px = float(min(max(self.frames_per_px, 0.05), self._max_fpp() * 1.02))
        max_start = max(0.0, self.total_frames - self.width() * self.frames_per_px)
        self.view_start = float(min(max(0.0, self.view_start), max_start))

    def zoom_fit(self) -> None:
        self._fitted = True
        self.frames_per_px = self._max_fpp()
        self.view_start = 0.0
        self._clamp_view()
        self.viewChanged.emit()
        self.update()

    def zoom(self, factor: float, anchor_x: float | None = None) -> None:
        """factor < 1 zooms in. Keeps the frame under anchor_x still."""
        if not self.doc:
            return
        self._fitted = False
        ax = self.width() / 2 if anchor_x is None else anchor_x
        anchor = self.view_start + ax * self.frames_per_px
        self.frames_per_px *= factor
        self._clamp_view()
        self.view_start = anchor - ax * self.frames_per_px
        self._clamp_view()
        self.viewChanged.emit()
        self.update()

    def zoom_selection(self) -> None:
        if self.doc and not self.doc.selection.empty:
            s, e = self.doc.selection.start, self.doc.selection.end
            self._fitted = False
            self.frames_per_px = (e - s) / max(1, self.width() * 0.9)
            self.view_start = s - (e - s) * 0.05
            self._clamp_view()
            self.viewChanged.emit()
            self.update()

    def scroll_px(self, dx: float) -> None:
        if dx:
            self._fitted = False
        self.view_start += dx * self.frames_per_px
        self._clamp_view()
        self.viewChanged.emit()
        self.update()

    def center_on(self, frame: float) -> None:
        self.view_start = frame - self.width() * self.frames_per_px / 2
        self._clamp_view()
        self.viewChanged.emit()
        self.update()

    def ensure_visible(self, frame: int) -> None:
        s, e = self.visible_range()
        if frame < s or frame > e:
            self.view_start = frame - self.width() * self.frames_per_px * 0.1
            self._clamp_view()
            self.viewChanged.emit()

    def set_playhead(self, frame: int | None) -> None:
        self.playhead = frame
        if frame is not None:
            self.ensure_visible(frame)
        self.update()

    def resizeEvent(self, event: QEvent) -> None:  # noqa: N802
        if self._fitted:
            self.frames_per_px = self._max_fpp()
            self.view_start = 0.0
        self._clamp_view()
        super().resizeEvent(event)  # type: ignore[arg-type]

    # ----- input -----
    def set_beats(self, beats: list[int], downbeats: list[int] | None = None) -> None:
        self.beats = list(beats)
        self.downbeats = set(downbeats or [])
        self.update()

    def set_slices(self, slices: list[int], editable: bool = True) -> None:
        self.slices = sorted(set(slices))
        self.slice_edit = editable and bool(slices)
        self.update()

    def _slice_at(self, x: float) -> int | None:
        for i, f in enumerate(self.slices):
            if f > 0 and abs(self.frame_to_x(f) - x) <= 4:
                return i
        return None

    def _snap(self, frame: int) -> int:
        if self.snap_beats and len(self.beats) > 1:
            from music_editor.core.beats import snap

            return snap(frame, self.beats, 4)
        if self.snap_zero and self.doc:
            return edits.nearest_zero_crossing(
                self.doc.audio, frame, search=int(max(64, self.frames_per_px * 4))
            )
        return frame

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self.doc:
            return
        x = event.position().x()
        if self.slice_edit:
            hit = self._slice_at(x)
            if event.button() == Qt.MouseButton.RightButton and hit is not None:
                del self.slices[hit]
                self.slicesChanged.emit()
                self.update()
                return
            if event.button() == Qt.MouseButton.LeftButton and hit is not None:
                self._drag_slice = hit
                return
            if (
                event.button() == Qt.MouseButton.LeftButton
                and event.modifiers() & Qt.KeyboardModifier.AltModifier
            ):
                f = self.x_to_frame(x)
                idx = max(0, sum(1 for s in self.slices if s <= f) - 1)
                self.sliceClicked.emit(idx)
        if event.button() != Qt.MouseButton.LeftButton:
            return
        frame = self._snap(self.x_to_frame(x))
        sel = self.doc.selection
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            anchor = sel.start if not sel.empty and abs(frame - sel.start) > abs(frame - sel.end) else sel.end
            if sel.empty:
                anchor = self.doc.cursor
            self._drag_anchor = anchor
            self.doc.set_selection(anchor, frame)
        else:
            self._drag_anchor = frame
            self.doc.cursor = frame
            self.doc.set_selection(frame, frame)
            self.cursorMoved.emit(frame)
        self.selectionChanged.emit()
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._hover_x = event.position().x()
        if self._drag_slice is not None and self.doc:
            f = self._snap(self.x_to_frame(self._hover_x))
            lo = self.slices[self._drag_slice - 1] + 1 if self._drag_slice > 0 else 1
            hi = (
                self.slices[self._drag_slice + 1] - 1
                if self._drag_slice + 1 < len(self.slices)
                else self.total_frames - 1
            )
            self.slices[self._drag_slice] = int(min(max(f, lo), hi))
            self.update()
            return
        if self.slice_edit and self._slice_at(self._hover_x) is not None:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.unsetCursor()
        if self.doc and self._drag_anchor is not None and event.buttons() & Qt.MouseButton.LeftButton:
            x = event.position().x()
            if x < 0:
                self.scroll_px(x / 4)
            elif x > self.width():
                self.scroll_px((x - self.width()) / 4)
            frame = self._snap(self.x_to_frame(x))
            self.doc.set_selection(self._drag_anchor, frame)
            self.selectionChanged.emit()
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_anchor = None
        if self._drag_slice is not None:
            self._drag_slice = None
            self.slicesChanged.emit()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        """Double click selects the region under the mouse, or everything."""
        if not self.doc:
            return
        frame = self.x_to_frame(event.position().x())
        if self.slice_edit:
            self.slices = sorted({*self.slices, self._snap(frame)})
            self.slicesChanged.emit()
            self.update()
            return
        for r in self.doc.regions:
            if r.start <= frame <= r.end:
                self.doc.set_selection(r.start, r.end)
                break
        else:
            self.doc.select_all()
        self.selectionChanged.emit()
        self.update()

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hover_x = None
        self.update()

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        pixel = event.pixelDelta()
        angle = event.angleDelta()
        mods = event.modifiers()
        horizontal = angle.x() if angle.x() else pixel.x()
        if horizontal and not mods:
            # Two finger sideways swipe on a touchpad scrolls.
            self.scroll_px(-(pixel.x() if pixel.x() else angle.x() / 4))
        elif mods & Qt.KeyboardModifier.ShiftModifier:
            delta = angle.y() or angle.x() or pixel.y()
            self.scroll_px(-delta / 2)
        else:
            delta = angle.y() if angle.y() else pixel.y() * 4
            if delta:
                self.zoom(0.85 ** (delta / 120), event.position().x())
        event.accept()

    def event(self, ev: QEvent) -> bool:
        if isinstance(ev, QNativeGestureEvent) and ev.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            self.zoom(1 / (1 + ev.value()), ev.position().x())
            return True
        return super().event(ev)

    # ----- painting -----
    def _tok(self, name: str, fallback: str) -> QColor:
        return qcolor(self.tokens.get(name, fallback))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), self._tok("bg", "#121418"))
        if not self.doc or not self.cache:
            p.setPen(self._tok("text_muted", "#9aa3b2"))
            p.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Drop an audio or video file here, or press Ctrl+O to open, Ctrl+D to download a link",
            )
            return
        self._paint_ruler(p, w)
        body = QRectF(0, RULER_H, w, h - RULER_H)
        self._paint_regions(p, body)
        if self.spectrogram:
            self._paint_spectrogram(p, body)
        else:
            p.drawPixmap(0, 0, self._wave_pixmap(body))
        self._paint_beats(p, body)
        self._paint_slices(p, body)
        self._paint_selection(p, body)
        self._paint_markers(p, body)
        self._paint_cursor_and_playhead(p, h)
        p.end()

    def _paint_ruler(self, p: QPainter, w: int) -> None:
        rate = self.doc.audio.sample_rate if self.doc else 48_000
        p.fillRect(QRectF(0, 0, w, RULER_H), self._tok("surface", "#1a1d23"))
        p.setPen(self._tok("border", "#323844"))
        p.drawLine(0, RULER_H - 1, w, RULER_H - 1)
        step = nice_step(self.frames_per_px / rate)
        start_s = self.view_start / rate
        first = math.floor(start_s / step) * step
        p.setPen(self._tok("text_muted", "#9aa3b2"))
        font = p.font()
        font.setPointSizeF(max(7.0, font.pointSizeF() * 0.85))
        p.setFont(font)
        t = first
        end_s = (self.view_start + w * self.frames_per_px) / rate
        grid = self._tok("beat_grid", "rgba(255,255,255,0.08)")
        while t <= end_s + step:
            x = self.frame_to_x(t * rate)
            p.setPen(self._tok("text_muted", "#9aa3b2"))
            p.drawLine(QPointF(x, RULER_H - 6), QPointF(x, RULER_H - 1))
            label = format_time(t, precise=step < 1)
            if step >= 1:
                label = label.split(".")[0]
            p.drawText(QPointF(x + 3, RULER_H - 8), label)
            p.setPen(grid)
            p.drawLine(QPointF(x, RULER_H), QPointF(x, self.height()))
            t += step

    def _wave_pixmap(self, body: QRectF) -> QPixmap:
        assert self.doc is not None
        sel = self.doc.selection
        key = (
            self.cache,
            self.view_start,
            self.frames_per_px,
            self.width(),
            self.height(),
            self.devicePixelRatioF(),
            sel.start,
            sel.end,
            tuple(self.tokens.items()),
        )
        if self._wave_layer is None or key != self._wave_key:
            self._wave_layer = blank_layer(self)
            painter = QPainter(self._wave_layer)
            self._paint_wave(painter, body)
            painter.end()
            self._wave_key = key
        return self._wave_layer

    def _paint_wave(self, p: QPainter, body: QRectF) -> None:
        assert self.cache is not None and self.doc is not None
        w = int(body.width())
        s, e = self.visible_range()
        mins, maxs = self.cache.columns(s, e, w)
        channels = mins.shape[1]
        lane_h = body.height() / channels
        wave = self._tok("waveform", "#4fc3f7")
        sel_col = self._tok("waveform_selected", "#ffffff")
        sel = self.doc.selection
        sx0, sx1 = self.frame_to_x(sel.start), self.frame_to_x(sel.end)
        for c in range(channels):
            top = body.top() + c * lane_h
            mid = top + lane_h / 2
            amp = lane_h / 2 * 0.92
            p.setPen(self._tok("border", "#323844"))
            p.drawLine(QPointF(0, mid), QPointF(w, mid))
            if c:
                p.drawLine(QPointF(0, top), QPointF(w, top))
            lo = mins[:, c]
            hi = maxs[:, c]
            ok = ~np.isnan(lo)
            xs = np.nonzero(ok)[0]
            if xs.size == 0:
                continue
            if self.frames_per_px < 2:
                # Zoomed in to individual samples: draw a line through the samples.
                p.setPen(QPen(wave, 1.4))
                path = QPainterPath()
                start = int(max(0, math.floor(s)))
                end = int(min(self.total_frames, math.ceil(e) + 1))
                ys = self.doc.audio.samples[start:end, c]
                for i, v in enumerate(ys):
                    pt = QPointF(self.frame_to_x(start + i), mid - float(v) * amp)
                    path.moveTo(pt) if i == 0 else path.lineTo(pt)
                p.drawPath(path)
                if self.frames_per_px < 0.25:
                    p.setBrush(wave)
                    for i, v in enumerate(ys):
                        p.drawEllipse(QPointF(self.frame_to_x(start + i), mid - float(v) * amp), 2.5, 2.5)
                continue
            y_top = mid - np.clip(hi, -1, 1) * amp
            y_bot = mid - np.clip(lo, -1, 1) * amp
            for x in xs:
                in_sel = not sel.empty and sx0 <= x <= sx1
                p.setPen(sel_col if in_sel else wave)
                y0, y1 = float(y_top[x]), float(y_bot[x])
                if y1 - y0 < 1:
                    y1 = y0 + 1
                p.drawLine(QPointF(x + 0.5, y0), QPointF(x + 0.5, y1))

    def _paint_spectrogram(self, p: QPainter, body: QRectF) -> None:
        assert self.doc is not None
        if self._spec_img is None or self._spec_for != id(self.doc.audio):
            spec = spectrogram_db(self.doc.audio, n_fft=1024, hop=256)
            # Keep frequency resolution sane for drawing: up to 256 rows, log spaced.
            bins = spec.shape[0]
            rows = np.unique(np.geomspace(1, bins - 1, 256).astype(int))
            spec = spec[rows][::-1]
            norm = ((spec + 90) / 90).clip(0, 1)
            colors = _spectro_palette()
            rgb = colors[(norm * 255).astype(np.uint8)]
            rgba = np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)])
            rgba = np.ascontiguousarray(rgba)
            img = QImage(
                rgba.data, rgba.shape[1], rgba.shape[0], rgba.shape[1] * 4, QImage.Format.Format_RGBA8888
            )
            self._spec_img = img.copy()
            self._spec_for = id(self.doc.audio)
        img = self._spec_img
        hop = 256
        s, e = self.visible_range()
        src = QRectF(s / hop, 0, (e - s) / hop, img.height())
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.drawImage(body, img, src)

    def _paint_regions(self, p: QPainter, body: QRectF) -> None:
        assert self.doc is not None
        color = self._tok("region", "rgba(61,220,151,0.18)")
        p.setPen(Qt.PenStyle.NoPen)
        for r in self.doc.regions:
            x0, x1 = self.frame_to_x(r.start), self.frame_to_x(r.end)
            if x1 < 0 or x0 > body.width():
                continue
            p.fillRect(QRectF(x0, body.top(), x1 - x0, body.height()), color)
            p.setPen(self._tok("success", "#3ddc97"))
            p.drawText(QPointF(x0 + 4, body.top() + 14), r.name)
            p.setPen(Qt.PenStyle.NoPen)

    def _paint_beats(self, p: QPainter, body: QRectF) -> None:
        if not self.beats:
            return
        lo, hi = self.visible_range()
        step = (self.beats[-1] - self.beats[0]) / max(1, len(self.beats) - 1)
        if step / self.frames_per_px < 6:  # too dense to be useful
            return
        color = self._tok("beat_grid", "rgba(255,255,255,0.08)")
        strong = QColor(color)
        strong.setAlpha(min(255, color.alpha() * 3))
        for b in self.beats:
            if lo <= b <= hi:
                x = self.frame_to_x(b)
                p.setPen(QPen(strong if b in self.downbeats else color, 1))
                p.drawLine(QPointF(x, body.top()), QPointF(x, body.bottom()))

    def _paint_slices(self, p: QPainter, body: QRectF) -> None:
        if not self.slices:
            return
        pen = QPen(self._tok("accent", "#7c5cff"), 1.5, Qt.PenStyle.DashLine)
        for i, f in enumerate(self.slices):
            x = self.frame_to_x(f)
            if -2 <= x <= body.width() + 2:
                p.setPen(pen)
                p.drawLine(QPointF(x, body.top()), QPointF(x, body.bottom()))
                p.setPen(self._tok("accent", "#7c5cff"))
                p.drawText(QPointF(x + 3, body.bottom() - 4), str(i + 1))

    def _paint_selection(self, p: QPainter, body: QRectF) -> None:
        assert self.doc is not None
        sel = self.doc.selection
        if sel.empty:
            return
        x0, x1 = self.frame_to_x(sel.start), self.frame_to_x(sel.end)
        p.fillRect(
            QRectF(x0, body.top(), max(1.0, x1 - x0), body.height()),
            self._tok("selection", "rgba(124,92,255,0.28)"),
        )
        p.setPen(QPen(self._tok("accent", "#7c5cff"), 1))
        p.drawLine(QPointF(x0, body.top()), QPointF(x0, body.bottom()))
        p.drawLine(QPointF(x1, body.top()), QPointF(x1, body.bottom()))

    def _paint_markers(self, p: QPainter, body: QRectF) -> None:
        assert self.doc is not None
        color = self._tok("marker", "#ffb547")
        for m in self.doc.markers:
            x = self.frame_to_x(m.frame)
            if 0 <= x <= body.width():
                p.setPen(QPen(color, 1, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(x, 0), QPointF(x, body.bottom()))
                p.setPen(color)
                p.setBrush(color)
                tri = QPainterPath()
                tri.moveTo(x - 5, 0)
                tri.lineTo(x + 5, 0)
                tri.lineTo(x, 8)
                tri.closeSubpath()
                p.drawPath(tri)
                p.drawText(QPointF(x + 6, RULER_H + 12), m.name)

    def _paint_cursor_and_playhead(self, p: QPainter, h: int) -> None:
        assert self.doc is not None
        x = self.frame_to_x(self.doc.cursor)
        p.setPen(QPen(self._tok("text", "#e6e8ec"), 1))
        p.drawLine(QPointF(x, RULER_H), QPointF(x, h))
        if self.playhead is not None:
            px = self.frame_to_x(self.playhead)
            p.setPen(QPen(self._tok("playhead", "#ffde59"), 2))
            p.drawLine(QPointF(px, 0), QPointF(px, h))
        if self._hover_x is not None and self._drag_anchor is None:
            p.setPen(QPen(self._tok("text_muted", "#9aa3b2"), 1, Qt.PenStyle.DotLine))
            p.drawLine(QPointF(self._hover_x, RULER_H), QPointF(self._hover_x, h))


_PALETTE: np.ndarray | None = None


def _spectro_palette() -> np.ndarray:
    """256 colour map from dark blue through purple and orange to yellow (like 'magma')."""
    global _PALETTE
    if _PALETTE is None:
        stops = np.array(
            [
                [0, 0, 4],
                [40, 11, 84],
                [101, 21, 110],
                [159, 42, 99],
                [212, 72, 66],
                [245, 125, 21],
                [250, 193, 39],
                [252, 255, 164],
            ],
            dtype=np.float64,
        )
        xs = np.linspace(0, 1, len(stops))
        t = np.linspace(0, 1, 256)
        _PALETTE = np.stack([np.interp(t, xs, stops[:, i]) for i in range(3)], axis=1).astype(np.uint8)
    return _PALETTE


class OverviewStrip(QWidget):
    """Whole file mini map. Shows the visible window; click or drag to move the view."""

    def __init__(self, view: WaveformView, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("OverviewStrip")
        self.view = view
        self._wave_layer: QPixmap | None = None
        self._wave_key: tuple[object, ...] = ()
        self.setFixedHeight(36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        view.viewChanged.connect(self.update)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._move(event.position().x())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._move(event.position().x())

    def _move(self, x: float) -> None:
        total = self.view.total_frames
        if total:
            self.view.center_on(x / max(1, self.width()) * total)
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        v = self.view
        p.fillRect(self.rect(), qcolor(v.tokens.get("surface", "#1a1d23")))
        if not v.cache or not v.total_frames:
            return
        w, h = self.width(), self.height()
        color = v.tokens.get("text_muted", "#9aa3b2")
        key = (v.cache, w, h, self.devicePixelRatioF(), color)
        if self._wave_layer is None or key != self._wave_key:
            self._wave_layer = blank_layer(self)
            painter = QPainter(self._wave_layer)
            mins, maxs = v.cache.columns(0, v.total_frames, w)
            lo, hi = np.nanmin(mins, axis=1), np.nanmax(maxs, axis=1)
            painter.setPen(qcolor(color))
            mid = h / 2
            for x in range(w):
                if not np.isnan(lo[x]):
                    painter.drawLine(QPointF(x, mid - hi[x] * mid * 0.9), QPointF(x, mid - lo[x] * mid * 0.9))
            painter.end()
            self._wave_key = key
        p.drawPixmap(0, 0, self._wave_layer)
        s, e = v.visible_range()
        x0, x1 = s / v.total_frames * w, min(e, v.total_frames) / v.total_frames * w
        accent = qcolor(v.tokens.get("accent", "#7c5cff"))
        fill = QColor(accent)
        fill.setAlpha(50)
        p.fillRect(QRectF(x0, 0, max(3.0, x1 - x0), h), fill)
        p.setPen(QPen(accent, 1))
        p.drawRect(QRectF(x0, 0.5, max(3.0, x1 - x0), h - 1))
        if v.playhead is not None:
            px = v.playhead / v.total_frames * w
            p.setPen(QPen(qcolor(v.tokens.get("playhead", "#ffde59")), 1))
            p.drawLine(QPointF(px, 0), QPointF(px, h))
