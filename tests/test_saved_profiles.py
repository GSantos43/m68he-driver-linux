import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from m68he import saved_profiles as profiles


class SavedProfileTests(unittest.TestCase):
    def snapshot(self):
        return {'travel': {'1': 120}, 'maps': {f'{int(s)}:{int(l)}': {'1': 0xff123456} for s, _ in profiles.VISIBLE_SYSTEMS for l, _, _ in profiles.VISIBLE_LAYERS}}

    def test_roundtrip_preserves_layers_and_32_bit_codes(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(profiles, 'profile_directory', return_value=Path(directory)):
            saved = profiles.save_profile('Trabalho', self.snapshot())
            self.assertEqual(profiles.load_profiles(), [saved])
            profiles.save_profile('Jogos', self.snapshot(), saved['id'])
            self.assertEqual(len(profiles.load_profiles()), 1)
            self.assertEqual(profiles.load_profiles()[0]['name'], 'Jogos')

    def test_shortcut_persists_and_duplicate_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(profiles, 'profile_directory', return_value=Path(directory)):
            saved = profiles.save_profile('Coding', self.snapshot(), shortcut='Ctrl+Alt+1')
            saved = profiles.save_profile('Coding PT', self.snapshot(), saved['id'])
            self.assertEqual(saved['shortcut'], 'Ctrl+Alt+1')
            with self.assertRaisesRegex(ValueError, 'já está associado'):
                profiles.save_profile('Gaming', self.snapshot(), shortcut='Ctrl+Alt+1')
            saved = profiles.save_profile('Coding PT', self.snapshot(), saved['id'], shortcut='')
            self.assertEqual(saved['shortcut'], '')
            profiles.save_profile('Gaming', self.snapshot(), shortcut='Ctrl+Alt+1')

    def test_invalid_snapshot_never_touches_hardware(self):
        snapshot = self.snapshot()
        snapshot['travel']['1'] = 500
        with patch.object(profiles, 'capture') as capture:
            with self.assertRaises(ValueError):
                profiles.apply(object(), snapshot, [1])
            capture.assert_not_called()

    def test_failed_apply_restores_original_and_retains_backup(self):
        target = self.snapshot()
        before = self.snapshot()
        before['travel']['1'] = 200
        with tempfile.TemporaryDirectory() as directory, patch.object(profiles, 'profile_directory', return_value=Path(directory)/'profiles'), patch.object(profiles, 'capture', return_value=before), patch.object(profiles, '_write', side_effect=[OSError('readback'), None]) as write:
            with self.assertRaisesRegex(OSError, 'estado anterior restaurado'):
                profiles.apply(object(), target, [1])
            self.assertEqual(write.call_args_list[1].args[1], before)
            self.assertTrue((Path(directory)/'profile-restore-backup.json').exists())

    def test_missing_layer_rejected(self):
        snapshot = self.snapshot()
        snapshot['maps'].pop(next(iter(snapshot['maps'])))
        with self.assertRaises(ValueError):
            profiles.validate_snapshot(snapshot, [1])

    def test_capture_includes_both_systems_and_all_three_layers(self):
        with patch.object(profiles, 'get_key_travel', return_value=120), patch.object(profiles, 'get_keymaps', return_value={1: 0xff123456}) as maps:
            result = profiles.capture(object(), [1])
            self.assertEqual(result, self.snapshot())
            self.assertEqual(maps.call_count, 6)

    def test_writes_verify_each_layer_and_preserve_codes(self):
        with patch.object(profiles, 'set_key_travel') as travel, patch.object(profiles, 'set_keymaps') as maps:
            profiles._write(object(), self.snapshot())
            self.assertEqual(travel.call_args.args[1:], (1, 120))
            self.assertEqual(maps.call_count, 6)
            self.assertTrue(all(call.kwargs['verify'] for call in maps.call_args_list))
            self.assertTrue(all(call.args[1] == {1: 0xff123456} for call in maps.call_args_list))

    def test_apply_progress_finishes_after_verified_writes(self):
        messages = []
        with tempfile.TemporaryDirectory() as directory, patch.object(profiles, 'profile_directory', return_value=Path(directory)/'profiles'), patch.object(profiles, 'get_key_travel', return_value=120), patch.object(profiles, 'get_keymaps', return_value={1: 0xff123456}), patch.object(profiles, 'set_key_travel'), patch.object(profiles, 'set_keymaps'):
            profiles.apply(object(), self.snapshot(), [1], progress=lambda *args: messages.append(args))
        self.assertTrue(messages[0][0].startswith('Backup'))
        self.assertEqual(messages[-1][1], messages[-1][2])
        self.assertTrue(all(a[1] <= b[1] for a,b in zip(messages,messages[1:])))
