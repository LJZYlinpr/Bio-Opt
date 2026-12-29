# BioOpt

**Performance optimization for bioinformatics workflows in ChatGPT**

BioOpt helps researchers identify bottlenecks, test code changes, and measure whether an optimization preserves scientific results. It evaluates both the modified operation and the workflow that consumes its output.

**Supported platform** — OpenAI ChatGPT only. BioOpt requires a workspace that permits skill uploads and use.

[Download BioOpt v0.2.0](https://github.com/LJZYlinpr/Bio-Opt/releases/download/v0.2.0/bioopt.skill) · [Release notes](RELEASE_NOTES.md) · [Benchmark evidence](#benchmark-evidence)

## Get started in ChatGPT

1. Download [`bioopt.skill`](https://github.com/LJZYlinpr/Bio-Opt/releases/download/v0.2.0/bioopt.skill). This single package includes the complete BioOpt workflow. Review the [skill instructions](skills/bioopt/SKILL.md) and [release checksums](https://github.com/LJZYlinpr/Bio-Opt/releases/download/v0.2.0/SHA256SUMS-v0.2.0.txt) before use.
2. In ChatGPT, open **Plugins** in the sidebar and select **Skills**. Choose **Add** → **Upload from your computer**, then select `bioopt.skill`. Complete any review prompted by ChatGPT. Availability depends on your account and workspace settings. See [OpenAI’s guide to Skills in ChatGPT](https://help.openai.com/en/articles/20001066-skills-in-chatgpt).
3. Start a conversation and provide the relevant source files, dependency versions, and a small reproducible input. Include the command or function that produces the reference result. Use synthetic or de-identified data that you are authorized to share.
4. State which outputs must match, how they should be compared, and what resource limits apply. Reserve separate inputs for the final evaluation.

### Example request

> Use BioOpt to reduce the end-to-end runtime of my Scanpy workflow. I attached the analysis script, environment specification, and two synthetic datasets. Use the first dataset for development and reserve the second for an independent retest.
>
> Preserve gene order, group labels, scores, adjusted p-values, and the downstream marker table exactly. Compare the original and optimized workflows on the same CPU budget. Report paired timings, peak memory, any output differences, and the conditions that require a fallback. If you cannot run a step, identify what is missing and leave its result unverified.

### What to expect

A completed evaluation includes the proposed code change, a reproducible baseline, paired measurements, output comparisons, and a description of when to use the original implementation. Execution depends on the files, dependencies, and compute resources available to the session. BioOpt records unavailable measurements as unknown. Each benchmark below documents its execution environment and any shared-resource limitations.

## How BioOpt works

**Baseline → Watcher → AU → FC → Gold and Silver retrieval → AO → Independent retest**

| Stage | Purpose |
| --- | --- |
| Baseline | Reproduce the original workflow and define the outputs, acceptance criteria, and resource budget before optimization. |
| [Watcher](docs/task-monitoring.md) | Relate elapsed time to CPU, memory, disk I/O, network, GPU, and GPU memory measurements. Identify gaps in observation. |
| [Source audit (AU)](skills/au/SKILL.md) | Trace the bottleneck to functions, data dependencies, and downstream callers. |
| [Feature coverage (FC)](skills/fc/SKILL.md) | Exercise documented interfaces, boundary cases, failure paths, and combinations of changes. |
| [Gold and Silver retrieval](skills/bioopt-auto-optimization/references/trajectory-catalog.md) | Find reviewed cases with similar computational mechanisms. Check their assumptions and recorded counterexamples. |
| [Autonomous optimization (AO)](skills/ao/SKILL.md) | Test one candidate at a time against both the original implementation and the best verified version. |
| Independent retest | Freeze the candidate and evaluate it on reserved inputs using the original acceptance criteria. |

### Iteration and compatibility

Optimization takes place on development inputs. After each trial, BioOpt measures the best verified version again, locates the remaining bottleneck, and revisits source code, test coverage, and relevant evidence before the next change.

For two interacting changes, BioOpt compares the original workflow, each change separately, and both together. Checks cover intermediate values, final outputs, and declared side effects such as input mutation, array ownership, warning behavior, and random state. If a retest leads to another code change, the revised implementation requires a fresh holdout.

## Benchmark evidence

The current catalog contains **two Gold cases** and **five Silver cases**. Each approval covers the documented implementation, workload, and comparison criteria. The [current BioOpt skill](skills/bioopt.skill) includes CellGemma. The original v0.2.0 release contains SpatialZ and the five Silver cases.

### Silver cases

Each cell reports the median of six paired runtime ratios on synthetic holdouts, followed by the number of pairs in which the candidate was faster. Each run used a fresh process. The operator and downstream workflow were evaluated on separate inputs.

| Operation | Operator speedup | Workflow speedup | Conditions and limitations |
| --- | ---: | ---: | --- |
| [Scanpy Wilcoxon ranking](trajectories/silver/scanpy/ljzylinpr/doubled-rank-histogram/README.md) | 3.322× (6/6) | 2.052× (6/6) | Scanpy 1.10.2, main-thread execution with tie correction. Unsupported warning hooks and call forms use the original implementation. |
| [scikit-bio Bray–Curtis distances](trajectories/silver/scikit-bio/ljzylinpr/threshold-overlap-bray-curtis/README.md) | 1.718× (6/6) | 1.653× (6/6) | scikit-bio 0.7.0, high-dimensional sparse matrices with low integer counts. Counts concentrated in one column can slow the candidate down. |
| [SciPy radius queries](trajectories/silver/scipy/ljzylinpr/repeated-radius-annuli/README.md) | 1.398× (5/6) | 1.551× (5/6) | SciPy 1.14.1, four radii and repeated query centers visible in the first 4,096 rows. No stable advantage over fixed deduplication was established. |
| [Squidpy neighborhood enrichment](trajectories/silver/squidpy/ljzylinpr/directed-csr-counter/README.md) | 1.334× (6/6) | 1.287× (6/6) | Squidpy 1.6.5, single-threaded execution on in-memory AnnData with a CSR graph. First-call compilation affects timing. |
| [Bioframe interval counts](trajectories/silver/bioframe/ljzylinpr/strand-point-count-coverage/README.md) | 1.316× (6/6) | 1.265× (6/6) | Bioframe 0.8.0, strand-aware counts with the default return behavior. Smaller GENCODE examples missed the performance threshold. |

The [independent review and replay materials](trajectories/campaigns/omics-depth-20261228/silver/README.md) include per-case decisions, paired measurements, and source mappings. The replay checks output equivalence on new examples. It does not recreate the historical timings.

### Gold cases

The [CellGemma E4B study](trajectories/gold/cellgemma/ljzylinpr/repeated-prefill/README.md) tested repeated sampling on Perturb-ME. Across 220 paired requests, generation time fell from **8,228.53 s to 3,441.76 s (2.39×)** against a low-memory Hugging Face reference. Generated tokens, final CUDA random states and reconstructed expression arrays matched. A shared GPU incident interrupted the run after 22 of 80 groups. The result covers those groups only and excludes downstream scoring.

In the [SpatialZ expression synthesis study](trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md), in-memory generation time fell from **157.229 s to 39.943 s (3.94×)** across three MERFISH cases on an NVIDIA A100. Coordinates, cell-type labels, descriptor blocks, and expression arrays matched in all three cases. The timing excludes output serialization, volume merging, and plotting.

## Documentation

- [Optimization and iteration criteria](skills/ao/references/iteration.md)
- [Resource measurement and coverage limits](docs/watch-coverage.md)
- [Evidence requirements and contribution guidelines](trajectories/README.md)
- [Changelog](CHANGELOG.md) · [v0.2.0 release and known limitations](https://github.com/LJZYlinpr/Bio-Opt/releases/tag/v0.2.0)
