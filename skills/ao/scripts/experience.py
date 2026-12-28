"""Explicit private acceptance and a separate, offline-only contribution draft."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

if __package__:
    from .evaluate import evaluate
else:
    from evaluate import evaluate


def home():
    default = Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")/"bioopt/memory"
    return Path(os.environ.get("BIOOPT_MEMORY_DIR") or default).expanduser().resolve()


def read(p):
    return json.loads(p.read_text(encoding="utf8"))


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def records():
    for path in sorted(home().glob("*.json")):
        if not re.fullmatch(r"[0-9a-f]{64}", path.stem) or path.is_symlink():
            continue
        row = read(path)
        if row.get("schema") == "bioopt.personal.1" and row.get("id") == path.stem:
            yield row


def prior():
    for r in records():
        yield dict(tier="personal", id=r["id"], source="private", title=r["case"],
                   signal=r["condition"], change=r["mechanism"], scope=r["scope"])


def accept(args):
    if not args.confirm:
        raise ValueError("Explicit user acceptance is required before saving BioOpt memory")
    from bioopt.contracts import load_spec
    p = args.attempt.resolve(strict=True)
    receipt_path = p/"measure/receipt.json"
    r = read(receipt_path)
    cfg = read(p.parent/"campaign.json")
    original = read(p/"decision.json")
    proposal = read(p/"proposal.json")
    spec = load_spec(p/"task.json", p/"candidate.json")
    pins = dict(spec.manifest_sha256)
    if (r["manifest_sha256"] != pins or pins != dict(proposal["hashes"])
            or cfg["task_sha256"] != pins["task"] or r["case_id"] != spec.case_id
            or r["environment"] != cfg["environment"] or r["workdir"] != cfg["workdir"]
            or r["input_sha256"] != dict(spec.inputs)
            or any(x != spec.candidate_id for x in (r["candidate_id"], original["candidate"], proposal["candidate"]))
            or r["candidate_revision"] != spec.candidate_revision
            or r["baseline_revision"] != spec.baseline_revision
            or r["warmups"] != spec.warmups or r["repeats"] != spec.repeats
            or r["commands"] != {k:list(v) for k,v in spec.commands.items()}
            or original.get("receipt_sha256") != digest(receipt_path)):
        raise ValueError("Changed or unsealed evidence. Revalidate in a fresh attempt.")
    result = evaluate(r, cfg["policy"])
    if (result["decision"] != "review" or original["decision"] != "review"
            or result["pairs"] != original["pairs"]
            or result["median_gain_pct"] != original["median_gain_pct"]):
        raise ValueError("The candidate lacks a matching verified recommendation")
    if not args.condition.strip() or not proposal["change"].strip():
        raise ValueError("Record the mechanism and applicability condition")
    key = digest(receipt_path)
    row = dict(schema="bioopt.personal.1", id=key, case=spec.case_id,
               candidate=spec.candidate_id, baseline_revision=spec.baseline_revision,
               candidate_revision=spec.candidate_revision, scope=spec.claim_scope,
               contract=spec.equivalence_contract, condition=args.condition, mechanism=proposal["change"],
               accepted_at=datetime.now(timezone.utc).isoformat(), origin=args.origin,
               objective=result["objective"], median_gain_pct=result["median_gain_pct"],
               values=[[x["baseline"][result["objective"]], x["candidate"][result["objective"]]]
                       for x in result["pairs"]], manifest_sha256=pins, evidence=str(p), formal_tier=None)
    folder = home()
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    dest = folder/(key+".json")
    with tempfile.NamedTemporaryFile("w", dir=folder, encoding="utf8", delete=False) as tmp:
        json.dump(row, tmp, indent=2, allow_nan=False, ensure_ascii=False)
        tmp.write("\n")
    try:
        os.link(tmp.name, dest)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    tier = "silver" if args.origin == "agent" else "gold"
    return dict(id=key, stored=str(dest), eligible_draft=tier, published=False,
                prompt=f"已保存至 BioOpt 私人记忆。是否另行生成 {tier.title()} 待审投稿草稿？默认仅本地保存。")


def contribute(args):
    if __package__:
        from .archive import save
    else:
        from archive import save
    r = next((r for r in records() if r["id"] == args.id), None)
    if r is None:
        raise ValueError("Unknown accepted experience")
    info = read(args.public)
    tier = "silver" if r["origin"] == "agent" else "gold"
    fields = {"method", "submitter", "topic", "workload", "scope", "contract",
              "signal", "change", "condition", "baseline_revision", "candidate_revision"}
    if tier == "silver":
        fields.update(("model", "harness", "config_revision", "budget", "human_intervention"))
    if set(info) != fields or any(not isinstance(v, str) or not v.strip() for v in info.values()):
        raise ValueError("Provide exactly these explicitly public text fields: "+", ".join(sorted(fields)))
    parts = [info[k] for k in ("method", "submitter", "topic")]
    if not all(re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", k) for k in parts):
        raise ValueError("Use lower-case method, submitter and topic slugs")
    key = "/".join(parts)
    path = Path("trajectories",tier,key)
    dest = args.out/path
    dest.mkdir(parents=True, exist_ok=False)
    # The only fields transferred from private evidence are the metric, values and gain.
    summary = {k:r[k] for k in ("objective","values","median_gain_pct")}
    save(dest/"measurements.json", summary)
    agent = {k:info[k] for k in ("model","harness","config_revision","budget","human_intervention")} if tier=="silver" else None
    record = dict(schema_version="1.2", trajectory_id=key, title=info["change"],
                  category=tier, algorithm=parts[0], submitter=parts[1], contributors=[parts[1]],
                  case_id=parts[2], origin="agent_autonomous" if agent else "expert_led",
                  agent=agent, decision="accepted", review=dict(status="pending",record=None),
                  bottlenecks=[info["signal"]], optimization_mechanisms=[info["change"]],
                  baseline_revision=info["baseline_revision"], candidate_revision=info["candidate_revision"],
                  claim_scope=info["scope"], steps=[dict(id="pilot", hypothesis=info["signal"],
                  change=info["change"], invariants=[info["condition"],info["contract"]],
                  result=f"Median paired reduction {r['median_gain_pct']:.3f}% for {r['objective']}",
                  decision="retained", evidence_ids=["pairs"])],
                  comparisons=[dict(id="paired", scope=info["scope"], workload=info["workload"],
                  comparison_type="paired", verification=dict(comparison=info["contract"]), timing=summary,
                  limitations=["Pending independent review"], evidence_ids=["pairs"])],
                  artifacts=dict(other_evidence=[dict(id="pairs",kind="measurements",
                  path=(path/"measurements.json").as_posix(),sha256=digest(dest/"measurements.json"))]))
    save(dest/"trajectory.json", record)
    text = (f"# {info['change']}\n\nPending {tier.title()} review.\n\n"
            f"{info['workload']}\n\n{info['scope']}\n\n{info['signal']}\n\n"
            f"{info['condition']}\n\n{info['contract']}\n\n"
            "See [paired measurements](measurements.json). Add permitted code, negative trials and review evidence before submitting.\n")
    (dest/"README.md").write_text(text, encoding="utf8")
    return dict(draft=str(dest), review="pending", published=False, tier=tier)
