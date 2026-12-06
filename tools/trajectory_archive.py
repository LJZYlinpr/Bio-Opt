#!/usr/bin/env python3
"""Validate the Gold and Silver archive and refresh the Skill catalog."""

import argparse
from datetime import date
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "trajectories"
CATALOG = ROOT / "skills/bioopt-auto-optimization/references/trajectory-catalog.md"
PUBLIC_REPO = "https://github.com/LJZYlinpr/Bio-Opt/blob/main"
TIERS = {"gold": "expert_led", "silver": "agent_autonomous"}
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def text_list(value):
    return isinstance(value, list) and bool(value) and all(map(text, value))


def check_reference(ref):
    require(text(ref), "Evidence and review references must be nonempty strings")
    link = urlsplit(ref)
    if link.scheme == "https" and link.netloc:
        return
    if link.scheme == "artifact" and link.path:
        return
    path = Path(link.path)
    require(not link.scheme and not link.netloc and not path.is_absolute() and ".." not in path.parts,
            f"Expected a repository-relative path, HTTPS URL or artifact ID, got {ref}")
    require((ROOT / path).is_file(), f"Missing repository file {ref}")


def check_evidence(record):
    artifacts = record["artifacts"]
    require(isinstance(artifacts, dict), "Expected an artifacts object")
    evidence = artifacts["other_evidence"]
    require(isinstance(evidence, list) and evidence, "Add at least one supporting evidence record")
    ids = set()
    for item in evidence:
        require(isinstance(item, dict) and text(item.get("id")) and text(item.get("kind")),
                "Each evidence entry needs an ID and kind")
        require(item["id"] not in ids, f"Duplicate evidence ID {item['id']}")
        ids.add(item["id"])
        check_reference(item["path"])
    for key in ("task_manifest", "candidate_manifest", "patch"):
        if artifacts.get(key) is not None:
            check_reference(artifacts[key])
    receipts = artifacts.get("receipts", [])
    require(isinstance(receipts, list), "Expected a list of receipt references")
    for receipt in receipts:
        check_reference(receipt)
    for stage, fields in {
        "steps": ("hypothesis", "change", "result", "decision"),
        "comparisons": ("scope", "workload", "comparison_type"),
    }.items():
        rows = record[stage]
        require(isinstance(rows, list) and rows, f"Add at least one entry to {stage}")
        row_ids = set()
        for row in rows:
            require(isinstance(row, dict) and text(row.get("id")), f"Each {stage} entry needs an ID")
            require(row["id"] not in row_ids, f"Duplicate {stage} ID {row['id']}")
            row_ids.add(row["id"])
            require(all(text(row.get(field)) for field in fields), f"Incomplete {stage} entry {row['id']}")
            refs = row.get("evidence_ids")
            require(text_list(refs) and set(refs) <= ids, f"Unresolved evidence in {stage} entry {row['id']}")
            if stage == "comparisons":
                require(isinstance(row.get("verification"), dict) and row["verification"],
                        f"Missing verification for comparison {row['id']}")


def load_entry(path, allow_pending):
    tier, method, submitter, name, _ = path.relative_to(ARCHIVE).parts
    require(all(SLUG.fullmatch(slug) for slug in (method, submitter, name)),
            "Use lowercase letters, digits and hyphen separators in each directory name")
    record = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(record, dict), "Expected a JSON object")
    entry_id = f"{method}/{submitter}/{name}"
    require(record.get("schema_version") == "1.2", "Use schema 1.2 for Gold and Silver records")
    require(record.get("trajectory_id") == entry_id, f"Expected trajectory_id {entry_id}")
    require(record.get("category") == tier and record.get("submitter") == submitter,
            "Category and submitter must match the directory")
    require(record.get("origin") == TIERS[tier], f"{tier.title()} requires origin {TIERS[tier]}")
    require(record.get("decision") == "accepted", "Gold and Silver require an accepted experiment")
    for field in ("title", "algorithm", "case_id", "claim_scope", "baseline_revision", "candidate_revision"):
        require(text(record.get(field)), f"Missing {field}")
    for field in ("contributors", "bottlenecks", "optimization_mechanisms"):
        require(text_list(record.get(field)), f"Add at least one entry to {field}")
    report = path.with_name("README.md")
    require(report.is_file() and text(report.read_text(encoding="utf-8")), "Missing case README.md")
    check_evidence(record)

    review = record["review"]
    require(isinstance(review, dict), "Expected a review object")
    if tier == "silver":
        agent = record.get("agent")
        require(isinstance(agent, dict), "Silver requires an agent object")
        require(all(text(agent.get(field)) for field in ("model", "harness", "human_intervention"))
                and "config_revision" in agent and bool(agent.get("budget")),
                "Document the model, harness, configuration, actual budget, and human intervention")
    if allow_pending and review.get("status") == "pending":
        return record

    approval = review.get("record")
    require(review.get("status") == "approved" and isinstance(approval, dict),
            "Record reviewer approval before merging")
    require(all(text(approval.get(key)) for key in ("reviewer", "date", "method", "scope", "report")),
            "Approval needs reviewer, date, method, scope, and a report reference")
    date.fromisoformat(approval["date"])
    check_reference(approval["report"])
    if tier == "silver":
        require(approval.get("independent_of_candidate_generation") is True,
                "Silver requires an evaluation independent of candidate generation")
    return record


def markdown(value):
    return re.sub(r"([\\\[\]<>])", r"\\\1", " ".join(value.split()))


def render_catalog(entries):
    lines = ["# Published trajectory catalog", "",
             "Generated by `python3 tools/trajectory_archive.py --write-catalog`.", "",
             "Search the bottleneck or mechanism, then open the case for its tested conditions and evidence.", ""]
    for tier in TIERS:
        lines.extend([f"## {tier.title()}", ""])
        selected = [(path, row) for path, row in entries if row["category"] == tier]
        if not selected:
            lines.extend(["This tier is open for submissions.", ""])
        for path, row in selected:
            url = f"{PUBLIC_REPO}/{path.with_name('README.md').relative_to(ROOT).as_posix()}"
            mechanisms = markdown(" · ".join(row["optimization_mechanisms"]))
            bottlenecks = markdown(" · ".join(row["bottlenecks"]))
            lines.extend([
                f"- **{markdown(row['algorithm'])}** · [{markdown(row['title'])}]({url})",
                f"  by `{row['submitter']}`",
                f"  - Bottlenecks — {bottlenecks}",
                f"  - Mechanisms — {mechanisms}",
                f"  - Evidence scope — {markdown(row['claim_scope'])}",
            ])
        if selected:
            lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--allow-pending", action="store_true", help="Check a draft before review")
    options.add_argument("--write-catalog", action="store_true", help="Regenerate the approved catalog")
    args = parser.parse_args()
    errors, entries, seen = [], [], set()
    for tier in TIERS:
        tier_dir = ARCHIVE / tier
        manifests = set(tier_dir.rglob("trajectory.json"))
        manifests.update(case / "trajectory.json" for case in tier_dir.glob("*/*/*") if case.is_dir())
        for path in sorted(manifests):
            try:
                require(len(path.relative_to(ARCHIVE).parts) == 5,
                        "Use <tier>/<method>/<submitter>/<trajectory>/trajectory.json")
                require(path.is_file(), "Missing trajectory.json")
                row = load_entry(path, args.allow_pending)
                require(row["trajectory_id"] not in seen, f"Duplicate trajectory ID {row['trajectory_id']}")
                seen.add(row["trajectory_id"])
                entries.append((path, row))
            except (KeyError, OSError, TypeError, ValueError) as error:
                errors.append(f"{path.relative_to(ROOT)}: {error}")

    if not errors and not args.allow_pending:
        expected = render_catalog(entries)
        if args.write_catalog:
            CATALOG.write_text(expected, encoding="utf-8")
        elif not CATALOG.is_file() or CATALOG.read_text(encoding="utf-8") != expected:
            errors.append("Stale catalog. Run python3 tools/trajectory_archive.py --write-catalog")

    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"Checked {len(entries)} Gold/Silver records")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
