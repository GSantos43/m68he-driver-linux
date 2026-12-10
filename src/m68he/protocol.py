"""Verified BY Tech framing used by the official M68 HE v2 driver (VID 372E / PID 10A3)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
import time

from .transport import HidTransport, REPORT_ID, REPORT_PAYLOAD_SIZE

CHECKSUM_OFFSET = 62
HEADER_SIZE = 6
MAX_DATA_SIZE = CHECKSUM_OFFSET - HEADER_SIZE  # 56 bytes
CUSTOM_RGB_EFFECT_ID = 19
CUSTOM_RGB_BATCH_SIZE = 11  # 11 * 5 = 55 <= 56 bytes
KEYMAP_BATCH_SIZE = 9  # 9 * 6 = 54 <= 56 bytes

# Official internal enum values from vendor-bytech-LsHfqGFv.js
LAYER_NORMAL = 0
LAYER_FN1 = 1
LAYER_FN2 = 2
LAYER_TAP = 3

SYSTEM_WINDOWS = 0
SYSTEM_MAC = 1

KEY_RESET_CODE = 0x01  # Si.KeyReset in vendor-bytech
ONBOARD_PROFILE_COUNT = 3  # 0=Fn+X, 1=Fn+C, 2=Fn+V on M68 HE v2


@dataclass(frozen=True)
class Frame:
    command: int
    parameter: int
    packet_count: int
    packet_index: int
    data: bytes


@dataclass(frozen=True)
class RapidTrigger:
    enabled: bool
    press: int
    release: int


@dataclass(frozen=True)
class DeviceFeatures:
    """Device feature flags decoded from 0x82/0x0F (empty echo on M68 HE v2 fw 02 01)."""

    raw_length: int = 0
    key_id_rgb: bool = False
    full_keys_rgb: bool = False
    led_bead_table_565: bool = False
    led_bead_rgb565: bool = False
    lighting_effect_direction: bool = False
    recorded_lighting_storage_size: int = 0

    @classmethod
    def from_bytes(cls, data: bytes) -> "DeviceFeatures":
        if not data:
            return cls(raw_length=0)
        padded = data.ljust(56, b"\x00")
        b9 = padded[9]
        return cls(
            raw_length=len(data),
            key_id_rgb=bool(b9 & (1 << 0)),
            full_keys_rgb=bool(b9 & (1 << 1)),
            led_bead_table_565=bool(b9 & (1 << 2)),
            led_bead_rgb565=bool(b9 & (1 << 3)) and bool(b9 & (1 << 4)),
            lighting_effect_direction=(padded[16] == 1),
            recorded_lighting_storage_size=padded[13],
        )


@dataclass(frozen=True)
class CustomRgbWriteResult:
    """Honest write + independent readback outcome for 0x06/0x00 -> 0x86/0x00."""

    requested: dict[int, tuple[int, int, int]]
    echoed: dict[int, tuple[int, int, int]]
    readback: dict[int, tuple[int, int, int]]
    mismatches: dict[int, tuple[tuple[int, int, int], tuple[int, int, int] | None]]
    matched: bool
    frames_sent: int
    diagnostic_note: str = ""


@dataclass(frozen=True)
class MainRgb:
    """Main-light effect record; some variants include an eighth direction byte."""

    effect: int
    color_index: int
    color: tuple[int, int, int]
    brightness: int
    speed: int
    direction: int | None = None

    def to_bytes(self) -> bytes:
        if not 0 <= self.effect <= 18:
            raise ValueError("RGB effect must be between 0 and 18")
        if not 0 <= self.color_index <= 7:
            raise ValueError("RGB color index must be between 0 and 7")
        if len(self.color) != 3 or any(not 0 <= value <= 255 for value in self.color):
            raise ValueError("RGB channels must be bytes")
        if not 0 <= self.brightness <= 20:
            raise ValueError("RGB brightness must be between 0 and 20")
        if not 1 <= self.speed <= 4:
            raise ValueError("RGB speed must be between 1 and 4")
        if self.direction is not None and not 0 <= self.direction <= 255:
            raise ValueError("RGB direction must be a byte")
        record = (self.effect, self.color_index, *self.color, self.brightness, self.speed)
        return bytes(record if self.direction is None else (*record, self.direction))

    @classmethod
    def from_bytes(cls, data: bytes) -> "MainRgb":
        if len(data) not in (7, 8):
            raise ValueError(f"Expected 7 or 8 RGB bytes, received {len(data)}")
        return cls(
            data[0],
            data[1],
            (data[2], data[3], data[4]),
            data[5],
            data[6],
            data[7] if len(data) == 8 else None,
        )


def encode_layer_and_system(layer: int = LAYER_NORMAL, system: int = SYSTEM_WINDOWS) -> int:
    """Encode official BY Tech (layer & 3) | ((system & 7) << 2) parameter byte."""
    if not 0 <= layer <= 3:
        raise ValueError(f"Layer must be between 0 and 3, got {layer}")
    if not 0 <= system <= 7:
        raise ValueError(f"System must be between 0 and 7, got {system}")
    return (layer & 0x03) | ((system & 0x07) << 2)


def decode_layer_and_system(parameter: int) -> tuple[int, int]:
    """Decode parameter byte into (layer, system)."""
    if not 0 <= parameter <= 255:
        raise ValueError("Parameter must be a byte")
    return (parameter & 0x03, (parameter >> 2) & 0x07)


def encode_frame(command: int, parameter: int = 0, data: bytes = b"") -> bytes:
    """Encode one HID payload (the transport adds report ID 09)."""
    if not 0 <= command <= 255 or not 0 <= parameter <= 255:
        raise ValueError("Command and parameter must be bytes")
    if len(data) > MAX_DATA_SIZE:
        raise ValueError(f"Single frame can contain at most {MAX_DATA_SIZE} data bytes")
    frame = bytearray(REPORT_PAYLOAD_SIZE)
    frame[:HEADER_SIZE] = bytes((command, parameter, 0, 1, 0, len(data)))
    frame[HEADER_SIZE : HEADER_SIZE + len(data)] = data
    frame[CHECKSUM_OFFSET] = (255 - ((sum(frame) + REPORT_ID) & 0xFF)) & 0xFF
    return bytes(frame)


def encode_multi_frames(
    command: int,
    parameter: int,
    data: bytes,
    chunk_size: int = MAX_DATA_SIZE,
) -> list[bytes]:
    """Encode multi-packet HID payloads matching BY Tech buildCommands."""
    if not 0 <= command <= 255 or not 0 <= parameter <= 255:
        raise ValueError("Command and parameter must be bytes")
    if not 1 <= chunk_size <= MAX_DATA_SIZE:
        raise ValueError(f"chunk_size must be between 1 and {MAX_DATA_SIZE}")
    chunks = [data[i : i + chunk_size] for i in range(0, len(data), chunk_size)] or [b""]
    total = len(chunks)
    if total > 255:
        raise ValueError("Too many packets for BY Tech frame header")
    frames: list[bytes] = []
    for idx, chunk in enumerate(chunks):
        frame = bytearray(REPORT_PAYLOAD_SIZE)
        frame[:HEADER_SIZE] = bytes((command, parameter, 0, total, idx, len(chunk)))
        frame[HEADER_SIZE : HEADER_SIZE + len(chunk)] = chunk
        frame[CHECKSUM_OFFSET] = (255 - ((sum(frame) + REPORT_ID) & 0xFF)) & 0xFF
        frames.append(bytes(frame))
    return frames


def is_valid_frame(payload: bytes) -> bool:
    return (
        len(payload) == REPORT_PAYLOAD_SIZE
        and ((sum(payload) + REPORT_ID) & 0xFF) == 255
    )


def decode_frame(report: bytes) -> Frame:
    if len(report) != REPORT_PAYLOAD_SIZE + 1 or report[0] != REPORT_ID:
        raise ValueError("Unexpected HID report ID or length")
    payload = report[1:]
    if not is_valid_frame(payload):
        raise ValueError("Invalid frame checksum")
    command, parameter, _reserved, packet_count, packet_index, data_length = payload[:6]
    if data_length > MAX_DATA_SIZE or packet_count == 0 or packet_index >= packet_count:
        raise ValueError("Invalid frame header")
    return Frame(command, parameter, packet_count, packet_index, payload[6 : 6 + data_length])


def exchange(
    transport: HidTransport,
    command: int,
    parameter: int = 0,
    data: bytes = b"",
    timeout: float = 1.0,
) -> Frame:
    """Send one command and await its matching single-packet response."""
    for _ in range(20):
        if not transport.read():
            break
    transport.write(encode_frame(command, parameter, data))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        report = transport.read()
        if report:
            try:
                frame = decode_frame(report)
            except ValueError:
                continue
            if frame.command == command and frame.parameter == parameter:
                if frame.packet_count != 1:
                    raise NotImplementedError("Multi-packet responses are not supported in exchange()")
                return frame
        time.sleep(0.005)
    raise TimeoutError(f"No valid response for command {command:02X}/{parameter:02X}")


def exchange_multi(
    transport: HidTransport,
    command: int,
    parameter: int = 0,
    data: bytes = b"",
    *,
    chunk_size: int = MAX_DATA_SIZE,
    timeout: float = 1.0,
) -> list[Frame]:
    """Send a single- or multi-packet BY Tech command and collect matching packet responses."""
    frames_out = encode_multi_frames(command, parameter, data, chunk_size=chunk_size)
    total = len(frames_out)
    responses: list[Frame] = []
    for idx, payload in enumerate(frames_out):
        for _ in range(20):
            if not transport.read():
                break
        transport.write(payload)
        deadline = time.monotonic() + timeout
        matched_frame: Frame | None = None
        while time.monotonic() < deadline:
            report = transport.read()
            if report:
                try:
                    frame = decode_frame(report)
                except ValueError:
                    continue
                if (
                    frame.command == command
                    and frame.parameter == parameter
                    and frame.packet_count == total
                    and frame.packet_index == idx
                ):
                    matched_frame = frame
                    break
            time.sleep(0.005)
        if matched_frame is None:
            raise TimeoutError(
                f"No valid response for command {command:02X}/{parameter:02X} "
                f"packet {idx + 1}/{total}"
            )
        responses.append(matched_frame)
    return responses


def get_model_code(transport: HidTransport) -> int:
    response = exchange(transport, 0x82, 0x01, bytes(6))
    if len(response.data) != 6:
        raise ValueError("Unexpected model response")
    return int.from_bytes(response.data, "big")


def get_device_features(transport: HidTransport) -> DeviceFeatures:
    """Query 0x82/0x0F device features; tolerates empty echo on M68 HE v2 fw 02 01."""
    response = exchange(transport, 0x82, 0x0F, b"", timeout=0.5)
    return DeviceFeatures.from_bytes(response.data)


def get_active_profile(transport: HidTransport, timeout: float = 1.0) -> int:
    """Read active onboard profile index via 0x90/0x00 (0=Fn+X, 1=Fn+C, 2=Fn+V).

    On M68 HE v2 firmware 02 01, 0x90/0x00 responds with data_length=0 and places
    the active profile index byte directly at payload[6] (matching official
    IProfileService.getProfile -> protocol.decode(n, 1)[0]).
    """
    for _ in range(20):
        if not transport.read():
            break
    transport.write(encode_frame(0x90, 0x00, b""))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        report = transport.read()
        if report:
            try:
                frame = decode_frame(report)
            except ValueError:
                continue
            if frame.command == 0x90 and frame.parameter == 0x00:
                if frame.data:
                    return frame.data[0]
                return report[1 + HEADER_SIZE]
        time.sleep(0.005)
    raise TimeoutError("No valid response for command 90/00")


def set_active_profile(
    transport: HidTransport,
    profile_id: int,
    *,
    verify: bool = True,
    settle_s: float = 0.12,
) -> int:
    """Switch active onboard profile via 0x10/0x00 [profile_id] and verify via 0x90/0x00."""
    if not 0 <= profile_id < ONBOARD_PROFILE_COUNT:
        raise ValueError(
            f"Profile ID must be between 0 and {ONBOARD_PROFILE_COUNT - 1}, got {profile_id}"
        )
    exchange(transport, 0x10, 0x00, bytes((profile_id,)))
    if settle_s > 0:
        time.sleep(settle_s)
    if verify:
        actual = get_active_profile(transport)
        if actual != profile_id:
            raise OSError(f"Profile readback was {actual}, expected {profile_id}")
        return actual
    return profile_id


def get_key_travel(transport: HidTransport, key_id: int) -> int:
    if not 0 <= key_id <= 0xFFFF:
        raise ValueError("Key ID must be a 16-bit integer")
    response = exchange(transport, 0x93, data=key_id.to_bytes(2, "big"))
    if len(response.data) != 5 or int.from_bytes(response.data[:2], "big") != key_id:
        raise ValueError("Unexpected key travel response")
    return int.from_bytes(response.data[2:4], "big")


def set_key_travel(transport: HidTransport, key_id: int, hundredths_mm: int) -> int:
    if not 1 <= key_id <= 0xFFFF:
        raise ValueError("Invalid key ID")
    if not 10 <= hundredths_mm <= 340:
        raise ValueError("Actuation must be between 0.10 and 3.40 mm")
    data = key_id.to_bytes(2, "big") + hundredths_mm.to_bytes(2, "big") + b"\x00"
    exchange(transport, 0x13, data=data)
    actual = get_key_travel(transport, key_id)
    if actual != hundredths_mm:
        raise OSError(f"Keyboard readback was {actual}, expected {hundredths_mm}")
    return actual


def get_rapid_trigger(transport: HidTransport, key_id: int) -> RapidTrigger:
    if not 1 <= key_id <= 0xFFFF:
        raise ValueError("Invalid key ID")
    response = exchange(transport, 0x99, data=key_id.to_bytes(2, "big"))
    data = response.data
    if len(data) != 8 or int.from_bytes(data[:2], "big") != key_id:
        raise ValueError("Unexpected Rapid Trigger response")
    return RapidTrigger(
        enabled=bool(data[2] & 1),
        press=int.from_bytes(data[3:5], "big"),
        release=int.from_bytes(data[5:7], "big"),
    )


def set_rapid_trigger(
    transport: HidTransport, key_id: int, setting: RapidTrigger
) -> RapidTrigger:
    if not 1 <= key_id <= 0xFFFF:
        raise ValueError("Invalid key ID")
    if not 0 <= setting.press <= 340 or not 0 <= setting.release <= 340:
        raise ValueError("Rapid Trigger distances must be between 0 and 3.40 mm")
    if setting.enabled and (setting.press == 0 or setting.release == 0):
        raise ValueError("Enabled Rapid Trigger distances must be at least 0.01 mm")
    data = (
        key_id.to_bytes(2, "big")
        + bytes([int(setting.enabled)])
        + setting.press.to_bytes(2, "big")
        + setting.release.to_bytes(2, "big")
        + b"\x00"
    )
    exchange(transport, 0x19, data=data)
    actual = get_rapid_trigger(transport, key_id)
    if actual != setting:
        raise OSError(f"Rapid Trigger readback was {actual}, expected {setting}")
    return actual


def get_main_rgb(transport: HidTransport) -> MainRgb:
    """Read the legacy BY Tech main-light record (84/01)."""
    response = exchange(transport, 0x84, 0x01)
    return MainRgb.from_bytes(response.data)


def set_main_rgb(transport: HidTransport, setting: MainRgb) -> MainRgb:
    """Write and verify main lighting through 04/01, never through echo-only 04/04."""
    target = setting.to_bytes()
    current = get_main_rgb(transport)
    if setting.color_index in range(1, 7) and setting.color != current.color:
        raise ValueError("Preset color indices cannot be edited as fixed RGB")
    # With color_index 7, this firmware keeps the previous RGB channels.
    # Stage the channels in fixed-color mode if an exact restoration is needed.
    if setting.color_index == 7 and setting.color != current.color:
        stage_base = current if 0 <= current.effect <= 18 and 1 <= current.speed <= 4 else setting
        stage = replace(stage_base, color_index=0, color=setting.color)
        exchange(transport, 0x04, 0x01, stage.to_bytes())
        if get_main_rgb(transport) != stage:
            raise OSError("Keyboard rejected staged RGB color")
    exchange(transport, 0x04, 0x01, target)
    actual = get_main_rgb(transport)
    if actual != setting:
        raise OSError(f"RGB readback was {actual}, expected {setting}")
    return actual


def write_main_rgb_step(
    transport: HidTransport,
    setting: MainRgb,
    brightness: int,
    *,
    enter_effect: bool = False,
) -> None:
    """Fire-and-forget main RGB brightness step for smooth hardware fade-in without blocking."""
    b = max(0, min(20, int(brightness)))
    if setting.effect == CUSTOM_RGB_EFFECT_ID:
        if enter_effect:
            transport.write(encode_frame(0x04, 0x02, bytes((CUSTOM_RGB_EFFECT_ID,))))
        payload = bytes((CUSTOM_RGB_EFFECT_ID, 0, *setting.color, b, 0))
        transport.write(encode_frame(0x04, 0x01, payload))
        return
    if enter_effect:
        transport.write(encode_frame(0x04, 0x02, bytes((setting.effect,))))
    stepped = replace(setting, brightness=b)
    transport.write(encode_frame(0x04, 0x01, stepped.to_bytes()))


def resume_main_rgb(transport: HidTransport, setting: MainRgb) -> MainRgb:
    """Exit volatile RAM live-RGB override (0x08) immediately and restore MainRgb without stalls."""
    if setting.effect == CUSTOM_RGB_EFFECT_ID:
        return activate_custom_rgb_mode(transport, setting.brightness)
    transport.write(encode_frame(0x04, 0x02, bytes((setting.effect,))))
    return set_main_rgb(transport, setting)


def update_live_rgb(
    transport: HidTransport,
    key_colors: Mapping[int, tuple[int, int, int]],
) -> int:
    """Send real-time RAM per-key RGB via 0x08/0x01 (fire-and-forget, grouped by color)."""
    grouped: dict[tuple[int, int, int], list[int]] = {}
    for kid, rgb in key_colors.items():
        if not 1 <= kid <= 255:
            raise ValueError(f"Live RGB key ID must fit in 1 byte: {kid}")
        if len(rgb) != 3 or any(not 0 <= c <= 255 for c in rgb):
            raise ValueError(f"Invalid RGB tuple for key {kid}: {rgb}")
        grouped.setdefault((rgb[0], rgb[1], rgb[2]), []).append(kid)

    payload = bytearray()
    for (r, g, b), ids in grouped.items():
        for start in range(0, len(ids), 255):
            sub = ids[start : start + 255]
            payload.extend((r, g, b, len(sub)))
            payload.extend(sub)

    frames = encode_multi_frames(0x08, 0x01, bytes(payload))
    for frame in frames:
        transport.write(frame)
    return len(frames)


def update_full_keys_rgb(
    transport: HidTransport,
    color: tuple[int, int, int],
) -> int:
    """Send uniform real-time RAM RGB to all keys via 0x08/0x02 [R, G, B]."""
    if len(color) != 3 or any(not 0 <= c <= 255 for c in color):
        raise ValueError(f"Invalid uniform RGB tuple: {color}")
    transport.write(encode_frame(0x08, 0x02, bytes(color)))
    return 1


def activate_custom_rgb_mode(transport: HidTransport, brightness: int | None = None) -> MainRgb:
    """Switch main lighting to per-key CustomMode (effect 19) and verify readback.

    Uses official 0x04/0x02 [19] (changeEffect), and optionally updates brightness via 0x04/0x01.
    On this M68 HE firmware, effect 19 normalizes color_index to 7 and speed to 0 on 0x84/0x01 reads.
    """
    if brightness is not None and not 0 <= brightness <= 20:
        raise ValueError("RGB brightness must be between 0 and 20")
    exchange(transport, 0x04, 0x02, bytes((CUSTOM_RGB_EFFECT_ID,)))
    actual = get_main_rgb(transport)
    if brightness is not None and actual.brightness != brightness:
        payload = bytes((CUSTOM_RGB_EFFECT_ID, 0, *actual.color, brightness, 0))
        exchange(transport, 0x04, 0x01, payload)
        actual = get_main_rgb(transport)
    if actual.effect != CUSTOM_RGB_EFFECT_ID:
        raise OSError(
            f"CustomMode readback was effect={actual.effect}, expected {CUSTOM_RGB_EFFECT_ID}"
        )
    if brightness is not None and actual.brightness != brightness:
        raise OSError(
            f"CustomMode brightness readback was {actual.brightness}, expected {brightness}"
        )
    return actual


def get_custom_main_rgb(
    transport: HidTransport,
    key_ids: Sequence[int],
    *,
    slot: int = 0,
) -> dict[int, tuple[int, int, int]]:
    """Read per-key CustomMode RGB colors via 0x86/slot in aligned batches of 11 keys."""
    if not 0 <= slot <= 255:
        raise ValueError("Custom RGB slot must be a byte")
    ids = list(key_ids)
    for kid in ids:
        if not 1 <= kid <= 0xFFFF:
            raise ValueError(f"Invalid key ID: {kid}")
    if not ids:
        return {}
    colors: dict[int, tuple[int, int, int]] = {}
    for start in range(0, len(ids), CUSTOM_RGB_BATCH_SIZE):
        chunk = ids[start : start + CUSTOM_RGB_BATCH_SIZE]
        req = b"".join(kid.to_bytes(2, "big") for kid in chunk)
        resp = exchange(transport, 0x86, slot, req)
        if len(resp.data) != len(chunk) * 5:
            raise ValueError(
                f"Unexpected custom RGB read length {len(resp.data)} for {len(chunk)} keys"
            )
        for idx, expected_kid in enumerate(chunk):
            offset = idx * 5
            kid = int.from_bytes(resp.data[offset : offset + 2], "big")
            if kid != expected_kid:
                raise ValueError(
                    f"Unexpected custom RGB key ID order at index {idx}: "
                    f"got {kid}, expected {expected_kid}"
                )
            colors[kid] = (resp.data[offset + 2], resp.data[offset + 3], resp.data[offset + 4])
    return colors


def write_custom_main_rgb_checked(
    transport: HidTransport,
    key_colors: Mapping[int, tuple[int, int, int]],
    *,
    slot: int = 0,
    retries: int = 1,
) -> CustomRgbWriteResult:
    """Write per-key CustomMode RGB via 0x06/slot (batches of <=11) and perform independent 0x86 readback.

    An echoed 0x06/00 response is NEVER treated as confirmation. Only an independent 0x86/00
    readback matching every requested key ID counts as matched=True.
    """
    if not 0 <= slot <= 255:
        raise ValueError("Custom RGB slot must be a byte")
    items = list(key_colors.items())
    for kid, rgb in items:
        if not 1 <= kid <= 0xFFFF:
            raise ValueError(f"Invalid key ID: {kid}")
        if len(rgb) != 3 or any(not 0 <= c <= 255 for c in rgb):
            raise ValueError(f"Invalid RGB tuple for key {kid}: {rgb}")
    if not items:
        return CustomRgbWriteResult(
            requested={},
            echoed={},
            readback={},
            mismatches={},
            matched=True,
            frames_sent=0,
        )

    requested = dict(items)
    echoed: dict[int, tuple[int, int, int]] = {}
    payload = b"".join(
        kid.to_bytes(2, "big") + bytes((r, g, b))
        for kid, (r, g, b) in items
    )

    last_exc: Exception | None = None
    resps: list[Frame] = []
    attempts = max(1, retries + 1)
    for attempt in range(attempts):
        try:
            resps = exchange_multi(
                transport,
                0x06,
                slot,
                payload,
                chunk_size=CUSTOM_RGB_BATCH_SIZE * 5,
            )
            last_exc = None
            break
        except TimeoutError as exc:
            last_exc = exc
            if attempt + 1 < attempts:
                time.sleep(0.03)
    if last_exc is not None:
        raise last_exc

    expected_chunks = [
        items[i : i + CUSTOM_RGB_BATCH_SIZE]
        for i in range(0, len(items), CUSTOM_RGB_BATCH_SIZE)
    ]
    if len(resps) != len(expected_chunks):
        raise ValueError(
            f"Unexpected custom RGB echo packet count {len(resps)}, expected {len(expected_chunks)}"
        )
    for chunk_items, frame in zip(expected_chunks, resps):
        expected_len = len(chunk_items) * 5
        if len(frame.data) != expected_len:
            raise ValueError(
                f"Invalid custom RGB ACK length {len(frame.data)}, expected {expected_len}"
            )
        for idx, (expected_kid, _expected_rgb) in enumerate(chunk_items):
            offset = idx * 5
            kid = int.from_bytes(frame.data[offset : offset + 2], "big")
            if kid != expected_kid:
                raise ValueError(
                    f"Invalid custom RGB ACK key ID at index {idx}: "
                    f"got {kid}, expected {expected_kid}"
                )
            echoed[kid] = (
                frame.data[offset + 2],
                frame.data[offset + 3],
                frame.data[offset + 4],
            )

    readback = get_custom_main_rgb(transport, list(requested.keys()), slot=slot)
    mismatches: dict[int, tuple[tuple[int, int, int], tuple[int, int, int] | None]] = {}
    for kid, expected_rgb in requested.items():
        actual_rgb = readback.get(kid)
        if actual_rgb != expected_rgb:
            mismatches[kid] = (expected_rgb, actual_rgb)

    matched = len(mismatches) == 0
    note = ""
    if not matched:
        if echoed == requested:
            note = (
                "O teclado ecoou os bytes em 0x06/00, mas o readback independente em 0x86/00 "
                "manteve os valores anteriores (comportamento observado no firmware 02 01 com efeito 19 ativo)."
            )
        else:
            note = "Divergência entre os bytes enviados em 0x06/00 e o readback 0x86/00."
    return CustomRgbWriteResult(
        requested=requested,
        echoed=echoed,
        readback=readback,
        mismatches=mismatches,
        matched=matched,
        frames_sent=len(resps),
        diagnostic_note=note,
    )


def set_custom_main_rgb(
    transport: HidTransport,
    key_colors: Mapping[int, tuple[int, int, int]],
    *,
    verify: bool = False,
    slot: int = 0,
) -> dict[int, tuple[int, int, int]]:
    """Write per-key CustomMode RGB colors via 0x06/slot in aligned batches of 11 keys."""
    if verify:
        result = write_custom_main_rgb_checked(transport, key_colors, slot=slot, retries=1)
        if not result.matched:
            bad = ", ".join(
                f"ID {kid}: esperado {exp} vs lido {act}"
                for kid, (exp, act) in list(result.mismatches.items())[:5]
            )
            raise OSError(f"Custom per-key RGB readback mismatch ({bad})")
        return result.readback

    items = list(key_colors.items())
    for kid, rgb in items:
        if not 1 <= kid <= 0xFFFF:
            raise ValueError(f"Invalid key ID: {kid}")
        if len(rgb) != 3 or any(not 0 <= c <= 255 for c in rgb):
            raise ValueError(f"Invalid RGB tuple for key {kid}: {rgb}")
    if not items:
        return {}
    payload = b"".join(
        kid.to_bytes(2, "big") + bytes((r, g, b))
        for kid, (r, g, b) in items
    )
    resps = exchange_multi(transport, 0x06, slot, payload, chunk_size=CUSTOM_RGB_BATCH_SIZE * 5)
    expected_chunks = [
        items[i : i + CUSTOM_RGB_BATCH_SIZE]
        for i in range(0, len(items), CUSTOM_RGB_BATCH_SIZE)
    ]
    if len(resps) != len(expected_chunks):
        raise ValueError(
            f"Unexpected custom RGB echo packet count {len(resps)}, expected {len(expected_chunks)}"
        )
    for chunk_items, frame in zip(expected_chunks, resps):
        if len(frame.data) != len(chunk_items) * 5:
            raise ValueError(
                f"Invalid custom RGB ACK length {len(frame.data)}, expected {len(chunk_items) * 5}"
            )
        for idx, (expected_kid, _expected_rgb) in enumerate(chunk_items):
            offset = idx * 5
            kid = int.from_bytes(frame.data[offset : offset + 2], "big")
            if kid != expected_kid:
                raise ValueError(
                    f"Invalid custom RGB ACK key ID at index {idx}: "
                    f"got {kid}, expected {expected_kid}"
                )
    return dict(items)


def get_keymaps(
    transport: HidTransport,
    key_ids: Sequence[int],
    *,
    layer: int = LAYER_NORMAL,
    system: int = SYSTEM_WINDOWS,
) -> dict[int, int]:
    """Read 32-bit keycodes via 0x83/p in aligned batches of 9 keys (54 bytes RX/packet)."""
    param = encode_layer_and_system(layer, system)
    ids = list(key_ids)
    for kid in ids:
        if not 1 <= kid <= 0xFFFF:
            raise ValueError(f"Invalid key ID: {kid}")
    if not ids:
        return {}
    result: dict[int, int] = {}
    for start in range(0, len(ids), KEYMAP_BATCH_SIZE):
        chunk = ids[start : start + KEYMAP_BATCH_SIZE]
        req = b"".join(kid.to_bytes(2, "big") for kid in chunk)
        resp = exchange(transport, 0x83, param, req)
        if len(resp.data) != len(chunk) * 6:
            raise ValueError(
                f"Unexpected keymap read length {len(resp.data)} for {len(chunk)} keys"
            )
        for idx, expected_kid in enumerate(chunk):
            offset = idx * 6
            kid = int.from_bytes(resp.data[offset : offset + 2], "big")
            if kid != expected_kid:
                raise ValueError(
                    f"Unexpected keymap key ID order at index {idx}: "
                    f"got {kid}, expected {expected_kid}"
                )
            code = int.from_bytes(resp.data[offset + 2 : offset + 6], "big")
            result[kid] = code
    return result


def set_keymaps(
    transport: HidTransport,
    key_codes: Mapping[int, int],
    *,
    layer: int = LAYER_NORMAL,
    system: int = SYSTEM_WINDOWS,
    verify: bool = True,
) -> dict[int, int]:
    """Write 32-bit keycodes via 0x03/p (batches of 9) and optionally verify via 0x83/p."""
    param = encode_layer_and_system(layer, system)
    items = list(key_codes.items())
    for kid, code in items:
        if not 1 <= kid <= 0xFFFF:
            raise ValueError(f"Invalid key ID: {kid}")
        if not 0 <= code <= 0xFFFFFFFF:
            raise ValueError(f"Keycode must be unsigned 32-bit integer, got {code:#x}")
    if not items:
        return {}
    for start in range(0, len(items), KEYMAP_BATCH_SIZE):
        chunk = items[start : start + KEYMAP_BATCH_SIZE]
        req = b"".join(
            kid.to_bytes(2, "big") + code.to_bytes(4, "big")
            for kid, code in chunk
        )
        exchange(transport, 0x03, param, req)
    expected = dict(items)
    if verify:
        actual = get_keymaps(transport, list(expected.keys()), layer=layer, system=system)
        mismatches = {
            kid: (expected[kid], actual.get(kid))
            for kid in expected
            if actual.get(kid) != expected[kid]
        }
        if mismatches:
            summary = ", ".join(
                f"ID {kid}: esperado 0x{exp:08X} vs lido "
                + (f"0x{act:08X}" if act is not None else "None")
                for kid, (exp, act) in list(mismatches.items())[:5]
            )
            raise OSError(f"Keymap readback mismatch on layer={layer}/sys={system} ({summary})")
        return actual
    return expected


def reset_keymap_layer(
    transport: HidTransport,
    *,
    layer: int = LAYER_NORMAL,
    system: int = SYSTEM_WINDOWS,
) -> Frame:
    """Reset one keymap layer via official 0x11/p [0x01]. Always back up before calling."""
    param = encode_layer_and_system(layer, system)
    return exchange(transport, 0x11, param, bytes((KEY_RESET_CODE,)))
