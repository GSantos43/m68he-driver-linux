"""Command-line diagnostics for the M68 HE."""

import argparse
from dataclasses import replace
from datetime import datetime
import sys
import time

from .lighting import format_rgb_summary
from .protocol import (
    encode_frame,
    get_active_profile,
    get_main_rgb,
    set_active_profile,
    set_main_rgb,
)
from .transport import HidTransport, find_devices


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="M68 HE USB/HID diagnostics")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list connected M68 HE devices")
    sub.add_parser("profile", help="read the active onboard profile (90/00)")
    prof_set = sub.add_parser("profile-set", help="switch the active onboard profile (10/00)")
    prof_set.add_argument("profile_id", type=int, choices=(0, 1, 2), help="0=Fn+X, 1=Fn+C, 2=Fn+V")
    sub.add_parser("brightness", help="read main light brightness (via 84/01)")
    sub.add_parser("rgb", help="read the main RGB effect, color and intensity (84/01)")
    rgb_set = sub.add_parser("rgb-set", help="write and verify main RGB settings (04/01)")
    rgb_set.add_argument("--effect", type=int, help="effect ID (0-18)")
    rgb_set.add_argument("--brightness", type=int, help="brightness (0-20)")
    rgb_set.add_argument("--speed", type=int, help="speed (1-4)")
    color = rgb_set.add_mutually_exclusive_group()
    color.add_argument("--color", help="fixed color as RRGGBB")
    color.add_argument("--random-color", action="store_true", help="use random/mixed color (index 7)")
    sub.add_parser("firmware", help="read firmware version")
    sub.add_parser("travel", help="read Escape key actuation setting")
    sub.add_parser("model", help="read keyboard variant code")
    sub.add_parser("precision", help="read actuation precision")
    sub.add_parser("rapid", help="read Escape key Rapid Trigger setting")
    monitor = sub.add_parser("monitor", help="show incoming configuration reports")
    monitor.add_argument("--seconds", type=float, default=0, help="0 = until Ctrl+C")
    args = parser.parse_args(argv)
    devices = find_devices()
    if args.command == "list":
        if not devices:
            print("M68 HE (372E:10A3) not found")
            return 1
        for index, device in enumerate(devices):
            print(
                f"{index}: {device.product} — {device.manufacturer} "
                f"rev {device.release:04x} — serial {device.serial}"
            )
        return 0
    if not devices:
        print("M68 HE (372E:10A3) not found", file=sys.stderr)
        return 1
    if args.command in ("brightness", "rgb", "rgb-set"):
        try:
            with HidTransport(devices[0]) as transport:
                current = get_main_rgb(transport)
                if args.command == "brightness":
                    print(current.brightness)
                elif args.command == "rgb":
                    print(current)
                    print(format_rgb_summary(current))
                else:
                    updates = {
                        name: value
                        for name in ("effect", "brightness", "speed")
                        if (value := getattr(args, name)) is not None
                    }
                    if args.color:
                        if len(args.color) != 6:
                            raise ValueError("--color must have six hex digits")
                        try:
                            channels = bytes.fromhex(args.color)
                        except ValueError as exc:
                            raise ValueError("--color must have six hex digits") from exc
                        updates.update(color_index=0, color=tuple(channels))
                    elif args.random_color:
                        updates["color_index"] = 7
                    if not updates:
                        raise ValueError("Specify at least one RGB change")
                    actual = set_main_rgb(transport, replace(current, **updates))
                    print(actual)
                    print(format_rgb_summary(actual))
            return 0
        except (OSError, ValueError, TimeoutError) as exc:
            print(f"RGB error: {exc}", file=sys.stderr)
            return 2
    if args.command in ("profile", "profile-set"):
        shortcuts = {0: "Fn+X", 1: "Fn+C", 2: "Fn+V"}
        try:
            with HidTransport(devices[0]) as transport:
                if args.command == "profile":
                    pid = get_active_profile(transport)
                else:
                    pid = set_active_profile(transport, args.profile_id, verify=True)
                sc = shortcuts.get(pid, "—")
                print(f"Perfil ativo: {pid} (Configuração a bordo {pid + 1} · {sc})")
            return 0
        except (OSError, ValueError, TimeoutError) as exc:
            print(f"Profile error: {exc}", file=sys.stderr)
            return 2
    if args.command in ("firmware", "travel", "model", "precision", "rapid"):
        try:
            with HidTransport(devices[0]) as transport:
                frame = {
                    "firmware": encode_frame(0x82, 0x02, b"\x00\x00"),
                    "travel": encode_frame(0x93, 0x00, b"\x00\x01"),
                    "model": encode_frame(0x82, 0x01, bytes(6)),
                    "precision": encode_frame(0x82, 0x08),
                    "rapid": encode_frame(0x99, 0x00, b"\x00\x01"),
                }[args.command]
                transport.write(frame)
                deadline = time.monotonic() + 1
                responses = []
                while time.monotonic() < deadline:
                    report = transport.read()
                    if report:
                        responses.append(report)
                    time.sleep(0.01)
                for report in responses:
                    print("response:", report.hex(" "))
                if not responses:
                    print("No response within one second", file=sys.stderr)
                    return 3
                return 0
        except OSError as exc:
            print(f"HID error: {exc}", file=sys.stderr)
            return 2
    deadline = time.monotonic() + args.seconds if args.seconds else None
    print("Listening for incoming HID report 09. Press Ctrl+C to stop.")
    try:
        with HidTransport(devices[0]) as transport:
            while deadline is None or time.monotonic() < deadline:
                report = transport.read()
                if report:
                    print(f"{datetime.now().isoformat(timespec='milliseconds')}  {report.hex(' ')}")
                else:
                    time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        print(f"HID error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
