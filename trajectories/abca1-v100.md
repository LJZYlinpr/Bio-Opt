# ABCA-1 performance history on Tesla V100

The most recent full comparisons are the [SpatialZ 951-layer reconstruction](gold/spatialz/ljzylinpr/abca1-four-v100-sliced-ot/README.md) and [Tangram 147-section evaluation](silver/tangram/ljzylinpr/abca1-147-section-prefetch/README.md). Later experiments ran on smaller workloads. Each row below identifies its own starting point. The version letters in the pilot records are local to that experiment.

## SpatialZ

| Experiment | Timings or decision | Verification and interpretation |
| --- | --- | --- |
| [Expression synthesis](gold/spatialz/ljzylinpr/expression-synthesis/README.md) | Grouped sampling and expression gathering | Existing Gold case. The published A100 timing has a separate workload. |
| [Five measured sections](gold/spatialz/ljzylinpr/abca1-four-v100-sliced-ot/pilots.json) | Reject the first run. Deterministic repeat gave a median 10.043× per layer over 25 same-device pairs. | First attempt failed on 17 generated files and the merge. Strict repeat matched 26/26 and merged data. |
| [Two-card full reference and pilot](gold/spatialz/ljzylinpr/abca1-four-v100-sliced-ot/measurements.json) | 35,828.525 s through output. Separate 23-layer pilot averaged 1,061.90 → 656.02 s. | 951 targets in the reference. The 23-layer experiment had another 29 validation layers. |
| [First four-card reconstruction](gold/spatialz/ljzylinpr/abca1-four-v100-sliced-ot/layers.csv) | 17,630.415 s with preparation overlap | All 951 generated files matched the two-card reference. Device count changed. |
| [Four-card sliced OT](gold/spatialz/ljzylinpr/abca1-four-v100-sliced-ot/README.md) | **17,630.415 → 15,494.313 s, 1.138×** | Identical schedule and device budget. Four pilot outputs per arm and 951 first losses. Final full-array equivalence remains open. |
| [Batched voting, sparse counts and OT backward](gold/spatialz/ljzylinpr/abca1-four-v100-sliced-ot/pilots.json) | 179.68 → 44.98 s | Two layers, sum of means. |
| [Single maximum radius](silver/spatialz/ljzylinpr/single-pass-radius/README.md) | Fresh comparison 47.94 → 38.87 s | Same two layers. The 080 CPU confirmation covers only the neighborhood stage. |

## Tangram

| Experiment | Timings or decision | Verification and interpretation |
| --- | --- | --- |
| [Full output runs](silver/tangram/ljzylinpr/abca1-147-section-prefetch/production.json) | Original, legacy and later upstream controller intervals of 7,045.36, 4,870.56 and 6,344.24 s | Legacy matched 147 pairs of stored mapping and projection files. Two full merged comparisons passed. Different launch and input conditions. |
| [Kernel and scheduling pilots](silver/tangram/ljzylinpr/abca1-147-section-prefetch/pilots.json) | Reject inexact fusion. Test exact Adam, addmm, concurrency and one-job lookahead. | Keep the 060 window separate from full 060. Cluster trials are a different task. |
| [Three full Watcher arms](silver/tangram/ljzylinpr/abca1-147-section-prefetch/README.md) | **5,994.136 → 4,244.453 → 3,150.750 s, 1.902× vs upstream** | 147/147 sections matched in each candidate arm. The sum of four block durations excludes H5AD writes and merging. |
| [Tensor reuse and background projection](silver/tangram/ljzylinpr/abca1-147-section-prefetch/pilots.json) | 187.51 → 179.43 s | Eight sections, sum of four group means. |
| [Fused prediction cosine](silver/tangram/ljzylinpr/abca1-147-section-prefetch/pilots.json) | 88.09 → 84.50 s | Four sections, two group means. A supplemental reverse-order pair is recorded separately. |
| [Ordered initialization](silver/tangram/ljzylinpr/ordered-normal-initializer/README.md) | Fresh comparison 83.90 → 78.01 s | Four sections. The four-seed CPU confirmation covers initialization only. |

## Recheck the evidence

From the repository root, run the draft validator and the four evidence checks. They read the public digests, timing records and verification summaries without launching GPU jobs.

```sh
python3 tools/trajectory_archive.py --allow-pending
for file in trajectories/{gold,silver}/{spatialz,tangram}/ljzylinpr/*/check.py; do
    if test -f "$file"; then python3 "$file" || exit 1; fi
done
```

The full sliced-OT submission follows the existing human-directed expert record. Tangram and the two later pilots are agent-led submissions. Each has a separate pending review. The original expression-synthesis approval covers only its own scope.
