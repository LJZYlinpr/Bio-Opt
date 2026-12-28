# BioOpt v0.2.0

Evidence-driven optimization for bioinformatics workflows. BioOpt combines baseline reproduction, resource observation, source review, feature coverage, scoped knowledge retrieval, and paired candidate evaluation.

## English quick start

From a Linux checkout with Python 3.10 or newer:

```sh
python3 -m pip install -e .
python3 -m bioopt --help
python3 skills/ao/scripts/ao.py retrieve "sparse pairwise distance"
```

Use the [combined BioOpt Skill](skills/bioopt/SKILL.md), or install its [offline package](skills/bioopt.skill) in a compatible Skill host. The [worked tutorial](docs/new-repository.md) walks through reproduction, coverage, one paired trial, rollback, and independent confirmation.

## 中文简明教程

在 Linux、Python 3.10 及以上的仓库检出目录安装并查看命令：

```sh
python3 -m pip install -e .
python3 -m bioopt --help
python3 skills/ao/scripts/ao.py retrieve "稀疏成对距离"
```

在兼容 Skill 的宿主中使用[整合入口](skills/bioopt/SKILL.md)，或安装[离线 Skill 包](skills/bioopt.skill)。[新仓库教程](docs/new-repository.md)演示原版复现、功能覆盖、单个配对试验、回退和独立复测。

## Workflow and iteration

**Baseline → Watcher → AU → FC → Gold/Silver retrieval → AO → independent retest**

**Baseline → Watcher → AU → FC → 金银标准检索 → AO → 独立复测**

先固定原版、输出契约、资源预算和留出输入。Watcher 对齐阶段和资源；AU 审查函数、调用者和数据依赖；FC 把接口、教程、边界和回退变成可执行用例；检索仅提供带证据范围的 Gold/Silver 经验；AO 每次评估一个候选。完整步骤见 [BioOpt Skill](skills/bioopt/SKILL.md)。

AO 迭代使用开发集：决策后复测当前最优，再走 Watcher → AU → FC → 检索 → AO。新候选分别对比固定原版和当前最优，以区分累计收益与边际收益。互补改动按 **O, A, B, A+B** 在相同输入和独立副本上比较，逐项核对中间结果、完整输出、顺序和副作用。冻结后用未参与选型的完整链路独立复测；若复测推动了改动，原留出集转为开发证据，需另取新留出集。

| Component | Role | Guide |
| --- | --- | --- |
| Watcher | Observe resource and process-tree evidence; missing axes remain unknown. | [Monitoring](docs/task-monitoring.md), [R5 coverage rules](docs/watch-coverage.md) |
| AU | Map source definitions, dependencies, callers, and unresolved boundaries. | [AU Skill](skills/au/SKILL.md) |
| FC | Turn interfaces, tutorials, boundaries, and fallback paths into exercised coverage. | [FC Skill](skills/fc/SKILL.md) |
| AO | Coordinate bounded one-candidate trials, evidence review, rollback, and scoped retrieval. | [AO Skill](skills/ao/SKILL.md), [iteration rules](skills/ao/references/iteration.md) |
| Benchmark engine | Run paired commands and retain manifests, outputs, and receipts. | [Engine reference](docs/benchmark-engine.md) |

The optional Studio quest runner uses a Linux `bwrap` sandbox. It requires a working bubblewrap installation and permission to create the isolation environment. Five existing Studio sandbox tests could not create that environment on the main host, so Studio sandbox compatibility is not established here.

## Published evidence: one Gold and five Silver

The five Silver rows below report original/candidate wall-time ratios from six preregistered fresh-process pairs on synthetic holdouts. “Operator” is the operator holdout; “caller” is the end-to-end calling chain. The independent review recalculated these medians from paired raw rows.

| Case | Operator median (wins) | Caller median (wins) | Scope and recorded negative |
| --- | ---: | ---: | --- |
| [Bioframe I01](trajectories/silver/bioframe/ljzylinpr/strand-point-count-coverage/README.md) | 1.316× (6/6) | 1.265× (6/6) | Bioframe 0.8.0, pandas 2.2.3, NumPy 1.26.4, one CPU, default return and two tested high-volume shapes. Small GENCODE cases missed the new-process gate; extended metadata falls back. |
| [SciPy N02](trajectories/silver/scipy/ljzylinpr/repeated-radius-annuli/README.md) | 1.398× (5/6) | 1.551× (5/6) | SciPy 1.14.1, exact four-radius queries, no reusable center IDs, repeated centers visible in the first 4096 rows. The review did not establish that v3 improves on fixed de-duplication; that comparison missed its preregistered new-process gate. PBMC reverted and was slower. |
| [scikit-bio D03](trajectories/silver/scikit-bio/ljzylinpr/threshold-overlap-bray-curtis/README.md) | 1.718× (6/6) | 1.653× (6/6) | scikit-bio 0.7.0 and two registered sparse nonnegative integer matrices. Paul15, PBMC, and small tables fell back; no general expression or community-data gain is established. |
| [Scanpy R02](trajectories/silver/scanpy/ljzylinpr/doubled-rank-histogram/README.md) | 3.322× (6/6) | 2.052× (6/6) | Scanpy 1.10.2, CPython 3.10.16 and main-thread Wilcoxon with listed options. Unsupported warning hooks and call forms use native behavior; an earlier draft had a warning-behavior counterexample. |
| [Squidpy nhood_R2](trajectories/silver/squidpy/ljzylinpr/directed-csr-counter/README.md) | 1.334× (6/6) | 1.287× (6/6) | Squidpy 1.6.5, one main thread, in-memory AnnData/CSR and two synthetic workloads. Custom warning hooks and unsupported contexts fall back; an incremental comparison did not pass every cold or core-swap gate. |

The [SpatialZ Gold case](trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md) records three MERFISH generation pairs on an A100: 157.229 s before and 39.943 s after (3.94×). Coordinates, labels, descriptor blocks, and expression values matched in the listed cases. Its per-type-tree proposal is rejected because it can change the eligible donor set and random draws.

The [shared Silver review and replay](trajectories/campaigns/omics-depth-20261228/silver/README.md) contains five independent decisions, recalculated pair rows, source mappings, and a portable strict-function replay. The replay checks the listed contracts; it does not reproduce historical performance. Rejected and inconclusive steps are indexed as counterexamples, never as accepted optimizations.

These six records are scope-limited technical evidence. They do not guarantee correctness or compatibility for arbitrary inputs, versions, hardware, callers, or concurrent use. Follow each case's conditions and fallback rules before transferring a change.

## Build and supporting documents

Run `python3 tools/trajectory_archive.py` to strictly validate the Gold/Silver records and generated catalog. Run `python3 tools/package_skill.py` to rebuild the six offline Skill packages and the knowledge index from approved records. See the [changelog](CHANGELOG.md), [release notes](RELEASE_NOTES.md), [architecture](docs/architecture.md), and [trajectory contribution guide](trajectories/README.md).
