# BioOpt 0.1

BioOpt measures and improves the performance of existing bioinformatics workflows under predefined scientific acceptance criteria. Its research goals are to transfer verified optimization experience across algorithms, coordinate heterogeneous compute resources, and determine whether an optimizer can improve its own ability to solve unfamiliar tasks under a fixed budget.

The repository provides Agent Skills, a standalone paired benchmark engine, and measured optimization trajectories from spatial omics. A headless quest controller and Codex runner support scripted evaluation. See the [architecture and rollout](docs/architecture.md).

## Start with a new repository

Use [`$bioopt`](skills/bioopt/SKILL.md) or install the [all-in-one Skill](skills/bioopt.skill). It includes Watcher, AU and AO. The host agent prepares the environment, verifies what the workload means, implements changes and asks before saving a result. The installed CLI also works without a Skill host. See the [worked example](docs/new-repository.md).

新库可直接使用 `$bioopt`。先复现原版并核对任务，再结合 Watcher、AU 和历史轨迹迭代。只在用户确认后保存为私人经验，再单独询问是否准备脱敏投稿。未确认的试验保留在实验目录，不会自动入库或上传。

## Use the Skills

**AO** ([`$ao`](skills/ao/SKILL.md), [offline package](skills/ao.skill)) coordinates autonomous optimization for a reproduced algorithm. **AU** ([`$au`](skills/au/SKILL.md), [offline package](skills/au.skill)) inventories source and reviews each function and its consumers. The historical [optimization](skills/bioopt-auto-optimization.skill) and [audit](skills/bioopt-source-audit.skill) packages remain available. Repository discovery uses `.agents/skills/`. Run `python3 tools/package_skill.py` to refresh all five packages after changing the engine or knowledge base.

AO 自主优化把 [Watcher](docs/task-monitoring.md) 六项资源、AU 源码台账、金银轨迹、失败案例与文献机制一起用于设计小试。宿主 Agent 编写候选，配对引擎验证输出与性能。已通过的试验保留待独立复核，正式入库单独审批。AU 源码审计可只读运行。源码版从完整仓库调用，单独分发请用打包文件。

```sh
python3 skills/ao/scripts/ao.py retrieve "NumPy sampling random order"
python3 skills/ao/scripts/ao.py au scan /path/to/source /path/to/new-ledger
python3 skills/ao/scripts/ao.py diagnose /path/to/task.resources.summary.json
```

See the [source handoff](skills/ao/references/source-audit.md) and [bounded experiments](skills/ao/references/experiment-design.md) for verified paired trials, explicit resource ceilings, and review.

The [SpatialZ manual optimization](trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md) is the first Gold trajectory and the format reference for new records. Browse the [Gold and Silver catalog](skills/bioopt-auto-optimization/references/trajectory-catalog.md). Collaborators can submit multiple trajectories for a method by following the [contribution guide](trajectories/README.md).

The [expert decision index](skills/bioopt-auto-optimization/references/expert-trajectories/index.md) lets the Skill retrieve individual experiments by bottleneck and applicability. The [ABCA-1 sliced OT follow-up](skills/bioopt-auto-optimization/references/expert-trajectories/spatialz-sliced-ot.md) documents the later four-V100 reconstruction, with paired timings and the scope of the fidelity checks.

BioOpt 面向已复现的生物信息学工作流，在预先确定科学验收标准后优化计算性能。Skill 可按瓶颈和数据依赖检索专家决策。SpatialZ 的 ABCA-1 案例记录了四卡调度对照、OT 逐项优化和全量验收范围。 [专家决策索引](skills/bioopt-auto-optimization/references/expert-trajectories/index.md) · [ABCA-1 轨迹](skills/bioopt-auto-optimization/references/expert-trajectories/spatialz-sliced-ot.md)

合作者可以按算法、GitHub 用户名和轨迹主题提交多条记录。人工专家主导的案例申请 Gold，Agent 主导并通过独立验收的案例申请 Silver。 [中文投稿说明](trajectories/README.md#中文投稿说明)

## Run the Engine

From the repository root, install BioOpt with Python 3.10 or newer. Benchmark execution requires Linux. The core engine has no third-party runtime dependencies.

```sh
git clone --depth 1 https://github.com/LJZYlinpr/Bio-Opt.git
cd Bio-Opt
python3 -m pip install -e .
printf '%s\n' 1 2 3 4 5 > examples/paired/input.txt
bioopt check examples/paired/task.json --candidate examples/paired/candidate.json
bioopt benchmark examples/paired/task.json --candidate examples/paired/candidate.json --out runs/sum-values-demo
```

You can also use `PYTHONPATH=src python3 -m bioopt` in place of `bioopt` from a source checkout. The example compares two ways to sum an integer file and checks their output bytes. It demonstrates the interface. Process startup dominates the example timing.

A task manifest fixes the baseline revision, input hashes, verification command, timing scope, and run settings. A candidate manifest supplies an implementation command and its revision. The runner alternates execution order, saves separate logs and output directories, and verifies each pair. The receipt records measured wall time, observed peak RSS, and paired speedup. See the [manifest and receipt reference](docs/benchmark-engine.md).

## Monitor a workload

BioOpt monitors the launched process tree automatically and writes resource samples to JSONL. Try a single command or attach to an already-running task owned by your account.

```sh
bioopt run --out runs/watch-demo -- sleep 3
python3 -m bioopt.monitor --pid PID --until-exit --log runs/attached.resources.jsonl
```

Replace `PID` with the task's controller PID. The source checkout also provides `python3 tools/watch_user.py`. A single run writes `run.json`, `task.log`, and `task.resources.jsonl` when samples are available. Paired benchmarks save a trace for each arm. The default interval is 0.5 seconds. See the [watch guide](docs/task-monitoring.md) for metrics, attachment, and log interpretation.

## Existing evidence

| Case | Reported result | Verification scope |
| --- | --- | --- |
| SpatialZ manual optimization | Three MERFISH core generation cases on an A100 took 157.229 s before and 39.943 s after optimization, a 3.94× speedup. | Coordinates, labels, MENDER descriptors, and expression matched. See the [Gold trajectory](trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md). |
| SpatialZ Agent optimization | Two paired V100 runs of 12 MERFISH layers recorded 8.40× and 8.70× generation speedups. | Coordinates, labels, and expression matched with a fixed seed per layer. Final merge, writing, and plotting were outside the timed scope. See the [batching trajectory](skills/bioopt-auto-optimization/references/agent-trajectories/spatialz-batched-mender.md). |
| SpaGRN | A multiprocessing transport change completed the high-resolution tutorial. | A small pairwise comparison matched exactly. The original full-run time is an extrapolation. See the [transport trajectory](skills/bioopt-auto-optimization/references/agent-trajectories/spagrn-transport.md). |
| UniST | Repeated interpolation timings averaged 6.287 s with two threads and 5.296 s with eight. | The reconstructed TIFF hash matched across all six runs. See the [thread benchmark](algorithms/UniST/README.md). |

## Repository layout

| Path | Responsibility |
| --- | --- |
| [`src/bioopt/`](src/bioopt/) | Shared manifest parser, local executor, paired benchmark, and CLI. |
| [`src/bioopt/studio/`](src/bioopt/studio/) | Headless quest controller, Codex runner, and optional task presets for scripted pilots. |
| [`algorithms/`](algorithms/) | Algorithm source provenance, adapters, historical evidence, and reproduction notes. |
| [`skills/`](skills/) | Host integration, verification helpers, curated and contributed trajectories. |
| [`trajectories/`](trajectories/) | Gold, Silver, and Failure archives with instructions for preparing new records. |
| [`optimization-mining/`](optimization-mining/) | Literature-derived strategies and caveats for knowledge retrieval. |
| [`examples/paired/`](examples/paired/) | Minimal task and candidate example with a locally generated input. |
| [`docs/`](docs/) | Architecture and Engine reference. |
