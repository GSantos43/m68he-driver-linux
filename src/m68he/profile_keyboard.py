"""In-app keyboard picker reusing the application's complete keyboard geometry."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .keymap import decode_keycode
from .profile_controls import AppInput, control_style
from .system_keys import active_character_labels
from .themes import OBSIDIAN_THEME, TOKENS, ThemeSpec
from .widgets import VisualKeyboardPickerWidget


def _make_keyboard_icon(color: str = "#111111") -> QIcon:
    """Crisp 2x DPI vector keyboard icon for the white visual-picker trigger."""
    w, h = 24, 16
    pm = QPixmap(w * 2, h * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(2.0, 2.0)
    pen = QPen(QColor(color), 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(1.0, 1.0, w - 2.0, h - 2.0), 2.5, 2.5)
    for y in (5.0, 8.5):
        for x in (4.5, 8.2, 11.9, 15.6, 19.3):
            p.drawLine(QPoint(int(x), int(y)), QPoint(int(x + 1), int(y)))
    p.drawLine(7, 12, 17, 12)
    p.end()
    pm.setDevicePixelRatio(2.0)
    return QIcon(pm)


class KeyboardFunctionButton(QPushButton):
    """Preserved white button with keyboard icon opening the visual 106-key function picker."""

    keycode_selected = Signal(int, bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("profile-keyboard-button")
        self.setFixedSize(46, TOKENS.control_height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._popup: QFrame | None = None
        self._theme: ThemeSpec = OBSIDIAN_THEME
        self._code: int | None = None
        self._default_code: int | None = None
        self._labels: dict[int, str] = {}
        self._ignore_next_click = False
        self.setIcon(_make_keyboard_icon("#111111"))
        self.setIconSize(QSize(24, 16))
        self.clicked.connect(self._on_clicked)
        self.set_theme(self._theme)

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        r = theme.control_radius
        focus_color = theme.accent if not theme.is_light else "#0A0A0A"
        border_color = "#C8C8C8" if theme.is_light else "#D4D4D4"
        # Preserved signature white button with dark keyboard glyph across all 4 themes
        self.setStyleSheet(f"""
            QPushButton#profile-keyboard-button {{
                background: #FFFFFF;
                color: #111111;
                border: 1px solid {border_color};
                border-radius: {r}px;
                padding: 0;
            }}
            QPushButton#profile-keyboard-button:hover {{
                background: #F0F0F0;
                border-color: #9A9A9A;
            }}
            QPushButton#profile-keyboard-button:pressed {{
                background: #E2E2E2;
            }}
            QPushButton#profile-keyboard-button:focus {{
                border: 2px solid {focus_color};
            }}
            QPushButton#profile-keyboard-button:disabled {{
                background: #D4D4D4;
                border-color: #A3A3A3;
            }}
        """)
        if self._popup is not None:
            self.hide_picker()

    def set_layout_binding(self, binding):
        from .layout_detection import normalize_layout_binding
        from .system_keys import character_labels_for_layout
        self._layout_binding = normalize_layout_binding(binding)
        self._labels = character_labels_for_layout(self._layout_binding['layout'], self._layout_binding['variant'])
        self.hide_picker()

    def set_default_code(self, code):
        self._default_code = code

    def set_current_code(self, code: int | None) -> None:
        self._code = code
        label = self._labels.get(code) or (decode_keycode(code).label if code is not None else "Nenhuma")
        self.setToolTip(f"Escolher no teclado visual · atual: {label}")
        self.setAccessibleName(f"Escolher função da tecla. Atual: {label}")

    def _on_clicked(self) -> None:
        if self._ignore_next_click:
            self._ignore_next_click = False
            return
        if self._popup is not None:
            self.hide_picker()
        else:
            self.show_picker()

    def show_picker(self) -> None:
        self.hide_picker()
        if self._code is None or self._theme is None:
            return
        host = self.window()
        if host is None:
            return
        from .system_keys import character_labels_for_layout
        binding = getattr(self, '_layout_binding', {})
        self._labels = character_labels_for_layout(binding.get('layout', ''), binding.get('variant', ''))

        popup = QFrame(host)
        popup.setObjectName("profile-popover")
        popup.setStyleSheet(control_style(self._theme))

        layout = QVBoxLayout(popup)
        layout.setContentsMargins(TOKENS.space_4, TOKENS.space_3, TOKENS.space_4, TOKENS.space_3)
        layout.setSpacing(TOKENS.space_2)

        header = QHBoxLayout()
        header.setSpacing(TOKENS.space_2)
        title = QLabel("Escolher função da tecla")
        title.setProperty("role", "panel-title")
        header.addWidget(title)

        legend = QLabel("Branco: atual · amarelo claro: padrão do perfil")
        legend.setProperty("role", "muted")
        header.addWidget(legend, 1)

        all_layers = QPushButton("Aplicar às 3 camadas")
        all_layers.setCheckable(True)
        all_layers.setObjectName("profile-all-layers")
        all_layers.setFixedHeight(TOKENS.control_height)
        all_layers.setCursor(Qt.CursorShape.PointingHandCursor)
        r = self._theme.control_radius
        all_layers.setStyleSheet(
            f"QPushButton {{ background: {self._theme.surface_bg}; color: {self._theme.text_primary}; "
            f"border: 1px solid {self._theme.border_color}; border-radius: {r}px; padding: 0 12px; font-size: 12px; font-weight: 600; }} "
            f"QPushButton:hover {{ border-color: {self._theme.text_muted}; }} "
            f"QPushButton:checked {{ background: {self._theme.accent}; color: {self._theme.accent_text}; border-color: {self._theme.accent}; }}"
        )
        all_layers.setToolTip("Atribuir a mesma função às três camadas do banco selecionado.")
        header.addWidget(all_layers)
        if self._default_code is not None:
            from .themes import PROFILE_DEFAULT_BG, PROFILE_DEFAULT_FG
            restore = QPushButton("Restaurar função padrão")
            restore.setFixedHeight(TOKENS.control_height)
            restore.setStyleSheet(f"QPushButton {{ background: {PROFILE_DEFAULT_BG}; color: {PROFILE_DEFAULT_FG}; border: none; border-radius: {r}px; padding: 0 10px; }}")
            restore.clicked.connect(lambda: self._choose(self._default_code, False))
            header.addWidget(restore)

        close = QPushButton("Fechar")
        close.setFixedHeight(TOKENS.control_height)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.hide_picker)
        header.addWidget(close)
        layout.addLayout(header)

        search = AppInput()
        search.setPlaceholderText("Buscar tecla, símbolo ou código hex (ex.: |, Ç, F12, 0x29)…")
        layout.addWidget(search)

        # Preserve white highlight for the active function key across all themes
        picker = VisualKeyboardPickerWidget(theme=replace(self._theme, accent="#FFFFFF"))
        for *_, button in picker._buttons:
            if button.keycode in self._labels:
                button.label_text = self._labels[button.keycode]
                button.setToolTip(
                    f"{button.label_text} · 0x{button.keycode:08X}\nPrimeiro símbolo: normal. Segundo: Shift."
                )
        picker.set_active_keycode(self._code)
        picker.set_default_keycode(self._default_code)
        picker.keycode_selected.connect(lambda code: self._choose(code, all_layers.isChecked()))
        search.textChanged.connect(picker.set_search_filter)
        layout.addWidget(picker)

        from .layout_detection import layout_label
        source = "do perfil: " + layout_label(binding) if binding.get('layout') else "do layout ativo no sistema (quando disponível)"
        note = QLabel("Legendas " + source + ". Salvar e aplicar grava a atribuição no teclado para todos os aplicativos.")
        note.setProperty("role", "muted")
        note.setWordWrap(True)
        layout.addWidget(note)

        # Dynamic geometry clamped strictly inside the host window
        margin = 16
        width = min(1040, max(540, host.width() - 2 * margin))
        layout.activate()
        needed_h = max(356, popup.sizeHint().height() + 8)
        height = min(needed_h, max(300, host.height() - 2 * margin))

        origin = self.mapTo(host, QPoint(0, 0))
        x = max(margin, min(origin.x() - 120, host.width() - width - margin))
        y_above = origin.y() - height - 8
        if y_above >= margin:
            y = y_above
        else:
            y = max(margin, min(host.height() - height - margin, (host.height() - height) // 2))
        popup.setGeometry(x, y, width, height)

        self._popup = popup
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        popup.show()
        popup.raise_()
        search.setFocus()

    def _choose(self, code: int, all_layers: bool) -> None:
        self.hide_picker()
        self.keycode_selected.emit(code, all_layers)

    def hide_picker(self) -> None:
        if self._popup is not None:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            popup = self._popup
            self._popup = None
            popup.close()
            popup.deleteLater()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self.hide_picker()
        super().hideEvent(event)

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if self._popup is None:
            return False
        etype = event.type()
        if etype in (QEvent.Type.WindowDeactivate, QEvent.Type.Resize) and watched is self.window():
            self.hide_picker()
            return False
        if etype == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.hide_picker()
            self.setFocus()
            return True
        if etype == QEvent.Type.MouseButtonPress:
            point = event.globalPosition().toPoint()
            if not self._popup.rect().contains(self._popup.mapFromGlobal(point)):
                if self.rect().contains(self.mapFromGlobal(point)):
                    self._ignore_next_click = True
                self.hide_picker()
        return False
