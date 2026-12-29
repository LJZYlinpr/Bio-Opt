"""Check public timings and paired digests. Optionally re-read authorized output arrays."""
import argparse
import csv
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def table(name):
    with (HERE / "evidence" / (name + ".csv")).open(newline="") as f:
        return list(csv.DictReader(f))


def check_arrays(folder, row, audit=False):
    import numpy as np

    paired = []
    for prefix, arm in (("ref", "live_original"), ("opt", "candidate")):
        stem = f"{row['group']}.{int(row['draw']):02}.{arm}" + (".raw" if audit else "")
        receipt = json.loads((folder / (stem + ".json")).read_text())
        require(receipt["seed"] == int(row["seed"]), stem)
        require(receipt["seconds"] == float(row[prefix + "_seconds"]), stem)
        require(receipt["rng_sha256"] == row[prefix + "_rng_sha256"], stem)
        if audit:
            digests = receipt["logits_sha256"]
            chain = sha(b"".join(bytes.fromhex(h) for h in digests))
            require(len(digests) == 384 and chain == row[prefix + "_logits_chain"], stem)
        with np.load(folder / (stem + ".npz"), allow_pickle=False) as data:
            x, t = data["expected"], data["tokens"]
            batch = int(row["batch"])
            require(x.shape == (batch, 13946) and x.dtype == np.float64, stem)
            require(np.isfinite(x).all() and (x >= 0).all(), stem)
            require(t.shape == (batch, 384) and t.dtype == np.int64, stem)
            for arr, key in ((x, "matrix_sha256"), (t, "token_sha256")):
                require(sha(arr.tobytes()) == receipt[key] == row[prefix + "_" + key], stem)
            paired.append((x.tobytes(), t.tobytes()))
    require(paired[0] == paired[1], "Array mismatch at " + stem)


def summarize(label, rows):
    ref, opt = (math.fsum(float(r[arm + "_seconds"]) for r in rows) for arm in ("ref", "opt"))
    wins = sum(float(r["opt_seconds"]) < float(r["ref_seconds"]) for r in rows)
    print(f"{label:24} {len(rows):3} pairs  {ref:8.3f} / {opt:8.3f} s  {ref/opt:.4f}x  {wins} faster")
    return ref, opt, wins


def main(private):
    manifest = json.loads((HERE / "trajectory.json").read_text())
    for item in manifest["artifacts"]["other_evidence"]:
        path = Path(item["path"]).relative_to("trajectories/gold/" + manifest["trajectory_id"])
        require(sha((HERE / path).read_bytes()) == item["sha256"], str(path))
    coverage = table("coverage")
    plan = {g["group"]: g for g in coverage}
    require(len(coverage) == len(plan) == 80, "Planned groups")
    included = {g for g, p in plan.items() if p["included"] == "1"}
    require(len(included) == 22, "Completed groups")
    require(sum(int(g["ref_saved"]) + int(g["opt_saved"]) for g in coverage) == 462, "Saved sides")
    for g in included:
        require(plan[g]["ref_saved"] == plan[g]["opt_saved"] == "10", g)
    for name in ("audit", "pilot", "pairs"):
        rows = table(name)
        groups = included if name == "pairs" else {"High.CHST13.original.00", "High.CHST13.adapted.26"}
        draws = {"audit": [0, 1], "pilot": [2, 3], "pairs": range(10)}[name]
        expected = {(g, d) for g in groups for d in draws}
        keys = [(r["group"], int(r["draw"])) for r in rows]
        require(len(keys) == len(expected) and set(keys) == expected, "Missing or duplicate rows")
        if private:
            folder = private / "full/v4/requests"
            if name == "audit":
                folder, = (private / "runs").glob("lowmem-v4-*/results")
            if name == "pilot":
                folder = private / "pilot4/requests"
        for r in rows:
            g = r["group"]
            for key in ("batch", "prompt_width", "input_sha256"):
                require(plan[g][key] == r[key], g)
            panel, target, _, offset = g.split(".")
            seed_key = f"NEURAL50:1202040:{panel}:{target}:{int(r['draw'])}:{int(offset)}"
            seed = int.from_bytes(hashlib.sha256(seed_key.encode()).digest()[:8], "little") % (2**63-1)
            require(seed == int(r["seed"]), g)
            for key in ("token_sha256", "matrix_sha256", "rng_sha256", "logits_chain"):
                if key == "logits_chain" and name != "audit":
                    continue
                value = r["ref_" + key]
                require(re.fullmatch("[0-9a-f]{64}", value) and value == r["opt_" + key], g + " " + key)
            for key in ("ref_seconds", "opt_seconds"):
                require(0 < float(r[key]) < math.inf, g)
            require(r["hit"] in ("0", "1") and r["replays"] == "383" and r["grouped_calls"] == "2681", g)
            if private:
                check_arrays(folder, r, name == "audit")
        ref, opt, wins = summarize(name, rows)
    count = sum(int(r["batch"]) for r in rows)
    require((count, wins) == (2760, 217), "Unexpected coverage")
    require(sum(int(r["reference_vs_history_changes"]) for r in rows) == 20342351, "History")
    require(Counter(r["hit"] for r in rows) == {"1": 195, "0": 25}, "Cache state")
    require(Counter(r["first"] for r in rows) == {"live_original": 110, "candidate": 110}, "Order")
    timing = manifest["comparisons"][0]["timing"]
    for v, key in ((ref, "reference_seconds"), (opt, "candidate_seconds"), (ref/opt, "speedup")):
        require(abs(v-timing[key]) < 0.000001, key)
    same = [r for r in rows if r["same_gpu"] == r["same_process"] == "1"]
    require(len(same) == 189, "Matched subset")
    summarize("Same process and GPU", same)
    summarize("Snapshot hit", [r for r in rows if r["hit"] == "1"])
    summarize("Snapshot miss", [r for r in rows if r["hit"] == "0"])
    summarize("Exclude pilot target", [r for r in rows if ".CHST13." not in r["group"]])
    print(f"{count} cell draws, {count*384} tokens, {count*13946} expression values per arm")
    print("Private arrays checked." if private else "Public digests checked. No private arrays loaded.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private", type=Path, help="Authorized real/ directory with saved requests")
    main(parser.parse_args().private)
