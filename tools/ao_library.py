"""Build AO's portable index from the approved Gold/Silver archive."""
import json

from trajectory_archive import ARCHIVE, ROOT, TIERS, load_entry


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
    # Rejected and inconclusive steps remain searchable only as counterexamples
    # attached to an approved case. Unreviewed failures, literature leads, and
    # historical notes do not enter this release knowledge base.
    return rows
