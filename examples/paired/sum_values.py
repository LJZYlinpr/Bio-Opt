"""Provide two equivalent implementations for an engine walkthrough."""
import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("implementation", choices=("baseline", "candidate"))
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.input.open(encoding="utf-8") as source:
        if args.implementation == "baseline":
            total = 0
            for line in source:
                total += int(line)
        else:
            total = sum(map(int, source))
    args.output.write_text(f"{total}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
