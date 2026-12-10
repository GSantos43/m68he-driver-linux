import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from m68he.layout_detection import normalize_layout_binding, parse_rules_names, automatic_matches
from m68he.system_keys import character_labels_for_layout
from m68he.saved_profiles import save_profile, load_profiles


class LayoutDetectionTests(unittest.TestCase):
    def test_detected_group_selects_correct_layout_and_variant(self):
        raw = b'evdev\x00pc105\x00us,br,us\x00,,intl\x00grp:win_space_toggle\x00'
        self.assertEqual(parse_rules_names(raw,1)['layout'], 'br')
        self.assertEqual(parse_rules_names(raw,2)['variant'], 'intl')
        self.assertIsNone(parse_rules_names(raw,5))

    def test_unknown_layout_binding_does_not_enable_automatic_apply(self):
        self.assertFalse(normalize_layout_binding({'auto':True})['auto'])
        self.assertEqual(normalize_layout_binding({'layout':'../../invalid'})['layout'], '')

    def test_automatic_matches_require_explicit_opt_in_and_exact_variant(self):
        profiles = [{'id':'br','layout_binding':{'layout':'br','auto':True}}, {'id':'us','layout_binding':{'layout':'us','auto':False}}, {'id':'intl','layout_binding':{'layout':'us','variant':'intl','auto':True}}]
        self.assertEqual([p['id'] for p in automatic_matches(profiles, {'layout':'br'})], ['br'])
        self.assertEqual(automatic_matches(profiles, {'layout':'us'}), [])
        self.assertEqual(automatic_matches(profiles, None), [])

    def test_portuguese_and_english_produce_different_pipe_legends(self):
        br, us = character_labels_for_layout('br'), character_labels_for_layout('us')
        self.assertEqual(br[0x64], r'\ |')
        self.assertEqual(us[0x64], '< >')
        self.assertEqual(us[0x31], r'\ |')

    def test_binding_survives_save_capture_refresh_and_legacy_profiles(self):
        from m68he.keymap import VISIBLE_SYSTEMS, VISIBLE_LAYERS
        snapshot = {'travel':{'1':120},'maps':{f'{int(s)}:{int(l)}':{'1':4} for s,_ in VISIBLE_SYSTEMS for l,_,_ in VISIBLE_LAYERS}}
        with tempfile.TemporaryDirectory() as directory, patch('m68he.saved_profiles.profile_directory', return_value=Path(directory)):
            saved = save_profile('Coding', snapshot, layout_binding={'layout':'br','auto':True})
            save_profile('Coding BR', snapshot, saved['id'])
            self.assertEqual(load_profiles()[0]['layout_binding'], {'layout':'br','variant':'','auto':True})
            generic = save_profile('Genérico', snapshot)
            self.assertFalse(generic['layout_binding']['auto'])

    def test_auto_switch_is_not_retried_repeatedly_or_while_drafts_are_dirty(self):
        from m68he.qt_gui import MainWindow
        profiles = {'coding-us':{'id':'coding-us','layout_binding':{'layout':'us','auto':True}}}
        window = SimpleNamespace(_detected_input_layout=None, _layout_status_labels=[], profile_editor=SimpleNamespace(set_detected_layout=Mock(), dirty=True), _connected=True, _saved_profiles=profiles, _layout_connection_generation=1, _saved_profile_active=None, _layout_auto_attempt=None, _saved_profile_pending=None, _profile_busy=False, _keymap_busy=False, _mural_streaming=False, _keymap_drafts={}, _keymap_baselines={}, _apply_saved_profile=Mock())
        with patch('m68he.layout_detection.detect_active_layout', return_value={'layout':'us'}):
            MainWindow._poll_input_layout(window)
            window._apply_saved_profile.assert_not_called()
            window.profile_editor.dirty = False
            MainWindow._poll_input_layout(window)
            MainWindow._poll_input_layout(window)
            window._apply_saved_profile.assert_called_once_with('coding-us')
