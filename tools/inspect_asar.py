"""List or read files in an Electron ASAR archive without extracting it."""

import argparse
import json
import struct
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("path", nargs="?")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    with args.archive.open("rb") as archive:
        archive.seek(12)
        header_length = struct.unpack("<I", archive.read(4))[0]
        header = json.loads(archive.read(header_length))
        data_offset = 16 + header_length
        if args.path:
            entry = header
            for part in args.path.strip("/").split("/"):
                entry = entry["files"][part]
            if "files" in entry:
                raise ValueError("Path is a directory")
            archive.seek(data_offset + int(entry["offset"]))
            import sys

            data = archive.read(entry["size"])
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_bytes(data)
            else:
                sys.stdout.buffer.write(data)
        else:
            def walk(node: dict, prefix: str = "") -> None:
                for name, entry in node.get("files", {}).items():
                    path = f"{prefix}/{name}"
                    if "files" in entry:
                        walk(entry, path)
                    else:
                        print(f"{entry.get('size', 0):>10} {path}")

            walk(header)


if __name__ == "__main__":
    main()
