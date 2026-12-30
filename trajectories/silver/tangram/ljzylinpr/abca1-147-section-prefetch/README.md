# Tangram on all 147 ABCA-1 sections

**The matched full comparison reached 1.902× the upstream throughput.** Summed block time fell from 5,994.136 to 3,150.750 s (47.44% less time). The previous optimized Mapper took 4,244.453 s. Both candidates matched the official result on every section. This agent-led record is pending independent Silver review. [All ABCA-1 stages](../../../../abca1-v100.md) · [Manifest](trajectory.json) · [147 section records](sections.csv)

## Matched V100 comparison

| Execution block | Sections | Upstream (s) | Legacy (s) | Prefetch (s) |
| --- | ---: | ---: | ---: | ---: |
| Early | 8 | 90.138 | 65.106 | 53.851 |
| 0 | 47 | 2,081.962 | 1,487.634 | 1,059.078 |
| 1 | 46 | 1,921.057 | 1,355.699 | 1,026.530 |
| 2 | 46 | 1,900.979 | 1,336.014 | 1,011.292 |
| Total from unrounded times | 147 | 5,994.136 | 4,244.453 | 3,150.750 |

The short pilot used 8 sections and 30 epochs and is excluded. The early production block used the eight shortest historical fits. The remaining 139 sections were interleaved by historical duration and balanced into four device queues per block. Early and block 0 ran upstream, legacy, prefetch. Block 1 ran legacy, prefetch, upstream. Block 2 ran prefetch, upstream, legacy. Each section ran once per arm on its assigned card with the same CPU mask. Device sampling cannot establish exclusivity. This is a single campaign with no independent repeat estimate.

Four Tesla V100s each used a worker with ten CPU cores. The clock starts before launching workers and ends when all four finish. It covers imports, inputs, preprocessing, mapping, projection, held-out evaluation and hashing. H5AD writing, volume merge, reports and downtime between blocks are excluded. Per-section fit times overlap. Their sums of 20,242.61, 13,266.59 and 11,361.44 seconds measure worker time. Peak sampled per-GPU memory was 14.34, 12.82 and 14.57 GiB respectively. [Block summaries and measurement coverage](measurements.json) preserve unavailable early counters as null.

## Earlier full production and strict verification

The original production run, guarded legacy rollout and later upstream rerun all produced 147 sections and 4,167,870 targets. Each merged projection contained 1,122 genes. Target counts include cells without native coordinates. The stored summary records 2,846,908 with coordinates and 4,167,865 with training signal. Controller intervals were 7,045.357, 4,870.556 and 6,344.239 s respectively. Preparation readiness and device allocation differed, so these intervals are historical context only.

The strict rollout first checked sections 019, 052 and 080 against repeated originals. It then compared **147 mapping files and 147 projected-expression files** against the first production run. All matched. Its merged H5AD and the later upstream merged H5AD each matched that first run across 24 datasets, 82 attributes and 4,730,866,364 compared values. The later prefetch experiment used in-memory fingerprints. It did not write a third candidate merge. [Production files](production.csv) · [Merge receipts](production.json)

## What was tried

1. The [legacy implementation](src/legacy.py) omits inactive loss branches under guarded coefficients. It keeps the official Adam path. The first two-input benchmark used a 060 window and full 080. A faster fused density and stock fused Adam variant changed both mapping and projection and was rejected. The 147-section comparison uses the complete 060 section.
2. [Exact Adam](src/adam.cu) preserves the FP32 operation order and bias corrections. A layout experiment and [addmm backward](src/candidate.py) checked alternate gradient paths. Both addmm pilots matched upstream mapping, projection and history. Their upstream reference times came from earlier runs, including a different physical card on 080.
3. Two simultaneous workers improved throughput for selected pairs but reached 25,924 MiB on a large pair at 250 epochs. With a single active optimizer and a queued next mapper, the eight-section 250-epoch trial reduced the mean training gap from 36.93 to 7.85 s and wall time from 173.07 to 140.20 s. A 12-section 1,000-epoch cells pilot fell from 401.46 to 370.62 s. The separate 12-section clusters test changed the unit of mapping and is excluded from the cells claim.
4. The full prefetch arm combined pruning, exact Adam, addmm and one-section lookahead. The combined result cannot isolate each contribution. A later eight-section audit combined tensor sharing, cached normalization and asynchronous projection. The sum of four group means fell from 187.51 to 179.43 s. A separate 080/010 stress pair fell from 211.71 to 202.42 s. A subsequent four-section cosine pilot and the [ordered initialization](../ordered-normal-initializer/README.md) were smaller experiments. Their gains cannot be multiplied into the 147-section result. [All pilot records](pilots.json)

## Output contract and replay

The upstream commit is `4c68995a418f41dc8caef567598c4d9b47781a13`. The comparison uses cells mode, uniform target density, FP32, seed 42, 1,000 epochs, both enabled coefficients equal to one and 224 held-out genes before detection filtering. Reference pools and section assignments were frozen. Each candidate matched the official mapping and projection digests with shape and type, training history, reference and spatial axes, training and projection gene axes, and held-out median Pearson. Disabled entropy and vg histories had to be entirely NaN for 1,000 entries. Their NaN signs were ignored. Equivalence covers this computational task. It cannot establish biological accuracy.

Run `python3 check.py` here. It verifies the public files, section coverage and alignment, exact fingerprint matches, and totals. The combined fingerprint is SHA-256 over sorted compact JSON of the eight fields. The [worker](src/worker_modes.py) shows the comparison contract. Source exports normalize final newlines. The checker reconstructs those bytes when comparing the measured source hashes.

For independent GPU replay, request the authorized frozen inputs and environment by run ID from the maintainer. Use a fresh copy of the original workspace layout, the matching Tangram checkout and the verified Adam shared library built for V100. Place the worker files together, with the input and reference pools under the sibling directory expected by [worker.py](src/worker.py). The [launcher](src/phase.py) records historical CPU masks, environment and device slots, which must be mapped to the replay allocation. Use the same [ordered lanes](src/lanes.json), a small validation run and the recorded arm order. Recheck equality after compiler, hardware, optimization or random-state changes. No raw matrices, user environments or binary libraries are included.
