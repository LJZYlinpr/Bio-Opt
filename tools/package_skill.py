#!/usr/bin/env python3
"""Build identical offline AO/AU helpers under both short and historical Skill names."""
import json
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
from ao_library import library


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
ENGINE = ROOT / "src" / "bioopt"
GOLD_URL = (b"https://github.com/LJZYlinpr/Bio-Opt/blob/main/"
            b"trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md")


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and p.suffix in {".md", ".py", ".zip", ".yaml"}
            and "__pycache__" not in p.parts}


def package(short, legacy, shared):
    entries = files(SKILLS/legacy)
    entries.update(files(SKILLS/short))
    entries.update(shared)
    if short == "ao":
        entries["references/au.md"] = (SKILLS/"au/SKILL.md").read_bytes()
    for name in [short, legacy] + (["bioopt", "fc"] if short == "ao" else []):
        contents = dict(entries)
        if name in {"bioopt", "fc"}:
            contents.update(files(SKILLS/name))
        if name in {"ao", "bioopt-auto-optimization", "bioopt", "fc"}:
            examples = files(SKILLS/"fc")
            contents.update({relative: data for relative, data in examples.items()
                             if relative.startswith("examples/")})
            for relative, data in list(contents.items()):
                if relative.endswith("references/fc.md"):
                    contents[relative] = data.replace(b"../../fc/examples/", b"../examples/")
                if relative == "references/ao.md":
                    contents[relative] = contents[relative].replace(b"../../ao/references/", b"")
                if relative.endswith(".md"):
                    contents[relative] = contents[relative].replace(
                        b"../../../../trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md",
                        GOLD_URL,
                    )
        if name == legacy:
            contents["SKILL.md"] = (SKILLS/legacy/"SKILL.md").read_bytes()
            contents.pop("agents/openai.yaml", None)
            short_skill = (SKILLS/short/"SKILL.md").read_bytes()
            if short == "ao":
                short_skill = short_skill.replace(b"](references/", b"](")
            contents["references/"+short+".md"] = short_skill
        target = SKILLS / (name+".skill")
        temp = target.with_suffix(".tmp")
        with ZipFile(temp, "w") as archive:
            for relative, data in sorted(contents.items()):
                entry = ZipInfo(str(PurePosixPath(name, relative)))
                entry.external_attr = 0o644 << 16
                archive.writestr(entry, data, compress_type=ZIP_DEFLATED)
        temp.replace(target)


if __name__ == "__main__":
    sources = {"scripts/bioopt/"+p.name: p.read_bytes() for p in ENGINE.glob("*.py")}
    for file in ("__init__.py", "policy.py"):
        sources["scripts/bioopt/studio/"+file] = (ENGINE/"studio"/file).read_bytes()
    sources["references/knowledge.json"] = (json.dumps(library(), sort_keys=True, ensure_ascii=False,
                                                       indent=2)+"\n").encode()
    (ENGINE/"knowledge.json").write_bytes(sources["references/knowledge.json"])
    package("ao", "bioopt-auto-optimization", sources)
    package("au", "bioopt-source-audit", {})
