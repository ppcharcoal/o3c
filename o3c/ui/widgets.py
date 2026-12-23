"""Look of the window, and the small widgets the pages share."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import (QColorDialog, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget)

from .. import keys
from .. import protocol as p

ACCENT = "#ffb454"
STYLE = """
* { font-size: 14px; color: #e8e6e1; }
QWidget#root, QScrollArea, QScrollArea > QWidget > QWidget, QDialog, QMessageBox { background: #15171c; }
QScrollArea { border: 0; }
QLabel { background: transparent; }
QLabel[role=title] { font-size: 19px; font-weight: 700; }
QLabel[role=head] { font-size: 15px; font-weight: 700; }
QLabel[role=dim] { color: #9a9da6; }
QFrame[role=card] { background: #1d2027; border-radius: 12px; }
QFrame[role=bar] { background: #2b2618; border-radius: 12px; }
QPushButton { background: #2a2e37; border: 1px solid #363b46; border-radius: 8px; padding: 8px 14px; }
QPushButton:hover { background: #343945; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QSpinBox:focus { border-color: #ffb454; }
QPushButton:disabled { color: #666a74; background: #20232a; }
QPushButton:checked { background: #ffb454; color: #15171c; border-color: #ffb454; }
QPushButton[role=main] { background: #ffb454; color: #15171c; border-color: #ffb454; font-weight: 700; }
QPushButton[role=main]:hover { background: #ffc677; }
QPushButton[role=main]:disabled { background: #4a402e; color: #15171c; border-color: #4a402e; }
QPushButton[role=nav] { background: transparent; border: 0; border-radius: 8px; padding: 9px 12px; color: #b5b8c0; }
QPushButton[role=nav]:hover { background: #22252d; }
QPushButton[role=nav]:checked { background: #2a2e37; color: #ffb454; }
QComboBox, QLineEdit, QSpinBox { background: #14161a; border: 1px solid #363b46; border-radius: 8px; padding: 7px 10px; }
QComboBox QAbstractItemView { background: #1d2027; selection-background-color: #3a3f4b; border: 1px solid #363b46; }
QListWidget { background: #14161a; border: 1px solid #363b46; border-radius: 8px; padding: 4px; }
QListWidget::item { padding: 7px; border-radius: 6px; }
QListWidget::item:selected { background: #3a3f4b; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 17px; height: 17px; border-radius: 5px; border: 1px solid #4a505d; background: #14161a; }
QCheckBox::indicator:checked { background: #ffb454; border-color: #ffb454; }
QCheckBox:focus { color: #ffb454; }
QSlider::groove:horizontal { height: 5px; border-radius: 2px; background: #363b46; }
QSlider::sub-page:horizontal { background: #ffb454; border-radius: 2px; }
QSlider::handle:horizontal { width: 17px; height: 17px; margin: -6px 0; border-radius: 8px; background: #e8e6e1; }
QSlider::handle:horizontal:focus { background: #ffb454; }
QScrollBar:vertical { background: transparent; width: 10px; }
QScrollBar::handle:vertical { background: #363b46; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""


def label(text: str, role: str = "", wrap: bool = True) -> QLabel:
    w = QLabel(text)
    w.setWordWrap(wrap)
    if role:
        w.setProperty("role", role)
    return w


def button(text: str, on_click, role: str = "") -> QPushButton:
    b = QPushButton(text)
    if role:
        b.setProperty("role", role)
    b.clicked.connect(lambda *_: on_click())
    return b


def row(*items, stretch: bool = True) -> QHBoxLayout:
    box = QHBoxLayout()
    box.setSpacing(8)
    for item in items:
        box.addWidget(item) if isinstance(item, QWidget) else box.addLayout(item)
    if stretch:
        box.addStretch(1)
    return box


class Card(QFrame):
    def __init__(self, title: str = "", hint: str = ""):
        super().__init__()
        self.setProperty("role", "card")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(16, 14, 16, 16)
        self.box.setSpacing(10)
        if title:
            self.box.addWidget(label(title, "head"))
        if hint:
            self.box.addWidget(label(hint, "dim"))

    def add(self, item):
        self.box.addWidget(item) if isinstance(item, QWidget) else self.box.addLayout(item)
        return item


class Choice(QWidget):
    """A few buttons of which one is on."""
    picked = Signal(object)

    def __init__(self, options: dict, per_row: int = 4):
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.buttons = {}
        for i, (value, text) in enumerate(options.items()):
            b = QPushButton(text)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, v=value: self._click(v))
            grid.addWidget(b, i // per_row, i % per_row)
            self.buttons[value] = b

    def _click(self, value):
        self.set(value)
        self.picked.emit(value)

    def set(self, value):
        for v, b in self.buttons.items():
            b.setChecked(v == value)


class Slider(QWidget):
    """Slider with a name and a readable value. `changed` only fires for the user."""
    changed = Signal(int)

    def __init__(self, name: str, low: int, high: int, fmt=str, step: int = 1):
        super().__init__()
        self.fmt = fmt
        self.step = step
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(4)
        self.value_label = label("", "dim", wrap=False)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(low // step, high // step)
        self.slider.setAccessibleName(name)
        grid.addWidget(label(name, wrap=False), 0, 0)
        grid.addWidget(self.value_label, 0, 1, Qt.AlignmentFlag.AlignRight)
        grid.addWidget(self.slider, 1, 0, 1, 2)
        self.slider.valueChanged.connect(self._moved)

    def _moved(self, v: int):
        self.value_label.setText(self.fmt(v * self.step))
        self.changed.emit(v * self.step)

    def set(self, value: int):
        self.slider.blockSignals(True)
        self.slider.setValue(round(value / self.step))
        self.slider.blockSignals(False)
        self.value_label.setText(self.fmt(value))

    def value(self) -> int:
        return self.slider.value() * self.step

    def wheelEvent(self, event):
        event.ignore()


class Combo(QComboBox):
    """Combo box over a {value: text} dict that ignores the scroll wheel."""
    picked = Signal(object)

    def __init__(self, options: dict):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for value, text in options.items():
            self.addItem(text, value)
        self.activated.connect(lambda i: self.picked.emit(self.itemData(i)))

    def set(self, value):
        for i in range(self.count()):
            if self.itemData(i) == value:
                self.setCurrentIndex(i)
                return
        self.addItem(f"Other ({value})", value)
        self.setCurrentIndex(self.count() - 1)

    def value(self):
        return self.currentData()

    def wheelEvent(self, event):
        event.ignore()


class ColorButton(QPushButton):
    picked = Signal(tuple)

    def __init__(self, title: str = "Colour"):
        super().__init__(title)
        self.color = (255, 255, 255)
        self.clicked.connect(self._choose)

    def set(self, color):
        self.color = tuple(color)
        c = QColor(*self.color)
        ink = "#15171c" if c.lightness() > 130 else "#ffffff"
        self.setStyleSheet(f"background: {c.name()}; color: {ink}; font-weight: 700;")
        self.setText(c.name())

    def _choose(self):
        dialog = QColorDialog(QColor(*self.color), self)
        dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog)
        dialog.currentColorChanged.connect(self._preview)
        before = self.color
        if not dialog.exec():
            self.set(before)
            self.picked.emit(before)

    def _preview(self, c: QColor):
        self.set((c.red(), c.green(), c.blue()))
        self.picked.emit(self.color)


class Later(QTimer):
    """Runs a function once things stop changing for a moment."""

    def __init__(self, ms: int, fn):
        super().__init__()
        self.setSingleShot(True)
        self.setInterval(ms)
        self.timeout.connect(fn)


class ScreenView(QWidget):
    """The 160x80 screen, enlarged. Accepts dropped files; drag moves the picture."""
    dropped = Signal(str)
    moved = Signal(float, float)

    def __init__(self):
        super().__init__()
        self.image: QImage | None = None
        self.message = ""
        self.drag_from: QPointF | None = None
        self.setAcceptDrops(True)
        self.setMinimumSize(240, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def resizeEvent(self, e):
        self.setFixedHeight(min(self.width(), 560) // 2 + 16)
        super().resizeEvent(e)

    def show_image(self, img):
        rgb = img.convert("RGB")
        self.image = QImage(rgb.tobytes(), rgb.width, rgb.height, rgb.width * 3,
                            QImage.Format.Format_RGB888).copy()
        self.message = ""
        self.update()

    def show_message(self, text: str):
        self.image, self.message = None, text
        self.update()

    def _rect(self) -> QRectF:
        w = min(self.width() - 16, 544, (self.height() - 16) * 2)
        return QRectF((self.width() - w) / 2, (self.height() - w / 2) / 2, w, w / 2)

    def paintEvent(self, _event):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self._rect()
        q.setPen(QPen(QColor("#363b46"), 2))
        q.setBrush(QColor("#000000"))
        q.drawRoundedRect(r.adjusted(-6, -6, 6, 6), 10, 10)
        if self.image:
            q.drawImage(r, self.image)
        else:
            q.setPen(QColor("#9a9da6"))
            q.drawText(r.adjusted(12, 8, -12, -8),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)

    def dragEnterEvent(self, e):
        if any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self.dropped.emit(u.toLocalFile())
                return

    def mousePressEvent(self, e):
        self.drag_from = e.position()

    def mouseReleaseEvent(self, _e):
        self.drag_from = None

    def mouseMoveEvent(self, e):
        if self.drag_from is not None:
            d, r = e.position() - self.drag_from, self._rect()
            self.drag_from = e.position()
            self.moved.emit(d.x() / r.width(), d.y() / r.height())


class PadView(QWidget):
    """A drawing of the keypad. Click a part to select it."""
    selected = Signal(int)

    def __init__(self, knob: bool = True):
        super().__init__()
        self.knob = knob
        self.current = 0
        self.labels = [""] * 6
        self.colors: list[tuple[int, int, int] | None] = [None] * 3
        self.held: set[int] = set()
        self.setFixedHeight(230)
        self.setMinimumWidth(300)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Keypad. Use the arrow keys to choose a key.")

    def _parts(self) -> dict[int, QRectF]:
        w = min(self.width(), 460)
        x = (self.width() - w) / 2
        size = min(104.0, (w - 56) / 3)
        gap = (w - 32 - size * 3) / 2
        parts = {i: QRectF(x + 16 + i * (size + gap), 112, size, 102) for i in range(3)}
        if self.knob:
            kx = x + w - 90
            parts |= {3: QRectF(kx - 28, 24, 56, 56), 4: QRectF(kx - 76, 32, 40, 40),
                      5: QRectF(kx + 36, 32, 40, 40)}
        return parts

    def _text(self, q, rect, text, size, color):
        f = QFont(self.font())
        f.setPixelSize(size)
        f.setBold(True)
        q.setFont(f)
        q.setPen(QColor(color))
        q.drawText(rect, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)

    def paintEvent(self, _event):
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = min(self.width(), 460)
        x = (self.width() - w) / 2
        q.setPen(QPen(QColor("#363b46"), 1.5))
        q.setBrush(QColor("#22252d"))
        q.drawRoundedRect(QRectF(x + 1, 2, w - 2, 226), 20, 20)
        screen = QRectF(x + 20, 20, 128, 64)
        q.setBrush(QColor("#0a0b0e"))
        q.drawRoundedRect(screen, 6, 6)
        self._text(q, screen, "Screen", 12, "#5d616b")
        for i, r in self._parts().items():
            on = i == self.current
            q.setPen(QPen(QColor(ACCENT if on else "#454b58"), 3 if on else 1.5))
            if i < 3:
                color = self.colors[i]
                if color is not None:
                    glow = QColor(*color)
                    q.setBrush(glow)
                    q.drawRoundedRect(r, 14, 14)
                    q.setPen(Qt.PenStyle.NoPen)
                    q.setBrush(QColor("#2a2e37"))
                    q.drawRoundedRect(r.adjusted(9, 9, -9, -9), 9, 9)
                else:
                    q.setBrush(QColor("#4a3d25" if i in self.held else "#2f343f"))
                    q.drawRoundedRect(r, 14, 14)
                self._text(q, r.adjusted(10, 8, -10, -8), self.labels[i], 13, "#e8e6e1")
            else:
                q.setBrush(QColor("#4a3d25" if i in self.held else "#3a3f4b"))
                q.drawEllipse(r)
                self._text(q, r, {3: "Press", 4: "↺", 5: "↻"}[i], 12 if i == 3 else 20, "#e8e6e1")

    def select(self, i: int):
        self.current = i
        self.update()

    def _pick(self, i: int):
        self.select(i)
        self.selected.emit(i)

    def mousePressEvent(self, e):
        for i, r in self._parts().items():
            if r.contains(e.position()):
                self._pick(i)
                return

    def keyPressEvent(self, e):
        step = {Qt.Key.Key_Right: 1, Qt.Key.Key_Left: -1}.get(e.key())
        if step:
            self._pick((self.current + step) % len(self._parts()))
        else:
            super().keyPressEvent(e)


class KeyRecorder(QPushButton):
    """Click, then press the key or shortcut you want."""
    recorded = Signal(int, int)  # modifiers, usage
    IDLE = "Record: click, then press keys"

    def __init__(self):
        super().__init__(self.IDLE)
        self.active = False
        self.mods = 0
        self.clicked.connect(self._start)

    def _start(self):
        self.active, self.mods = True, 0
        self.setText("Press the keys now…")
        self.grabKeyboard()

    def _stop(self):
        if self.active:
            self.active = False
            self.releaseKeyboard()
            self.setText(self.IDLE)

    def event(self, e):
        # Tab and shortcuts would otherwise be taken by Qt before keyPressEvent.
        if self.active and e.type() in (e.Type.KeyPress, e.Type.ShortcutOverride):
            if e.type() == e.Type.KeyPress and not e.isAutoRepeat():
                self._press(e.nativeScanCode() - 8)
            e.accept()
            return True
        return super().event(e)

    def _press(self, code: int):
        if code in keys.EVDEV_MODIFIERS:
            self.mods |= keys.EVDEV_MODIFIERS[code]
        elif code in keys.EVDEV:
            self._finish(keys.EVDEV[code])

    def keyReleaseEvent(self, e):
        if self.active and not e.isAutoRepeat() and self.mods:
            self._finish(0)  # a modifier on its own
        else:
            super().keyReleaseEvent(e)

    def _finish(self, usage: int):
        mods = self.mods
        self._stop()
        self.recorded.emit(mods, usage)

    def focusOutEvent(self, e):
        self._stop()
        super().focusOutEvent(e)

    def hideEvent(self, e):
        self._stop()
        super().hideEvent(e)


def describe(b: p.Binding, command: str = "") -> str:
    v = b.values
    if b.mode == p.MODE_KEYBOARD:
        return command or keys.shortcut_name(v[0], v[1])
    if b.mode == p.MODE_KEYBOARD3:
        return keys.shortcut_name(*v)
    if b.mode == p.MODE_MEDIA:
        return keys.MEDIA.get(v[0], f"Media {v[0]}")
    if b.mode == p.MODE_MOUSE:
        return next((n for n, m in keys.MOUSE.items() if m == v), "Mouse")
    return "Advanced"
