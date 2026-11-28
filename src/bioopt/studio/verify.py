"""Independently compare the declared files produced by two implementations."""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import sys


def output_paths(value):
    if not isinstance(value, list) or not value or len(value) > 100:
        raise ValueError("declare 1 to 100 output file paths")
    paths = []
    for name in value:
        if not isinstance(name, str) or not name or "\0" in name or "\\" in name:
            raise ValueError("output paths must be nonempty POSIX paths")
        path = PurePosixPath(name)
        if not path.parts or path.is_absolute() or ".." in path.parts or path.as_posix() != name:
            raise ValueError(f"output path must be normalized and relative: {name}")
        paths.append(name)
    if len(set(paths)) != len(paths):
        raise ValueError("output paths must be unique")
    return paths


def output_file(root, name):
    current = root.resolve(strict=True)
    for part in PurePosixPath(name).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"output path contains a symbolic link: {name}")
    if not current.is_file():
        raise ValueError(f"missing output file: {name}")
    return current


def digest(path):
    with path.open("rb") as stream:
        result = sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def compare(baseline, candidate, outputs):
    files = []
    for name in output_paths(outputs):
        try:
            before = digest(output_file(baseline, name))
            after = digest(output_file(candidate, name))
            files.append({"path": name, "pass": before == after, "baseline_sha256": before, "candidate_sha256": after})
        except (OSError, ValueError) as exc:
            files.append({"path": name, "pass": False, "error": str(exc)})
    return {"pass": all(file["pass"] for file in files), "files": files}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--outputs-json", required=True)
    args = parser.parse_args(argv)
    try:
        result = compare(args.baseline, args.candidate, json.loads(args.outputs_json))
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
