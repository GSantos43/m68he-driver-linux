"""Comprehensive tests for Custom RGB state machine, Keymap codec/layers, Mural, and Stable Fluids."""

from importlib import resources
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from m68he.fluid import FluidConfig, StableFluidSim
from m68he.keymap import (
    KEYCODE_CATALOG,
    KeymapLayer,
    KeymapSystem,
    VISIBLE_LAYERS,
    catalog_for_category,
    decode_keycode,
    decode_macro_keycode,
    decode_rapid_fire_keycode,
    encode_macro_keycode,
    encode_rapid_fire_keycode,
    is_rapid_fire_keycode,
    layer_protocol_param,
    layer_ui_label,
    serialize_keycode,
    summarize_layer_diff,
)
from m68he.mural import (
    MediaFrameSource,
    MuralCrop,
    MuralSettings,
    MuralSetup,
    MuralStrategy,
    is_uniform_color_map,
    load_mural_setups,
    normalize_layout_rects,
    render_preset_frame,
    sample_image_for_keys,
    save_mural_setups,
    select_mural_strategy,
)
from m68he.protocol import (
    CustomRgbWriteResult,
    DeviceFeatures,
    MainRgb,
    decode_frame,
    decode_layer_and_system,
    encode_frame,
    encode_layer_and_system,
    encode_multi_frames,
    get_device_features,
    get_keymaps,
    reset_keymap_layer,
    set_keymaps,
    update_full_keys_rgb,
    write_custom_main_rgb_checked,
)
from m68he.transport import DeviceInfo, HidTransport, make_output_report


class FakeHid:
    def __init__(self, responses: list[bytes] | None = None):
        self.writes: list[bytes] = []
        self._queued: list[bytes] = list(responses or [])
        self._inbox: list[bytes] = []
        self.opened = False

    def open_path(self, _path):
        self.opened = True

    def set_nonblocking(self, _value):
        pass

    def write(self, report):
        self.writes.append(report)
        if self._queued:
            self._inbox.append(self._queued.pop(0))
        return len(report)

    def read(self, _length):
        if self._inbox:
            return list(self._inbox.pop(0))
        return []

    def close(self):
        self.opened = False


def make_report(command: int, parameter: int = 0, data: bytes = b"") -> bytes:
    return make_output_report(encode_frame(command, parameter, data))


def make_multi_reports(command: int, parameter: int, data: bytes, chunk_size: int) -> list[bytes]:
    return [
        make_output_report(frame)
        for frame in encode_multi_frames(command, parameter, data, chunk_size=chunk_size)
    ]


class KeymapCodecAndProtocolTests(unittest.TestCase):
    def test_layer_and_system_parameter_encoding(self):
        # Official mapping: Normal=0 ("Camada padrão"), Fn1=1 ("Camada Fn"), Fn2=2 ("Camada Fn1"), Tap=3
        self.assertEqual(layer_ui_label(KeymapLayer.NORMAL), "Camada padrão")
        self.assertEqual(layer_ui_label(KeymapLayer.FN1), "Camada Fn")
        self.assertEqual(layer_ui_label(KeymapLayer.FN2), "Camada Fn1")
        self.assertEqual([int(x[0]) for x in VISIBLE_LAYERS], [0, 1, 2])

        for sys_id in (KeymapSystem.WINDOWS, KeymapSystem.MAC):
            for ly in range(4):
                p = encode_layer_and_system(ly, sys_id)
                self.assertEqual(p, (ly & 3) | ((int(sys_id) & 7) << 2))
                self.assertEqual(decode_layer_and_system(p), (ly, int(sys_id)))
                self.assertEqual(layer_protocol_param(ly, sys_id), p)

    def test_keycode_round_trip_all_families_and_raw_preservation(self):
        samples = [
            (0x00000029, "hid", False),        # Esc
            (0x0000002A, "hid", False),        # Backspace
            (0x0000001A, "hid", False),        # W
            (0x0000002C, "hid", False),        # Space
            (0x00000033, "hid", False),        # Ç (ISO pt-BR)
            (0x00000064, "hid", False),        # \| / <> (ISO Non-US)
            (0x00010000, "modifier", False),   # L-Ctrl
            (0x00400000, "modifier", False),   # R-Alt / AltGr
            (0x00010600, "combo", False),      # Ctrl+C
            (0x01010100, "mouse", False),      # Mouse Left
            (0x020000CD, "consumer", False),   # Play/Pause
            (0x03000002, "macro", False),      # Macro #3
            (0x08030100, "lighting", False),   # Main Brightness +
            (0x0D000000, "fn", False),         # Fn
            (0x10040514, "rapid_fire", False), # Rapid Fire: A, 5x, 20ms
            # Undocumented special hardware families preserved verbatim in 32 bits
            (0x0700000B, "special_0x07", True),
            (0x09000001, "special_0x09", True),
            (0x11000000, "special_0x11", True),
            (0xAB123456, "special_0xAB", True),
        ]
        for raw, expected_family, expected_raw_only in samples:
            dec = decode_keycode(raw)
            self.assertEqual(dec.family, expected_family, f"Failed family for 0x{raw:08X}")
            self.assertEqual(dec.raw_only, expected_raw_only)
            self.assertEqual(serialize_keycode(dec), raw, f"Round-trip failed for 0x{raw:08X}")

        # Rapid Fire helper round-trip
        rf_code = encode_rapid_fire_keycode(0x1A, 12, 35)
        self.assertTrue(is_rapid_fire_keycode(rf_code))
        rf = decode_rapid_fire_keycode(rf_code)
        self.assertIsNotNone(rf)
        assert rf is not None
        self.assertEqual((rf.normal_keycode, rf.count, rf.interval_ms), (0x1A, 12, 35))

        # Macro helper round-trip
        m_code = encode_macro_keycode(4)
        self.assertEqual(decode_macro_keycode(m_code), 4)

        # Catalog search covers ISO pt-BR and categories
        self.assertGreater(len(KEYCODE_CATALOG), 140)
        self.assertTrue(any(e.keycode == 0x00000033 for e in catalog_for_category("Chave básica", "Ç")))
        self.assertTrue(any(e.keycode == 0x01010100 for e in catalog_for_category("Mouse")))
        self.assertTrue(any(e.keycode == 0x020000CD for e in catalog_for_category("Multimídia")))

    def test_keymap_read_write_verify_and_reset_over_hid(self):
        param = encode_layer_and_system(KeymapLayer.FN2, KeymapSystem.WINDOWS)
        self.assertEqual(param, 0x02)
        esc_2a = (1).to_bytes(2, "big") + (0x0000002A).to_bytes(4, "big")
        esc_29 = (1).to_bytes(2, "big") + (0x00000029).to_bytes(4, "big")
        fake = FakeHid([
            make_report(0x83, param, esc_29),  # initial read
            make_report(0x03, param, esc_2a),  # write echo
            make_report(0x83, param, esc_2a),  # verified readback
            make_report(0x11, param, b"\x01"), # layer reset
        ])
        info = DeviceInfo(b"/dev/fake", "M68 HE", "BY Tech", "TEST", 0x0102)
        with HidTransport(info, backend=fake) as transport:
            initial = get_keymaps(transport, [1], layer=KeymapLayer.FN2, system=KeymapSystem.WINDOWS)
            self.assertEqual(initial, {1: 0x00000029})
            written = set_keymaps(transport, {1: 0x0000002A}, layer=KeymapLayer.FN2, system=KeymapSystem.WINDOWS, verify=True)
            self.assertEqual(written, {1: 0x0000002A})
            reset_resp = reset_keymap_layer(transport, layer=KeymapLayer.FN2, system=KeymapSystem.WINDOWS)
            self.assertEqual(reset_resp.command, 0x11)
            self.assertEqual(reset_resp.parameter, param)

        # Readback mismatch must raise OSError (never silently succeed)
        bad_fake = FakeHid([
            make_report(0x03, param, esc_2a),  # echo
            make_report(0x83, param, esc_29),  # unchanged readback!
        ])
        with HidTransport(info, backend=bad_fake) as transport:
            with self.assertRaises(OSError):
                set_keymaps(transport, {1: 0x0000002A}, layer=KeymapLayer.FN2, system=KeymapSystem.WINDOWS, verify=True)


class CustomRgbHonestWriteTests(unittest.TestCase):
    def test_echo_only_is_not_marked_saved_and_reports_mismatches(self):
        # Simulates observed firmware 02 01 behavior in effect 19:
        # 0x06/00 echoes (255,0,0), but independent 0x86/00 returns (0,165,0)
        tx_echo = (1).to_bytes(2, "big") + bytes((255, 0, 0))
        hw_old = (1).to_bytes(2, "big") + bytes((0, 165, 0))
        fake = FakeHid([
            make_report(0x06, 0x00, tx_echo),
            make_report(0x86, 0x00, hw_old),
        ])
        info = DeviceInfo(b"/dev/fake", "M68 HE", "BY Tech", "TEST", 0x0102)
        with HidTransport(info, backend=fake) as transport:
            res = write_custom_main_rgb_checked(transport, {1: (255, 0, 0)})
            self.assertFalse(res.matched)
            self.assertEqual(res.echoed, {1: (255, 0, 0)})
            self.assertEqual(res.readback, {1: (0, 165, 0)})
            self.assertEqual(res.mismatches, {1: ((255, 0, 0), (0, 165, 0))})
            self.assertIn("0x06/00", res.diagnostic_note)

    def test_multi_packet_custom_rgb_batching_over_11_keys(self):
        # 13 keys -> 2 packets (11 keys = 55 bytes, 2 keys = 10 bytes)
        key_colors = {kid: (kid * 10 % 255, 100, 200) for kid in range(1, 14)}
        payload = b"".join(kid.to_bytes(2, "big") + bytes(rgb) for kid, rgb in key_colors.items())
        tx_resps = make_multi_reports(0x06, 0x00, payload, chunk_size=55)
        rb_chunk1 = b"".join(kid.to_bytes(2, "big") + bytes(key_colors[kid]) for kid in range(1, 12))
        rb_chunk2 = b"".join(kid.to_bytes(2, "big") + bytes(key_colors[kid]) for kid in range(12, 14))
        fake = FakeHid([
            *tx_resps,
            make_report(0x86, 0x00, rb_chunk1),
            make_report(0x86, 0x00, rb_chunk2),
        ])
        info = DeviceInfo(b"/dev/fake", "M68 HE", "BY Tech", "TEST", 0x0102)
        with HidTransport(info, backend=fake) as transport:
            res = write_custom_main_rgb_checked(transport, key_colors)
            self.assertTrue(res.matched)
            self.assertEqual(res.frames_sent, 2)
            self.assertEqual(res.readback, key_colors)
            # Check TX packet headers have total=2, idx=0 and idx=1
            f0 = decode_frame(fake.writes[0])
            f1 = decode_frame(fake.writes[1])
            self.assertEqual((f0.packet_count, f0.packet_index, len(f0.data)), (2, 0, 55))
            self.assertEqual((f1.packet_count, f1.packet_index, len(f1.data)), (2, 1, 10))


class MuralAndFluidTests(unittest.TestCase):
    def test_mural_strategy_selection_and_device_features(self):
        # M68 HE v2 returns empty 0x82/0x0F -> wired-fallback
        empty_feats = DeviceFeatures.from_bytes(b"")
        self.assertEqual(select_mural_strategy(empty_feats), MuralStrategy.WIRED_FALLBACK)

        # Wired LED bead without RGB565
        self.assertEqual(
            select_mural_strategy(empty_feats, has_led_bead_positions=True),
            MuralStrategy.WIRED_LED_BEAD,
        )
        # Wired LED bead with RGB565
        rgb565_feats = DeviceFeatures(led_bead_rgb565=True)
        self.assertEqual(
            select_mural_strategy(rgb565_feats, has_led_bead_positions=True),
            MuralStrategy.WIRED_RGB565_LED_BEAD,
        )
        # Wireless LED bead
        self.assertEqual(
            select_mural_strategy(rgb565_feats, is_wireless=True, has_led_bead_positions=True),
            MuralStrategy.WIRELESS_LED_BEAD,
        )
        # Wireless fallback
        self.assertEqual(
            select_mural_strategy(empty_feats, is_wireless=True, has_led_bead_positions=False),
            MuralStrategy.WIRELESS_FALLBACK,
        )

        # Verify 0x82/0x0F empty echo decoding over HID transport + 0x08/0x02 uniform write
        fake = FakeHid([make_report(0x82, 0x0F, b"")])
        info = DeviceInfo(b"/dev/fake", "M68 HE", "BY Tech", "TEST", 0x0102)
        with HidTransport(info, backend=fake) as transport:
            feats = get_device_features(transport)
            self.assertEqual(feats.raw_length, 0)
            self.assertEqual(select_mural_strategy(feats), MuralStrategy.WIRED_FALLBACK)
            sent = update_full_keys_rgb(transport, (10, 20, 30))
            self.assertEqual(sent, 1)
            uframe = decode_frame(fake.writes[-1])
            self.assertEqual((uframe.command, uframe.parameter, uframe.data), (0x08, 0x02, bytes((10, 20, 30))))

    def test_mural_quadrant_spatial_correspondence_and_media_decoders(self):
        layout = json.loads(resources.files("m68he").joinpath("layout_iso_pt_br.json").read_text("utf-8"))
        rects = normalize_layout_rects(layout)
        self.assertEqual(len(rects), 69)

        quad_img = render_preset_frame("quadrants", 0.0)
        colors = sample_image_for_keys(
            quad_img,
            rects,
            MuralCrop(0.0, 0.0, 1.0, 1.0, 0),
            MuralSettings(brightness=1.0, color_boost=False, gamma=1.0, power_limit=False),
        )
        # Top-Left: Esc (ID 1) -> Red
        self.assertGreater(colors[1][0], 220)
        self.assertLess(colors[1][1], 30)
        # Top-Right: Insert (ID 98) -> Green
        self.assertGreater(colors[98][1], 220)
        self.assertLess(colors[98][0], 30)
        # Bottom-Left: L-Ctrl (ID 67) -> Blue
        self.assertGreater(colors[67][2], 220)
        self.assertLess(colors[67][0], 30)
        # Bottom-Right: Right Arrow (ID 77) -> Yellow (high R + G, low B)
        self.assertGreater(colors[77][0], 220)
        self.assertGreater(colors[77][1], 190)
        self.assertLess(colors[77][2], 30)

        # Uniform detection helper
        self.assertEqual(is_uniform_color_map({1: (1, 2, 3), 2: (1, 2, 3)}), (1, 2, 3))
        self.assertIsNone(is_uniform_color_map({1: (1, 2, 3), 2: (1, 2, 4)}))

        # Test static PNG + animated GIF decoding + local setups persistence
        with tempfile.TemporaryDirectory() as tmp:
            png_path = Path(tmp) / "red.png"
            Image.new("RGB", (64, 36), (255, 0, 0)).save(png_path)
            gif_path = Path(tmp) / "anim.gif"
            f1 = Image.new("RGB", (64, 36), (255, 0, 0))
            f2 = Image.new("RGB", (64, 36), (0, 255, 0))
            f1.save(gif_path, save_all=True, append_images=[f2], duration=40, loop=0)

            src = MediaFrameSource()
            self.assertEqual(src.load_file(str(png_path)), "image")
            self.assertIsNotNone(src.current_frame())
            self.assertEqual(src.load_file(str(gif_path)), "gif")
            self.assertIsNotNone(src.current_frame())

            setups_file = Path(tmp) / "mural_setups.json"
            saved = [MuralSetup("Test Setup", "image", str(png_path), MuralCrop(0.1, 0.2, 0.7, 0.6, 90), 0.85, False)]
            save_mural_setups(saved, setups_file)
            loaded = load_mural_setups(setups_file)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0].name, "Test Setup")
            self.assertEqual(loaded[0].crop.rotation_deg, 90)

    def test_stable_fluids_stability_reduced_motion_and_mural_sharing(self):
        sim = StableFluidSim(FluidConfig(width=32, height=18))
        sim.inject_splat(0.5, 0.5, 1.5, -1.2, blue=1.4, cyan=1.4)
        sim.inject_keypress(0.3, 0.6)
        for _ in range(40):
            sim.step(0.033)
        raw = sim.rgb_bytes()
        self.assertEqual(len(raw), 32 * 18 * 3)
        self.assertTrue(any(b > 20 for b in raw))

        # Paused mode freezes simulation
        sim.set_paused(True)
        before = sim.rgb_bytes()
        sim.step(0.033)
        self.assertEqual(sim.rgb_bytes(), before)

        # Reduced motion keeps simulation bounded
        sim.set_paused(False)
        sim.set_reduced_motion(True)
        sim.step(0.033)
        self.assertEqual(len(sim.rgb_bytes()), 32 * 18 * 3)

        # Unified frame can feed Mural sampler directly
        img = Image.frombytes("RGB", sim.frame_size, sim.rgb_bytes())
        layout = json.loads(resources.files("m68he").joinpath("layout_iso_pt_br.json").read_text("utf-8"))
        sampled = sample_image_for_keys(img, normalize_layout_rects(layout), MuralCrop(), MuralSettings())
        self.assertEqual(len(sampled), 69)


class GuiAsyncStateMachineTests(unittest.TestCase):
    def test_epoch_discard_unsaved_custom_draft_and_layer_draft_preservation(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from m68he.qt_gui import MainWindow

        app = QApplication.instance() or QApplication([])
        win = MainWindow()
        try:
            win.show()
            app.processEvents()
            # Simulate connected state without real USB hardware
            win._connected = True
            win._rgb_has_hardware_read = True
            win._rgb_effect_id = 19
            win._rgb_epoch = 5

            # 1) Painting before initial 86/00 load completes is rejected
            win._custom_loaded_from_hw = False
            win._on_custom_keys_painted([1])
            self.assertEqual(win._custom_dirty_keys, {})

            # 2) Stale epoch callback (epoch=4) must be ignored
            win._on_custom_rgb_loaded(4, {1: (1, 2, 3)})
            self.assertFalse(win._custom_loaded_from_hw)

            # 3) Current epoch load completes -> painting now creates dirty set
            win._on_custom_rgb_loaded(5, {1: (0, 165, 0)})
            self.assertTrue(win._custom_loaded_from_hw)
            win._rgb_color.setRgb(255, 0, 0)
            win._on_custom_keys_painted([1])
            win._custom_paint_timer.stop()
            self.assertEqual(win._custom_dirty_keys, {1: (255, 0, 0)})

            # 4) Echo-only write result (matched=False) preserves dirty set & shows "Não salvo"
            win._rgb_epoch = 6
            fail_res = CustomRgbWriteResult(
                requested={1: (255, 0, 0)},
                echoed={1: (255, 0, 0)},
                readback={1: (0, 165, 0)},
                mismatches={1: ((255, 0, 0), (0, 165, 0))},
                matched=False,
                frames_sent=1,
                diagnostic_note="echo-only mismatch",
            )
            win._on_custom_rgb_saved(6, fail_res)
            self.assertEqual(win._custom_dirty_keys, {1: (255, 0, 0)})
            self.assertIn("Não salvo", win.rgb_mode_pill.text())
            self.assertIn("NÃO SALVO", win.rgb_status_banner.text())

            # Discard draft restores 86/00 baseline
            win._discard_custom_rgb_draft()
            self.assertEqual(win._custom_dirty_keys, {})
            self.assertEqual(win._custom_key_colors[1], (0, 165, 0))

            # 5) Boot screen starts active, enters workbench on page open, and visual full keyboard picks keys
            self.assertTrue(win._is_boot_active())
            QTest.mouseClick(win.welcome_card, Qt.MouseButton.LeftButton)
            self.assertEqual(win._boot_dive_animation.state(), win._boot_dive_animation.State.Running)
            QTest.qWait(win._boot_dive_animation.duration() + 250)
            self.assertFalse(win._is_boot_active())
            win._show_boot_screen(animate=False)
            win._keymap_baselines[(0, 0)] = {1: 0x00000029}
            win._keymap_baselines[(2, 0)] = {1: 0x00000029}
            win.show_page("basic", animate=False)
            self.assertFalse(win._is_boot_active())
            self.assertFalse(win.basic_visual_keyboard.isHidden())
            win._select_keymap_layer(2)
            win._connected = False
            win.on_keys_selected([1])
            win.basic_visual_keyboard.keycode_selected.emit(0x0000002A)
            win.show_page("rgb", animate=False)
            win.show_page("basic", animate=False)
            self.assertEqual(summarize_layer_diff(win._keymap_baselines[(2, 0)], win._keymap_drafts[(2, 0)]), {1: (0x29, 0x2A)})
            self.assertEqual(summarize_layer_diff(win._keymap_baselines[(0, 0)], win._keymap_drafts[(0, 0)]), {})
        finally:
            win.close()
            app.processEvents()

    def test_keyboard_view_mouse_trail_selection_not_marquee(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from m68he.qt_gui import KeyboardView

        app = QApplication.instance() or QApplication([])
        kb = KeyboardView()
        kb.resize(860, 232)
        kb.show()
        app.processEvents()
        emitted: list[list[int]] = []
        kb.selection_changed.connect(lambda ids: emitted.append(list(ids)))

        try:
            center = lambda kid: kb.key_by_id[kid].geometry().center()
            no_mod = Qt.KeyboardModifier.NoModifier

            # 1) Stepped trail Q(29) -> W(30) -> S(44) -> D(45) selects only keys touched by the path,
            # NOT A(43) or E(31) which a rectangular marquee box would capture.
            kb._on_canvas_mouse_press(center(29), no_mod, 29)
            kb._on_canvas_mouse_move(center(30))
            self.assertTrue(kb._trail_overlay.isVisible())
            kb._on_canvas_mouse_move(center(44))
            kb._on_canvas_mouse_move(center(45))
            self.assertEqual(set(kb.selected_ids), {29, 30, 44, 45})
            self.assertNotIn(43, kb.selected_ids)
            self.assertNotIn(31, kb.selected_ids)
            self.assertEqual(emitted, [])
            kb._on_canvas_mouse_release(center(45), no_mod)
            self.assertFalse(kb._trail_overlay.isVisible())
            self.assertEqual(len(emitted), 1)
            self.assertEqual(set(emitted[-1]), {29, 30, 44, 45})

            # 2) Fast single-move sweep Q(29) -> T(33) captures all keys crossed along the segment
            kb._on_canvas_mouse_press(center(29), no_mod, 29)
            kb._on_canvas_mouse_move(center(33))
            kb._on_canvas_mouse_release(center(33), no_mod)
            self.assertEqual(set(kb.selected_ids), {29, 30, 31, 32, 33})

            # 3) Shift+drag adds trailed keys A(43) -> S(44) to current selection
            shift_mod = Qt.KeyboardModifier.ShiftModifier
            kb._on_canvas_mouse_press(center(43), shift_mod, 43)
            kb._on_canvas_mouse_move(center(44))
            kb._on_canvas_mouse_release(center(44), shift_mod)
            self.assertEqual(set(kb.selected_ids), {29, 30, 31, 32, 33, 43, 44})

            # 4) Ctrl+drag starting on a selected key removes trailed keys W(30) -> E(31)
            ctrl_mod = Qt.KeyboardModifier.ControlModifier
            kb._on_canvas_mouse_press(center(30), ctrl_mod, 30)
            kb._on_canvas_mouse_move(center(31))
            kb._on_canvas_mouse_release(center(31), ctrl_mod)
            self.assertEqual(set(kb.selected_ids), {29, 32, 33, 43, 44})

            # 5) Ctrl+drag starting on an unselected key adds trailed keys F(46) -> G(47)
            kb._on_canvas_mouse_press(center(46), ctrl_mod, 46)
            kb._on_canvas_mouse_move(center(47))
            kb._on_canvas_mouse_release(center(47), ctrl_mod)
            self.assertEqual(set(kb.selected_ids), {29, 32, 33, 43, 44, 46, 47})

            # 6) Plain click still toggles single key selection
            kb._on_canvas_mouse_press(center(1), no_mod, 1)
            kb._on_canvas_mouse_release(center(1), no_mod)
            self.assertEqual(kb.selected_ids, [1])
            kb._on_canvas_mouse_press(center(1), no_mod, 1)
            kb._on_canvas_mouse_release(center(1), no_mod)
            self.assertEqual(kb.selected_ids, [])

            # 7) Custom paint mode (Modo personalizado) also uses segment trail + shows/hides trail overlay
            painted: list[int] = []
            kb.custom_keys_painted.connect(lambda ids: painted.extend(ids))
            kb.set_custom_paint_mode(True)
            kb._on_canvas_mouse_press(center(29), no_mod, 29)
            kb._on_canvas_mouse_move(center(32))
            self.assertTrue(kb._trail_overlay.isVisible())
            kb._on_canvas_mouse_release(center(32), no_mod)
            self.assertFalse(kb._trail_overlay.isVisible())
            self.assertEqual(set(painted), {29, 30, 31, 32})
        finally:
            kb.close()
            app.processEvents()

    def test_rgb_custom_mode_layout_fits_and_brush_not_black(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QApplication
        from m68he.qt_gui import MainWindow

        app = QApplication.instance() or QApplication([])
        win = MainWindow()
        try:
            win.apply_theme("shadcn_dark", persist=False)
            win.resize(1344, 863)
            win.show()
            win.show_page("rgb", animate=False)
            win._connected = False
            win._rgb_color = QColor(0, 0, 0)
            win._on_rgb_effect_clicked(19)
            self.assertNotEqual(
                (win._rgb_color.red(), win._rgb_color.green(), win._rgb_color.blue()),
                (0, 0, 0),
            )
            win._connected = True
            win._rgb_has_hardware_read = True
            win._custom_loaded_from_hw = True
            win._custom_dirty_keys = {i: (255, 59, 48) for i in range(1, 31)}
            win._on_custom_rgb_saved(
                win._rgb_epoch,
                CustomRgbWriteResult(
                    requested={i: (255, 59, 48) for i in range(1, 70)},
                    echoed={i: (255, 59, 48) for i in range(1, 70)},
                    readback={i: (0, 165, 0) if i <= 30 else (255, 59, 48) for i in range(1, 70)},
                    mismatches={i: ((255, 59, 48), (0, 165, 0)) for i in range(1, 31)},
                    matched=False,
                    frames_sent=7,
                    diagnostic_note="test",
                ),
            )
            app.processEvents()
            scroll = win.pages["rgb"]
            apply_bottom = win.rgb_apply_btn.mapTo(
                scroll.viewport(), win.rgb_apply_btn.rect().bottomLeft()
            ).y()
            self.assertLessEqual(apply_bottom, scroll.viewport().height())
        finally:
            win.close()
            app.processEvents()


class ConnectRgbWaveTests(unittest.TestCase):
    def test_connect_wave_blackouts_then_expands_green_and_blue_with_center_m(self) -> None:
        import json
        from importlib import resources
        from m68he.lighting import (
            CONNECT_FX_BLACKOUT_S,
            CONNECT_FX_EXPAND_S,
            CONNECT_FX_HOLD_S,
            CONNECT_FX_TOTAL_S,
            compute_center_m_key_ids,
            compute_key_radial_distances,
            render_connect_wave_frame,
        )

        iso_layout = json.loads(resources.files("m68he").joinpath("layout_iso_pt_br.json").read_text("utf-8"))
        ansi_layout = json.loads(resources.files("m68he").joinpath("layout_ansi.json").read_text("utf-8"))
        distances = compute_key_radial_distances(iso_layout)
        m_keys = compute_center_m_key_ids(iso_layout)
        m_keys_ansi = compute_center_m_key_ids(ansi_layout)
        self.assertEqual(len(distances), 69)
        expected_m = frozenset({18, 22, 31, 32, 35, 36, 44, 46, 48, 50, 56, 59, 60, 63, 68, 71})
        self.assertEqual(m_keys, expected_m)
        self.assertEqual(m_keys, m_keys_ansi)

        center_kid = min(distances, key=distances.get)
        corner_kid = max(distances, key=distances.get)
        self.assertLess(distances[center_kid], 0.15)
        self.assertGreaterEqual(distances[corner_kid], 0.99)

        # Phase 1: blackout
        uni, per = render_connect_wave_frame(distances, 0.04, m_keys)
        self.assertEqual(uni, (0, 0, 0))
        self.assertIsNone(per)

        # Phase 2 (early): center lights up green while outer corners are still dark
        uni, per = render_connect_wave_frame(distances, CONNECT_FX_BLACKOUT_S + 0.06, m_keys)
        self.assertIsNone(uni)
        assert per is not None
        cr, cg, cb = per[center_kid]
        self.assertGreater(cg, 160)
        self.assertGreater(cg, cr)
        self.assertGreater(cg, cb)
        self.assertEqual(per[corner_kid], (0, 0, 0))

        # Phase 2 (mid): interwoven blue waves appear alongside green expansion
        uni, per = render_connect_wave_frame(distances, CONNECT_FX_BLACKOUT_S + 0.34, m_keys)
        self.assertIsNone(uni)
        assert per is not None
        blue_keys = [kid for kid, (r, g, b) in per.items() if b >= 180 and b > g and b > r]
        green_keys = [kid for kid, (r, g, b) in per.items() if g >= 160 and g > b]
        self.assertGreater(len(blue_keys), 0)
        self.assertGreater(len(green_keys), 0)

        # Phase 3 (start): 16-key 'M' starts with dim green brightness
        uni, per_dim = render_connect_wave_frame(
            distances, CONNECT_FX_BLACKOUT_S + CONNECT_FX_EXPAND_S + 0.02, m_keys
        )
        self.assertIsNone(uni)
        assert per_dim is not None
        dim_g = per_dim[18][1]
        self.assertGreater(dim_g, 0)
        self.assertLess(dim_g, 80)

        # Phase 3 (peak): 16-key 'M' ramps smoothly up to full strong green brightness
        uni, per_bright = render_connect_wave_frame(
            distances, CONNECT_FX_BLACKOUT_S + CONNECT_FX_EXPAND_S + CONNECT_FX_HOLD_S - 0.06, m_keys
        )
        self.assertIsNone(uni)
        assert per_bright is not None
        for mk in m_keys:
            mr, mg, mb = per_bright[mk]
            self.assertGreaterEqual(mg, 240)
            self.assertGreater(mg, dim_g)
            self.assertGreater(mg, mb)
            self.assertGreater(mg, mr)
        bg_sample = per_bright[corner_kid]
        self.assertGreaterEqual(bg_sample[2], bg_sample[1])
        self.assertEqual(bg_sample[0], 0)

        # Phase 4: smooth fade-out of both M and blue aura
        uni, per = render_connect_wave_frame(
            distances, CONNECT_FX_BLACKOUT_S + CONNECT_FX_EXPAND_S + CONNECT_FX_HOLD_S + 0.12, m_keys
        )
        self.assertIsNone(uni)
        assert per is not None
        m_mid_g = per[18][1]
        self.assertGreater(m_mid_g, 0)
        self.assertLess(m_mid_g, 200)

        # Finished
        self.assertEqual(render_connect_wave_frame(distances, CONNECT_FX_TOTAL_S + 0.01, m_keys), (None, None))

    def test_worker_connect_fx_streams_ram_only_and_restores_saved_rgb(self) -> None:
        import time
        from unittest.mock import MagicMock
        from PySide6.QtWidgets import QApplication
        from m68he.lighting import CONNECT_FX_BLACKOUT_S, CONNECT_FX_RESUME_S, CONNECT_FX_TOTAL_S
        from m68he.protocol import MainRgb
        from m68he.qt_gui import HidWorker

        app = QApplication.instance() or QApplication([])
        worker = HidWorker()
        worker.transport = MagicMock()
        uniform_calls: list[tuple[int, int, int]] = []
        live_calls: list[dict[int, tuple[int, int, int]]] = []
        resume_steps: list[tuple[MainRgb, int, bool]] = []
        finished_epochs: list[int] = []

        worker.lighting.stream_uniform_rgb = lambda c: (uniform_calls.append(c), 1)[1]  # type: ignore[method-assign]
        worker.lighting.stream_live_rgb = lambda m: (live_calls.append(dict(m)), 2)[1]  # type: ignore[method-assign]
        worker.lighting.stream_main_rgb_step = lambda s, b, enter_effect=False: resume_steps.append(  # type: ignore[method-assign]
            (s, b, enter_effect)
        )
        worker.connect_fx_finished.connect(finished_epochs.append)

        saved = MainRgb(effect=1, color_index=0, color=(255, 255, 255), brightness=15, speed=2)
        worker._start_connect_fx(epoch=7, model=0x110000000064, saved_main=saved)
        self.assertTrue(worker._connect_fx_active)
        self.assertEqual(len(worker._connect_fx_m_keys), 16)
        self.assertEqual(uniform_calls[0], (0, 0, 0))

        # Step into radial expansion phase
        worker._connect_fx_start_ts -= CONNECT_FX_BLACKOUT_S + 0.25
        worker._tick_connect_fx()
        self.assertGreaterEqual(len(live_calls), 1)

        # Step into Phase 5 fade-in start (brightness starts low with enter_effect=True)
        worker._connect_fx_start_ts = time.monotonic() - (CONNECT_FX_TOTAL_S + 0.01)
        worker._tick_connect_fx()
        self.assertTrue(worker._connect_fx_active)
        self.assertEqual(len(resume_steps), 1)
        self.assertEqual(resume_steps[0][0], saved)
        self.assertLess(resume_steps[0][1], 5)
        self.assertTrue(resume_steps[0][2])

        # Mid fade-in -> brightness rises monotonically without re-entering effect
        worker._connect_fx_start_ts = time.monotonic() - (CONNECT_FX_TOTAL_S + CONNECT_FX_RESUME_S * 0.55)
        worker._tick_connect_fx()
        self.assertGreater(resume_steps[-1][1], resume_steps[0][1])
        self.assertLess(resume_steps[-1][1], saved.brightness)
        self.assertFalse(resume_steps[-1][2])

        # Past fade-in completion -> reaches exact saved.brightness and emits connect_fx_finished
        worker._connect_fx_start_ts = time.monotonic() - (CONNECT_FX_TOTAL_S + CONNECT_FX_RESUME_S + 0.05)
        worker._tick_connect_fx()
        app.processEvents()
        self.assertFalse(worker._connect_fx_active)
        self.assertEqual(resume_steps[-1][1], saved.brightness)
        self.assertEqual(finished_epochs, [7])


if __name__ == "__main__":
    unittest.main()
