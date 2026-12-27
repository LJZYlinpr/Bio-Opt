# SpatialZ full ABCA-1 reconstruction on four V100s

The three sliced-OT changes reduced elapsed time from **17,630.415 to 15,494.313 seconds** across 951 generated layers. This saved 2,136.102 seconds (12.12%, 1.138×). It is a human-directed follow-up to [expression synthesis](../expression-synthesis/README.md), submitted for Gold review. The maintainer set the resource budget, proposed testing extra concurrency and required fidelity pilots. The agent implemented the variants and executed the runs. [Decision narrative](../../../../../skills/bioopt-auto-optimization/references/expert-trajectories/spatialz-sliced-ot.md) · [All ABCA-1 stages](../../../../abca1-v100.md)

## The three complete runs

| Run | Generation (s) | Through final output (s) | Available numerical check |
| --- | ---: | ---: | --- |
| Two-card working reference | 35,454.141 | 35,828.525 | 951 layer files compared with the next run |
| Four-card reference with preparation overlap | 17,234.934 | 17,630.415 | All 951 generated files matched the two-card reference |
| Four-card shared-table implementation | 15,137.717 | 15,494.313 | Four complete pilot checks and 951 matching first logged losses |

The first row uses generation start, last layer completion and run completion from the event log. Both the device allocation and scheduler changed in the second row. The matched optimization comparison uses the last two rows. It includes four qualification jobs, generation, dense merge and structural verification, once per arm. The separate post-run numerical comparison falls outside that timer. Per-layer worker times overlap. Adding them cannot recover the elapsed time.

All runs use 147 measured sections. The 2,846,908 native cells and 18,540,735 synthesized cells give 21,387,643 rows by 1,122 genes. The four-card contracts pin the same schedule, default synthesis, seed 42, 1,000 iterations and 200 projections. The full trajectory predates the two-layer [radius optimization](../../../../silver/spatialz/ljzylinpr/single-pass-radius/README.md).

## How the decisions changed

1. The early five-section window appeared fast at 21,374.00 versus 1,123.58 s. Only 9 of 26 generated layers matched. The merged file also differed. Discard that timing claim. Repeating with a deterministic solver and pinned uniform mass scans gave 26/26 matches and an exact merged comparison. The median speedup over the 25 same-GPU layer pairs was 10.043×. This is a per-layer measurement for sections 57–61.
2. A separate agent experiment on 23 layers tested a faster OT path, preparation behind an OT lock and a revised memory reservation. Four baseline runs averaged 1,061.901 s. The three final runs with the revised reservation averaged 656.023 s. The earlier reservation variant took 744.722 s and is retained separately. All 23 layers matched per run, plus 29 additional probes. Its full-volume forecast was never a measured runtime for that variant.
3. A scheduling pilot compared one OT slot, one slot with preparation ahead and two concurrent slots. Preparing ahead helped on both GPUs. Two active OT stages gave mixed throughput and a longer tail. The four-card production runs kept one active OT slot and up to three processes per device.
4. For fixed uniform masses the cumulative grids, merged quantiles and lookup intervals depend on shape and numerical configuration. Reuse those tables within a layer, retain the changing coordinate sort, use sorted values directly and share identical lookup columns. Six cache pilot coordinates matched. The separate [pilot measurements](../../../../../algorithms/SpatialZ/evidence/abca1-sliced-ot/measurements.json) also cover forward and gradient checks, direct sorting and a MERFISH transfer test. The full median logged OT time fell from 59.83 to 40.28 s per layer. Check uniformity, ties, gradients, projection identity and cache lifetime again on new workloads. The tables cannot be reused unchanged for adaptive weights.

## What the evidence supports

The archived two-card versus first four-card comparator recorded 951/951 exact generated H5AD files, each covering 12 datasets and 55 attributes. The older reference arrays were subsequently cleaned up. For the shared-table run, each GPU qualified its first output against a retained pilot. Every production layer logged a matching initial loss, accounted for 2,000 OT calls and passed its column checks. These checks leave **full-array equivalence of the final shared-table run unresolved**. Only the earlier transition has a 951-file comparison. The evidence also leaves whole-volume biological accuracy open.

Run from this directory with Python 3.10 or newer.

```sh
python3 check.py
diff -u src/baseline_trial.py src/shared_trial.py || test "$?" = 1
```

[Layer records](layers.csv) contain the three worker times, the first transition's file checks, the two four-card loss values, OT times and cache counts. [Run summaries](measurements.json) pin the schedule, trial and controller hashes. [Pilots](pilots.json) include rejected output checks and the later two-layer A/C timings. The checker recomputes the results from these records. For a new full numerical check, obtain the authorized frozen inputs, scheduler and reference harness from the maintainer using the recorded run IDs. Regenerate both arms and retain all outputs. The worker snapshots expect the original input layout, grant-file controller, expression kernel and [quantile cache](../../../../../algorithms/SpatialZ/evidence/abca1-sliced-ot/quantile_cache.py). No raw arrays are distributed.
