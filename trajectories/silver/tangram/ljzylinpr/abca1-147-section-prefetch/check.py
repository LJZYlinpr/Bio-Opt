"""Check historical files and recompute the matched comparison from public evidence."""
import csv
import hashlib
import json
from math import isclose
from pathlib import Path
from statistics import mean

root = Path(__file__).resolve().parent
repo = root.parents[4]
if not __debug__:
    raise SystemExit("Run without -O to enable evidence checks")


def load(path):
    return json.loads((root/path).read_bytes())


def rows(path):
    with (root/path).open() as f:
        return list(csv.DictReader(f))


record = load("trajectory.json")
for item in record["artifacts"]["other_evidence"]:
    path = repo/item["path"]
    assert path.resolve().is_relative_to(root)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], path
production = load("production.json")
first = rows("production.csv")
assert len(first) == 147
assert all(r["mapping_exact"] == r["projection_exact"] == "1" for r in first)
for m in (production["legacy_vs_initial_merged"], production["initial_vs_later_upstream_merged"]["files"][0]):
    assert m["exact"] and (m["datasets"], m["attributes"], m["values"]) == (24, 82, 4730866364)
data = load("measurements.json")
# The text exports normalize final newlines. Reconstruct the measured byte streams.
for name, digest in data["code_sha256"].items():
    content = (root/"src"/name).read_bytes().rstrip(b"\n")
    assert any(hashlib.sha256(content+b"\n"*n).hexdigest() == digest for n in range(4)), name
ordered = load("src/lanes.json")
sections = rows("sections.csv")
arms = ["official", "legacy", "prefetch"]
targets = {r["section"]: int(r["spatial_cells"]) for r in first}
assert len(sections) == len({r["section"] for r in sections}) == len(targets) == 147
assert sum(targets.values()) == 4167870
assert set(data["blocks"]) == {"early", "0", "1", "2"}
for r in sections:
    assert targets[r["section"]] == int(r["target_cells"]) and int(r["epochs"]) == 1000
    assert len({r[k+"_fingerprint"] for k in arms}) == 1
    assert all(len(r[k]) == 64 for k in ("mapping_sha256", "projection_sha256", "official_fingerprint"))
for block, b in data["blocks"].items():
    trial = [r for r in sections if r["block"] == block]
    assert sorted(b["order"]) == sorted(arms)
    for lane, ids in ordered[block].items():
        assert [r["section"] for r in trial if r["lane"] == lane] == ids
    for k in arms:
        a = b["arms"][k]
        assert len(trial) == a["sections"] and sum(int(r["target_cells"]) for r in trial) == a["cells"]
        assert isclose(sum(float(r[k+"_fit_s"]) for r in trial), a["sum_train_s"])
times = {}
for k in arms:
    times[k] = sum(b["arms"][k]["elapsed_s"] for b in data["blocks"].values())
    a = data["totals"][k]
    assert isclose(times[k], a["elapsed_s"]) and a["sections"] == a["exact"] == 147
    assert isclose(times["official"]/times[k], a["wall_speedup"])
    assert isclose(sum(float(r[k+"_fit_s"]) for r in sections), a["sum_train_s"])
    print(f"{k} {times[k]:.3f} s, {a['wall_speedup']:.3f}x, 147 sections")
pilots = load("pilots.json")
assert pilots["strict_gate"]["pass"]
assert all(p["exact_fidelity"] == (p["candidate"] == "pruned") for p in pilots["first"])
assert all(p["exact"] for p in pilots["addmm"])
assert all(x["exact"] == 8 for x in pilots["watch_smoke"].values())
for r in pilots["concurrency"]["runs"]:
    assert all(r["exact_output"].values())
audit = pilots["later_audit"]
pairs = {x["sections"] for x in audit}
assert len(audit) == 24 and len(pairs) == 4
for arm in "AC":
    cost = sum(mean(x["wall_s"] for x in audit if x["arm"] == arm and x["sections"] == k) for k in pairs)
    print(f"Later eight-section audit, arm {arm}, sum of means {cost:.2f} s")
print("Full matched comparison excludes writing H5AD and merging.")
