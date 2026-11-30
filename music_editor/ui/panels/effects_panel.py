"""Effects rack: build a chain of effects, preview it, compare A/B, apply it, save it as a preset."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from music_editor.core import dsp, presets


class ParamControl(QWidget):
    """A slider and a number box kept in sync, or a drop-down for choices."""

    changed = Signal(str, float)

    def __init__(self, param: dsp.Param, value: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.param = param
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        label = QLabel(param.label)
        label.setProperty("role", "muted")
        label.setMinimumWidth(70)
        lay.addWidget(label)
        if param.choices:
            self.combo = QComboBox()
            self.combo.addItems(list(param.choices))
            self.combo.setCurrentIndex(int(value))
            self.combo.currentIndexChanged.connect(lambda i: self.changed.emit(param.name, float(i)))
            lay.addWidget(self.combo, 1)
            return
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.box = QDoubleSpinBox()
        self.box.setRange(param.lo, param.hi)
        span = param.hi - param.lo
        self.box.setDecimals(0 if span >= 100 and float(param.default).is_integer() else 2)
        self.box.setSingleStep(span / 100)
        if param.unit:
            self.box.setSuffix(f" {param.unit}")
        self.box.setValue(value)
        self.slider.setValue(self._to_slider(value))
        self.slider.valueChanged.connect(lambda v: self.box.setValue(self._from_slider(v)))
        self.box.valueChanged.connect(self._box_changed)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.box)

    def _to_slider(self, v: float) -> int:
        p = self.param
        return int(round((v - p.lo) / (p.hi - p.lo or 1) * 1000))

    def _from_slider(self, s: int) -> float:
        p = self.param
        return p.lo + (p.hi - p.lo) * s / 1000

    def _box_changed(self, v: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(self._to_slider(v))
        self.slider.blockSignals(False)
        self.changed.emit(self.param.name, float(v))


class EffectCard(QFrame):
    removed = Signal(object)
    moved = Signal(object, int)
    changed = Signal()

    def __init__(self, effect: dsp.Effect, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.effect = effect
        self.setProperty("role", "card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)
        head = QHBoxLayout()
        self.on = QCheckBox(effect.label)
        self.on.setChecked(not effect.bypass)
        self.on.setToolTip("Untick to bypass this effect")
        self.on.toggled.connect(self._toggle)
        head.addWidget(self.on, 1)
        for text, tip, delta in (("▲", "Move up", -1), ("▼", "Move down", 1)):
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, d=delta: self.moved.emit(self, d))
            head.addWidget(b)
        rm = QToolButton()
        rm.setText("✕")
        rm.setToolTip("Remove this effect")
        rm.clicked.connect(lambda: self.removed.emit(self))
        head.addWidget(rm)
        lay.addLayout(head)
        info = dsp.EFFECTS.get(effect.kind)
        if effect.kind == "vst3":
            path = QLabel(Path(effect.path).name or "No plugin file")
            path.setProperty("role", "muted")
            path.setToolTip(effect.path)
            lay.addWidget(path)
        for param in info.params if info else ():
            ctl = ParamControl(param, effect.value(param.name))
            ctl.changed.connect(self._param)
            lay.addWidget(ctl)

    def _toggle(self, on: bool) -> None:
        self.effect.bypass = not on
        self.changed.emit()

    def _param(self, name: str, value: float) -> None:
        self.effect.params[name] = value
        self.changed.emit()


class EffectsPanel(QWidget):
    previewRequested = Signal(object)  # list[Effect]
    stopRequested = Signal()
    applyRequested = Signal(object)
    abChanged = Signal(bool)  # True = hear the original (B)
    presetsChanged = Signal()
    targetChanged = Signal(str)

    TARGETS = (
        ("editor", "Editor selection (bake in)"),
        ("clip", "Selected timeline clip"),
        ("track", "Selected timeline track"),
        ("master", "Timeline master"),
    )

    def __init__(self, preset_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "panel")
        self.preset_dir = preset_dir
        self.chain: list[dsp.Effect] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        top = QGridLayout()
        self.target = QComboBox()
        for key, label in self.TARGETS:
            self.target.addItem(label, key)
        self.target.setToolTip(
            "Where the chain goes. On the timeline it stays editable (non destructive); in the editor Apply "
            "bakes it into the audio."
        )
        self.target.currentIndexChanged.connect(lambda _i: self._target_changed())
        top.addWidget(self.target, 2, 0, 1, 2)
        self.preset = QComboBox()
        self.preset.setToolTip("Load a preset chain (the viral styles are at the top)")
        self.preset.activated.connect(self._load_preset)
        top.addWidget(self.preset, 0, 0, 1, 2)
        self.add_btn = QPushButton("Add effect")
        self.add_btn.setMenu(self._effect_menu())
        top.addWidget(self.add_btn, 1, 0)
        self.save_btn = QPushButton("Save preset...")
        self.save_btn.clicked.connect(self._save_preset)
        top.addWidget(self.save_btn, 1, 1)
        outer.addLayout(top)
        self.hint = QLabel("Pick a preset or add effects. They apply to the selection, or the whole file.")
        self.hint.setWordWrap(True)
        self.hint.setProperty("role", "muted")
        outer.addWidget(self.hint)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setProperty("role", "panel")
        self.cards = QVBoxLayout(inner)
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.cards.setSpacing(6)
        self.cards.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        bottom = QGridLayout()
        self.preview_btn = QPushButton("Preview")
        self.preview_btn.setProperty("variant", "primary")
        self.preview_btn.setToolTip("Render the chain on the selection and play it (the file is not changed)")
        self.preview_btn.clicked.connect(lambda: self.previewRequested.emit(self.chain))
        self.ab_btn = QPushButton("A/B")
        self.ab_btn.setCheckable(True)
        self.ab_btn.setToolTip("Switch between the processed (A) and original (B) sound while previewing")
        self.ab_btn.toggled.connect(self.abChanged.emit)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.stopRequested.emit)
        self.apply_btn = QPushButton("Apply")
        self.apply_btn.setToolTip("Bake the chain into the audio (undo with Ctrl+Z)")
        self.apply_btn.clicked.connect(lambda: self.applyRequested.emit(self.chain))
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(lambda: self.set_chain([]))
        bottom.addWidget(self.preview_btn, 0, 0, 1, 2)
        bottom.addWidget(self.ab_btn, 0, 2)
        bottom.addWidget(self.apply_btn, 1, 0)
        bottom.addWidget(self.stop_btn, 1, 1)
        bottom.addWidget(self.clear_btn, 1, 2)
        outer.addLayout(bottom)
        self.refresh_presets()
        self._update_buttons()

    @property
    def target_key(self) -> str:
        return str(self.target.currentData())

    def _target_changed(self) -> None:
        editor = self.target_key == "editor"
        self.apply_btn.setText("Apply" if editor else "Set on " + self.target_key)
        self.targetChanged.emit(self.target_key)

    # ----- menus and presets -----
    def _effect_menu(self) -> QMenu:
        menu = QMenu(self)
        groups: dict[str, QMenu] = {}
        for info in dsp.EFFECTS.values():
            if info.kind == "vst3":
                continue
            sub = groups.get(info.group) or menu.addMenu(info.group)
            groups[info.group] = sub
            sub.addAction(info.label, lambda k=info.kind: self.add(dsp.make(k)))
        menu.addSeparator()
        menu.addAction("VST3 plugin (experimental)...", self._add_vst3)
        return menu

    def _add_vst3(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a VST3 plugin", "", "VST3 plugins (*.vst3);;All files (*)"
        )
        if path:
            self.add(dsp.Effect("vst3", path=path))

    def refresh_presets(self) -> None:
        self.preset.blockSignals(True)
        self.preset.clear()
        self.preset.addItem("Presets...")
        self.preset.insertSeparator(1)
        for name in presets.VIRAL:
            self.preset.addItem(name, ("viral", name))
        user = presets.load_presets(self.preset_dir)
        if user:
            self.preset.insertSeparator(self.preset.count())
            for name in user:
                self.preset.addItem(f"★ {name}", ("user", name))
        self.preset.blockSignals(False)

    def _load_preset(self, index: int) -> None:
        data = self.preset.itemData(index)
        if not data:
            return
        kind, name = data
        chain = (
            presets.VIRAL[name] if kind == "viral" else presets.load_presets(self.preset_dir).get(name, [])
        )
        self.set_chain([dsp.Effect(e.kind, dict(e.params), e.bypass, e.path) for e in chain])
        self.hint.setText(f"Loaded “{name}”. Tweak it, then Preview or Apply.")
        self.preset.setCurrentIndex(0)

    def _save_preset(self) -> None:
        if not self.chain:
            return
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:")
        if ok and name.strip():
            presets.save_preset(self.preset_dir, name.strip(), self.chain)
            self.refresh_presets()
            self.presetsChanged.emit()

    # ----- chain editing -----
    def set_chain(self, chain: list[dsp.Effect]) -> None:
        self.chain = list(chain)
        self._rebuild()

    def add(self, effect: dsp.Effect) -> None:
        self.chain.append(effect)
        self._rebuild()

    def _rebuild(self) -> None:
        while self.cards.count() > 1:
            item = self.cards.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()
        for e in self.chain:
            card = EffectCard(e)
            card.removed.connect(self._remove)
            card.moved.connect(self._move)
            self.cards.insertWidget(self.cards.count() - 1, card)
        self._update_buttons()

    def _remove(self, card: EffectCard) -> None:
        self.chain.remove(card.effect)
        self._rebuild()

    def _move(self, card: EffectCard, delta: int) -> None:
        i = self.chain.index(card.effect)
        j = max(0, min(len(self.chain) - 1, i + delta))
        if i != j:
            self.chain.insert(j, self.chain.pop(i))
            self._rebuild()

    def _update_buttons(self) -> None:
        has = bool(self.chain)
        for b in (self.preview_btn, self.apply_btn, self.save_btn, self.clear_btn, self.ab_btn):
            b.setEnabled(has)
