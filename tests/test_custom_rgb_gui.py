"""Regression tests for custom per-key RGB protocol validation and GUI state machine."""

from __future__ import annotations

import os
import unittest

from m68he.protocol import (
    CUSTOM_RGB_EFFECT_ID,
    CustomRgbWriteResult,
    MainRgb,
    encode_frame,
    get_active_profile,
    get_custom_main_rgb,
    get_keymaps,
    set_active_profile,
    set_custom_main_rgb,
    write_custom_main_rgb_checked,
)
from m68he.transport import DeviceInfo, HidTransport, make_output_report


class FakeHid:
    def __init__(self, responses: list[bytes] | None = None) -> None:
        self.writes: list[bytes] = []
        self._queued: list[bytes] = list(responses or [])
        self._inbox: list[bytes] = []
        self.opened = False

    def open_path(self, _path) -> None:
        self.opened = True

    def set_nonblocking(self, _value: int) -> None:
        pass

    def write(self, report: bytes) -> int:
        self.writes.append(report)
        if self._queued:
            self._inbox.append(self._queued.pop(0))
        return len(report)

    def read(self, _length: int) -> list[int]:
        if self._inbox:
            return list(self._inbox.pop(0))
        return []

    def close(self) -> None:
        self.opened = False


def make_report(command: int, parameter: int = 0, data: bytes = b"") -> bytes:
    return make_output_report(encode_frame(command, parameter, data))


class CustomRgbProtocolStrictValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.info = DeviceInfo(b"/dev/fake", "M68 HE", "BY Tech", "TEST", 0x0102)

    def test_get_custom_main_rgb_rejects_swapped_key_id_order(self) -> None:
        # Request [1, 2], device responds with [2, 1] -> must raise ValueError
        swapped = (2).to_bytes(2, "big") + bytes((1, 2, 3)) + (1).to_bytes(2, "big") + bytes((4, 5, 6))
        fake = FakeHid([make_report(0x86, 0x00, swapped)])
        with HidTransport(self.info, backend=fake) as transport:
            with self.assertRaises(ValueError):
                get_custom_main_rgb(transport, [1, 2])

    def test_set_custom_main_rgb_rejects_truncated_or_swapped_ack(self) -> None:
        # Swapped key ID in 0x06/00 ACK must raise ValueError
        bad_ack = (99).to_bytes(2, "big") + bytes((255, 0, 0))
        fake = FakeHid([make_report(0x06, 0x00, bad_ack)])
        with HidTransport(self.info, backend=fake) as transport:
            with self.assertRaises(ValueError):
                write_custom_main_rgb_checked(transport, {1: (255, 0, 0)})

        # Truncated ACK must also raise ValueError on verify=False
        fake_trunc = FakeHid([make_report(0x06, 0x00, b"\x00\x01\xff")])
        with HidTransport(self.info, backend=fake_trunc) as transport:
            with self.assertRaises(ValueError):
                set_custom_main_rgb(transport, {1: (255, 0, 0)}, verify=False)

    def test_set_custom_main_rgb_verify_raises_on_echo_only_mismatch(self) -> None:
        echo = (1).to_bytes(2, "big") + bytes((255, 0, 0))
        old_rb = (1).to_bytes(2, "big") + bytes((0, 165, 0))
        fake = FakeHid([
            make_report(0x06, 0x00, echo),
            make_report(0x86, 0x00, old_rb),
        ])
        with HidTransport(self.info, backend=fake) as transport:
            with self.assertRaises(OSError) as ctx:
                set_custom_main_rgb(transport, {1: (255, 0, 0)}, verify=True)
            self.assertIn("ID 1", str(ctx.exception))

    def test_get_keymaps_rejects_swapped_key_ids(self) -> None:
        swapped = (
            (30).to_bytes(2, "big") + (0x0000001A).to_bytes(4, "big")
            + (1).to_bytes(2, "big") + (0x00000029).to_bytes(4, "big")
        )
        fake = FakeHid([make_report(0x83, 0x00, swapped)])
        with HidTransport(self.info, backend=fake) as transport:
            with self.assertRaises(ValueError):
                get_keymaps(transport, [1, 30], layer=0, system=0)

    def test_onboard_profile_read_and_switch_zero_length_payload_byte(self) -> None:
        # Simulate M68 HE v2 fw 02 01: 0x90/0x00 sets data_length=0 and puts profile ID at payload[6]
        def make_zero_len_profile_report(pid: int) -> bytes:
            payload = bytearray(63)
            payload[:6] = bytes((0x90, 0x00, 0x00, 0x01, 0x00, 0x00))
            payload[6] = pid
            payload[62] = (255 - ((sum(payload) + 0x09) & 0xFF)) & 0xFF
            return make_output_report(bytes(payload))

        fake = FakeHid([
            make_zero_len_profile_report(0),
            make_report(0x10, 0x00, b"\x01"),
            make_zero_len_profile_report(1),
        ])
        with HidTransport(self.info, backend=fake) as transport:
            self.assertEqual(get_active_profile(transport), 0)
            self.assertEqual(set_active_profile(transport, 1, verify=True, settle_s=0.0), 1)
            with self.assertRaises(ValueError):
                set_active_profile(transport, 5, verify=False, settle_s=0.0)


class CustomRgbGuiRobustnessTests(unittest.TestCase):
    def test_out_of_order_disconnect_reconnect_and_separate_intended_vs_confirmed_colors(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from m68he.qt_gui import MainWindow

        app = QApplication.instance() or QApplication([])
        win = MainWindow()
        try:
            win.show_page("rgb", animate=False)
            win._connected = True
            win._rgb_has_hardware_read = True
            win._rgb_effect_id = CUSTOM_RGB_EFFECT_ID
            win._rgb_brightness_val = 20
            win.keyboard.set_rgb_preview_mode(True)
            win._update_rgb_preview()
            win._rgb_epoch = 10

            # 1) Load confirmed hardware baseline: Esc = (0, 165, 0)
            win._on_custom_rgb_loaded(10, {1: (0, 165, 0), 30: (0, 0, 0)})
            esc_btn = win.keyboard.key_by_id[1]
            self.assertFalse(esc_btn.custom_unsaved)
            self.assertIn("#00A500", esc_btn.toolTip())

            # 2) Paint Esc red -> intended=#FF0000, confirmed=#00A500 shown separately
            win._rgb_color.setRgb(255, 0, 0)
            win._on_custom_keys_painted([1])
            win._custom_paint_timer.stop()
            self.assertTrue(esc_btn.custom_unsaved)
            self.assertIsNotNone(esc_btn.custom_confirmed_color)
            assert esc_btn.custom_confirmed_color is not None
            self.assertEqual(
                (esc_btn.custom_confirmed_color.red(), esc_btn.custom_confirmed_color.green(), esc_btn.custom_confirmed_color.blue()),
                (0, 165, 0),
            )
            self.assertIsNotNone(esc_btn.rgb_preview_color)
            assert esc_btn.rgb_preview_color is not None
            self.assertEqual(
                (esc_btn.rgb_preview_color.red(), esc_btn.rgb_preview_color.green(), esc_btn.rgb_preview_color.blue()),
                (255, 0, 0),
            )
            self.assertIn("#FF0000", esc_btn.toolTip())
            self.assertIn("#00A500", esc_btn.toolTip())
            self.assertIn("NÃO SALVO", esc_btn.toolTip())

            # 3) Out-of-order / stale epoch callbacks (including epoch=0 and old epoch=9) MUST be ignored
            stale_success = CustomRgbWriteResult(
                requested={1: (255, 0, 0)},
                echoed={1: (255, 0, 0)},
                readback={1: (255, 0, 0)},
                mismatches={},
                matched=True,
                frames_sent=1,
            )
            win._on_custom_rgb_saved(0, stale_success)
            win._on_custom_rgb_saved(9, stale_success)
            self.assertEqual(win._custom_dirty_keys, {1: (255, 0, 0)})
            self.assertEqual(win._custom_saved_baseline[1], (0, 165, 0))

            # 4) Disconnect and reconnect preserves draft and invalidates previous session epoch
            old_epoch = win._rgb_epoch
            win._reset_disconnected_ui("Desconectado")
            self.assertGreater(win._rgb_epoch, old_epoch)
            self.assertEqual(win._custom_dirty_keys, {1: (255, 0, 0)})

            # Stale response from before disconnect must be ignored
            win._on_rgb_loaded(old_epoch, MainRgb(1, 0, (0, 0, 255), 10, 1))
            self.assertFalse(win._rgb_has_hardware_read)

            # Reconnect and load hardware baseline again -> draft stays visible & separated
            win._connected = True
            win._rgb_has_hardware_read = True
            win._rgb_effect_id = CUSTOM_RGB_EFFECT_ID
            cur_epoch = win._rgb_epoch
            win._on_custom_rgb_loaded(cur_epoch, {1: (0, 165, 0), 30: (0, 0, 0)})
            self.assertEqual(win._custom_dirty_keys, {1: (255, 0, 0)})
            self.assertEqual(win._custom_saved_baseline[1], (0, 165, 0))
            self.assertTrue(win.keyboard.key_by_id[1].custom_unsaved)

            # 5) Retry MUST actually emit _req_write_custom_rgb and NEVER alter visual baseline by itself
            emitted_writes: list[tuple[int, dict]] = []
            win._req_write_custom_rgb.connect(lambda ep, batch: emitted_writes.append((ep, dict(batch))))
            win._retry_custom_rgb_writes()
            self.assertEqual(len(emitted_writes), 1)
            self.assertEqual(emitted_writes[0][1], {1: (255, 0, 0)})
            self.assertEqual(win._custom_saved_baseline[1], (0, 165, 0))

            # 6) Activation of CustomMode while dirty keys exist must NOT falsely report saved
            win._custom_busy = False
            win._rgb_busy = True
            win._on_rgb_saved(win._rgb_epoch, MainRgb(19, 7, (0, 0, 0), 20, 0), True)
            self.assertIn("não salvas", win.rgb_status_banner.text())
            self.assertEqual(win._custom_dirty_keys, {1: (255, 0, 0)})

            # 7) On Profile 0 (Fn+X), Custom RGB shows 1-click button to switch to Profile 1 (Fn+C)
            win._rgb_busy = False
            win._on_profile_loaded(win._rgb_epoch, 0)
            self.assertFalse(win.custom_switch_profile_btn.isHidden())
            self.assertIn("Fn+X", win.shadcn_profile_lbl.text())

            # Switching to Profile 1 hides the Profile-0 lock button and updates sidebar + profile cards + header breadcrumb
            win._on_profile_changed(win._rgb_epoch, 1, MainRgb(19, 7, (0, 0, 0), 15, 0), True)
            self.assertEqual(win._active_profile, 1)
            self.assertTrue(win.custom_switch_profile_btn.isHidden())
            self.assertIn("Fn+C", win.shadcn_profile_lbl.text())
            self.assertIn("Fn+C", win.ios_breadcrumb.text())

            # 8) Connecting on default route ('parameters') while CustomMode is already active,
            # receiving custom colors, then opening 'rgb' renders all lit keys immediately
            win._custom_dirty_keys.clear()
            win.show_page("parameters", animate=False)
            win._rgb_epoch += 1
            ep = win._rgb_epoch
            win._on_rgb_loaded(ep, MainRgb(19, 7, (0, 0, 0), 15, 0))
            win._on_custom_rgb_loaded(ep, {1: (255, 0, 4), 98: (0, 145, 255)})
            win.show_page("rgb", animate=False)
            esc_btn2 = win.keyboard.key_by_id[1]
            self.assertIsNotNone(esc_btn2.rgb_preview_color)
            assert esc_btn2.rgb_preview_color is not None
            self.assertEqual(
                (esc_btn2.rgb_preview_color.red(), esc_btn2.rgb_preview_color.green(), esc_btn2.rgb_preview_color.blue()),
                (255, 0, 4),
            )
            self.assertGreater(esc_btn2.rgb_preview_color.alpha(), 100)
        finally:
            app.removeEventFilter(win)
            win.scan_timer.stop()
            win._mural_timer.stop()
            win.close()
            if win._hid_thread.isRunning():
                win._hid_thread.quit()
                win._hid_thread.wait(2000)
            win.deleteLater()
            app.processEvents()

    def test_keyboard_component_behaves_specifically_per_screen_without_mixing_rgb_and_actuation(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from m68he.protocol import RapidTrigger
        from m68he.qt_gui import KeyboardViewMode, MainWindow

        app = QApplication.instance() or QApplication([])
        win = MainWindow(initial_theme_id="shadcn_dark")
        try:
            win._req_read_keys.disconnect()
            win._req_read_keymap.disconnect()
            win._req_set_spotlight.disconnect()
            win._req_clear_spotlight.disconnect()
            win.keyboard.resize(900, 232)
            app.processEvents()

            win._connected = True
            win._rgb_has_hardware_read = True
            win._rgb_epoch = 20
            win.keyboard.set_connected(True)

            # Populate actuation + Rapid Trigger state for Esc(1) and W(30)
            win._on_key_state_read(1, 150, RapidTrigger(True, 20, 20))
            win._on_key_state_read(30, 120, RapidTrigger(True, 10, 10))

            # 1) RGB Custom mode: paint Esc red over green confirmed baseline -> shows RGB draft, NO actuation
            win._rgb_effect_id = CUSTOM_RGB_EFFECT_ID
            win._rgb_brightness_val = 20
            win.show_page("rgb", animate=False)
            self.assertEqual(win.keyboard.mode, KeyboardViewMode.RGB_CUSTOM)

            win._on_custom_rgb_loaded(20, {1: (0, 165, 0), 30: (0, 0, 255)})
            win._rgb_color.setRgb(255, 0, 0)
            win._on_custom_keys_painted([1])
            win._custom_paint_timer.stop()

            esc = win.keyboard.key_by_id[1]
            self.assertEqual(esc.mode, KeyboardViewMode.RGB_CUSTOM)
            self.assertFalse(esc.show_indicators)
            self.assertFalse(esc.acceptDrops())
            self.assertTrue(esc.custom_unsaved)
            self.assertIsNotNone(esc.custom_confirmed_color)
            self.assertIsNotNone(esc.rgb_preview_color)
            self.assertIn("#FF0000", esc.toolTip())
            self.assertIn("NÃO SALVO", esc.toolTip())
            self.assertNotIn("Acionamento", esc.toolTip())

            # Background actuation read while on RGB Custom must NOT overwrite RGB tooltip or show indicators
            win._on_key_state_read(1, 150, RapidTrigger(True, 20, 20))
            self.assertIn("NÃO SALVO", esc.toolTip())
            self.assertNotIn("Acionamento", esc.toolTip())
            self.assertFalse(esc.show_indicators)

            # Clicking in RGB_CUSTOM paints, does NOT select keys
            sel_events: list[list[int]] = []
            paint_events: list[list[int]] = []
            win.keyboard.selection_changed.connect(lambda ids: sel_events.append(list(ids)))
            win.keyboard.custom_keys_painted.connect(lambda ids: paint_events.append(list(ids)))
            w_center = win.keyboard.key_by_id[30].geometry().center()
            win.keyboard._on_canvas_mouse_press(w_center, Qt.KeyboardModifier.NoModifier, 30)
            win.keyboard._on_canvas_mouse_release(w_center, Qt.KeyboardModifier.NoModifier)
            win._custom_paint_timer.stop()
            self.assertEqual(sel_events, [])
            self.assertEqual(paint_events, [[30]])

            # 2) Parameters screen: shows ONLY actuation height & Rapid Trigger; ZERO custom RGB rim/dot/colors
            win.show_page("parameters", animate=False)
            self.assertEqual(win.keyboard.mode, KeyboardViewMode.PARAMETERS)
            self.assertEqual(esc.mode, KeyboardViewMode.PARAMETERS)
            self.assertTrue(esc.show_indicators)
            self.assertFalse(esc.acceptDrops())
            self.assertFalse(esc.custom_unsaved)
            self.assertIsNone(esc.custom_confirmed_color)
            self.assertIsNone(esc.rgb_preview_color)
            self.assertIn("Acionamento: 1.50 mm", esc.toolTip())
            self.assertIn("Rapid Trigger: Ligado", esc.toolTip())
            self.assertNotIn("NÃO SALVO", esc.toolTip())
            self.assertNotIn("0x86/00", esc.toolTip())
            # Unsaved RGB draft is still preserved in memory for when user returns to RGB Custom
            self.assertEqual(win._custom_dirty_keys[1], (255, 0, 0))

            # Background custom RGB callback while on Parameters must NOT leak amber rim/dot onto Parameters
            win._on_custom_rgb_loaded(20, {1: (0, 165, 0), 30: (0, 0, 255)})
            self.assertFalse(esc.custom_unsaved)
            self.assertIsNone(esc.custom_confirmed_color)
            self.assertIsNone(esc.rgb_preview_color)
            self.assertIn("Acionamento: 1.50 mm", esc.toolTip())

            # Clicking in Parameters selects keys and does NOT paint RGB
            paint_events.clear()
            sel_events.clear()
            esc_center = esc.geometry().center()
            win.keyboard._on_canvas_mouse_press(esc_center, Qt.KeyboardModifier.NoModifier, 1)
            win.keyboard._on_canvas_mouse_release(esc_center, Qt.KeyboardModifier.NoModifier)
            self.assertEqual(sel_events, [[1]])
            self.assertEqual(paint_events, [])

            # 3) RGB Standard Effect (non-custom): read-only lighting preview, no selection, no actuation, no draft rim
            win._rgb_effect_id = 2  # Breathing
            win.show_page("rgb", animate=False)
            self.assertEqual(win.keyboard.mode, KeyboardViewMode.RGB_EFFECT)
            self.assertFalse(esc.show_indicators)
            self.assertFalse(esc.custom_unsaved)
            self.assertIsNone(esc.custom_confirmed_color)
            self.assertIsNotNone(esc.rgb_preview_color)
            self.assertIn("Prévia RGB", esc.toolTip())
            self.assertNotIn("Acionamento", esc.toolTip())
            self.assertNotIn("NÃO SALVO", esc.toolTip())

            sel_events.clear()
            paint_events.clear()
            win.keyboard._on_canvas_mouse_press(w_center, Qt.KeyboardModifier.NoModifier, 30)
            win.keyboard._on_canvas_mouse_release(w_center, Qt.KeyboardModifier.NoModifier)
            self.assertEqual(sel_events, [])
            self.assertEqual(paint_events, [])

            # 4) Returning to RGB Custom restores preserved unsaved draft visuals cleanly
            win._rgb_effect_id = CUSTOM_RGB_EFFECT_ID
            win.show_page("rgb", animate=False)
            self.assertEqual(win.keyboard.mode, KeyboardViewMode.RGB_CUSTOM)
            self.assertTrue(esc.custom_unsaved)
            self.assertIsNotNone(esc.custom_confirmed_color)
            self.assertIn("#FF0000", esc.toolTip())
            self.assertIn("NÃO SALVO", esc.toolTip())

            # 5) Basic Key (Keymap) screen: layer legends + drops enabled, no actuation, no RGB, no actuation read spam
            win._keymap_baselines[(0, 0)] = {1: 0x00000029}
            win._keymap_drafts[(0, 0)] = {1: 0x0000002A}
            win.show_page("basic", animate=False)
            self.assertEqual(win.keyboard.mode, KeyboardViewMode.KEYMAP)
            self.assertFalse(esc.show_indicators)
            self.assertFalse(esc.custom_unsaved)
            self.assertIsNone(esc.rgb_preview_color)
            self.assertTrue(esc.acceptDrops())
            self.assertTrue(esc.layer_override_dirty)
            self.assertIn("Camada", esc.toolTip())
            self.assertNotIn("Acionamento", esc.toolTip())
            self.assertNotIn("0x86/00", esc.toolTip())

            read_requests: list[list[int]] = []
            win._req_read_keys.connect(lambda ids: read_requests.append(list(ids)))
            win.keyboard._on_canvas_mouse_press(w_center, Qt.KeyboardModifier.NoModifier, 30)
            win.keyboard._on_canvas_mouse_release(w_center, Qt.KeyboardModifier.NoModifier)
            self.assertEqual(read_requests, [])

            # 6) Advanced / Macro screens: clean SELECT mode, base legends restored
            win.show_page("advanced", animate=False)
            self.assertEqual(win.keyboard.mode, KeyboardViewMode.SELECT)
            self.assertEqual(esc.label_text, esc.base_label_text)
            self.assertFalse(esc.layer_override_dirty)
            self.assertFalse(esc.show_indicators)
            self.assertFalse(esc.custom_unsaved)
            self.assertFalse(esc.acceptDrops())

            # 7) Mural screen (Shadcn Dark has mural_uses_top_keyboard=True): read-only MURAL lighting mode
            win._mural_last_key_colors = {1: (10, 200, 255), 30: (255, 80, 0)}
            win.show_page("mural", animate=False)
            self.assertEqual(win.keyboard.mode, KeyboardViewMode.MURAL)
            self.assertFalse(esc.show_indicators)
            self.assertFalse(esc.custom_unsaved)
            self.assertIsNotNone(esc.rgb_preview_color)
            self.assertIn("Mural RGB", esc.toolTip())
            sel_events.clear()
            win.keyboard._on_canvas_mouse_press(esc_center, Qt.KeyboardModifier.NoModifier, 1)
            win.keyboard._on_canvas_mouse_release(esc_center, Qt.KeyboardModifier.NoModifier)
            self.assertEqual(sel_events, [])

            # 8) Monitor / Device Info screens: read-only MONITOR mode (no selection, no RGB, no actuation)
            win.show_page("monitor", animate=False)
            self.assertEqual(win.keyboard.mode, KeyboardViewMode.MONITOR)
            self.assertFalse(esc.show_indicators)
            self.assertFalse(esc.custom_unsaved)
            self.assertIsNone(esc.rgb_preview_color)
            self.assertFalse(esc.acceptDrops())
            sel_events.clear()
            win.keyboard._on_canvas_mouse_press(esc_center, Qt.KeyboardModifier.NoModifier, 1)
            win.keyboard._on_canvas_mouse_release(esc_center, Qt.KeyboardModifier.NoModifier)
            self.assertEqual(sel_events, [])
        finally:
            app.removeEventFilter(win)
            win.scan_timer.stop()
            win._mural_timer.stop()
            win.close()
            if win._hid_thread.isRunning():
                win._hid_thread.quit()
                win._hid_thread.wait(2000)
            win.deleteLater()
            app.processEvents()

    def test_custom_rgb_brush_and_eraser_drag_paints_continuously(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from m68he.protocol import CustomRgbWriteResult
        from m68he.qt_gui import KeyboardViewMode, MainWindow

        app = QApplication.instance() or QApplication([])
        win = MainWindow(initial_theme_id="shadcn_dark")
        try:
            win._req_write_custom_rgb.disconnect()
            sent_batches: list[tuple[int, dict[int, tuple[int, int, int]]]] = []
            win._req_write_custom_rgb.connect(lambda ep, batch: sent_batches.append((ep, dict(batch))))

            win.resize(1340, 840)
            win.show_page("rgb", animate=False)
            win._connected = True
            win._rgb_has_hardware_read = True
            win._rgb_effect_id = CUSTOM_RGB_EFFECT_ID
            win._rgb_epoch = 30
            win.keyboard.set_mode(KeyboardViewMode.RGB_CUSTOM)
            win._on_custom_rgb_loaded(30, {kid: (0, 0, 0) for kid in win.keyboard.key_by_id})
            app.processEvents()

            # Drag with brush across Q(29) -> W(30) -> E(31) -> R(32)
            row_ids = [29, 30, 31, 32]
            win._set_custom_tool("brush")
            win._rgb_color.setRgb(34, 197, 94)
            pts = [win.keyboard.key_by_id[kid].geometry().center() for kid in row_ids]

            win.keyboard._on_canvas_mouse_press(pts[0], Qt.KeyboardModifier.NoModifier, row_ids[0])
            # Drag must survive _sync_rgb_ui_state() called on the first key press
            self.assertIsNotNone(win.keyboard._drag_origin)
            for pt in pts[1:]:
                win.keyboard._on_canvas_mouse_move(pt)
            for kid in row_ids:
                self.assertEqual(win._custom_key_colors[kid], (34, 197, 94))
                self.assertEqual(win._custom_dirty_keys[kid], (34, 197, 94))

            # Release flushes all dragged keys to hardware immediately
            win.keyboard._on_canvas_mouse_release(pts[-1], Qt.KeyboardModifier.NoModifier)
            self.assertEqual(len(sent_batches), 1)
            ep1, batch1 = sent_batches[0]
            self.assertEqual(set(batch1.keys()), set(row_ids))

            # Paint one more key T(33) while batch1 is still in flight -> auto-flushes when batch1 returns
            t_pt = win.keyboard.key_by_id[33].geometry().center()
            win.keyboard._on_canvas_mouse_press(t_pt, Qt.KeyboardModifier.NoModifier, 33)
            win.keyboard._on_canvas_mouse_release(t_pt, Qt.KeyboardModifier.NoModifier)
            self.assertEqual(len(sent_batches), 1)  # still busy
            win._on_custom_rgb_saved(
                ep1,
                CustomRgbWriteResult(
                    requested=batch1,
                    echoed=batch1,
                    readback=batch1,
                    mismatches={},
                    matched=True,
                    frames_sent=1,
                ),
            )
            self.assertEqual(len(sent_batches), 2)
            ep2, batch2 = sent_batches[1]
            self.assertEqual(batch2, {33: (34, 197, 94)})
            win._on_custom_rgb_saved(
                ep2,
                CustomRgbWriteResult(
                    requested=batch2,
                    echoed=batch2,
                    readback=batch2,
                    mismatches={},
                    matched=True,
                    frames_sent=1,
                ),
            )
            self.assertEqual(win._custom_dirty_keys, {})

            # Now drag with eraser across Q..R -> erases every key along the drag to (0, 0, 0)
            win._set_custom_tool("eraser")
            win.keyboard._on_canvas_mouse_press(pts[0], Qt.KeyboardModifier.NoModifier, row_ids[0])
            self.assertIsNotNone(win.keyboard._drag_origin)
            for pt in pts[1:]:
                win.keyboard._on_canvas_mouse_move(pt)
            for kid in row_ids:
                self.assertEqual(win._custom_key_colors[kid], (0, 0, 0))
            win.keyboard._on_canvas_mouse_release(pts[-1], Qt.KeyboardModifier.NoModifier)
            self.assertEqual(len(sent_batches), 3)
            self.assertEqual(sent_batches[2][1], {kid: (0, 0, 0) for kid in row_ids})
        finally:
            app.removeEventFilter(win)
            win.scan_timer.stop()
            win._mural_timer.stop()
            win.close()
            if win._hid_thread.isRunning():
                win._hid_thread.quit()
                win._hid_thread.wait(2000)
            win.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
