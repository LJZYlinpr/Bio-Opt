# BioOpt architecture

BioOpt accepts an existing scientific workload and improves its execution under a fixed correctness contract. The Engine and the Skill share the benchmark implementation. The headless quest controller uses the same contracts to deploy a task, drive Codex rounds, and record the evidence for scripted pilots.

```mermaid
flowchart LR
    Task[Evaluator-owned task] --> Bench[Paired benchmark]
    Skill[Skill and host Agent] --> Candidate[Candidate manifest]
    Engine[Headless quest controller] --> Candidate
    Candidate --> Bench
    Bench --> Executor[Local Linux executor]
    Bench --> Verify[Task-owned verifier]
    Executor --> Logs[Logs and measured resources]
    Verify --> Evidence[Versioned benchmark receipt]
    Logs --> Evidence
    Evidence -.-> Archive[Future trajectory and evolution archive]
    Evidence --> Engine
    Archive -.-> Engine
```

## Module boundaries

| Component | Present implementation | Extension boundary |
| --- | --- | --- |
| Task and provenance | `contracts.py` parses the baseline, candidate, verification criteria, timing scope, run settings, and input pins. | Add repository setup and adapter metadata when real cases require them. Pin upstream commits, dependency locks, commands, and dataset digests. |
| Execution and profiling | `execution.py` launches trusted commands inside the caller's Linux allocation and captures wall time, RSS, and allocation context. `monitor.py` samples the process tree and records a resource trace for each workload. | Watch supports optional stage spans. Keep official workload entry points and case-specific measurements in algorithm adapters. |
| Benchmark and verification | `benchmark.py` controls repetitions, order, evidence capture, and the acceptance gates. The task supplies the verifier command. | Add independent verification adapters for scientific formats and scale-dependent criteria. Keep short development trials and evaluator-owned final runs separate. |
| Optimization controller | The headless controller qualifies the original, invokes Codex for each candidate, and uses receipts and an attempt budget to retain or reject changes. The Skill guides optimization when invoked directly by an Agent. | AO supports budgeted trials, mechanism retrieval and user-confirmed private experience. Candidate design and fusion remain with the host agent. |
| Resource Scheduler | Commands inherit the current allocation and get aligned numerical library thread settings. | Represent stage dependencies and resource requirements as a DAG. Add an allocation backend when workloads need it, with policy separate from execution and independent accounting for compute and I/O. |
| Trajectory Library | The [Gold and Silver catalog](../skills/bioopt-auto-optimization/references/trajectory-catalog.md) lists accepted cases by method and submitting account, including the first [SpatialZ Gold trajectory](../trajectories/gold/spatialz/ljzylinpr/expression-synthesis/README.md). The Skill also stores expert decisions and Agent case notes. `optimization-mining/` holds literature patterns. | Enrich retrieval by execution stage, workload size, hardware and scientific invariants as the archive grows. |
| RSI | The benchmark accepts versioned artifacts that can be used to compare controller variants. | Add a versioned optimizer configuration and separate evolution trials. Put promotion and holdout scoring under the independent evaluator. |
| BioOpt Zoo | `algorithms/` contains existing cases and reproduction artifacts. | Package validated implementations with their adapters, evidence, and reproduction instructions. |

Keep the core Engine independent of any particular model, Skill host, scheduling system, or omics file format. Add an abstraction when a second concrete adapter needs it. The packaged Skill embeds the same Python sources so the hosted workflow can still run paired benchmarks on a machine with no local checkout.

## Evaluation ownership

The evaluator prepares the baseline and verification contract before the Agent submits candidates. Use a task-specific verifier for schema, ordering, values, spatial or graph structure, and downstream results as appropriate. A numerical tolerance needs a scientific justification and a baseline repeatability check when the workload is stochastic. Store the verifier and protected data outside candidate-controlled writes. The runner is a process launcher, and isolation and quotas are supplied by the execution environment.

The profiler should connect each hypothesized bottleneck to a measured stage or operation. Report whole-workload performance under a declared timing boundary alongside local changes. Resource accounting should cover allocated CPU cores and CPU model, GPU model and device count, host RAM, peak GPU memory, utilization, storage, and communication where those affect the comparison. Report both equal hardware and equal resource cost comparisons if configurations differ.

Use distinct development, validation, and final blind workloads. Record all attempts in the campaign denominator. Gold represents reproducible, expert-led cases. Silver represents independently validated Agent cases. Keep failed and inconclusive attempts in Failure Memory and literature-only evidence in the mining catalog. Record Agent versions and promotion decisions in the evolution archive. An Agent case can receive human review while retaining its origin.

## Rollout against the project plan

| Milestone | Deliverable and evidence |
| --- | --- |
| Foundation | Use one case to complete deployment, baseline, profiling, a candidate patch, and scientific verification through the normal workload entry point. Reuse SpatialZ evidence and use isoST and SpaceTracer as candidate workloads for subsequent coverage once their sources, inputs, and baselines are ready. UniST is an existing separate interpolation case. |
| Gold and Silver | Target at least 15 expert-led algorithm packages and complete autonomous optimization and evaluation for at least 30 packages. Report the number that qualify as Silver and preserve rejected trials. Compare full trajectories with a no-retrieval control and a final-patch-only control. Add Gold, Silver, and Failure Memory ablations. |
| Joint scheduling | Compare local optimization with DAG-based optimization under matched hardware or a declared cost budget. Record stage timings and bottleneck movement. |
| RSI | Compare fixed, adaptive, and recursive controller versions under the same budgets. Freeze splits and metrics, record independent lineages, and promote versions only after independent evaluation. |
| Blind validation | Target at least five unseen algorithm packages, selected independently across computing patterns. Measure accepted optimizations and cost under matched model and resource settings and collect expert review. |
| Feasibility | Measure the largest verified workload completed by the original and optimized implementations under the same time and resource limits. Document original failures and verify outputs at the claimed scale. |

The first implementation milestone is a repeatable measurement and acceptance loop. The planned study uses the same receipts and task definitions to compare coding agents, agents with the Skill, and headless controller variants under comparable conditions.
