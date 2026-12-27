"""Build AO's portable index from accepted trajectories and separately labelled leads."""
import json
from pathlib import Path
import re

from trajectory_archive import ARCHIVE, ROOT, TIERS, load_entry

REF = ROOT / "skills/bioopt-auto-optimization/references"


def library():
    rows, seen = [], set()
    for tier in sorted(TIERS):
        for path in sorted((ARCHIVE / tier).rglob("trajectory.json")):
            raw = json.loads(path.read_text(encoding="utf8"))
            if raw.get("review", {}).get("status") != "approved":
                continue
            item = load_entry(path, allow_pending=False)
            key = item["trajectory_id"]
            if key in seen:
                raise ValueError(f"Duplicate trajectory {key}")
            seen.add(key)
            source = path.relative_to(ROOT).as_posix()
            rows.append(dict(tier=tier, id=key, source=source, title=item["title"],
                             signal=item["bottlenecks"], change=item["optimization_mechanisms"],
                             scope=item["claim_scope"], review=item["review"], steps=item["steps"]))
            for step in item["steps"]:
                if step["decision"] in ("rejected", "inconclusive"):
                    rows.append(dict(tier="failure", id=key+"#"+step["id"], source=source,
                                     title=step["hypothesis"], change=step["change"],
                                     signal=step["result"], scope=item["claim_scope"],
                                     invariants=step.get("invariants", [])))
    for path in sorted((ARCHIVE / "failure").rglob("trajectory.json")):
        item = json.loads(path.read_text(encoding="utf8"))
        rows.append(dict(tier="failure", id=path.relative_to(ROOT).as_posix(),
                         source=path.relative_to(ROOT).as_posix(), title=item.get("title", path.parent.name),
                         signal=item.get("bottlenecks", []), change=item.get("optimization_mechanisms", []),
                         scope=item.get("claim_scope", ""), steps=item.get("steps", [])))
    index = REF / "expert-trajectories/index.md"
    for line in index.read_text(encoding="utf8").splitlines():
        if not line.startswith("| ") or "](" not in line:
            continue
        symptom, action, condition, citation = (v.strip() for v in line.strip("|").split("|"))
        source = "references/expert-trajectories/" + re.search(r"\]\(([^)]+)\)", citation)[1]
        rows.append(dict(tier="expert_note", id=source, source=source, title=action, signal=symptom,
                         change=action, scope=condition))
    for p in sorted((REF/"agent-trajectories").rglob("*.md")):
        if p.parent == REF/"agent-trajectories" and p.name == "README.md":
            continue
        text = p.read_text(encoding="utf8")
        source = "references/" + p.relative_to(REF).as_posix()
        rows.append(dict(tier="agent_note", id=source, source=source, title=text.splitlines()[0].strip("# "),
                         signal=text[:1600], scope="Historical case. Check the linked scope and negative results."))
    for p in sorted((ROOT/"optimization-mining/entries").glob("*.md")):
        header = p.read_text(encoding="utf8").split("\n---", 1)[0]
        meta = {k: v.strip('"') for k, v in re.findall(r"^(\w+): (.+)$", header, re.M)}
        rows.append(dict(tier="literature", id=meta["slug"], source=p.relative_to(ROOT).as_posix(),
                         title=meta["method"], change=meta["mechanism"], scope=meta["equivalence"],
                         families=meta.get("optimization_families")))
    return rows
