"""Local profile editor: changes stay in a draft until explicitly saved."""
from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import Qt, Signal, QTimer, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .keymap import KEYCODE_CATALOG, VISIBLE_LAYERS, VISIBLE_SYSTEMS, decode_keycode
from .profile_controls import AppHeight, AppInput, AppSelect, control_style
from .saved_profiles import save_profile, validate_snapshot, profile_defaults, changed_keys
from .themes import OBSIDIAN_THEME, TOKENS, ThemeSpec

ProfileSelect = AppSelect


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class ProfileEditor(QWidget):
    background_changed = Signal(object)
    saved = Signal(object)
    apply_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.profile = None
        self.draft = None
        self.defaults = None
        self.defaults_source = "profile_initial"
        self._reveal_pending = False
        self._global_reduced_motion = False
        self.dirty = False
        self._applied_to_keyboard = False
        self._loading = False
        self._keys: list[tuple[str, str]] = []
        self.physical_keyboard = None
        self._system_labels: dict[int, str] = {}
        self._detected_layout = None
        self._theme: ThemeSpec = OBSIDIAN_THEME
        self._view_buttons: list[tuple[bool, QPushButton]] = []
        self._view_segment: QFrame | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(TOKENS.space_2)

        # Clean, grounded empty state card
        self.empty_card = QFrame()
        self.empty_card.setProperty("role", "subcard")
        empty_lay = QVBoxLayout(self.empty_card)
        empty_lay.setContentsMargins(TOKENS.space_5, TOKENS.space_5, TOKENS.space_5, TOKENS.space_5)
        empty_lay.setSpacing(TOKENS.space_2)
        empty_title = QLabel("Nenhum perfil selecionado")
        empty_title.setProperty("role", "panel-title")
        empty_lay.addWidget(empty_title)
        self.empty = QLabel(
            "Crie um perfil a partir do teclado conectado ou selecione um perfil salvo acima para editar.\n"
            "As edições ficam no computador até você clicar em Salvar e aplicar."
        )
        self.empty.setWordWrap(True)
        self.empty.setProperty("role", "muted")
        empty_lay.addWidget(self.empty)
        layout.addWidget(self.empty_card)

        self.form = QWidget()
        from .profile_effects import ProfileRevealEffect
        self._reveal_effects: list[ProfileRevealEffect] = []

        def _make_section(*, max_offset: float = 16.0, spacing: int = 0) -> tuple[QWidget, QVBoxLayout]:
            sec = QWidget(self.form)
            sec_lay = QVBoxLayout(sec)
            sec_lay.setContentsMargins(0, 0, 0, 0)
            sec_lay.setSpacing(spacing)
            eff = ProfileRevealEffect(sec, max_offset=max_offset)
            sec.setGraphicsEffect(eff)
            self._reveal_effects.append(eff)
            return sec, sec_lay

        self._reveal = QVariantAnimation(self)
        self._reveal.setStartValue(0.0)
        self._reveal.setEndValue(1.0)
        self._reveal.setEasingCurve(QEasingCurve.Type.Linear)
        self._reveal.valueChanged.connect(self._apply_reveal_progress)
        self._reveal.finished.connect(self._finish_reveal)
        form = QVBoxLayout(self.form)
        form.setContentsMargins(0, TOKENS.space_1, 0, 0)
        form.setSpacing(TOKENS.space_3)
        layout.addWidget(self.form)

        # Section 0: Profile Name (+ view mode segmented toggle attached via attach_keyboard)
        sec_name, sec_name_lay = _make_section(max_offset=16.0)
        self._top_row = QHBoxLayout()
        self._top_row.setContentsMargins(0, 0, 0, 0)
        self._top_row.setSpacing(TOKENS.space_2)
        name_lbl = QLabel("Nome do perfil")
        name_lbl.setProperty("role", "section-label")
        name_lbl.setFixedWidth(116)
        self._top_row.addWidget(name_lbl)
        self.name = AppInput()
        self.name.setMaxLength(80)
        self.name.setPlaceholderText("Ex.: Trabalho, Jogos, Programação")
        self.name.textChanged.connect(self._name_changed)
        self._top_row.addWidget(self.name, 1)
        sec_name_lay.addLayout(self._top_row)
        form.addWidget(sec_name)

        # Section 1: Background & reduced motion
        sec_bg, sec_bg_lay = _make_section(max_offset=18.0)
        from .profile_background import BACKGROUND_OPTIONS
        appearance = QHBoxLayout()
        appearance.setContentsMargins(0, 0, 0, 0)
        appearance.setSpacing(TOKENS.space_2)
        bg_lbl = QLabel("Fundo do perfil")
        bg_lbl.setProperty("role", "section-label")
        bg_lbl.setFixedWidth(116)
        appearance.addWidget(bg_lbl)
        self.background_select = AppSelect()
        self.background_select.setFixedWidth(210)
        for label, kind in BACKGROUND_OPTIONS:
            self.background_select.addItem(label, kind)
        self.background_select.activated.connect(self._background_changed)
        appearance.addWidget(self.background_select)
        self.reduced_motion = QPushButton("Movimento reduzido")
        self.reduced_motion.setObjectName("profile-toggle-btn")
        self.reduced_motion.setCheckable(True)
        self.reduced_motion.setFixedHeight(TOKENS.control_height)
        self.reduced_motion.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reduced_motion.setToolTip("Mantém o fundo do perfil estático para reduzir movimento")
        self.reduced_motion.toggled.connect(self._background_changed)
        appearance.addWidget(self.reduced_motion)
        appearance.addStretch(1)
        sec_bg_lay.addLayout(appearance)
        from .profile_shortcuts import ShortcutInput
        shortcuts = QHBoxLayout()
        shortcuts.addWidget(QLabel('Atalho global'))
        self.shortcut = ShortcutInput()
        self.shortcut.textChanged.connect(self._name_changed)
        shortcuts.addWidget(self.shortcut, 1)
        clear_shortcut = QPushButton('Limpar atalho')
        clear_shortcut.clicked.connect(self.shortcut.clear)
        shortcuts.addWidget(clear_shortcut)
        sec_bg_lay.addLayout(shortcuts)
        form.addWidget(sec_bg)

        # Section 2: Input layout & detected layout note
        sec_lang, sec_lang_lay = _make_section(max_offset=18.0, spacing=TOKENS.space_2)
        from .layout_detection import LAYOUT_CHOICES
        language = QHBoxLayout()
        language.setContentsMargins(0, 0, 0, 0)
        language.setSpacing(TOKENS.space_2)
        lang_lbl = QLabel("Layout de entrada")
        lang_lbl.setProperty("role", "section-label")
        lang_lbl.setFixedWidth(116)
        language.addWidget(lang_lbl)
        self.input_layout = AppSelect()
        self.input_layout.setFixedWidth(240)
        for label, code, variant in LAYOUT_CHOICES:
            self.input_layout.addItem(label, (code, variant))
        self.input_layout.activated.connect(self._input_layout_changed)
        language.addWidget(self.input_layout)
        self.layout_auto = QPushButton("Ativar ao detectar este layout")
        self.layout_auto.setObjectName("profile-toggle-btn")
        self.layout_auto.setCheckable(True)
        self.layout_auto.setFixedHeight(TOKENS.control_height)
        self.layout_auto.setCursor(Qt.CursorShape.PointingHandCursor)
        self.layout_auto.toggled.connect(self._input_layout_changed)
        language.addWidget(self.layout_auto)
        language.addStretch(1)
        sec_lang_lay.addLayout(language)
        self.detected_layout_note = QLabel("Detectando layout do sistema…")
        self.detected_layout_note.setWordWrap(True)
        self.detected_layout_note.setProperty("role", "muted")
        sec_lang_lay.addWidget(self.detected_layout_note)
        form.addWidget(sec_lang)

        # Section 3: System Bank, Layer, and Search
        sec_filters, sec_filters_lay = _make_section(max_offset=18.0)
        filters = QHBoxLayout()
        filters.setContentsMargins(0, 0, 0, 0)
        filters.setSpacing(TOKENS.space_2)
        sys_lbl = QLabel("Banco")
        sys_lbl.setProperty("role", "section-label")
        sys_lbl.setFixedWidth(116)
        filters.addWidget(sys_lbl)
        self.system = AppSelect()
        self.system.setFixedWidth(164)
        for system, label in VISIBLE_SYSTEMS:
            self.system.addItem("Windows / Linux" if int(system) == 0 else label, int(system))
        filters.addWidget(self.system)

        layer_lbl = QLabel("Camada")
        layer_lbl.setProperty("role", "section-label")
        filters.addWidget(layer_lbl)
        self.layer = AppSelect()
        self.layer.setFixedWidth(156)
        for layer, label, _ in VISIBLE_LAYERS:
            self.layer.addItem(label, int(layer))
        filters.addWidget(self.layer)

        self.search = AppInput()
        self.search.setPlaceholderText("Buscar tecla ou ação…")
        self.search.textChanged.connect(self._filter)
        filters.addWidget(self.search, 1)
        sec_filters_lay.addLayout(filters)
        form.addWidget(sec_filters)

        self.system.currentIndexChanged.connect(self._refresh_table)
        self.layer.currentIndexChanged.connect(self._refresh_table)

        # Section 4: Centerpiece (visual keyboard / key table)
        self._center_section, self._center_layout = _make_section(max_offset=14.0)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Tecla física", "Ativação (mm)", "Mapeamento nesta camada"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(214)
        self.table.setMaximumHeight(248)
        self.table.itemSelectionChanged.connect(self._load_key)
        self._center_layout.addWidget(self.table)
        form.addWidget(self._center_section)

        # Section 5: Selected Key Controls directly below keyboard (uniform 34px baseline)
        sec_details, sec_details_lay = _make_section(max_offset=16.0, spacing=TOKENS.space_3)
        selection_row = QHBoxLayout()
        selection_row.addWidget(QLabel("Tecla selecionada"))
        self.key_label = QLabel("Selecione uma tecla")
        self.key_label.setObjectName("profile-key-chip")
        self.key_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.key_label.setMinimumWidth(68)
        selection_row.addWidget(self.key_label)
        selection_row.addStretch()
        sec_details_lay.addLayout(selection_row)

        from .widgets import AnimatedTabWidget
        from .actuation import ActuationEditor
        from .profile_keyboard import KeyboardFunctionButton, _make_keyboard_icon
        self.detail_tabs = AnimatedTabWidget(theme=self._theme)
        self.detail_tabs.setObjectName("profile-key-details-tabs")
        self.detail_tabs.setMinimumHeight(160)
        self.detail_tabs.setMaximumHeight(195)

        activation_page = QWidget()
        activation_layout = QVBoxLayout(activation_page)
        activation_layout.setContentsMargins(0, 6, 0, 0)
        self.actuation = ActuationEditor(theme=self._theme)
        self.actuation.setToolTip("Altura de ativação desta tecla (0,10 a 3,40 mm), compartilhada por todas as camadas.")
        self.actuation.valueChanged.connect(self._height_changed)
        activation_layout.addWidget(self.actuation)
        activation_layout.addStretch()
        self.detail_tabs.addTab(activation_page, "Ativação")

        function_page = QWidget()
        function_layout = QVBoxLayout(function_page)
        function_layout.setContentsMargins(0, 10, 0, 0)
        mapping_row = QHBoxLayout()
        mapping_row.setSpacing(TOKENS.space_3)
        self.keyboard_function = KeyboardFunctionButton()
        self.keyboard_function.keycode_selected.connect(self._visual_mapping_selected)
        mapping_row.addWidget(self.keyboard_function)
        self.mapping = AppSelect(searchable=True)
        for entry in KEYCODE_CATALOG:
            self.mapping.addItem(f"{entry.label} · 0x{entry.keycode:08X}", entry.keycode)
        self.mapping.activated.connect(self._mapping_changed)
        mapping_row.addWidget(self.mapping, 1)
        function_layout.addLayout(mapping_row)
        function_hint = QLabel("Clique no tecladinho para escolher a função. O amarelo claro identifica a função padrão desta tecla.")
        function_hint.setWordWrap(True)
        function_hint.setProperty("role", "muted")
        function_layout.addWidget(function_hint)
        function_layout.addStretch()
        self.detail_tabs.addTab(function_page, _make_keyboard_icon(self._theme.text_primary), "Função")
        sec_details_lay.addWidget(self.detail_tabs)

        hint = QLabel(
            "Linux usa o banco Windows / Linux. A ativação (mm) é global por tecla; o mapeamento vale para o banco e a camada ativos."
        )
        hint.setWordWrap(True)
        hint.setProperty("role", "muted")
        sec_details_lay.addWidget(hint)

        div = QFrame()
        div.setProperty("role", "divider")
        sec_details_lay.addWidget(div)

        self.changed_legend = QLabel("Verde claro: tecla alterada nesta camada ou na altura de ativação.")
        self.changed_legend.setProperty("role", "muted")
        self.changed_legend.setWordWrap(True)
        sec_details_lay.addWidget(self.changed_legend)
        self.restore_prompt = QFrame()
        self.restore_prompt.setProperty("role", "subcard")
        prompt = QVBoxLayout(self.restore_prompt)
        prompt.setContentsMargins(12, 10, 12, 10)
        message = QLabel("Restaurar as alturas e os mapeamentos iniciais deste perfil em todas as camadas e bancos? A gravação no teclado só acontece em Salvar e aplicar.")
        message.setWordWrap(True)
        prompt.addWidget(message)
        buttons = QHBoxLayout()
        confirm = QPushButton("Restaurar padrões do perfil")
        confirm.clicked.connect(self._confirm_restore_defaults)
        buttons.addWidget(confirm)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.restore_prompt.hide)
        buttons.addWidget(cancel)
        prompt.addLayout(buttons)
        self.restore_prompt.hide()
        sec_details_lay.addWidget(self.restore_prompt)
        form.addWidget(sec_details)

        # Section 6: Status Pill (Left) + Explicit Actions (Right)
        sec_actions, sec_actions_lay = _make_section(max_offset=16.0)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(TOKENS.space_2)

        self.status = QLabel("")
        self.status.setObjectName("profile-state-pill")
        self.status.setProperty("state", "local")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        actions.addWidget(self.status)
        actions.addStretch(1)

        self.restore_defaults_button = QPushButton("Restaurar padrões")
        self.restore_defaults_button.setFixedHeight(TOKENS.control_height)
        self.restore_defaults_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.restore_defaults_button.setToolTip("Restaurar o mapeamento e as alturas da referência inicial deste perfil.")
        self.restore_defaults_button.clicked.connect(self.restore_prompt.show)
        actions.addWidget(self.restore_defaults_button)
        self.revert = QPushButton("Descartar alterações")
        self.revert.setFixedHeight(TOKENS.control_height)
        self.revert.setCursor(Qt.CursorShape.PointingHandCursor)
        self.revert.clicked.connect(self._discard)
        actions.addWidget(self.revert)

        self.save_button = QPushButton("Salvar perfil")
        self.save_button.setFixedHeight(TOKENS.control_height)
        self.save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_button.clicked.connect(self.save)
        actions.addWidget(self.save_button)

        self.apply_button = QPushButton("Salvar e aplicar")
        self.apply_button.setProperty("role", "accent")
        self.apply_button.setFixedHeight(TOKENS.control_height)
        self.apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_button.clicked.connect(self._save_and_apply)
        actions.addWidget(self.apply_button)
        sec_actions_lay.addLayout(actions)
        form.addWidget(sec_actions)

        # Last section effect finishes last, so its enabled state tracks the whole cascade
        self._reveal_effect = self._reveal_effects[-1]
        self.form.hide()

    def set_theme(self, theme: ThemeSpec) -> None:
        self._theme = theme
        r = theme.control_radius
        self.setStyleSheet(
            control_style(theme)
            + f"""
            QTableWidget {{
                background: {theme.surface_bg};
                color: {theme.text_primary};
                gridline-color: {theme.border_color};
                border: 1px solid {theme.border_color};
                border-radius: {r}px;
                selection-background-color: {theme.accent};
                selection-color: {theme.accent_text};
            }}
            QTableWidget::item {{
                padding: 4px 10px;
            }}
            QHeaderView::section {{
                background: {theme.elevated_bg};
                color: {theme.text_muted};
                padding: 7px 10px;
                border: none;
                border-bottom: 1px solid {theme.border_color};
                font-size: {TOKENS.font_caption}px;
                font-weight: 600;
            }}
        """
        )
        self.keyboard_function.set_theme(theme)
        self.actuation.set_theme(theme)
        self.detail_tabs.set_theme(theme)
        from .profile_keyboard import _make_keyboard_icon
        self.detail_tabs.setTabIcon(1, _make_keyboard_icon(theme.text_primary))
        if self.physical_keyboard:
            self.physical_keyboard.set_theme(theme)
        for select in (self.system, self.layer, self.mapping, self.background_select, self.input_layout):
            select.set_theme(theme)
        _repolish(self.status)

    def set_applied_state(self, applied: bool) -> None:
        self._applied_to_keyboard = bool(applied)
        if not self.dirty:
            self._status()

    def can_leave(self) -> bool:
        if not self.dirty:
            return True
        self._set_status_pill("Salve ou descarte as alterações antes de continuar.", "error")
        return False

    def load(self, profile, keys, *, applied: bool = False, animate: bool = True) -> None:
        from .system_keys import active_character_labels

        self._reveal.stop()
        self._finish_reveal()
        self.restore_prompt.hide()
        self._loading = True
        self.profile = deepcopy(profile)
        self.draft = deepcopy(profile["snapshot"]) if profile else None
        self.defaults, self.defaults_source = profile_defaults(profile) if profile else (None, "profile_initial")
        self._keys = [
            (str(key["id"]), str(getattr(button, "base_label_text", key.get("name", key.get("label", key["id"])))))
            for key, button in keys
        ]
        self.dirty = False
        self._applied_to_keyboard = bool(applied) and profile is not None
        self.name.set_error(False)
        self.form.setVisible(profile is not None)
        self.empty_card.setVisible(profile is None)
        self.empty.setVisible(profile is None)
        self.name.setText(profile["name"] if profile else "")
        self.shortcut.setText(profile.get("shortcut", "") if profile else "")
        from .profile_background import normalize_background
        background = normalize_background(profile.get("background") if profile else None)
        self.background_select.setCurrentIndex(self.background_select.findData(background['kind']))
        self.reduced_motion.setChecked(background['reduced_motion'])
        self.reduced_motion.setProperty("active", background['reduced_motion'])
        _repolish(self.reduced_motion)
        from .layout_detection import normalize_layout_binding, layout_label
        binding = normalize_layout_binding(profile.get("layout_binding") if profile else None)
        target = (binding["layout"], binding["variant"])
        if self.input_layout.findData(target) < 0:
            self.input_layout.addItem(layout_label(binding), target)
        self.input_layout.setCurrentIndex(self.input_layout.findData(target))
        self.layout_auto.setChecked(binding['auto'])
        self._loading = False
        self.actuation.set_reduced_motion(self._global_reduced_motion or self.reduced_motion.isChecked())
        self._refresh_layout_preview()
        self._refresh_table()
        self._status()
        if self.form.layout() is not None:
            self.form.layout().activate()
        self.updateGeometry()
        self.background_changed.emit(background)
        self._reveal_pending = bool(profile) and animate
        from .themes import motion_duration
        if self._reveal_pending and not self._global_reduced_motion and not self.reduced_motion.isChecked() and motion_duration(280):
            self._prepare_reveal()
        QTimer.singleShot(0, self._start_reveal)

    def _prepare_reveal(self) -> None:
        for eff in self._reveal_effects:
            eff.set_progress(0.0)
            eff.setEnabled(True)

    def _apply_reveal_progress(self, value: object) -> None:
        t = max(0.0, min(1.0, float(value)))
        count = len(self._reveal_effects)
        if count <= 1:
            eased = 1.0 - (1.0 - t) ** 3
            for eff in self._reveal_effects:
                eff.set_progress(eased)
            return
        step = 0.072
        span = max(0.2, 1.0 - (count - 1) * step)
        for idx, eff in enumerate(self._reveal_effects):
            start = idx * step
            local = max(0.0, min(1.0, (t - start) / span))
            eased = 1.0 - (1.0 - local) ** 3
            eff.set_progress(eased)
            if local >= 1.0 and eff.isEnabled():
                eff.setEnabled(False)

    def _finish_reveal(self) -> None:
        for eff in self._reveal_effects:
            eff.set_progress(1.0)
            eff.setEnabled(False)

    def _start_reveal(self):
        if not self._reveal_pending or not self.isVisible():
            return
        self._reveal_pending = False
        from .themes import motion_duration
        duration = 0 if self._global_reduced_motion or self.reduced_motion.isChecked() else motion_duration(280)
        if not duration:
            self._finish_reveal()
            return
        self._prepare_reveal()
        self._reveal.setDuration(duration)
        self._reveal.start()

    def set_reduced_motion(self, reduced):
        self._global_reduced_motion = bool(reduced)
        self.actuation.set_reduced_motion(reduced or self.reduced_motion.isChecked())
        if reduced:
            self._reveal_pending = False
            self._reveal.stop()
            self._finish_reveal()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._start_reveal)

    def hideEvent(self, event):
        self._reveal.stop()
        self._finish_reveal()
        super().hideEvent(event)

    def _pair(self) -> str:
        return f"{self.system.currentData()}:{self.layer.currentData()}"

    def _refresh_table(self, *_) -> None:
        if not self.draft or self._loading:
            return
        previous = self.table.currentRow()
        self._loading = True
        self.table.setRowCount(len(self._keys))
        for row, (key, label) in enumerate(self._keys):
            code = self.draft["maps"][self._pair()].get(key)
            items = [
                f"{label}  ·  ID {key}",
                f'{self.draft["travel"].get(key, 100) / 100:.2f}',
                self._code_label(code) + f" · 0x{code:08X}" if code is not None else "Ausente neste perfil",
            ]
            for col, text in enumerate(items):
                self.table.setItem(row, col, QTableWidgetItem(text))
        self._loading = False
        self._filter()
        if self._keys:
            self.table.selectRow(max(0, min(previous, len(self._keys) - 1)))
        self._load_key()
        self._sync_change_indicators()

    def _filter(self, *_) -> None:
        query = self.search.text().casefold()
        for row in range(self.table.rowCount()):
            self.table.setRowHidden(
                row,
                not any(query in self.table.item(row, col).text().casefold() for col in range(3)),
            )

    def _current_key(self):
        row = self.table.currentRow()
        return self._keys[row] if 0 <= row < len(self._keys) else (None, "")

    def _load_key(self) -> None:
        if self._loading or not self.draft:
            return
        key, label = self._current_key()
        if key is None:
            return
        self._loading = True
        self.key_label.setText(label)
        self.key_label.setToolTip(f"Tecla física selecionada: {label} (ID {key})")
        self.actuation.setValue(self.draft["travel"].get(key, 100) / 100)
        self.actuation.setEnabled(key in self.draft["travel"])
        code = self.draft["maps"][self._pair()].get(key)
        index = self.mapping.findData(code)
        if index < 0 and code is not None:
            self.mapping.addItem(f"{decode_keycode(code).label} · 0x{code:08X}", code)
            index = self.mapping.count() - 1
        self.mapping.setCurrentIndex(index)
        self.keyboard_function.set_default_code(self.defaults["maps"][self._pair()].get(key) if self.defaults else None)
        self.keyboard_function.set_current_code(code)
        self.keyboard_function.setEnabled(code is not None)
        if self.physical_keyboard:
            self.physical_keyboard.selected_ids = [int(key)]
            for physical_key, button in self.physical_keyboard.keys:
                button.is_selected = physical_key["id"] == int(key)
                button.update()
        self.mapping.setEnabled(code is not None)
        self._loading = False

    def _layout_binding_value(self):
        from .layout_detection import normalize_layout_binding
        code, variant = self.input_layout.currentData() or ('', '')
        return normalize_layout_binding({'layout': code, 'variant': variant, 'auto': self.layout_auto.isChecked()})

    def set_detected_layout(self, detected):
        self._detected_layout = detected
        from .layout_detection import layout_key, layout_label
        if detected and self.input_layout.findData(layout_key(detected)) < 0:
            self.input_layout.addItem(layout_label(detected), layout_key(detected))
        self._update_layout_note()
        if self.profile and not self._layout_binding_value()['layout']:
            self._refresh_layout_preview()
            self._refresh_table()

    def _update_layout_note(self):
        from .layout_detection import layout_label, layout_key
        detected = self._detected_layout
        text = 'Layout do sistema: ' + (layout_label(detected) if detected else 'não detectado')
        binding = self._layout_binding_value()
        if binding['layout'] and detected and layout_key(binding) != layout_key(detected):
            text += ' · Prévia do perfil: ' + layout_label(binding) + '. Troque o layout no sistema para produzir esses caracteres.'
        self.detected_layout_note.setText(text)

    def _refresh_layout_preview(self):
        from .system_keys import active_character_labels, character_labels_for_layout
        binding = self._layout_binding_value()
        self._system_labels = character_labels_for_layout(binding['layout'], binding['variant']) if binding['layout'] else active_character_labels()
        self.keyboard_function.set_layout_binding(binding)
        if not binding['layout'] and self.layout_auto.isChecked():
            self.layout_auto.blockSignals(True)
            self.layout_auto.setChecked(False)
            self.layout_auto.blockSignals(False)
        self.layout_auto.setEnabled(bool(binding['layout']))
        self.layout_auto.setProperty('active', binding['auto'])
        _repolish(self.layout_auto)
        self._refresh_mapping_labels()
        self._update_layout_note()

    def _input_layout_changed(self, *_):
        if self._loading or not self.profile:
            return
        self.dirty = True
        self._status()
        self._refresh_layout_preview()
        self._refresh_table()

    def _background_value(self):
        return {"kind": self.background_select.currentData() or "none", "reduced_motion": self.reduced_motion.isChecked()}

    def _background_changed(self, *_):
        if self._loading or not self.profile:
            return
        self.actuation.set_reduced_motion(self._global_reduced_motion or self.reduced_motion.isChecked())
        self.dirty = True
        self._status()
        self.reduced_motion.setProperty("active", self.reduced_motion.isChecked())
        _repolish(self.reduced_motion)
        self.background_changed.emit(self._background_value())

    def _name_changed(self, *_) -> None:
        if not self._loading and self.profile:
            self.name.set_error(not self.name.text().strip())
            self.dirty = True
            self._applied_to_keyboard = False
            self._status()

    def _height_changed(self, value: float) -> None:
        if self._loading or not self.draft:
            return
        key, _ = self._current_key()
        if key:
            self.draft["travel"][key] = round(value * 100)
            self.table.item(self.table.currentRow(), 1).setText(f"{value:.2f}")
            self.dirty = True
            self._applied_to_keyboard = False
            self._status()

    def _mapping_changed(self, index: int) -> None:
        if self._loading or not self.draft:
            return
        key, _ = self._current_key()
        code = self.mapping.itemData(index)
        if key and code is not None:
            self.draft["maps"][self._pair()][key] = code
            self.table.item(self.table.currentRow(), 2).setText(f"{self._code_label(code)} · 0x{code:08X}")
            self.keyboard_function.set_current_code(code)
            self.dirty = True
            self._applied_to_keyboard = False
            self._status()

    def _code_label(self, code: int) -> str:
        return self._system_labels.get(code) or decode_keycode(code).label

    def _refresh_mapping_labels(self) -> None:
        current = self.mapping.currentData()
        self.mapping.blockSignals(True)
        self.mapping.clear()
        for entry in KEYCODE_CATALOG:
            self.mapping.addItem(f"{self._code_label(entry.keycode)} · 0x{entry.keycode:08X}", entry.keycode)
        self.mapping.setCurrentIndex(self.mapping.findData(current))
        self.mapping.blockSignals(False)

    def attach_keyboard(self, keyboard) -> None:
        self.physical_keyboard = keyboard
        self._center_layout.insertWidget(self._center_layout.indexOf(self.table), keyboard)
        keyboard.selection_changed.connect(self._physical_key_selected)
        self.table.hide()

        seg = QFrame()
        seg.setObjectName("profile-segmented")
        seg.setFixedHeight(TOKENS.control_height)
        seg_lay = QHBoxLayout(seg)
        seg_lay.setContentsMargins(3, 2, 3, 2)
        seg_lay.setSpacing(2)
        self._view_buttons = []
        for title, visual in [("Teclado visual", True), ("Lista de teclas", False)]:
            button = QPushButton(title)
            button.setProperty("role", "profile-seg")
            button.setProperty("active", visual)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, show=visual: self._set_visual_mode(show))
            seg_lay.addWidget(button)
            self._view_buttons.append((visual, button))
        self._view_segment = seg
        self._top_row.addWidget(seg)

    def _set_visual_mode(self, show_visual: bool) -> None:
        if self.physical_keyboard is not None:
            self.physical_keyboard.setVisible(show_visual)
        self.table.setVisible(not show_visual)
        for is_vis, btn in self._view_buttons:
            btn.setProperty("active", is_vis == show_visual)
            _repolish(btn)

    def _physical_key_selected(self, keys) -> None:
        if keys:
            row = next((i for i, (key, _) in enumerate(self._keys) if int(key) == keys[-1]), None)
            if row is not None:
                self.table.selectRow(row)
                self._load_key()

    def _visual_mapping_selected(self, code: int, all_layers: bool = False) -> None:
        if not self.draft:
            return
        if self.mapping.findData(code) < 0:
            self.mapping.addItem(f"{self._code_label(code)} · 0x{code:08X}", code)
        self.mapping.setCurrentIndex(self.mapping.findData(code))
        self._mapping_changed(self.mapping.currentIndex())
        if all_layers:
            key, _ = self._current_key()
            if key:
                for layer, _, _ in VISIBLE_LAYERS:
                    self.draft["maps"][f"{self.system.currentData()}:{int(layer)}"][key] = code
        self._sync_change_indicators()
        suffix = " nas 3 camadas" if all_layers else ""
        self._set_status_pill(
            f"Alterações pendentes{suffix} · use Salvar e aplicar para gravar no teclado",
            "pending",
        )

    def _sync_change_indicators(self):
        if not self.draft or not self.defaults:
            return
        from .themes import PROFILE_CHANGED_BG, PROFILE_CHANGED_FG
        modified = changed_keys(self.draft, self.defaults, self._pair())
        for row, (key, _) in enumerate(self._keys):
            for column in range(self.table.columnCount()):
                item = self.table.item(row, column)
                if item:
                    item.setBackground(QBrush(QColor(PROFILE_CHANGED_BG)) if key in modified else QBrush())
                    item.setForeground(QBrush(QColor(PROFILE_CHANGED_FG)) if key in modified else QBrush())
        if self.physical_keyboard:
            for key, button in self.physical_keyboard.keys:
                identity = str(key['id'])
                button.profile_modified = identity in modified
                default_code = self.defaults['maps'][self._pair()].get(identity)
                current_code = self.draft['maps'][self._pair()].get(identity)
                if default_code is not None and current_code is not None:
                    button.setToolTip(f"{button.base_label_text} · atual: {self._code_label(current_code)}\nPadrão do perfil: {self._code_label(default_code)}\nAtivação: {self.draft['travel'].get(identity, 0)/100:.2f} mm")
                button.update()
        reference = "referência inicial do perfil" if self.defaults_source == 'profile_initial' else "referência da configuração anteriormente salva"
        self.changed_legend.setText(f"Verde claro: {len(modified)} tecla(s) alterada(s) nesta camada ou na altura · {reference}.")
        self.restore_defaults_button.setEnabled(any(changed_keys(self.draft, self.defaults, pair) for pair in self.draft['maps']))

    def _confirm_restore_defaults(self):
        if not self.defaults:
            return
        self.draft = deepcopy(self.defaults)
        self.restore_prompt.hide()
        self.dirty = True
        self._applied_to_keyboard = False
        self._refresh_table()
        self._status()
        self._set_status_pill("Padrões restaurados no rascunho · use Salvar e aplicar para gravar no teclado", "pending")

    def _set_status_pill(self, text: str, state: str) -> None:
        self.status.setText(text)
        self.status.setProperty("state", state)
        _repolish(self.status)

    def _status(self) -> None:
        self._sync_change_indicators()
        if not self.profile:
            self._set_status_pill("", "local")
        elif self.dirty:
            self._set_status_pill("● Alterações pendentes (não salvas)", "pending")
        elif self._applied_to_keyboard:
            self._set_status_pill("● Aplicado ao teclado", "applied")
        else:
            self._set_status_pill("● Salvo no computador", "local")
        self.save_button.setEnabled(self.dirty)
        self.revert.setEnabled(self.dirty)

    def _discard(self) -> None:
        if self.profile:
            self.load(
                self.profile,
                [({"id": int(k), "name": label}, None) for k, label in self._keys],
                applied=self._applied_to_keyboard,
                animate=False,
            )

    def save(self) -> bool:
        if not self.profile:
            return False
        if not self.name.text().strip():
            self.name.set_error(True)
            self._set_status_pill("Informe um nome para o perfil.", "error")
            self.name.setFocus()
            return False
        self.name.set_error(False)
        try:
            validate_snapshot(self.draft, [int(k) for k in self.draft["travel"]])
            self.profile = save_profile(self.name.text(), deepcopy(self.draft), self.profile["id"], background=self._background_value(), layout_binding=self._layout_binding_value(), defaults=self.defaults, shortcut=self.shortcut.text())
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self._set_status_pill(str(exc), "error")
            return False
        self.dirty = False
        self._applied_to_keyboard = False
        self._status()
        self.saved.emit(self.profile)
        return True

    def _save_and_apply(self) -> None:
        if self.save():
            self.apply_requested.emit(self.profile["id"])
