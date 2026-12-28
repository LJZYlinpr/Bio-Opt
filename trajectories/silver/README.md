# Silver trajectories

This release includes five Agent-led optimizations independently evaluated on 2026-12-28 against frozen scientific and performance criteria. Each approval is limited to its stated software versions, caller, inputs, and fallback conditions. See the [Gold and Silver catalog](../../skills/bioopt-auto-optimization/references/trajectory-catalog.md#silver) and the [shared review and replay archive](../campaigns/omics-depth-20261228/silver/README.md).

## Independent new-process paired medians

Each ratio is original wall time divided by candidate wall time across six preregistered fresh-process pairs. The first column is the operator holdout; the second is the end-to-end caller. The positive cases are synthetic registered workloads. These medians are not general workload guarantees.

| ID | Operator holdout | Caller | Main limit or negative case |
| --- | ---: | ---: | --- |
| I01 · Bioframe | 1.316× (6/6) | 1.265× (6/6) | Two high-volume synthetic shapes passed; the small GENCODE cases missed the new-process gate and extended metadata falls back. |
| N02 · SciPy | 1.398× (5/6) | 1.551× (5/6) | Repeated coordinates must be visible in the first 4096 rows and no reusable center-ID mapping may be available. The review did not establish that v3 improves on fixed de-duplication; that comparison did not meet its preregistered new-process gate. |
| D03 · scikit-bio | 1.718× (6/6) | 1.653× (6/6) | Only two registered high-dimensional sparse nonnegative integer matrices passed; Paul15, PBMC, and small tables fell back. |
| R02 · Scanpy | 3.322× (6/6) | 2.052× (6/6) | Scanpy 1.10.2, CPython 3.10.16, main-thread Wilcoxon and the listed keyword/finite-rank conditions. Unsupported warning hooks and call forms use native behavior. |
| SqR2 · Squidpy | 1.334× (6/6) | 1.287× (6/6) | Two single-thread synthetic workloads passed; custom warning hooks and unsupported contexts fall back. A separate incremental comparison did not pass every cold or core-swap gate. |

The [campaign report](../campaigns/omics-depth-20261228/silver/README.md) links each independent decision and records recalculated paired rows. The [portable strict replay](../campaigns/omics-depth-20261228/silver/README.md) checks function behavior only; it does not rerun historical timings.

## Submit a new trajectory

Use the [contribution guide](../README.md#submit-a-pull-request) and keep draft or pending work separate from this approved catalog. Do not label a rejected or inconclusive attempt as an accepted optimization.
