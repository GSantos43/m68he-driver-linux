"""Extract key positions from the first-party FURYCUBE layout module."""

import argparse
import ast
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    source = args.source.read_text(encoding="utf-8")
    start = source.index("'keycaps':[") + len("'keycaps':")
    depth = 0
    end = start
    for index in range(start, len(source)):
        if source[index] == "[":
            depth += 1
        elif source[index] == "]":
            depth -= 1
            if depth == 0:
                end = index + 1
                break
    if end == start:
        raise ValueError("Could not locate keycap list")
    keys = ast.literal_eval(source[start:end])
    result = [
        {field: key[field] for field in ("id", "x", "y", "width", "height")}
        for key in keys
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(result)} keys to {args.output}")


if __name__ == "__main__":
    main()
