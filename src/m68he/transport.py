"""HID transport for the M68 HE configuration collection."""

from dataclasses import dataclass
import sys
from typing import Any, Callable

if sys.platform.startswith("linux"):
    try:
        import hidraw as hid
    except ImportError:  # pragma: no cover - fallback when hidraw backend is unavailable
        import hid
else:
    import hid

VID = 0x372E
PID = 0x10A3
CONFIG_USAGE_PAGE = 0xFF60
CONFIG_USAGE = 0x0061
REPORT_ID = 0x09
REPORT_PAYLOAD_SIZE = 63


@dataclass(frozen=True)
class DeviceInfo:
    path: bytes
    product: str
    manufacturer: str
    serial: str
    release: int


def find_devices() -> list[DeviceInfo]:
    """Return only the vendor configuration collection, never the keyboard input."""
    matches = []
    for entry in hid.enumerate(VID, PID):
        if (
            entry["usage_page"] == CONFIG_USAGE_PAGE
            and entry["usage"] == CONFIG_USAGE
            and entry["interface_number"] == 2
        ):
            matches.append(
                DeviceInfo(
                    path=entry["path"],
                    product=entry.get("product_string") or "M68 HE",
                    manufacturer=entry.get("manufacturer_string") or "",
                    serial=entry.get("serial_number") or "",
                    release=entry.get("release_number") or 0,
                )
            )
    return matches


def make_output_report(payload: bytes) -> bytes:
    if len(payload) > REPORT_PAYLOAD_SIZE:
        raise ValueError("HID payload exceeds 63 bytes")
    return bytes([REPORT_ID]) + payload.ljust(REPORT_PAYLOAD_SIZE, b"\x00")


class HidTransport:
    def __init__(
        self,
        info: DeviceInfo,
        backend: Any | None = None,
        on_report: Callable[[str, bytes], None] | None = None,
    ):
        self.info = info
        self._device = backend or hid.device()
        self._opened = False
        self.on_report = on_report

    def open(self) -> None:
        if self._opened:
            return
        self._device.open_path(self.info.path)
        self._device.set_nonblocking(True)
        self._opened = True

    def close(self) -> None:
        if self._opened:
            self._device.close()
            self._opened = False

    def read(self) -> bytes | None:
        if not self._opened:
            raise RuntimeError("Device is closed")
        data = self._device.read(REPORT_PAYLOAD_SIZE + 1)
        if not data:
            return None
        report = bytes(data)
        if self.on_report:
            self.on_report("RX", report)
        return report

    def write(self, payload: bytes) -> None:
        if not self._opened:
            raise RuntimeError("Device is closed")
        report = make_output_report(payload)
        written = self._device.write(report)
        if written != len(report):
            raise OSError(f"Short HID write: {written}/{len(report)} bytes")
        if self.on_report:
            self.on_report("TX", report)

    def __enter__(self) -> "HidTransport":
        self.open()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
