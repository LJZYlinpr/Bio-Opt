# BioOpt

BioOpt measures and improves the performance of existing bioinformatics workflows under predefined scientific acceptance criteria. Its research goals are to transfer verified optimization experience across algorithms, coordinate heterogeneous compute resources, and determine whether an optimizer can improve its own ability to solve unfamiliar tasks under a fixed budget.

The repository provides a local optimization Studio, a standalone benchmark engine, an importable Skill, and workflow-specific evidence from spatial omics. Studio coordinates deployment and multiple candidate rounds through the Codex CLI and the same paired benchmark used by the Skill. Distributed scheduling and recursive self-improvement remain research milestones. See the [architecture and rollout](docs/architecture.md).

## Open the Studio

```sh
PYTHONPATH=src python3 -m bioopt studio
```

Open `http://127.0.0.1:21880` using the token in `runs/studio/access-token`. Create a task from a GitHub repository with a small test dataset or choose the SpatialZ example. The [Studio guide](docs/studio.md) covers Linux prerequisites, task inputs, and the optimization loop.

## Run the Engine

From the repository root, install BioOpt with Python 3.10 or newer. Benchmark execution requires Linux. The core engine has no third-party runtime dependencies.

```sh
python3 -m pip install -e .
printf '%s\n' 1 2 3 4 5 > examples/paired/input.txt
bioopt check examples/paired/task.json --candidate examples/paired/candidate.json
bioopt benchmark examples/paired/task.json --candidate examples/paired/candidate.json --out runs/sum-values-demo
```

You can also use `PYTHONPATH=src python3 -m bioopt` in place of `bioopt` from a source checkout. The example compares two ways to sum an integer file and checks their output bytes. It demonstrates the interface. Process startup dominates the example timing.

A task manifest fixes the baseline revision, input hashes, verification command, timing scope, and run settings. A candidate manifest supplies an implementation command and its revision. The runner alternates execution order, saves separate logs and output directories, and verifies each pair. The receipt records measured wall time, observed peak RSS, and paired speedup. See the [manifest and receipt reference](docs/benchmark-engine.md).

## Use the Skill

The Skill guides an Agent through checking a locally reproduced baseline, profiling, proposing changes, reviewing isolated pilots, comparing compatible combinations, and validating an accepted candidate at the target scale. Its benchmark wrapper uses the same Engine. In Mira, upload the [packaged Skill](skills/bioopt-auto-optimization.skill), or import the [Skill directory](skills/bioopt-auto-optimization/) from GitHub and make the Engine available in the execution environment.

```text
https://github.com/LJZYlinpr/Bio-Opt/tree/main/skills/bioopt-auto-optimization
```

See the [Skill entry point](skills/bioopt-auto-optimization/SKILL.md) and [trajectory guide](skills/bioopt-auto-optimization/references/trajectory-format.md).

To turn a completed optimization run into a Gold, Silver, or Failure record, use the [trajectory archive instructions and templates](trajectories/README.md).

## Existing evidence

| Case | Reported result | Verification scope |
| --- | --- | --- |
| SpatialZ manual optimization | Three MERFISH core generation cases on an A100 took 157.229 s before and 39.943 s after optimization, a 3.94× speedup. | Coordinates, labels, MENDER descriptors, and expression matched. See [SpatialZ evidence](algorithms/SpatialZ/README.md). |
| SpatialZ Agent optimization | Two paired V100 runs of 12 MERFISH layers recorded 8.40× and 8.70× generation speedups. | Coordinates, labels, and expression matched with a fixed seed per layer. Final merge, writing, and plotting were outside the timed scope. See the [batching trajectory](skills/bioopt-auto-optimization/references/agent-trajectories/spatialz-batched-mender.md). |
| SpaGRN | A multiprocessing transport change completed the high-resolution tutorial. | A small pairwise comparison matched exactly. The original full-run time is an extrapolation. See the [transport trajectory](skills/bioopt-auto-optimization/references/agent-trajectories/spagrn-transport.md). |
| UniST | Repeated interpolation timings averaged 6.287 s with two threads and 5.296 s with eight. | The reconstructed TIFF hash matched across all six runs. See the [thread benchmark](algorithms/UniST/README.md). |

## Repository layout

| Path | Responsibility |
| --- | --- |
| [`src/bioopt/`](src/bioopt/) | Shared manifest parser, local executor, paired benchmark, and CLI. |
| [`src/bioopt/studio/`](src/bioopt/studio/) | Local Web Studio, quest controller, Codex runner, and optional task presets. |
| [`algorithms/`](algorithms/) | Algorithm source provenance, adapters, historical evidence, and reproduction notes. |
| [`skills/`](skills/) | Host integration, verification helpers, curated and contributed trajectories. |
| [`trajectories/`](trajectories/) | Gold, Silver, and Failure archives with instructions for preparing new records. |
| [`optimization-mining/`](optimization-mining/) | Literature-derived strategies and caveats for knowledge retrieval. |
| [`examples/paired/`](examples/paired/) | Minimal task and candidate example with a locally generated input. |
| [`docs/`](docs/) | Architecture, Engine reference, and the original [showcase](docs/index.html). |
