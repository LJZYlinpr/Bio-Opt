"""Check public records without requiring the restricted ABCA-1 arrays."""
import csv
import hashlib
import json
from math import isclose
from pathlib import Path
from statistics import mean, median

root = Path(__file__).resolve().parent
repo = root.parents[4]
if not __debug__:
    raise SystemExit("Run without -O to enable evidence checks")


def load(path):
    return json.loads(path.read_bytes())


record = load(root/"trajectory.json")
for item in record["artifacts"]["other_evidence"]:
    path = repo/item["path"]
    assert path.resolve().is_relative_to(repo)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], path
data = load(root/"measurements.json")
pilot = load(root/"pilots.json")
published = load(repo/"algorithms/SpatialZ/evidence/abca1-sliced-ot/measurements.json")
with (root/"layers.csv").open() as f:
    layers = list(csv.DictReader(f))
assert len(layers) == len({r["layer"] for r in layers}) == 951
assert sum(int(r["cells"]) for r in layers) == data["generated"] == 18540735
assert data["native"] + data["generated"] == data["shape"][0] == 21387643
assert data["shape"][1] == 1122
for r in layers:
    assert r["two_vs_four_exact"] == "1" and (int(r["datasets"]), int(r["attributes"])) == (12, 55)
    assert r["four_first_loss"] == r["shared_first_loss"]
    assert int(r["shared_builds"]) + int(r["shared_hits"]) == 2000
    assert int(r["shared_exact_column_checks"]) > 0
qualification = sorted(r["layer"] for r in layers if r["pilot_exact_both"] == "1")
assert len(qualification) == 4
times = []
for prefix, arm in (("four", "four_card_baseline"), ("shared", "four_card_candidate")):
    a = data[arm]
    assert a["qualification_layers"] == qualification and a["completed"] == len(layers)
    assert a["wall_s"] == published[arm]["wall_s"]
    assert isclose(a["generation_total_s"] + a["merge_and_structure_check_s"], a["wall_s"], abs_tol=.002)
    stages = [float(r[prefix+"_ot_s"]) for r in layers]
    assert median(stages) == a["median_logged_ot_s"] == published[arm]["logged_ot"]["median_s"]
    assert isclose(sum(stages), published[arm]["logged_ot"]["sum_device_s"])
    times.append(a["wall_s"])
assert times == data["comparison"]["wall_s"]
saving = 100*(1-times[1]/times[0])
assert isclose(saving, data["comparison"]["reduction_pct"])
window = pilot["strict_repeat"]
pairs = window["pairs"]
assert len(pairs) == 26 and all(p["exact"] for p in pairs) and window["summary"]["exact"]
ratios = [p["original_seconds"]/p["optimized_seconds"] for p in pairs if p["same_gpu"]]
assert len(ratios) == 25 and isclose(median(ratios), window["summary"]["median_measured_layer_speedup"])
failed = pilot["five_section_window"]["checks"]
assert sum(not value for value in failed.values()) == 18 and not failed["merged.h5ad"]
small = pilot["two_gpu_pilots"]
assert all(v["exact"] for v in small.values())
a = mean(small[f"baseline-rep{i}"]["wall_s"] for i in (1, 2, 3, 4))
b = mean(small[f"final-rep{i}"]["wall_s"] for i in (2, 3, 4))
print(f"Strict window, median of 25 same-device pairs {median(ratios):.3f}x")
print(f"23-layer pilot {a:.3f} -> {b:.3f} s ({a/b:.3f}x)")
print("Two vs four cards, 951/951 exact generated files in archived comparisons")
print(f"Four vs four cards {times[0]:.3f} -> {times[1]:.3f} s ({saving:.2f}% saved)")
print("4 pilot H5ADs per arm, 951 first losses. Full shared-table output equality is unresolved.")
