import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from m68he.profile_editor import ProfileEditor
from m68he.profile_controls import AppSelect
from m68he.keymap import VISIBLE_SYSTEMS, VISIBLE_LAYERS
from m68he.themes import THEMES


class ProfileEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.editor = ProfileEditor()
        self.profile = {'id': 'a'*32, 'name': 'Trabalho', 'snapshot': {'travel': {'1': 120, '2': 200}, 'maps': {f'{int(s)}:{int(l)}': {'1': 4, '2': 0xff123456} for s, _ in VISIBLE_SYSTEMS for l, _, _ in VISIBLE_LAYERS}}}
        self.keys = [({'id': 1}, SimpleNamespace(base_label_text='Esc')), ({'id': 2}, SimpleNamespace(base_label_text='A'))]
        self.editor.load(self.profile, self.keys)

    def tearDown(self):
        self.editor.close()

    def test_layer_edits_are_isolated_and_height_is_global(self):
        self.editor.actuation.setValue(1.50)
        self.editor.layer.setCurrentIndex(1)
        self.editor.mapping._choose(self.editor.mapping.findData(5))
        self.assertEqual(self.editor.draft['maps']['0:1']['1'], 5)
        self.assertEqual(self.editor.draft['maps']['0:0']['1'], 4)
        self.assertEqual(self.editor.draft['travel']['1'], 150)
        self.assertEqual(self.profile['snapshot']['travel']['1'], 120)
        self.assertTrue(self.editor.dirty)

    def test_save_preserves_unknown_codes_and_discard_restores(self):
        with tempfile.TemporaryDirectory() as directory, patch('m68he.saved_profiles.profile_directory', return_value=Path(directory)):
            self.editor.name.setText('Jogos')
            self.editor.actuation.setValue(2.10)
            self.assertTrue(self.editor.save())
            self.assertEqual(self.editor.profile['snapshot']['maps']['0:0']['2'], 0xff123456)
            self.editor.actuation.setValue(3)
            self.editor._discard()
            self.assertFalse(self.editor.dirty)
            self.assertEqual(self.editor.draft['travel']['1'], 210)

    def test_unsaved_changes_block_leaving_without_modal(self):
        self.editor.name.setText('Novo')
        self.assertFalse(self.editor.can_leave())
        self.assertIn('Salve ou descarte', self.editor.status.text())

    def test_custom_popover_is_embedded_and_themed(self):
        self.editor.detail_tabs.setCurrentIndex(1)
        self.editor.resize(950, 700)
        self.editor.show()
        for theme in THEMES:
            self.editor.set_theme(theme)
            self.app.processEvents()
            from PySide6.QtTest import QTest
            QTest.qWait(40)
            self.editor.mapping.showPopup()
            self.assertIs(self.editor.mapping._popup.parentWidget(), self.editor)
            self.editor.mapping.hidePopup()
        self.assertIsInstance(self.editor.system, AppSelect)

    def test_filter_controls_do_not_overlap(self):
        self.editor.resize(960, 700)
        self.editor.show()
        self.app.processEvents()
        self.assertLess(self.editor.system.geometry().right(), self.editor.layer.geometry().left())
        self.assertLess(self.editor.layer.geometry().right(), self.editor.search.geometry().left())

    def test_visual_choice_updates_current_layer_and_preserves_other_layers(self):
        self.editor._visual_mapping_selected(0x31)
        self.assertEqual(self.editor.draft['maps']['0:0']['1'], 0x31)
        self.assertEqual(self.editor.draft['maps']['0:1']['1'], 4)
        self.assertEqual(self.editor.draft['maps']['1:0']['1'], 4)
        self.assertTrue(self.editor.dirty)

    def test_explicit_all_layers_does_not_change_other_system(self):
        self.editor._visual_mapping_selected(0x31, all_layers=True)
        for layer in (0, 1, 2):
            self.assertEqual(self.editor.draft['maps'][f'0:{layer}']['1'], 0x31)
            self.assertEqual(self.editor.draft['maps'][f'1:{layer}']['1'], 4)

    def test_pipe_label_uses_active_layout_instead_of_static_iso_label(self):
        with patch('m68he.system_keys.active_character_labels', return_value={0x31: r'\ |', 0x64: '< >'}):
            self.editor.load(self.profile, self.keys)
        index = self.editor.mapping.findData(0x31)
        self.assertIn('|', self.editor.mapping._items[index][0])
        self.assertEqual(self.editor._code_label(0x64), '< >')

    def test_status_states_distinguish_local_pending_and_applied(self):
        self.editor.load(self.profile, self.keys, applied=False)
        self.assertEqual(self.editor.status.property('state'), 'local')
        self.editor.actuation.setValue(1.50)
        self.assertEqual(self.editor.status.property('state'), 'pending')
        self.editor.load(self.profile, self.keys, applied=True)
        self.assertEqual(self.editor.status.property('state'), 'applied')

    def test_visual_picker_search_renders_in_every_theme_and_stays_in_bounds(self):
        self.editor.resize(1100, 700)
        self.editor.show()
        for theme in THEMES:
            self.editor.set_theme(theme)
            self.editor.keyboard_function.show_picker()
            self.app.processEvents()
            popup = self.editor.keyboard_function._popup
            self.assertIsNotNone(popup)
            self.assertTrue(self.editor.rect().contains(popup.geometry()))
            from m68he.widgets import VisualKeyboardPickerWidget
            picker = popup.findChild(VisualKeyboardPickerWidget)
            self.assertIsNotNone(picker)
            picker.set_search_filter('esc')
            self.app.processEvents()
            self.assertFalse(popup.grab().isNull())
            self.editor.keyboard_function.hide_picker()

    def test_fluid_connection_button_lifecycle_and_states(self):
        from m68he.widgets import FluidConnectionButton
        btn = FluidConnectionButton()
        try:
            btn.resize(236, 62)
            self.assertFalse(btn._timer.isActive())
            btn.set_reduced_motion(False)
            btn.show()
            self.app.processEvents()
            self.assertTrue(btn._timer.isActive())
            for theme in THEMES:
                btn.set_theme(theme)
                btn.set_connected(False)
                self.assertFalse(btn.grab().isNull())
                btn.set_connected(True)
                self.assertFalse(btn.grab().isNull())
            btn.set_reduced_motion(True)
            self.assertFalse(btn._timer.isActive())
            btn.set_reduced_motion(False)
            self.assertTrue(btn._timer.isActive())
            btn.hide()
            self.assertFalse(btn._timer.isActive())
        finally:
            btn.close()

    def test_locked_select_emits_disabled_clicked_and_animated_tabs_switch_cleanly(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
        from m68he.widgets import AnimatedTabWidget, ConnectionRequiredOverlay
        host = QWidget()
        host.resize(700, 480)
        lay = QVBoxLayout(host)
        sel = AppSelect()
        sel.addItem('Selecionar perfil…', None)
        sel.addItem('Trabalho', 'work')
        sel.set_locked(True, tooltip='Conecte o M68 HE')
        clicked = []
        sel.disabled_clicked.connect(lambda: clicked.append(True))
        lay.addWidget(sel)
        tabs = AnimatedTabWidget()
        tabs.addTab(QLabel('Aba 1'), 'Perfis mapeados')
        tabs.addTab(QLabel('Aba 2'), 'Memória do teclado')
        lay.addWidget(tabs)
        modal = ConnectionRequiredOverlay(host)
        host.show()
        self.app.processEvents()
        try:
            self.assertFalse(sel.button.isEnabled())
            QTest.mouseClick(sel, Qt.MouseButton.LeftButton)
            self.assertEqual(clicked, [True])
            self.assertIsNone(sel._popup)
            modal.open_prompt(device_available=True)
            self.assertTrue(modal.isVisible())
            for theme in THEMES:
                tabs.set_theme(theme)
                modal.set_theme(theme)
                tabs.setCurrentIndex(1)
                tabs.setCurrentIndex(0)
                self.assertFalse(host.grab().isNull())
            modal.hide()
            self.assertFalse(modal.isVisible())
        finally:
            host.close()

    def test_background_preview_discard_and_save_are_independent_of_keymaps(self):
        from copy import deepcopy
        original = deepcopy(self.editor.draft)
        self.editor.background_select._choose(self.editor.background_select.findData('matrix'))
        self.assertTrue(self.editor.dirty)
        self.assertEqual(self.editor.draft, original)
        self.editor._discard()
        self.assertEqual(self.editor.background_select.currentData(), 'none')
        self.editor.background_select._choose(self.editor.background_select.findData('matrix'))
        with tempfile.TemporaryDirectory() as directory, patch('m68he.saved_profiles.profile_directory', return_value=Path(directory)):
            self.assertTrue(self.editor.save())
            self.assertEqual(self.editor.profile['background']['kind'], 'matrix')
            self.assertEqual(self.editor.profile['snapshot'], original)

    def test_input_layout_binding_updates_preview_and_survives_save(self):
        self.editor.input_layout._choose(self.editor.input_layout.findData(('br', '')))
        self.assertEqual(self.editor._code_label(0x64), r'\ |')
        self.editor.layout_auto.setChecked(True)
        self.assertTrue(self.editor.dirty)
        with tempfile.TemporaryDirectory() as directory, patch('m68he.saved_profiles.profile_directory', return_value=Path(directory)):
            self.assertTrue(self.editor.save())
            self.assertEqual(self.editor.profile['layout_binding'], {'layout':'br','variant':'','auto':True})
        self.editor.input_layout._choose(self.editor.input_layout.findData(('us', '')))
        self.assertEqual(self.editor._code_label(0x64), '< >')
        self.editor._discard()
        self.assertEqual(self.editor.input_layout.currentData(), ('br', ''))

    def test_any_layout_never_keeps_auto_activation_enabled(self):
        self.editor.input_layout._choose(self.editor.input_layout.findData(('us', '')))
        self.editor.layout_auto.setChecked(True)
        self.editor.input_layout._choose(self.editor.input_layout.findData(('', '')))
        self.assertFalse(self.editor.layout_auto.isChecked())
        self.assertFalse(self.editor._layout_binding_value()['auto'])

    def test_restore_defaults_reverts_all_layers_and_heights_without_applying(self):
        from copy import deepcopy
        original = deepcopy(self.editor.draft)
        applied = []
        self.editor.apply_requested.connect(applied.append)
        self.editor._visual_mapping_selected(0x31, all_layers=True)
        self.editor.actuation.setValue(3.0)
        self.editor._confirm_restore_defaults()
        self.assertEqual(self.editor.draft, original)
        self.assertTrue(self.editor.dirty)
        self.assertFalse(applied)

    def test_saved_modified_key_remains_marked_against_initial_reference(self):
        self.editor._visual_mapping_selected(0x31)
        self.assertTrue(self.editor.restore_defaults_button.isEnabled())
        with tempfile.TemporaryDirectory() as directory, patch('m68he.saved_profiles.profile_directory', return_value=Path(directory)):
            self.assertTrue(self.editor.save())
            self.editor.load(self.editor.profile, self.keys, animate=False)
        self.assertEqual(self.editor.defaults['maps']['0:0']['1'], 4)
        self.assertEqual(self.editor.keyboard_function._default_code, 4)
        self.assertTrue(self.editor.restore_defaults_button.isEnabled())

    def test_default_function_is_yellow_in_custom_picker(self):
        from m68he.widgets import VisualKeyboardPickerWidget
        self.editor.show()
        self.editor._visual_mapping_selected(5)
        self.editor.keyboard_function.show_picker()
        self.app.processEvents()
        picker = self.editor.keyboard_function._popup.findChild(VisualKeyboardPickerWidget)
        default = next(button for *_, button in picker._buttons if button.keycode == 4)
        current = next(button for *_, button in picker._buttons if button.keycode == 5)
        self.assertTrue(default.is_default)
        self.assertFalse(default.is_active)
        self.assertTrue(current.is_active)
        self.editor.keyboard_function.hide_picker()

    def test_reveal_finishes_and_reduced_motion_disables_effect(self):
        from PySide6.QtTest import QTest
        self.editor.show()
        self.editor.load(self.profile, self.keys)
        self.app.processEvents()
        QTest.qWait(330)
        self.assertFalse(self.editor._reveal_effect.isEnabled())
        self.editor.set_reduced_motion(True)
        self.editor.load(self.profile, self.keys)
        self.app.processEvents()
        self.assertFalse(self.editor._reveal_effect.isEnabled())

    def test_iso_picker_restores_exact_backslash_default_code(self):
        from m68he.widgets import VisualKeyboardPickerWidget
        picker = VisualKeyboardPickerWidget()
        try:
            chosen = []
            picker.keycode_selected.connect(chosen.append)
            picker.set_active_keycode(0x31)
            picker.set_default_keycode(0x31)
            key = next(button for *_, button in picker._buttons if button.keycode == 0x32)
            self.assertTrue(key.is_active)
            self.assertTrue(key.is_default)
            key.click()
            self.assertEqual(chosen, [0x31])
        finally:
            picker.close()

    def test_actuation_tab_reuses_switch_component_and_synchronizes_slider(self):
        from m68he.actuation import SwitchDepthWidget
        from m68he.qt_gui import SwitchDepthWidget as ParametersSwitch
        self.assertIs(SwitchDepthWidget, ParametersSwitch)
        self.assertIsInstance(self.editor.actuation.visual, ParametersSwitch)
        self.editor.actuation.slider.setValue(175)
        self.assertEqual(self.editor.actuation.value(), 1.75)
        self.assertEqual(self.editor.draft['travel']['1'], 175)
        self.assertEqual(self.editor.actuation.input.value(), 1.75)
        self.assertEqual(self.editor.actuation.visual._target_mm, 1.75)
        self.assertTrue(self.editor.dirty)

    def test_key_detail_tabs_keep_mapping_and_actuation_independent(self):
        self.assertEqual(self.editor.detail_tabs.tabText(0), 'Ativação')
        self.assertEqual(self.editor.detail_tabs.tabText(1), 'Função')
        self.assertFalse(self.editor.detail_tabs.tabIcon(1).isNull())
        before = self.editor.draft['travel']['1']
        self.editor.detail_tabs.setCurrentIndex(1)
        self.editor._visual_mapping_selected(5)
        self.assertEqual(self.editor.draft['maps']['0:0']['1'], 5)
        self.editor.detail_tabs.setCurrentIndex(0)
        self.assertEqual(self.editor.actuation.value(), before/100)
