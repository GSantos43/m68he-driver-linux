import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from m68he.saved_profiles import save_profile, load_profiles, profile_defaults, changed_keys
from m68he.keymap import VISIBLE_SYSTEMS, VISIBLE_LAYERS


def snapshot():
    return {'travel': {'1': 200, '2': 120}, 'maps': {f'{int(s)}:{int(l)}': {'1': 0x29, '2': 0xff123456} for s, _ in VISIBLE_SYSTEMS for l, _, _ in VISIBLE_LAYERS}}


class ProfileDefaultsTests(unittest.TestCase):
    def test_defaults_remain_immutable_after_multiple_saves_and_capture_refresh(self):
        original = snapshot()
        with tempfile.TemporaryDirectory() as directory, patch('m68he.saved_profiles.profile_directory', return_value=Path(directory)):
            profile = save_profile('Coding', original)
            edited = deepcopy(original)
            edited['maps']['0:0']['1'] = 0x31
            edited['travel']['2'] = 150
            save_profile('Coding', edited, profile['id'])
            loaded = load_profiles()[0]
            self.assertEqual(loaded['defaults'], original)
            self.assertEqual(loaded['snapshot'], edited)
            self.assertEqual(changed_keys(edited, original, '0:0'), {'1','2'})
            self.assertEqual(changed_keys(edited, original, '0:1'), {'2'})

    def test_legacy_reference_is_explicitly_not_factory_data(self):
        defaults, source = profile_defaults({'snapshot':snapshot()})
        self.assertEqual(source, 'legacy_saved')
        defaults['maps']['0:0']['1'] = 0
        self.assertEqual(snapshot()['maps']['0:0']['1'], 0x29)

    def test_duplicate_preserves_original_reference_and_unknown_32_bit_codes(self):
        original = snapshot()
        edited = deepcopy(original)
        edited['maps']['0:0']['1'] = 0x31
        with tempfile.TemporaryDirectory() as directory, patch('m68he.saved_profiles.profile_directory', return_value=Path(directory)):
            duplicate = save_profile('Cópia', edited, defaults=original)
            self.assertEqual(duplicate['defaults']['maps']['0:0']['2'], 0xff123456)
            self.assertEqual(changed_keys(duplicate['snapshot'], duplicate['defaults'], '0:0'), {'1'})
