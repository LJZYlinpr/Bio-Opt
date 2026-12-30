"""Recompute the reported effects and check archived evidence, using only Python."""
from pathlib import Path
from statistics import mean, median
import hashlib
import json
import math

root = Path(__file__).resolve().parent
meta = json.loads((root/"trajectory.json").read_text())
if not __debug__:
    raise SystemExit("Run without -O to enable evidence checks")
for item in meta["artifacts"]["other_evidence"]:
    path = root.parents[4]/item["path"]
    assert path.resolve().is_relative_to(root)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], path
data = json.loads((root/"measurements.json").read_text())
prev = data["previous"]
arms = ("A", prev, "D")
orders = {"C": {"sz010":"ACDDCA", "sz041":"DCAACD", "sz010x":"DCCD"},
          "B": {"tg010":"ABDDBA", "tg041":"DBAABD"}}[prev]
totals = dict.fromkeys(arms, 0.)
matched = 0
assert set(orders) == set(data["runs"])
for case, order in orders.items():
    rows = data["runs"][case]
    assert "".join(r["arm"] for r in rows) == order
    for i, r in enumerate(rows):
        assert r["run"] == i and r["wall"] > 0
        assert len(r["outputs"]) == (1 if prev == "C" else 2)
        assert set(r["outputs"]) == set(data["workloads"][case])
        for key, fingerprint in r["outputs"].items():
            ref = data["references"][key]
            if prev == "C":
                assert (fingerprint["datasets"], fingerprint["attributes"]) == (12, 55)
                assert fingerprint["file_sha256"] == ref["file_sha256"]
                assert fingerprint["descriptors"] == ref["descriptors"]
            else:
                assert fingerprint == ref["official"] == ref["prefetch"]
            matched += 1
    times = {a: mean(r["wall"] for r in rows if r["arm"] == a) for a in set(order)}
    if not case.endswith("x"):
        for a in arms:
            totals[a] += times[a]
    print(case, order, times)
assert matched == (16 if prev == "C" else 24)
claim, isolated = meta["comparisons"]
for arm in arms:
    assert math.isclose(totals[arm], claim["timing"]["sum_of_means_s"][arm])
savings = 100*(1-totals["D"]/totals[prev])
assert math.isclose(savings, claim["timing"]["reduction_pct"])
print("main", totals, f"{savings:.2f}% less time", matched, "matched outputs")
pairs = data["cpu_pairs"]
assert len(pairs) == 4
for i, p in enumerate(pairs):
    assert p["order"] == ["baseline", "candidate"][::1-2*(i%2)]
    assert p["status"] == [0,0,0] and p["fingerprints"][0] == p["fingerprints"][1]
    assert min(p["seconds"]) > 0
a, b = zip(*(p["seconds"] for p in pairs))
gain = median(100*(1-y/x) for x, y in zip(a,b))
assert math.isclose(gain, isolated["timing"]["median_paired_reduction_pct"])
assert [median(a), median(b)] == isolated["timing"]["medians_s"]
assert gain >= data["cpu_policy"]["min_gain_pct"]
if prev == "B":
    bad = data["negative_control"]
    assert bad["status"][-1] != 0 and bad["fingerprints"][0] != bad["fingerprints"][1]
else:
    assert json.loads((root/"gate.json").read_text())["good"] == [1]
print("CPU stage test", median(a), median(b), f"{gain:.2f}% median paired reduction")
