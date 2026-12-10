"""Application-owned controls for the profile workflow; no native menus/dialogs."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QLocale, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDoubleValidator, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .themes import OBSIDIAN_THEME, TOKENS, ThemeSpec, rgba_css


def _chevron_pixmap(color: str, *, up: bool = False) -> QPixmap:
    """Crisp 2x vector chevron for AppSelect triggers."""
    size = 12
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2.0, 2.0)
    pen = QPen(QColor(color), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    if up:
        p.drawLine(3, 7, 6, 4)
        p.drawLine(6, 4, 9, 7)
    else:
        p.drawLine(3, 5, 6, 8)
        p.drawLine(6, 8, 9, 5)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return pm


class AppInput(QLineEdit):
    """Application-styled text field with uniform control height and zero native context menu."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("profile-input")
        self.setFixedHeight(TOKENS.control_height)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

    def set_error(self, has_error: bool) -> None:
        self.setProperty("error", bool(has_error))
        self.style().unpolish(self)
        self.style().polish(self)


class AppSelect(QWidget):
    """Application-owned dropdown with embedded themed popover, search, and keyboard nav."""

    activated = Signal(int)
    currentIndexChanged = Signal(int)
    disabled_clicked = Signal()

    def __init__(self, parent: QWidget | None = None, *, searchable: bool = False) -> None:
        super().__init__(parent)
        self._items: list[tuple[str, object]] = []
        self._index: int = -1
        self._searchable = searchable
        self._popup: QFrame | None = None
        self._scroll: QScrollArea | None = None
        self._theme: ThemeSpec = OBSIDIAN_THEME
        self._ignore_next_click = False

        self.setMinimumWidth(116)
        self.setFixedHeight(TOKENS.control_height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.button = QPushButton()
        self.button.setObjectName("profile-select-button")
        self.button.setFixedHeight(TOKENS.control_height)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.button.setProperty("expanded", False)

        content = QHBoxLayout(self.button)
        content.setContentsMargins(TOKENS.space_3, 0, TOKENS.space_2 + 2, 0)
        content.setSpacing(TOKENS.space_2)

        self.text_label = QLabel("Selecionar…")
        self.text_label.setObjectName("profile-select-text")
        self.text_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.text_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self.arrow_label = QLabel()
        self.arrow_label.setObjectName("profile-select-arrow")
        self.arrow_label.setFixedSize(12, 12)
        self.arrow_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.arrow_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        content.addWidget(self.text_label, 1)
        content.addWidget(self.arrow_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.button.clicked.connect(self._on_button_clicked)
        layout.addWidget(self.button)
        self._refresh_chevron(expanded=False)

    def _refresh_chevron(self, *, expanded: bool) -> None:
        color = self._theme.text_primary if expanded else self._theme.text_muted
        self.arrow_label.setPixmap(_chevron_pixmap(color, up=expanded))
        self.button.setProperty("expanded", expanded)
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        style = control_style(theme)
        self.setStyleSheet(style)
        self._refresh_chevron(expanded=self._popup is not None)
        if self._popup is not None:
            self._popup.setStyleSheet(style)

    def setEnabled(self, enabled: bool) -> None:  # type: ignore[override]
        super().setEnabled(enabled)
        self.button.setEnabled(enabled)
        self.text_label.setProperty("disabled_state", not enabled)
        self.text_label.style().unpolish(self.text_label)
        self.text_label.style().polish(self.text_label)
        self._refresh_chevron(expanded=False)
        if not enabled:
            self.hidePopup()

    def set_locked(self, locked: bool, *, tooltip: str = "") -> None:
        """Disable the trigger button while keeping mouse clicks routed to `disabled_clicked`."""
        self._locked = bool(locked)
        self.button.setEnabled(not self._locked)
        self.text_label.setProperty("disabled_state", self._locked)
        self.text_label.style().unpolish(self.text_label)
        self.text_label.style().polish(self.text_label)
        self._refresh_chevron(expanded=False)
        if tooltip:
            self.setToolTip(tooltip)
            self.button.setToolTip(tooltip)
        if self._locked:
            self.hidePopup()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if getattr(self, "_locked", False) and event.button() == Qt.MouseButton.LeftButton:
            self.disabled_clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def addItem(self, text: str, data: object = None) -> None:
        self._items.append((text, data))
        if self._index < 0:
            self.setCurrentIndex(0)

    def insertSeparator(self, index: int) -> None:
        self._items.insert(index, ("", "__separator__"))

    def clear(self) -> None:
        self.hidePopup()
        self._items.clear()
        self._index = -1
        self.text_label.setText("Selecionar…")
        self.text_label.setProperty("placeholder", True)
        self.text_label.style().unpolish(self.text_label)
        self.text_label.style().polish(self.text_label)

    def count(self) -> int:
        return len(self._items)

    def itemData(self, index: int) -> object:
        return self._items[index][1] if 0 <= index < len(self._items) else None

    def itemText(self, index: int) -> str:
        return self._items[index][0] if 0 <= index < len(self._items) else ""

    def currentData(self) -> object:
        return self.itemData(self._index)

    def currentText(self) -> str:
        return self.itemText(self._index)

    def currentIndex(self) -> int:
        return self._index

    def findData(self, data: object) -> int:
        return next((i for i, (_, value) in enumerate(self._items) if value == data), -1)

    def findText(self, text: str) -> int:
        return next((i for i, (label, _) in enumerate(self._items) if label == text), -1)

    def setCurrentText(self, text: str) -> None:
        idx = self.findText(text)
        if idx >= 0:
            self.setCurrentIndex(idx)

    def setCurrentIndex(self, index: int) -> None:
        changed = self._index != index
        self._index = index
        valid = 0 <= index < len(self._items)
        text = self._items[index][0] if valid else "Selecionar…"
        is_placeholder = not valid or self._items[index][1] is None
        self.text_label.setText(text)
        self.text_label.setProperty("placeholder", is_placeholder)
        self.text_label.style().unpolish(self.text_label)
        self.text_label.style().polish(self.text_label)
        self.button.setToolTip(text)
        self.button.setAccessibleName(text)
        if changed:
            self.currentIndexChanged.emit(index)

    def _on_button_clicked(self) -> None:
        if self._ignore_next_click:
            self._ignore_next_click = False
            return
        if self._popup is not None:
            self.hidePopup()
        else:
            self.showPopup()

    def showPopup(self) -> None:
        self.hidePopup()
        if not self.isEnabled():
            return
        host = self.window()
        if host is None:
            return

        popup = QFrame(host)
        popup.setObjectName("profile-popover")
        popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        layout = QVBoxLayout(popup)
        layout.setContentsMargins(TOKENS.space_2, TOKENS.space_2, TOKENS.space_2, TOKENS.space_2)
        layout.setSpacing(TOKENS.space_1 + 2)

        search = AppInput()
        search.setPlaceholderText("Buscar ação ou código…")
        search.setVisible(self._searchable)
        if self._searchable:
            layout.addWidget(search)

        scroll = QScrollArea()
        scroll.setObjectName("profile-popover-scroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll = scroll

        content = QWidget()
        content.setObjectName("profile-popover-content")
        rows = QVBoxLayout(content)
        rows.setContentsMargins(0, 0, 2, 0)
        rows.setSpacing(2)

        buttons: list[tuple[str, QPushButton]] = []
        selected_button: QPushButton | None = None
        separators: list[QFrame] = []
        option_count = 0
        sep_count = 0

        for index, (text, value) in enumerate(self._items):
            if value == "__separator__":
                line = QFrame()
                line.setObjectName("profile-divider")
                line.setFixedHeight(1)
                rows.addWidget(line)
                separators.append(line)
                sep_count += 1
                continue

            is_selected = index == self._index and value is not None
            button = QPushButton(text)
            button.setObjectName("profile-option")
            button.setProperty("selected", is_selected)
            button.setFixedHeight(30)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setEnabled(value is not None)
            button.setToolTip(text)
            button.clicked.connect(lambda _=False, i=index: self._choose(i))
            rows.addWidget(button)
            buttons.append((text.casefold(), button))
            option_count += 1
            if is_selected:
                selected_button = button

        empty_label = QLabel("Nenhuma opção encontrada")
        empty_label.setObjectName("profile-empty-option")
        empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_label.setFixedHeight(36)
        empty_label.hide()
        rows.addWidget(empty_label)
        rows.addStretch()

        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        def _apply_filter(query: str) -> None:
            q = query.strip().casefold()
            visible_count = 0
            for text_cf, btn in buttons:
                matches = (not q) or (q in text_cf)
                btn.setVisible(matches)
                if matches:
                    visible_count += 1
            for sep in separators:
                sep.setVisible(not q)
            empty_label.setVisible(visible_count == 0)

        if self._searchable:
            search.textChanged.connect(_apply_filter)

        # Compute exact, non-overflowing popover geometry inside host window
        margin = 12
        max_w = max(180, host.width() - 2 * margin)
        preferred_w = max(self.width(), 280 if self._searchable else 220)
        width = min(preferred_w, max_w)

        search_h = (TOKENS.control_height + TOKENS.space_2) if self._searchable else 0
        row_gaps = max(0, option_count + sep_count - 1) * 2
        content_h = option_count * 30 + sep_count * 7 + row_gaps + 2 * TOKENS.space_2 + search_h + 4
        max_h = min(360, max(120, host.height() - 2 * margin))
        height = min(max_h, max(48, content_h))

        top_left = self.mapTo(host, QPoint(0, 0))
        below_y = top_left.y() + self.height() + 4
        above_y = top_left.y() - height - 4
        space_below = host.height() - margin - below_y
        space_above = top_left.y() - margin - 4

        if space_below >= height:
            y = below_y
        elif space_above >= height:
            y = above_y
        elif space_below >= space_above:
            height = max(96, space_below)
            y = below_y
        else:
            height = max(96, space_above)
            y = max(margin, top_left.y() - height - 4)

        x = max(margin, min(top_left.x(), host.width() - width - margin))
        popup.setGeometry(x, y, width, height)
        popup.setStyleSheet(control_style(self._theme))

        self._popup = popup
        self._refresh_chevron(expanded=True)
        popup.show()
        popup.raise_()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

        if selected_button is not None:
            scroll.ensureWidgetVisible(selected_button, 0, 24)
        if self._searchable:
            search.setFocus()
        elif selected_button is not None:
            selected_button.setFocus()
        else:
            scroll.setFocus()

    def _choose(self, index: int) -> None:
        self.setCurrentIndex(index)
        self.hidePopup()
        self.button.setFocus()
        self.activated.emit(index)

    def hidePopup(self) -> None:
        if self._popup is not None:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            popup = self._popup
            self._popup = None
            self._scroll = None
            popup.close()
            self._refresh_chevron(expanded=False)

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self.hidePopup()
        super().hideEvent(event)

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if self._popup is None:
            return False
        etype = event.type()
        if etype in (QEvent.Type.WindowDeactivate, QEvent.Type.Resize) and watched is self.window():
            self.hidePopup()
            return False
        if etype == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.hidePopup()
                self.button.setFocus()
                return True
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                options = [
                    b
                    for b in self._popup.findChildren(QPushButton)
                    if b.objectName() == "profile-option" and b.isVisible() and b.isEnabled()
                ]
                if not options:
                    return False
                focus = QApplication.focusWidget()
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    if isinstance(focus, QLineEdit):
                        options[0].click()
                        return True
                    if focus in options:
                        focus.click()
                        return True
                elif key == Qt.Key.Key_Home:
                    target = options[0]
                    target.setFocus()
                    if self._scroll is not None:
                        self._scroll.ensureWidgetVisible(target, 0, 16)
                    return True
                elif key == Qt.Key.Key_End:
                    target = options[-1]
                    target.setFocus()
                    if self._scroll is not None:
                        self._scroll.ensureWidgetVisible(target, 0, 16)
                    return True
                else:
                    step = 1 if key == Qt.Key.Key_Down else -1
                    if focus in options:
                        nxt = (options.index(focus) + step) % len(options)
                    else:
                        nxt = 0 if step > 0 else len(options) - 1
                    target = options[nxt]
                    target.setFocus()
                    if self._scroll is not None:
                        self._scroll.ensureWidgetVisible(target, 0, 16)
                    return True
        if etype == QEvent.Type.MouseButtonPress:
            point = event.globalPosition().toPoint()
            in_popup = self._popup.rect().contains(self._popup.mapFromGlobal(point))
            if not in_popup:
                in_trigger = self.button.rect().contains(self.button.mapFromGlobal(point))
                if in_trigger:
                    self._ignore_next_click = True
                self.hidePopup()
        return False


class AppHeight(QWidget):
    """Application-owned numeric actuation height stepper (0.10 – 3.40 mm)."""

    valueChanged = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._value = 1.20
        self.setFixedHeight(TOKENS.control_height)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(TOKENS.space_1)

        self.minus_button = QPushButton("−")
        self.plus_button = QPushButton("+")
        self.minus_button.setToolTip("Diminuir altura em 0,10 mm")
        self.plus_button.setToolTip("Aumentar altura em 0,10 mm")
        for button in (self.minus_button, self.plus_button):
            button.setObjectName("profile-step")
            button.setFixedSize(32, TOKENS.control_height)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.input = AppInput()
        self.input.setFixedWidth(68)
        self.input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        validator = QDoubleValidator(0.10, 3.40, 2, self)
        validator.setLocale(QLocale.c())
        self.input.setValidator(validator)
        self.input.setText("1.20")
        self.input.editingFinished.connect(self._edited)
        self.input.installEventFilter(self)

        self.unit_label = QLabel("mm")
        self.unit_label.setObjectName("profile-unit")
        self.unit_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

        self.minus_button.clicked.connect(lambda: self.setValue(self._value - 0.10))
        self.plus_button.clicked.connect(lambda: self.setValue(self._value + 0.10))

        layout.addWidget(self.minus_button)
        layout.addWidget(self.input)
        layout.addWidget(self.plus_button)
        layout.addWidget(self.unit_label)

    def setValue(self, value: float) -> None:
        value = round(max(0.10, min(3.40, float(value))), 2)
        changed = value != self._value
        self._value = value
        self.input.setText(f"{value:.2f}")
        self.minus_button.setEnabled(self.isEnabled() and value > 0.10)
        self.plus_button.setEnabled(self.isEnabled() and value < 3.40)
        if changed:
            self.valueChanged.emit(value)

    def setEnabled(self, enabled: bool) -> None:  # type: ignore[override]
        super().setEnabled(enabled)
        self.input.setEnabled(enabled)
        self.minus_button.setEnabled(enabled and self._value > 0.10)
        self.plus_button.setEnabled(enabled and self._value < 3.40)

    def value(self) -> float:
        return self._value

    def _edited(self) -> None:
        raw = self.input.text().strip().replace(",", ".")
        try:
            self.setValue(float(raw))
        except ValueError:
            self.input.setText(f"{self._value:.2f}")

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if watched is self.input and event.type() == QEvent.Type.KeyPress:
            step = 0.01 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 0.10
            if event.key() == Qt.Key.Key_Up:
                self.setValue(self._value + step)
                return True
            if event.key() == Qt.Key.Key_Down:
                self.setValue(self._value - step)
                return True
        return super().eventFilter(watched, event)


def control_style(t: ThemeSpec) -> str:
    """Centralized stylesheet for profile controls driven strictly by ThemeSpec + TOKENS."""
    r_ctrl = t.control_radius
    r_pop = t.popover_radius
    r_opt = max(6, r_ctrl - 2)
    h = TOKENS.control_height
    h_inner = h - 2  # Qt QSS min/max-height is content box (excludes 1px top+bottom border)

    hover_bg = rgba_css(t.text_primary, 0.07) if not t.is_light else t.elevated_bg
    pressed_bg = rgba_css(t.text_primary, 0.12) if not t.is_light else rgba_css(t.text_primary, 0.08)
    disabled_bg = rgba_css(t.surface_bg, 0.55) if not t.is_light else t.surface_bg
    disabled_fg = rgba_css(t.text_muted, 0.55)
    focus_border = t.border_color
    popover_bg = t.surface_bg if t.is_light else t.elevated_bg
    popover_border = t.border_color if t.is_light else rgba_css(t.text_primary, 0.16)
    option_hover = rgba_css(t.text_primary, 0.08) if not t.is_light else t.elevated_bg
    danger_soft = rgba_css(t.danger, 0.12)
    danger_border = rgba_css(t.danger, 0.35)
    warn_soft = rgba_css(t.warning, 0.12)
    warn_border = rgba_css(t.warning, 0.34)
    success_soft = rgba_css(t.success, 0.12)
    success_border = rgba_css(t.success, 0.30)

    return f"""
        QPushButton#profile-select-button {{
            background: {t.surface_bg};
            color: {t.text_primary};
            border: 1px solid {t.border_color};
            border-radius: {r_ctrl}px;
            padding: 0;
            min-height: {h_inner}px;
            max-height: {h_inner}px;
            text-align: left;
            font-size: {TOKENS.font_control}px;
            font-weight: 500;
        }}
        QPushButton#profile-select-button:hover {{
            background: {hover_bg};
            border-color: {t.border_color};
        }}
        QPushButton#profile-select-button:pressed {{
            background: {pressed_bg};
        }}
        QPushButton#profile-select-button:focus,
        QPushButton#profile-select-button[expanded="true"] {{
            border: 1px solid {focus_border};
        }}
        QPushButton#profile-select-button:disabled {{
            background: {disabled_bg};
            border-color: {t.border_color};
        }}
        QLabel#profile-select-text {{
            background: transparent;
            color: {t.text_primary};
            border: none;
            font-size: {TOKENS.font_control}px;
            font-weight: 500;
        }}
        QLabel#profile-select-text[placeholder="true"] {{
            color: {t.text_muted};
            font-weight: 400;
        }}
        QLabel#profile-select-text[disabled_state="true"] {{
            color: {disabled_fg};
        }}
        QLabel#profile-select-arrow {{
            background: transparent;
            border: none;
        }}

        QFrame#profile-popover {{
            background: {popover_bg};
            border: 1px solid {popover_border};
            border-radius: {r_pop}px;
        }}
        QFrame#profile-popover QWidget#profile-popover-content,
        QFrame#profile-popover QScrollArea#profile-popover-scroll {{
            background: transparent;
            color: {t.text_primary};
            border: none;
        }}
        QLabel#profile-empty-option {{
            color: {t.text_muted};
            font-size: {TOKENS.font_control}px;
            background: transparent;
        }}
        QPushButton#profile-option {{
            background: transparent;
            color: {t.text_primary};
            border: 1px solid transparent;
            border-radius: {r_opt}px;
            padding: 0 {TOKENS.space_3}px;
            text-align: left;
            font-size: {TOKENS.font_control}px;
            font-weight: 500;
        }}
        QPushButton#profile-option:hover {{
            background: {option_hover};
            color: {t.text_primary};
        }}
        QPushButton#profile-option:focus {{
            background: {option_hover};
            border-color: {focus_border};
            color: {t.text_primary};
        }}
        QPushButton#profile-option[selected="true"] {{
            background: {t.accent};
            color: {t.accent_text};
            font-weight: 600;
        }}
        QPushButton#profile-option[selected="true"]:hover,
        QPushButton#profile-option[selected="true"]:focus {{
            background: {t.accent_hover};
            color: {t.accent_text};
            border-color: {t.accent_hover};
        }}
        QPushButton#profile-option:disabled {{
            color: {disabled_fg};
            background: transparent;
        }}

        QLineEdit#profile-input {{
            min-height: {h_inner}px;
            max-height: {h_inner}px;
            background: {t.surface_bg};
            color: {t.text_primary};
            border: 1px solid {t.border_color};
            border-radius: {r_ctrl}px;
            padding: 0 {TOKENS.space_3}px;
            font-size: {TOKENS.font_control}px;
            selection-background-color: {t.accent};
            selection-color: {t.accent_text};
        }}
        QLineEdit#profile-input:hover {{
            border-color: {t.border_color};
        }}
        QLineEdit#profile-input:focus {{
            border: 1px solid {focus_border};
        }}
        QLineEdit#profile-input[error="true"] {{
            border: 1px solid {t.danger};
        }}
        QLineEdit#profile-input:disabled {{
            background: {disabled_bg};
            color: {disabled_fg};
            border-color: {t.border_color};
        }}

        QPushButton#profile-step {{
            background: {t.surface_bg};
            color: {t.text_primary};
            border: 1px solid {t.border_color};
            border-radius: {r_ctrl}px;
            padding: 0;
            font-size: 14px;
            font-weight: 600;
        }}
        QPushButton#profile-step:hover {{
            background: {hover_bg};
            border-color: {t.border_color};
        }}
        QPushButton#profile-step:pressed {{
            background: {pressed_bg};
        }}
        QPushButton#profile-step:focus {{
            border-color: {focus_border};
        }}
        QPushButton#profile-step:disabled {{
            background: {disabled_bg};
            color: {disabled_fg};
            border-color: {t.border_color};
        }}

        QLabel#profile-unit {{
            color: {t.text_muted};
            font-size: {TOKENS.font_caption}px;
            font-weight: 600;
            padding-left: 2px;
        }}

        QFrame#profile-divider {{
            background: {t.border_color};
            border: none;
            margin: 3px 4px;
        }}

        QFrame#profile-segmented {{
            background: {t.surface_bg};
            border: 1px solid {t.border_color};
            border-radius: {r_ctrl}px;
        }}
        QPushButton[role="profile-seg"] {{
            background: transparent;
            color: {t.text_muted};
            border: 1px solid transparent;
            border-radius: {r_opt}px;
            padding: 0 {TOKENS.space_3}px;
            min-height: {h - 6}px;
            max-height: {h - 6}px;
            font-size: {TOKENS.font_control}px;
            font-weight: 600;
        }}
        QPushButton[role="profile-seg"]:hover {{
            color: {t.text_primary};
            background: {hover_bg};
        }}
        QPushButton[role="profile-seg"][active="true"] {{
            background: {t.elevated_bg};
            color: {t.text_primary};
            border-color: {t.border_color};
        }}
        QPushButton[role="profile-seg"]:focus {{
            border-color: {focus_border};
        }}

        QPushButton#profile-toggle-btn {{
            background: {t.surface_bg};
            color: {t.text_muted};
            border: 1px solid {t.border_color};
            border-radius: {r_ctrl}px;
            padding: 0 {TOKENS.space_3}px;
            min-height: {h_inner}px;
            max-height: {h_inner}px;
            font-size: {TOKENS.font_control}px;
            font-weight: 500;
        }}
        QPushButton#profile-toggle-btn:hover {{
            background: {hover_bg};
            border-color: {t.border_color};
            color: {t.text_primary};
        }}
        QPushButton#profile-toggle-btn:checked,
        QPushButton#profile-toggle-btn[active="true"] {{
            background: {t.accent};
            color: {t.accent_text};
            border-color: {t.accent};
            font-weight: 600;
        }}
        QPushButton#profile-toggle-btn:focus {{
            border-color: {focus_border};
        }}

        QFrame#profile-inline-bar {{
            background: {t.elevated_bg if not t.is_light else t.surface_bg};
            border: 1px solid {t.border_color};
            border-radius: {r_ctrl}px;
        }}
        QFrame#profile-inline-danger {{
            background: {danger_soft};
            border: 1px solid {danger_border};
            border-radius: {r_ctrl}px;
        }}

        QPushButton[role="profile-danger"] {{
            background: {danger_soft};
            color: {t.danger};
            border: 1px solid {danger_border};
            border-radius: {r_ctrl}px;
            padding: 0 {TOKENS.space_3}px;
            min-height: {h_inner}px;
            max-height: {h_inner}px;
            font-size: {TOKENS.font_control}px;
            font-weight: 600;
        }}
        QPushButton[role="profile-danger"]:hover {{
            background: {t.danger};
            color: #FFFFFF;
            border-color: {t.danger};
        }}
        QPushButton[role="profile-danger"]:disabled {{
            background: {disabled_bg};
            color: {disabled_fg};
            border-color: {t.border_color};
        }}

        QLabel#profile-state-pill {{
            border-radius: {r_opt}px;
            padding: 4px {TOKENS.space_2 + 2}px;
            font-size: {TOKENS.font_caption}px;
            font-weight: 600;
        }}
        QLabel#profile-state-pill[state="local"] {{
            background: {t.elevated_bg};
            color: {t.text_muted};
            border: 1px solid {t.border_color};
        }}
        QLabel#profile-state-pill[state="pending"] {{
            background: {warn_soft};
            color: {t.warning};
            border: 1px solid {warn_border};
        }}
        QLabel#profile-state-pill[state="applied"] {{
            background: {success_soft};
            color: {t.success};
            border: 1px solid {success_border};
        }}
        QLabel#profile-state-pill[state="error"] {{
            background: {danger_soft};
            color: {t.danger};
            border: 1px solid {danger_border};
        }}
        QLabel#profile-key-chip {{
            background: {t.elevated_bg};
            color: {t.text_primary};
            border: 1px solid {t.border_color};
            border-radius: {r_opt}px;
            padding: 0 {TOKENS.space_3}px;
            min-height: {h_inner}px;
            max-height: {h_inner}px;
            font-size: {TOKENS.font_control}px;
            font-weight: 700;
        }}
    """
