from importlib import resources
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from m68he.lighting import (
    CUSTOM_EFFECT_ID,
    MAIN_RGB_EFFECTS,
    LightingService,
    LightingStatus,
    format_rgb_summary,
    is_editable_record,
)
from m68he.protocol import (
    Frame,
    MainRgb,
    RapidTrigger,
    activate_custom_rgb_mode,
    decode_frame,
    encode_frame,
    get_custom_main_rgb,
    get_key_travel,
    get_main_rgb,
    get_model_code,
    get_rapid_trigger,
    is_valid_frame,
    set_custom_main_rgb,
    set_key_travel,
    set_main_rgb,
    set_rapid_trigger,
    update_live_rgb,
)
from m68he.themes import (
    DEFAULT_THEME_ID,
    THEMES,
    get_theme,
    load_saved_theme_id,
    load_theme_qss,
    save_theme_id,
)
from m68he.transport import DeviceInfo, HidTransport, find_devices, make_output_report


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


def make_input_report(command: int, parameter: int = 0, data: bytes = b"") -> bytes:
    return make_output_report(encode_frame(command, parameter, data))


class ProtocolTests(unittest.TestCase):
    def test_restore_preserves_record_without_extra_white_or_disabled_mode(self):
        from m68he import protocol
        from unittest.mock import Mock
        from m68he.transport import make_output_report
        saved = MainRgb(effect=3, color_index=0, color=(255,255,255), brightness=20, speed=2)
        operations = []
        transport = Mock()
        transport.write.side_effect = lambda data: operations.append(('write', protocol.decode_frame(make_output_report(data)).data))
        def change(_transport, command, parameter, data):
            operations.append(('switch', data))
        def verify(_transport, setting):
            operations.append(('verify', setting))
            return setting
        with patch.object(protocol, 'exchange', side_effect=change), patch.object(protocol, 'set_main_rgb', side_effect=verify):
            actual = protocol.resume_main_rgb(transport, saved)
        self.assertEqual(operations, [('write', bytes([3])), ('verify', saved)])
        self.assertEqual(actual, saved)

    def test_known_profile_request_frame(self):
        payload = encode_frame(0x90)
        self.assertEqual(payload[:6], bytes.fromhex("90 00 00 01 00 00"))
        self.assertEqual(payload[-1], 0x65)
        self.assertTrue(is_valid_frame(payload))
        self.assertEqual(make_output_report(payload)[:2], bytes.fromhex("09 90"))
        self.assertEqual(len(make_output_report(payload)), 64)

    def test_main_rgb_read_and_write_frames_and_checksum(self):
        read_payload = encode_frame(0x84, 0x01)
        self.assertEqual(read_payload[:6], bytes.fromhex("84 01 00 01 00 00"))
        self.assertTrue(is_valid_frame(read_payload))
        expected_read_cs = (255 - ((0x09 + 0x84 + 0x01 + 0x01) & 0xFF)) & 0xFF
        self.assertEqual(read_payload[-1], expected_read_cs)

        rec = MainRgb(2, 7, (0, 0, 0), 15, 1)
        write_payload = encode_frame(0x04, 0x01, rec.to_bytes())
        self.assertEqual(write_payload[:13], bytes.fromhex("04 01 00 01 00 07 02 07 00 00 00 0f 01"))
        self.assertTrue(is_valid_frame(write_payload))

        # Corrupt checksum must be rejected by decode_frame
        bad_report = bytearray(make_output_report(write_payload))
        bad_report[-1] ^= 0x01
        with self.assertRaises(ValueError):
            decode_frame(bytes(bad_report))

    def test_main_rgb_record_from_connected_keyboard(self):
        record = MainRgb.from_bytes(bytes.fromhex("02 07 00 00 00 0f 01"))
        self.assertEqual(record, MainRgb(2, 7, (0, 0, 0), 15, 1))
        self.assertEqual(record.to_bytes(), bytes.fromhex("02 07 00 00 00 0f 01"))

        with_direction = MainRgb.from_bytes(bytes.fromhex("02 07 00 00 00 0f 01 03"))
        self.assertEqual(with_direction.direction, 3)
        self.assertEqual(with_direction.to_bytes(), bytes.fromhex("02 07 00 00 00 0f 01 03"))

        # CustomMode (19) is handled via activate_custom_rgb_mode / 0x86/0x00 / 0x06/0x00,
        # not MainRgb.to_bytes() directly
        custom = MainRgb.from_bytes(bytes.fromhex("13 07 ff 00 00 0f 00"))
        self.assertEqual(custom.effect, CUSTOM_EFFECT_ID)
        self.assertTrue(is_editable_record(custom))
        with self.assertRaises(ValueError):
            custom.to_bytes()

        with self.assertRaises(ValueError):
            MainRgb.from_bytes(b"\x01\x02\x03")

    def test_main_rgb_rejects_out_of_range_values(self):
        invalid_cases = [
            MainRgb(-1, 0, (255, 0, 0), 15, 1),
            MainRgb(19, 0, (255, 0, 0), 15, 1),
            MainRgb(2, 8, (255, 0, 0), 15, 1),
            MainRgb(2, 0, (256, 0, 0), 15, 1),
            MainRgb(2, 0, (255, 0, 0), 21, 1),
            MainRgb(2, 0, (255, 0, 0), -1, 1),
            MainRgb(2, 0, (255, 0, 0), 15, 0),
            MainRgb(2, 0, (255, 0, 0), 15, 5),
            MainRgb(2, 0, (255, 0, 0), 15, 1, direction=256),
        ]
        for bad in invalid_cases:
            with self.assertRaises(ValueError):
                bad.to_bytes()

    @patch("m68he.protocol.exchange")
    def test_main_rgb_read_uses_legacy_parameter(self, exchange_mock):
        exchange_mock.return_value = Frame(0x84, 1, 1, 0, bytes.fromhex("02 07 00 00 00 0f 01"))
        self.assertEqual(get_main_rgb(None).brightness, 15)
        exchange_mock.assert_called_once_with(None, 0x84, 0x01)

    @patch("m68he.protocol.exchange")
    def test_random_color_restoration_stages_fixed_channels(self, exchange_mock):
        original = MainRgb(2, 7, (128, 0, 0), 15, 1)
        stage = MainRgb(2, 0, (0, 0, 0), 15, 1)
        target = MainRgb(2, 7, (0, 0, 0), 15, 1)
        exchange_mock.side_effect = [
            Frame(0x84, 1, 1, 0, original.to_bytes()),
            Frame(0x04, 1, 1, 0, b""),
            Frame(0x84, 1, 1, 0, stage.to_bytes()),
            Frame(0x04, 1, 1, 0, b""),
            Frame(0x84, 1, 1, 0, target.to_bytes()),
        ]
        self.assertEqual(set_main_rgb(None, target), target)
        self.assertEqual(exchange_mock.call_args_list[1].args, (None, 0x04, 0x01, stage.to_bytes()))
        self.assertEqual(exchange_mock.call_args_list[3].args, (None, 0x04, 0x01, target.to_bytes()))

    @patch("m68he.protocol.exchange")
    def test_main_rgb_readback_mismatch_raises(self, exchange_mock):
        current = MainRgb(2, 7, (0, 0, 0), 15, 1)
        target = MainRgb(1, 0, (255, 0, 0), 15, 1)
        exchange_mock.side_effect = [
            Frame(0x84, 1, 1, 0, current.to_bytes()),
            Frame(0x04, 1, 1, 0, b""),
            Frame(0x84, 1, 1, 0, current.to_bytes()),  # unexpected readback
        ]
        with self.assertRaises(OSError):
            set_main_rgb(None, target)

    def test_main_rgb_end_to_end_over_hid_transport(self):
        info = DeviceInfo(b"/dev/hidraw7", "M68 HE", "BY Tech", "SERIAL", 0x0102)
        initial = MainRgb(2, 7, (0, 0, 0), 15, 1)
        target = MainRgb(1, 0, (255, 0, 0), 14, 2)
        fake = FakeHid(
            responses=[
                make_input_report(0x84, 0x01, initial.to_bytes()),  # read_main_rgb
                make_input_report(0x84, 0x01, initial.to_bytes()),  # set_main_rgb pre-read
                make_input_report(0x04, 0x01, b""),                 # 04/01 write ack
                make_input_report(0x84, 0x01, target.to_bytes()),   # 84/01 readback verify
            ]
        )
        service = LightingService()
        self.assertEqual(service.state.status, LightingStatus.DISCONNECTED)
        with HidTransport(info, backend=fake) as transport:
            service.attach(transport)
            loaded = service.read_main_rgb()
            self.assertEqual(loaded, initial)
            self.assertEqual(service.state.status, LightingStatus.READY)
            built = service.build_target(
                effect=1, random_color=False, color=(255, 0, 0), brightness=14, speed=2
            )
            self.assertEqual(built, target)
            actual = service.apply_main_rgb(built)
            self.assertEqual(actual, target)
            self.assertEqual(service.state.hardware_setting, target)
            self.assertIsNotNone(service.state.last_confirmed_at)
            service.detach()
        self.assertEqual(service.state.status, LightingStatus.DISCONNECTED)
        # Ensure 0x84/0x04 and 0x04/0x04 were NEVER sent
        for raw_report in fake.writes:
            frame = decode_frame(raw_report)
            self.assertNotEqual((frame.command, frame.parameter), (0x84, 0x04))
            self.assertNotEqual((frame.command, frame.parameter), (0x04, 0x04))

    def test_lighting_service_custom_mode_and_validation(self):
        info = DeviceInfo(b"/dev/hidraw7", "M68 HE", "BY Tech", "SERIAL", 0x0102)
        custom_bytes = bytes.fromhex("13 07 84 00 ff 0f 00")
        fake = FakeHid(responses=[make_input_report(0x84, 0x01, custom_bytes)])
        service = LightingService()
        with HidTransport(info, backend=fake) as transport:
            service.attach(transport)
            loaded = service.read_main_rgb()
            self.assertEqual(loaded.effect, CUSTOM_EFFECT_ID)
            self.assertEqual(service.state.status, LightingStatus.READY)
            self.assertTrue(service.state.is_editable_on_hardware)
            with self.assertRaises(ValueError):
                service.build_target(
                    effect=CUSTOM_EFFECT_ID, random_color=False, color=(255, 0, 0), brightness=15, speed=1
                )
        self.assertEqual(len(MAIN_RGB_EFFECTS), 20)
        self.assertIn("Respiração", format_rgb_summary(MainRgb(2, 7, (0, 0, 0), 15, 1)))
        self.assertIn("Modo personalizado", format_rgb_summary(MainRgb(19, 7, (0, 0, 0), 20, 0)))

    def test_transport_sends_only_configuration_report(self):
        fake = FakeHid()
        info = DeviceInfo(b"path", "M68 HE", "BY Tech", "", 0x0102)
        with HidTransport(info, backend=fake) as transport:
            transport.write(encode_frame(0x90))
        self.assertFalse(fake.opened)
        self.assertEqual(fake.writes[0][0], 0x09)

    @patch("m68he.transport.hid.enumerate")
    def test_discovery_ignores_keyboard_input_collections(self, enumerate_hid):
        base = dict(
            path=b"path",
            product_string="M68 HE",
            manufacturer_string="BY Tech",
            serial_number="",
            release_number=0x0102,
            interface_number=2,
        )
        enumerate_hid.return_value = [
            dict(base, usage_page=0x0001, usage=0x0006),
            dict(base, usage_page=0xFF60, usage=0x0061),
        ]
        devices = find_devices()
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0].path, b"path")

    def test_model_and_travel_read_write_readback(self):
        info = DeviceInfo(b"/dev/hidraw6", "M68 HE", "BY Tech", "SERIAL", 0x0102)
        fake = FakeHid(
            responses=[
                make_input_report(0x82, 0x01, bytes.fromhex("11 00 00 00 00 64")),
                make_input_report(0x93, 0x00, bytes.fromhex("00 01 00 C8 00")),
                make_input_report(0x13, 0x00, bytes.fromhex("00 01 00 64 00")),
                make_input_report(0x93, 0x00, bytes.fromhex("00 01 00 64 00")),
            ]
        )
        with HidTransport(info, backend=fake) as transport:
            self.assertEqual(get_model_code(transport), 0x110000000064)
            self.assertEqual(get_key_travel(transport, 1), 200)
            self.assertEqual(set_key_travel(transport, 1, 100), 100)
        self.assertEqual(len(fake.writes), 4)
        self.assertEqual(decode_frame(fake.writes[2]).command, 0x13)
        self.assertEqual(decode_frame(fake.writes[3]).command, 0x93)

    def test_rapid_trigger_read_write_readback_and_validation(self):
        info = DeviceInfo(b"/dev/hidraw6", "M68 HE", "BY Tech", "SERIAL", 0x0102)
        fake = FakeHid(
            responses=[
                make_input_report(0x99, 0x00, bytes.fromhex("00 1E 00 00 00 00 00 00")),
                make_input_report(0x19, 0x00, bytes.fromhex("00 1E 01 00 0A 00 0F 00")),
                make_input_report(0x99, 0x00, bytes.fromhex("00 1E 01 00 0A 00 0F 00")),
            ]
        )
        with HidTransport(info, backend=fake) as transport:
            self.assertEqual(get_rapid_trigger(transport, 30), RapidTrigger(False, 0, 0))
            updated = set_rapid_trigger(transport, 30, RapidTrigger(True, 10, 15))
            self.assertEqual(updated, RapidTrigger(True, 10, 15))
            with self.assertRaises(ValueError):
                set_rapid_trigger(transport, 30, RapidTrigger(True, 0, 10))
            with self.assertRaises(ValueError):
                set_key_travel(transport, 30, 5)

    def test_layout_and_assets_present(self):
        iso = json.loads(resources.files("m68he").joinpath("layout_iso_pt_br.json").read_text("utf-8"))
        ansi = json.loads(resources.files("m68he").joinpath("layout_ansi.json").read_text("utf-8"))
        self.assertEqual(len(iso), 69)
        self.assertEqual(len(ansi), 68)
        self.assertTrue(resources.files("m68he").joinpath("theme.qss").is_file())
        self.assertTrue(resources.files("m68he").joinpath("theme_ios.qss").is_file())
        self.assertTrue(resources.files("m68he").joinpath("theme_shadcn_light.qss").is_file())
        self.assertTrue(resources.files("m68he").joinpath("theme_shadcn_dark.qss").is_file())
        self.assertTrue(resources.files("m68he").joinpath("assets/m68he-control.png").is_file())
        self.assertTrue(resources.files("m68he").joinpath("assets/m68he-control.svg").is_file())
        self.assertTrue(resources.files("m68he").joinpath("assets/m68-logo-mark.svg").is_file())

    def test_theme_registry_qss_and_persistence(self):
        self.assertEqual([t.theme_id for t in THEMES], ["obsidian", "ios", "shadcn_light", "shadcn_dark"])
        for spec in THEMES:
            qss = load_theme_qss(spec)
            self.assertIn("QMainWindow", qss)
        self.assertEqual(get_theme("ios").accent, "#0091FF")
        self.assertEqual(get_theme("shadcn_light").shell_mode, "shadcn")
        self.assertEqual(get_theme("shadcn_light").accent, "#171717")
        self.assertEqual(get_theme("shadcn_light").canvas_bg, "#FFFFFF")
        self.assertEqual(get_theme("shadcn_dark").shell_mode, "shadcn")
        self.assertEqual(get_theme("shadcn_dark").accent, "#FAFAFA")
        self.assertEqual(get_theme("shadcn_dark").canvas_bg, "#0A0A0A")
        self.assertEqual(get_theme("unknown-id").theme_id, DEFAULT_THEME_ID)

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "settings.json"
            self.assertEqual(load_saved_theme_id(cfg), DEFAULT_THEME_ID)
            for theme_id in ("ios", "shadcn_light", "shadcn_dark", "obsidian"):
                save_theme_id(theme_id, cfg)
                self.assertEqual(load_saved_theme_id(cfg), theme_id)
            with self.assertRaises(ValueError):
                save_theme_id("nonexistent", cfg)

    def test_custom_per_key_rgb_protocol_and_activate(self):
        info = DeviceInfo(b"/dev/hidraw7", "M68 HE", "BY Tech", "SERIAL", 0x0102)
        # Firmware normalizes effect=19 readback to color_index=7, speed=0
        custom_main_resp = bytes.fromhex("13 07 ff ff ff 14 00")
        keys_read_resp = bytes.fromhex("00 01 ff ff ff 00 1e 00 00 00")
        keys_write_resp = bytes.fromhex("00 01 00 00 00 00 1e ff ff ff")
        fake = FakeHid(
            responses=[
                make_input_report(0x04, 0x02, bytes([19])),
                make_input_report(0x84, 0x01, custom_main_resp),
                make_input_report(0x86, 0x00, keys_read_resp),
                make_input_report(0x06, 0x00, keys_write_resp),
                make_input_report(0x86, 0x00, keys_write_resp),
            ]
        )
        with HidTransport(info, backend=fake) as transport:
            m19 = activate_custom_rgb_mode(transport, brightness=20)
            self.assertEqual(m19.effect, 19)
            self.assertEqual(m19.brightness, 20)
            read_map = get_custom_main_rgb(transport, [1, 30])
            self.assertEqual(read_map, {1: (255, 255, 255), 30: (0, 0, 0)})
            written = set_custom_main_rgb(
                transport, {1: (0, 0, 0), 30: (255, 255, 255)}, verify=True
            )
            self.assertEqual(written, {1: (0, 0, 0), 30: (255, 255, 255)})
            frame_count = update_live_rgb(transport, {30: (255, 255, 255), 1: (0, 0, 0)})
            self.assertEqual(frame_count, 1)
        self.assertEqual(decode_frame(fake.writes[0]).command, 0x04)
        self.assertEqual(decode_frame(fake.writes[0]).parameter, 0x02)
        self.assertEqual(decode_frame(fake.writes[2]).command, 0x86)
        self.assertEqual(decode_frame(fake.writes[3]).command, 0x06)
        self.assertEqual(decode_frame(fake.writes[5]).command, 0x08)
        self.assertEqual(decode_frame(fake.writes[5]).parameter, 0x01)


if __name__ == "__main__":
    unittest.main()
