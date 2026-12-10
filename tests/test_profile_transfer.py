import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch,Mock
from m68he import saved_profiles as store
from m68he.profile_transfer import export_profile,import_profile,MAX_FILE_BYTES


class ProfileTransferTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.root=Path(self.temp.name)
        self.patch=patch.object(store,'profile_directory',return_value=self.root/'profiles');self.patch.start()
        self.snapshot={'travel':{'1':120},'maps':{f'{int(s)}:{int(l)}':{'1':0xff123456} for s,_ in store.VISIBLE_SYSTEMS for l,_,_ in store.VISIBLE_LAYERS}}
        self.profile=store.save_profile('Coding',self.snapshot,background={'kind':'matrix','reduced_motion':True},layout_binding={'layout':'br','variant':'abnt2','auto':True},shortcut='Ctrl+Alt+1')
        self.file=self.root/'coding.json'

    def tearDown(self):
        self.patch.stop();self.temp.cleanup()

    def test_roundtrip_preserves_layers_defaults_background_and_layout(self):
        defaults=deepcopy(self.profile['defaults']);defaults['travel']['1']=200
        self.profile['defaults']=defaults;self.profile['defaults_source']='legacy_saved'
        export_profile(self.profile,self.file)
        with patch.object(store,'apply') as hardware:
            imported,notes=import_profile(self.file,[1])
            hardware.assert_not_called()
        self.assertNotEqual(imported['id'],self.profile['id'])
        self.assertEqual(imported['snapshot'],self.snapshot)
        self.assertEqual(imported['defaults'],defaults)
        self.assertEqual(imported['defaults_source'],'legacy_saved')
        self.assertEqual(imported['background'],self.profile['background'])
        self.assertEqual(imported['layout_binding'],{'layout':'br','variant':'abnt2','auto':False})
        self.assertEqual(imported['shortcut'],'')
        self.assertIn('importado',imported['name'])
        self.assertEqual(len(notes),3)
        original=next(p for p in store.load_profiles() if p['id']==self.profile['id'])
        self.assertEqual(original,self.profile | {'defaults':self.snapshot,'defaults_source':'profile_initial'})

    def test_nonconflicting_shortcut_is_retained_and_repeated_import_names_are_unique(self):
        self.profile['shortcut']='Ctrl+Alt+2'
        export_profile(self.profile,self.file)
        first,_=import_profile(self.file,[1]);second,_=import_profile(self.file,[1])
        self.assertEqual(first['shortcut'],'Ctrl+Alt+2')
        self.assertEqual(second['shortcut'],'')
        self.assertNotEqual(first['name'],second['name'])
        self.assertEqual(len(store.load_profiles()),3)

    def test_accepts_legacy_local_json_with_bom_without_trusting_identity(self):
        raw=deepcopy(self.profile);raw['id']='../../other';raw.pop('defaults');raw.pop('defaults_source')
        self.file.write_text('\ufeff'+json.dumps(raw),encoding='utf-8')
        imported,_=import_profile(self.file,[1])
        self.assertEqual(len(imported['id']),32)
        self.assertEqual(imported['defaults'],self.snapshot)
        self.assertEqual(imported['defaults_source'],'legacy_saved')

    def test_invalid_files_never_create_profiles(self):
        cases=[[],{}, {'format':'another-app','version':1}, {'format':'m68he-profile','version':99}]
        for field,value in [('snapshot',[]),('defaults',{'travel':{},'maps':{}}),('name',''),('background',{'kind':[]}),('layout_binding',{'layout':'../../bad'}),('version',True)]:
            data=deepcopy(self.profile);data[field]=value;cases.append(data)
        for data in cases:
            with self.subTest(data=data):
                self.file.write_text(json.dumps(data))
                with self.assertRaises(ValueError):import_profile(self.file,[1])
                self.assertEqual(len(store.load_profiles()),1)
        self.file.write_text('{broken')
        with self.assertRaises(ValueError):import_profile(self.file,[1])

    def test_layout_incompatible_missing_layers_and_invalid_values_are_rejected(self):
        export_profile(self.profile,self.file)
        with self.assertRaises(ValueError):import_profile(self.file,[1,2])
        for mutate in [lambda d:d['snapshot']['maps'].pop('0:0'),lambda d:d['snapshot']['travel'].update({'1':341}),lambda d:d['snapshot']['maps']['0:0'].update({'1':2**32})]:
            data=deepcopy(self.profile);mutate(data);self.file.write_text(json.dumps(data))
            with self.assertRaises(ValueError):import_profile(self.file,[1])
        self.assertEqual(len(store.load_profiles()),1)

    def test_size_limit_and_export_overwrite_are_enforced(self):
        self.file.write_bytes(b' '* (MAX_FILE_BYTES+1))
        with self.assertRaises(ValueError):import_profile(self.file,[1])
        self.file.write_text('original')
        with self.assertRaises(FileExistsError):export_profile(self.profile,self.file)
        self.assertEqual(self.file.read_text(),'original')
        export_profile(self.profile,self.file,overwrite=True)
        self.assertEqual(json.loads(self.file.read_text())['format'],'m68he-profile')
        self.assertFalse(list(self.root.glob('.m68-profile-*')))
        with self.assertRaises(ValueError):export_profile(self.profile,self.root/'profiles'/'x.json')

    def test_gui_import_uses_native_picker_and_selects_local_copy_offline(self):
        from m68he.qt_gui import MainWindow
        export_profile(self.profile,self.file)
        window=SimpleNamespace(profile_editor=SimpleNamespace(can_leave=lambda:True),
            _selected_saved_profile=lambda:None,_profile_transfer_directory=str(self.root),
            keyboard=SimpleNamespace(keys=[({'id':1},None)]),_layout_auto_attempt=None,
            _refresh_saved_profiles=Mock(),_select_editor_profile=Mock(),saved_profile_status=Mock(),statusBar=lambda:Mock())
        with patch('m68he.qt_gui.QFileDialog.getOpenFileName',return_value=(str(self.file),'')),patch.object(store,'apply') as apply:
            MainWindow._open_profile_transfer(window,'import')
            apply.assert_not_called()
        window._select_editor_profile.assert_called_once()
        selected=window._select_editor_profile.call_args.args[0]
        self.assertNotEqual(selected,self.profile['id'])
        self.assertIn('importado',window.saved_profile_status.setText.call_args.args[0])

    def test_cancelled_native_import_changes_nothing(self):
        from m68he.qt_gui import MainWindow
        window=SimpleNamespace(profile_editor=SimpleNamespace(can_leave=lambda:True),_selected_saved_profile=lambda:None,_profile_transfer_directory=str(self.root))
        with patch('m68he.qt_gui.QFileDialog.getOpenFileName',return_value=('','')):
            MainWindow._open_profile_transfer(window,'import')
        self.assertEqual(len(store.load_profiles()),1)
