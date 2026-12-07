"""Read-only inspection of the connected M68 HE HID collections."""

import argparse
import time

import hid

VID = 0x372E
PID = 0x10A3


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--watch", type=float, default=0, metavar="SECONDS")
    parser.add_argument("--feature", action="store_true")
    args = parser.parse_args()
    for item in hid.enumerate(VID, PID):
        print(
            f"interface={item['interface_number']} "
            f"usage={item['usage_page']:04x}:{item['usage']:04x} "
            f"product={item['product_string']}"
        )
        if item["interface_number"] != 2:
            continue
        device = hid.device()
        try:
            device.open_path(item["path"])
            print("  descriptor:", bytes(device.get_report_descriptor()).hex(" "))
            if args.feature and item["usage_page"] == 0xFF00:
                print("  feature 03:", bytes(device.get_feature_report(0x03, 64)).hex(" "))
            if args.watch and item["usage_page"] == 0xFF60:
                device.set_nonblocking(True)
                end = time.monotonic() + args.watch
                while time.monotonic() < end:
                    report = device.read(256)
                    if report:
                        print("  input:", bytes(report).hex(" "))
                    time.sleep(0.01)
        except OSError as exc:
            print("  open failed:", exc)
        finally:
            device.close()


if __name__ == "__main__":
    main()
