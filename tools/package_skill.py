#!/usr/bin/env python3
"""Build the self-contained BioOpt Skill archive from repository sources."""
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "bioopt-auto-optimization"
ENGINE = ROOT / "src" / "bioopt"
ARCHIVE = SKILL.with_suffix(".skill")


def main():
    entries = {
        PurePosixPath(SKILL.name, path.relative_to(SKILL).as_posix()): path
        for path in SKILL.rglob("*")
        if path.is_file() and path.suffix in {".md", ".py", ".zip"} and "__pycache__" not in path.parts
    }
    entries.update({
        PurePosixPath(SKILL.name, "scripts", "bioopt", path.name): path
        for path in ENGINE.glob("*.py")
    })
    temp = ARCHIVE.with_suffix(".tmp")
    with ZipFile(temp, "w") as archive:
        for name, path in sorted(entries.items()):
            entry = ZipInfo(name.as_posix())
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, path.read_bytes(), compress_type=ZIP_DEFLATED)
    temp.replace(ARCHIVE)


if __name__ == "__main__":
    main()
