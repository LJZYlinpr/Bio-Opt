# SpatialZ sliced OT on four V100s

This human-directed follow-up extends the [SpatialZ Gold case](README.md) to a different bottleneck. In the Fig. 3 trajectory, the expert traced unused cosine scores in expression synthesis and retained the original donor-selection semantics. In the December ABCA-1 experiment, the user fixed the four-card budget, required scientific fidelity, asked whether unused device memory could support concurrent jobs, and directed pilots before the full rerun. The Agent implemented the changes and ran the comparisons. The chronology below reconstructs the reasoning from those discussions, experiment plans, and receipts. Formal Gold review of this follow-up is pending.

## Workload and baseline

SpatialZ generates virtual layers from measured spatial-omics sections. The task was to rerun the [historical four-card ABCA-1 implementation](#evidence-and-reuse) with the same 147 measured sections, frozen target schedule of 951 layers, four physical V100s and CPU masks, one GPU OT slot per card, ahead-of-time preparation, three process slots per card, and deterministic float32. Both full runs used 1,000 iterations, 200 sliced optimal transport projections, seed 42 per layer, and the same expression and merge pipeline. This paired scope starts from an already optimized scheduling and synthesis baseline.

### 1. Distinguish GPU concurrency from preparation overlap

**Observation and reasoning.** During baseline generation, sampled GPU utilization had a median of 99% on each card, while peak sampled device memory use was about 8.1–9.6 GiB on 32 GiB cards. The 951 logged OT durations accounted for 58,171.85 device-seconds. Spare memory suggested room to admit another process, and the samples warranted checking whether the second process would fill idle intervals or compete for execution resources. A device-busy sample indicates active work and gives no direct estimate of streaming multiprocessor occupancy or bandwidth saturation.

**Pilot and decision.** On each of two cards, time the same four layers through final layer writes with A, one OT slot, B, one OT slot plus ahead-of-time preparation, and C, two OT slots. Reverse the order across cards. A/B/C took 502.72/479.10/479.97 s on GPU 2 and 499.09/484.44/509.48 s on GPU 4. The largest layer's OT went from about 101 to 221 s when overlapped. All 24 H5AD comparisons passed. Preparation improved the batch on both cards. Dual OT had mixed throughput results, so the full worker configuration kept one GPU OT slot per card with preparation overlap.

**Transfer test.** Log admission, stage start/end, completed units, and device telemetry for the same job mix with one and two simultaneous workers. Compare both whole-batch time and the slowest units. Include a preparation-only overlap arm if inputs or initialization precede device work. Under contention, keep the better measured configuration and investigate the dominant kernel.

### 2. Cache the weight-dependent maps

**Observation and reasoning.** The 1D transport computation rebuilds cumulative mass grids, merged quantiles, lookup indices, and interval weights. Projected coordinates change every iteration. Each side's weights are uniform and fixed by the number of points, so any permutation yields the same weight sequence. That makes the tables invariant for the fixed shapes and numerical configuration. Coordinate sorting and all coordinate-dependent arithmetic still execute every iteration.

**Pilot and decision.** Keep the original projection and update order, then cache only the tables. Across three target sizes on two V100s, OT fell from approximately 37.8 to 29.5–29.6 s, 61.5 to 45.0 s, and 100.6 to 70.6 s. Six final coordinate comparisons passed bit-for-bit. Four audited forward-loss and gradient comparisons and one independently generated complete layer H5AD also matched. This earned a place in the next incremental pilot.

**Transfer test.** Trace every input to the proposed cached object, including weights, shape, dtype, device, and numerical settings. Compare the object at two different states with a fixed key, then perturb the key or a weight to exercise invalidation or the reference path. In differentiable code, compare the forward result and gradients before a multi-iteration run. Weighted, trainable, or iteration-dependent inputs require a new dependency analysis. The recorded implementation asserts uniform weights when building a table and is scoped to a frozen caller. Generic reuse needs a validity check before each lookup or a guarantee from the caller.

### 3. Use the sorted values directly

**Observation and reasoning.** The baseline uses the sorting permutation immediately to gather the sorted coordinates. In the cached path, permutations are no longer needed to reorder uniform point weights. The same backend can supply the sorted values directly and avoid the separate gather.

**Pilot and decision.** Compare cache-only with cache plus direct sort on two target layers across two cards. The mean decrease across the two cards was 5.5% for the medium layer and 7.4% for the large layer, relative to cache-only. Four coordinate comparisons, sampled loss and gradient comparisons, and an independently generated medium-layer H5AD matched. Keep the change in the next combination.

**Transfer test.** Find all consumers of the permutation and run both implementations on inputs with ties as well as ordinary values. Verify index-dependent outputs or gradient assignment whenever they are part of the scientific contract. A value-only comparison may miss a different destination for a gradient at a tie.

### 4. Share identical tables across lanes

**Observation and reasoning.** Every projection has the same sizes and uniform mass schedule. The cache therefore held repeated copies across its projection axis. The tested implementation builds the dense maps once, checks every column against the first, then retains one column and expands it as a read-only view.

**Pilot and decision.** Compare the previous two-change combination with the new shared-column version. Across two ABCA-1 targets, OT fell from 42.40 to 40.99 s and 65.35 to 62.91 s. The retained cache storage fell by 200×. A transfer pilot generated two target layers from the author's MERFISH tutorial at 80 projections, with 13.9–15.0% lower OT time versus the deterministic original and 80× smaller retained tables. The four pilot XY comparisons matched bit-for-bit. The audited ABCA-1 losses and gradients and one complete MERFISH H5AD matched. Cache storage measures the tables kept after initialization. The dense check still occurs at construction, and these ratios do not quantify whole-device peak memory.

**Transfer test.** Compare the whole dense table to the projected broadcast view at construction, then inspect downstream reads and temporary allocations. Per-lane masks or weights can invalidate sharing. A downstream contiguous copy can eliminate the memory benefit. Measure the next combination against the strongest prior candidate.

## Full reconstruction and review scope

The full four-card comparison used one timed run per arm. Wall time includes qualification, layer generation, merge, and structural checks through the completed output. The post-run loss-log comparison is outside the timed boundary.

| Measurement | Previous four-card run | Three OT changes |
| --- | ---: | ---: |
| Logged OT per layer, median across 951 layers | 59.83 s | 40.28 s |
| Generation including qualification | 17,234.934 s | 15,137.717 s |
| End-to-end wall time | 17,630.415 s | 15,494.313 s |

The measured wall reduction was 2,136.102 s (12.1%, 1.138× speedup), with all 951 requested layers generated. Both outputs had 21,387,643 observations and 1,122 genes. A full layer stored-data and attribute comparison passed for the first generated layer on each GPU against retained pilot outputs. The per-layer production guards checked cached column equality and accounted for the expected 2,000 transport calls. The first logged loss also matched for 951 of 951 layers against the prior full-run logs. Previous full H5AD arrays had been cleaned up, so full-volume elementwise comparison remains unverified. The MERFISH test shows transfer between datasets for this solver. Cross-algorithm applicability remains a hypothesis to test.

## Evidence and reuse

The public measurement extract identifies the retained run records and summarizes their pairing, resource samples, and comparison scope. The source snapshot is the exact cache module used in the candidate. It expects the pinned deterministic CUDA caller and is supplied as evidence for inspecting dependencies and operation order. An independent recheck of the full output would require the frozen ABCA-1 input schedule and a newly generated original output. [Measurement extract](https://github.com/LJZYlinpr/Bio-Opt/blob/main/algorithms/SpatialZ/evidence/abca1-sliced-ot/measurements.json) · [Tested cache source](https://github.com/LJZYlinpr/Bio-Opt/blob/main/algorithms/SpatialZ/evidence/abca1-sliced-ot/quantile_cache.py)

To reuse a decision, start with a local stage profile and a dependency trace. Name the intermediate where a difference should first appear, run the matched small test, and archive the outcome with its input, hardware, and correctness scope. The full run illustrates why both kernel time and end-to-end time matter. A roughly one-third reduction in median OT time translated to 12.1% wall-time savings for this workload.
