# SpatialZ on ABCA-1 with one neighborhood query

[Earlier full comparison](../../../../gold/spatialz/ljzylinpr/abca1-four-v100-sliced-ot/README.md) · [ABCA-1 V100 history](../../../../abca1-v100.md)

**The two layer means summed to 38.87 s with D, down from 47.94 s with C (18.91% less time).** Both arms already use optimized label votes, OT gradients and expression synthesis. This measures an incremental change in the default MENDER path. Independent Silver review is pending.

## Where the time went

| Generated layer | Order | A (s) | C (s) | D (s) | C to D reduction |
| --- | --- | ---: | ---: | ---: | ---: |
| 010-011-003 | ACDDCA | 71.22 | 21.06 | 18.79 | 10.80% |
| 041-042-003 | DCAACD | 109.45 | 26.88 | 20.08 | 25.27% |
| 010-011-003 repeat, excluded from totals | DCCD | | 22.69 | 19.07 | 15.95% |

A already shared quantile plans and used direct sorting and grouped expression draws. [C](src/szfast.py) batched the single-neighbor label votes and applied sparse graph multiplication at six radii. It also routed the uniform OT backward pass through [a rank-based kernel](src/routed.cu). The forward values matched for three accumulation orders. Only order 1 also preserved both gradient comparisons on four shapes. [The gate](gate.json) records the two exactness flags and the two mismatch counts per order. Changes between A and C were measured together.

The six graphs in C still represented nested disks. [D](src/sznext.py) queries radius 90 once per batch of 1,024 points. Each edge goes to the first enclosing radius among 15, 30, 45, 60, 75 and 90. This keeps self edges, inclusive outer boundaries, the transposed count direction and global type ordering. The pinned MENDER constructor drops expression, so D also passes zero-column copies to this stage and restores the descriptors on the original objects. The combined change reduced the summed microenvironment means from 12.57 to 2.84 s. OT varied from 25.87 to 26.55 s.

The specialization requires the verified radius mode, unnormalized counts, self inclusion and the same constructor behavior. The fallback in the archived helper points to the previous optimized implementation, which also has restrictions. Route unsupported modes to the original upstream implementation. Recheck boundary distances, ties, missing categories and downstream consumers on new inputs.

## Scope and verification

The ABCA-1 workloads generated 7,929 and 13,383 cells by 1,122 genes with seed 42, 1,000 iterations and 200 projections. Each workload ran in one resident process with 10 logical CPUs and one Tesla V100-SXM2 32 GB. Each run read the two flanking H5AD files, regenerated the layer, checked finiteness and finished writing the output. The historical comparison ran outside the timer. The total adds unrounded per-layer means. Two repeats per arm limit estimates of timing variability.

All 16 output file SHA-256 digests matched the corresponding archived reference, including the four reverse-order runs. The original comparator also verified 12 datasets and 55 attributes per file, including exact floating-point values. Fingerprints of the two flanking and generated layer descriptors agreed across all arms. The descriptor digest covers canonical JSON of the three dtype, shape and content-hash records. This checks numerical reproduction on these layers. Biological accuracy and whole-volume throughput remain untested.

Half-second Watcher observations suggest CPU use fell from 79.07 to 50.47 core-seconds. Logical reads increased from 193.40 to 216.15 MiB. Each window had some incomplete process I/O samples. GPU busy time is a board estimate. Zero visible TCP endpoints cannot rule out filesystem or short-lived traffic.

## Inspect or repeat

From this directory run `python3 check.py` to verify artifact digests, inspect equality records and reproduce the figures from [individual measurements](measurements.json). See the [manifest](trajectory.json) for software versions, six resource measures, limitations and provenance. The checker does not read the original matrices.

For the separate CPU confirmation, install the [BioOpt Watcher revision](https://github.com/LJZYlinpr/Bio-Opt/tree/f0323dfba9ba96d8e709de3d22bf636af33e62f4) and use the matching SpatialZ environment. Verify the MENDER source hash in the manifest. Supply the authorized section as `080.h5ad` in the current working directory and compare its digest to `cpu_inputs_sha256`. Use an isolated four-logical-CPU allocation, disable GPU visibility and run with assertions enabled.

```sh
export CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 MKL_NUM_THREADS=4
python3 src/radius.py small
python3 src/radius.py C previous.json
python3 src/radius.py D candidate.json
cmp previous.json candidate.json
```

The 1,024-cell pilot preceded four alternating pairs on 37,068 cells. Each fresh process included input and fingerprint generation. Validation followed outside the clock. All six count arrays, descriptors, type order, cell and feature axes and spatial coordinates matched. Median times were 31.01 and 14.59 s, with a median paired reduction of 52.90%. The marked neighborhood operation alone took 18.28 and 2.12 s. These timings exclude OT and expression synthesis.

The supplied source covers the changed kernels and isolated driver. The full run additionally used the existing layer scheduler, deterministic OT setup, expression kernel and archived inputs. Select mode 1 only after gradient checks, install the C label rewrite in both arms, and for D bind `MENDER_single.radius_representation` to `sznext.radius` and wrap `perform_microenv_measure` with `sznext.micro`. The maintainer can coordinate access to the restricted full workload and original receipts by trajectory ID on the review PR. No input matrices are distributed.
