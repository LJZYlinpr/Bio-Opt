# SpatialZ manual expression-synthesis optimization

This expert-led trajectory is the first BioOpt Gold case and the format reference for subsequent records. The candidate was released with 3D-ST-Benchmark. Across three MERFISH generation cases on an A100, time fell from **157.229 s to 39.943 s (3.94×)**. Generated XY, cell types, MENDER descriptors, and expression values matched in all three cases. The benchmark measures in-memory generation and excludes output serialization, volume merge, and plotting. [Machine-readable record](trajectory.json) · [Benchmark release](https://github.com/Nirvana-shen/3D-ST-Benchmark) · [Raw MERFISH timings](../../../../../algorithms/SpatialZ/evidence/merfish_a100_three_cases.json)

The Skill can retrieve this case by its individual optimization decisions. A later ABCA-1 follow-up documents the transition from expression synthesis to GPU transport diagnosis and gives its own comparison and review scope. [Expert decision index](../../../../../skills/bioopt-auto-optimization/references/expert-trajectories/index.md) · [ABCA-1 sliced OT follow-up](../../../../../skills/bioopt-auto-optimization/references/expert-trajectories/spatialz-sliced-ot.md)

## Workload and baseline

SpatialZ reconstructs virtual slices from measured sections. The study used the upstream `syn_mode=default` method with MENDER descriptors. The pinned baseline is [SpatialZ commit `e1b5ed0`](https://github.com/senlin-lin/SpatialZ/tree/e1b5ed01e933729149e08399febca08db16ced14). The candidate and its paired comparison scripts are pinned to [3D-ST-Benchmark commit `79833dc`](https://github.com/Nirvana-shen/3D-ST-Benchmark/tree/79833dcfb687007e96e252ad43b8d6d7e955f87c/spatialz_acceleration). The [baseline source manifest](../../../../../algorithms/SpatialZ/original/SOURCE_MANIFEST.json) records the exact source checksum. The [SpatialZ method paper](https://www.nature.com/articles/s41592-025-02969-9) documents the underlying method.

The MERFISH test uses five measured tutorial slices and three target layers. Both arms used seed 42, `Beta=1`, 80 random projections, 1,000 geometry iterations, and `k_sam=50`. The release specifies Linux, Python 3.10, CUDA PyTorch, and GCC with OpenMP. The exact historical Python package set, CPU model, and job allocation are unavailable in the paired report.

## Bottleneck evidence

The [original sampler](../../../../../algorithms/SpatialZ/original/SpatialZ.py) computes a cosine score for every reference–query pair. It then reads scores only for reference cells found by the XY query and surviving the same-type filter. If there are `R` reference and `Q` generated cells, the original produces `R × Q` scores. The candidate evaluates up to `Q × min(R, k_sam)` scores for the donors that can affect output. The stock path also invokes `np.random.choice` once per gene for each query with eligible donors. Both observations come from tracing the code. The fixed-input pilot timed both changes together.

## Optimization attempts

The steps follow the dependencies between decisions. The historical records provide the implementation and outcomes, and the explanations reconstruct the reasoning from those sources.

| Step | Hypothesis and change | Check and decision |
| --- | --- | --- |
| `trace-cosine-consumers` | Donor membership is determined in XY before cosine scores are read. Trace the sampler to locate the scores it consumes. | Score pruning is applicable while donor selection stays independent of cosine similarity. |
| `reject-type-specific-tree` | A later transfer pilot queried a separate tree for each type. A rare-type query can then receive a distant same-type donor even when its original global XY neighborhood contains only other types. | The eligible donor set can change, including an empty row becoming nonempty. Preserve the global tree over both measured slices, request `min(k_sam, n_reference_of_type)` neighbors and then filter by type, keeping their order. The example and reported rejection come from the [expert notes](../../../../../skills/bioopt-auto-optimization/references/expert-trajectories/README.md#spatialz-manual-optimization). |
| `combine-score-pruning-and-compiled-sampling` | Normalize each descriptor once and score only eligible pairs. Prepare NumPy MT19937 uniforms in query and gene order for nonempty rows. The C++/OpenMP sampler finds the donor from the cumulative weights and copies that donor's value per gene. | Empty candidate rows retain zero expression and consume no draws in these inputs. The fixed-input ABCA-1 pilot and paired MERFISH comparisons support retaining the combined change within their tested scope. [Candidate score and draw code](../../../../../algorithms/SpatialZ/optimized/cpu.py) · [Sampling kernel](../../../../../algorithms/SpatialZ/optimized/sample.cpp) |
| `validate-through-generation` | Recompute geometry, labels, MENDER, and expression in both MERFISH arms. The harness uses the baseline's output shape to allocate the candidate query. | The candidate recomputes all donor choices and expression values from its own generated coordinates, labels and descriptors. Each of the three pairs matches the reported output checks. [Pinned harness](https://github.com/Nirvana-shen/3D-ST-Benchmark/blob/79833dcfb687007e96e252ad43b8d6d7e955f87c/spatialz_acceleration/reproduce_official.py) |
| `persist-per-layer` | For production, dispatch adjacent measured pairs and checkpoint each generated layer. CPU labeling, MENDER, sampling, and writing can overlap GPU geometry for later layers. | The streaming pilot matches its saved reference on the compared sparse arrays and axes. Fig. 3 records the scale reached by the production reconstruction. [Layer implementation](../../../../../algorithms/SpatialZ/optimized/full_pair.py) · [Streaming pilot](../../../../../algorithms/SpatialZ/evidence/streaming_three_layers.json) |

For the rejected tree change, suppose only one reference cell has type A and the closest reference cell to an A query has type B. The stock rule requests one neighbor from the global tree, receives the B cell, and drops it. The per-type tree returns the A cell. That changes the sampling distribution and draw count even when both arms use the same seed.

## Scientific validation

| Check | Starting point | Recorded comparison |
| --- | --- | --- |
| ABCA-1 at 40 µm | Both arms read the same two measured slices, fixed query XY and cell types, and fixed MENDER descriptors. Each arm runs its own expression synthesis. | The 8,756 × 1,122 matrix matched element by element. The released comparison also records equality for XY, labels, and the gene axis, which are fixed in this pilot. [ABCA-1 pilot record](https://github.com/Nirvana-shen/3D-ST-Benchmark/blob/79833dcfb687007e96e252ad43b8d6d7e955f87c/spatialz_acceleration/records/abca_pilot/COMPARISON.json) |
| Three MERFISH target layers | Both arms start from the measured inputs and pin the random seed. Each arm recomputes the generated fields. | `np.array_equal` for XY, labels, all three descriptor blocks per case, and expression. Across 2,612,370 expression values, there were zero differing entries and zero maximum absolute error. The paired harness records descriptor equality in the JSON. The later file verifier compares expression, XY, and labels from saved arrays and checks the descriptor flags from that JSON. [Paired report](../../../../../algorithms/SpatialZ/evidence/merfish_a100_three_cases.json) · [Verifier](../../../../../algorithms/SpatialZ/verify_reproduction.py) |
| ABCA-1 at 560, 580, and 600 µm | Streaming run compared with prior saved outputs from the same measured slice pair. | Exact matches are recorded for CSR data, indices and row pointers, spatial coordinates, categorical labels, and the gene index for all three layers. [Streaming record](../../../../../algorithms/SpatialZ/evidence/streaming_three_layers.json) |

The comparison is exact for the arrays and fields listed above on the recorded cases. The release provides the check scripts and MERFISH inputs. Bitwise equality of entire H5AD files and validation across other seeds or precision settings are outside this evidence scope.

## Performance and resources

| Case | Baseline | Candidate | Timing boundary and settings |
| --- | ---: | ---: | --- |
| MERFISH (1, 2), α=0.75, 5,505 cells | 53.764 s | 12.925 s | One paired sample on an NVIDIA A100-SXM4-40GB. |
| MERFISH (2, 3), α=0.50, 5,741 cells | 51.894 s | 13.694 s | One paired sample on the same device model. |
| MERFISH (4, 5), α=0.25, 5,608 cells | 51.571 s | 13.325 s | One paired sample on the same device model. |
| **MERFISH total** | **157.229 s** | **39.943 s** | **3.94×** from unrounded sums. In-memory geometry, labels, MENDER, and expression. The configured MENDER worker limits were 200 and 32. The candidate sampler used four OpenMP threads. |
| ABCA-1 at 40 µm | 96.107 s | 0.139 s | Fixed-input expression synthesis according to the [expert notes](../../../../../skills/bioopt-auto-optimization/references/expert-trajectories/README.md#spatialz-manual-optimization). The released equality JSON carries no timer output, so the timings have secondary provenance. |

The measured MERFISH gain applies to the combined implementation and settings. No matched ablation isolates the effect of candidate scoring, compiled sampling, or the MENDER worker limit. The three targets are different workloads with one timing each. The archived report contains no paired CPU utilization, host peak memory, or GPU utilization series.

The separate ABCA-1 streaming check observed CPU RSS at 916.75 MiB before release and 769.55 MiB after release at 560 µm. On that layer, peak device allocation was 330.92 MiB and allocation after release was 16.25 MiB. These are within-run measurements.

## Decision and applicability

The study released the combined expression optimization with a reproducible MERFISH comparison. The BioOpt maintainer approved archiving that expert trajectory as the first Gold case for release 0.1.0 on 2026-12-02. The approval covers the documented historical comparison and its stated scope.

The historical whole-series ABCA-1 artifact used for Fig. 3 contains 22,574,061 points across 1,133 depths. The study geometry audit records 144 measured depths, giving 989 generated depths by subtraction. This supports production scale. A matched full-volume baseline time is unavailable. [Fig. 3 release metadata](https://github.com/Nirvana-shen/3D-ST-Benchmark/blob/79833dcfb687007e96e252ad43b8d6d7e955f87c/reproducibility/figures/fig3/source_geometry.json) · [Geometry audit extract](evidence/abca1-geometry-audit-summary.json)

The donor-pruning change can transfer when the downstream sampler reads only candidates from a spatial query. Check tie ordering, absent cell types, empty candidate lists, precision near sampling boundaries, and the order of random draws when changing workloads.

### Reproduction commands

From the pinned 3D-ST-Benchmark release's `spatialz_acceleration/` directory, prepare the environment described in the [release instructions](https://github.com/Nirvana-shen/3D-ST-Benchmark/blob/79833dcfb687007e96e252ad43b8d6d7e955f87c/spatialz_acceleration/README.md).

```sh
bash build_kernel.sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
python reproduce_official.py --out /path/to/new/merfish-results
python verify_reproduction.py --official /path/to/new/merfish-results
```

The ABCA-1 component check requires the historical 40 µm geometry H5ADs and MENDER NPZ. Their original file hashes and a recoverable location are absent from the released comparison. See [`reproduce_abca.py`](https://github.com/Nirvana-shen/3D-ST-Benchmark/blob/79833dcfb687007e96e252ad43b8d6d7e955f87c/spatialz_acceleration/reproduce_abca.py) for the input contract.
