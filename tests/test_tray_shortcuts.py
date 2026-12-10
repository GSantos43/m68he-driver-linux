import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import ctypes
import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon,QPixmap
from PySide6.QtTest import QTest
from m68he.profile_shortcuts import GlobalProfileShortcuts,XEvent
from m68he.tray_loading import TrayLoading


class FakeTray:
    def __init__(self):
        pixmap=QPixmap(32,32);pixmap.fill()
        self.current=QIcon(pixmap)
        self.tooltip=''
    def icon(self): return self.current
    def setIcon(self,icon): self.current=icon
    def setToolTip(self,text): self.tooltip=text


class FakeX:
    def __init__(self,events): self.events=list(events)
    def XPending(self,display): return len(self.events)
    def XNextEvent(self,display,pointer):
        kind,code,state=self.events.pop(0)
        event=ctypes.cast(pointer,ctypes.POINTER(XEvent)).contents
        event.key.type=kind;event.key.keycode=code;event.key.state=state
    def XCloseDisplay(self,display): pass


class TrayShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.app=QApplication.instance() or QApplication([])

    def test_global_dispatch_without_active_window_and_with_lock_keys(self):
        with patch.dict(os.environ,{'XDG_SESSION_TYPE':'wayland'}):
            backend=GlobalProfileShortcuts()
        backend.display=1
        # Ctrl+Shift+H with CapsLock and NumLock enabled, including autorepeat.
        backend.bindings={(43,5):'coding'}
        backend.x=FakeX([(2,43,23),(2,43,23),(3,43,23),(2,43,5)])
        received=[];backend.activated.connect(received.append)
        self.assertIsNone(self.app.activeWindow())
        backend.poll()
        self.assertEqual(received,['coding','coding'])
        backend.close()

    def test_tray_animates_without_visible_window_and_restores_icon(self):
        tray=FakeTray();normal=tray.icon().cacheKey()
        loading=TrayLoading(tray)
        loading.start('Coding')
        self.assertTrue(loading.timer.isActive())
        self.assertIn('Coding',tray.tooltip)
        first=tray.icon().pixmap(64,64).toImage()
        QTest.qWait(160)
        self.assertNotEqual(first,tray.icon().pixmap(64,64).toImage())
        loading.stop()
        self.assertFalse(loading.timer.isActive())
        self.assertEqual(tray.icon().cacheKey(),normal)

    def test_restart_and_error_completion_do_not_leave_timer_running(self):
        tray=FakeTray();loading=TrayLoading(tray)
        loading.start('Coding');loading.start('Gaming')
        self.assertIn('Gaming',tray.tooltip)
        loading.stop();loading.stop()
        self.assertFalse(loading.timer.isActive())

    def test_hidden_profile_activation_uses_tray_without_overlay_or_focus(self):
        from m68he.qt_gui import MainWindow
        loading=Mock()
        window=SimpleNamespace(
            _connected=True, _saved_profile_pending=None, _profile_busy=False,
            _keymap_drafts={}, _keymap_baselines={}, _mural_streaming=False,
            _tray_loading=loading, _req_clear_spotlight=Mock(),
            _workbench_shell=Mock(), titlebar=Mock(), _profile_loading=None,
            isVisible=lambda:False, saved_profile_status=Mock(),
            statusBar=lambda:Mock(), _req_saved_profile=Mock(),
            keyboard=SimpleNamespace(keys=[]))
        profile={'id':'coding','name':'Coding','snapshot':{'maps':{},'travel':{}}}
        MainWindow._run_saved_profile(window,'apply',profile)
        loading.start.assert_called_once_with('Coding')
        self.assertIsNone(window._profile_loading)
        window._req_saved_profile.emit.assert_called_once_with('apply',profile['snapshot'],[])
