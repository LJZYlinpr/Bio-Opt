# BioOpt optimization trajectories

Read this guide when asked to prepare an optimization trajectory from an existing BioOpt run. Use the available source revisions, patches, task and candidate manifests, profiler outputs, logs, benchmark receipts, and verification reports. A trajectory records how an optimization was chosen, what was measured, and where the result applies.

Use the [SpatialZ manual optimization report](gold/spatialz-expression-synthesis/README.md) and [its JSON record](gold/spatialz-expression-synthesis/trajectory.json) as the reference for new records. Copy the structure and replace the workload, steps, and evidence with those for the new case.

## 1. Choose a destination

| Directory | Admission criteria |
| --- | --- |
| [`gold/`](gold/) | An expert led the optimization and the recorded changes meet the declared scientific and performance criteria. The evidence supports reproduction, and a human reviewer has approved the record. |
| [`silver/`](silver/) | An Agent led the optimization autonomously. An evaluator independent of candidate generation checked the result against the frozen scientific criteria and performance goal. Record the Agent configuration, actual budget, and any human intervention. Human review can approve a Silver record while preserving its Agent origin. |
| [`failure/`](failure/) | An evaluated attempt was rejected or remains inconclusive. Record the observed failure, evidence, and the scope in which it occurred. |

Keep drafts awaiting evidence or review in the run workspace until a routing decision has been made. Record the specific missing item if authorship or review status cannot be established. Keep literature-only reports in [`optimization-mining/`](../optimization-mining/). Keep any designated final blind inputs and verifier assets in evaluator-controlled storage.

## 2. Collect the evidence

1. Identify the algorithm, workload, upstream and tested revisions, environment, input identity, and original command. Record what the scientific output represents and which values, structures, or downstream results the verifier checks.
2. Locate the frozen acceptance criteria and compare them with the actual verifier invocation. Note tolerances, random seeds, and any timing or resource limits. Record missing evidence as `null` or an empty list in JSON and describe the gap in the report.
3. Read the profile, raw timings, validation outputs, and code changes. Link each attempted change to its hypothesis, evidence, result, and decision. Preserve failed trials inside a successful trajectory when they help explain the accepted change.
4. Record the measured workload, timing boundary, output comparison, repeat count, hardware, and resource settings. Label estimates and untested hypotheses. Report a speedup only within the directly measured comparison and declared timing scope. Use the evidence to support the archive decision.

Preparing a record uses existing artifacts. Running or rerunning an optimization, benchmark, or verifier requires explicit user authorization. Preserve the original evidence and report its limitations. Use the historical format when an older run predates the Engine, and link the original files instead of creating a retrospective Engine receipt.

## 3. Create one directory per trajectory

Choose a stable lowercase ID with words separated by hyphens, such as `spatialz-batched-mender`. Use a distinct ID for a materially different optimization or evaluation. Store the archive record under the selected category.

```text
trajectories/<category>/<trajectory-id>/
├── trajectory.json    # Machine-readable record
├── README.md          # Human-readable optimization report
├── task.json          # Frozen task manifest, if available locally
├── candidate.json     # Evaluated candidate manifest, if available locally
└── evidence/          # Original receipts or small supporting artifacts
```

Reuse existing versioned files by linking them. Store large inputs, outputs, and traces in their existing storage and record the location and SHA-256 when available. Record the optimizer patch or exact candidate revision. If the files live outside Git, include a durable identifier and access instructions appropriate for the project.

### `trajectory.json`

Use the following keys for new records. Version `1.1` adds `claim_scope`, `steps`, and `comparisons` to the original format. Set `category` to `gold`, `silver`, or `failure`. Use `expert_led`, `agent_autonomous`, `mixed`, or `unknown` for `origin`. Use `accepted`, `rejected`, or `inconclusive` for the outcome of the optimization. Set `review.status` to `approved`, `rejected`, or `pending` according to the archive review. Use paths relative to the repository root for repository files. Use external artifact identifiers or URLs for other files.

```json
{
  "schema_version": "1.1",
  "trajectory_id": "algorithm-optimization",
  "category": "failure",
  "algorithm": "Algorithm name",
  "case_id": "task manifest case ID or stable workload ID",
  "origin": "unknown",
  "bottlenecks": [],
  "optimization_mechanisms": [],
  "baseline_revision": null,
  "candidate_revision": null,
  "agent": null,
  "decision": "inconclusive",
  "review": {
    "status": "pending",
    "record": null
  },
  "claim_scope": "What the validation and measured performance cover",
  "steps": [],
  "comparisons": [],
  "artifacts": {
    "task_manifest": null,
    "candidate_manifest": null,
    "patch": null,
    "receipts": [],
    "other_evidence": []
  }
}
```

| Field | What to record |
| --- | --- |
| `claim_scope` | The precise workload and output boundary for the strongest supported claim. |
| `steps[]` | A stable `id`, `hypothesis`, `change`, `invariants`, `result`, `decision`, and `evidence_ids` for each step in decision order. Mark retrospective reasoning and give the first divergence for rejected attempts when available. |
| `comparisons[]` | One entry per evidence scope, with `id`, `scope`, `workload`, `comparison_type`, `conditions`, `verification`, `timing`, `limitations`, and `evidence_ids`. State which stages each arm computed and which inputs or intermediates were shared. |
| `timing` | Paired workload count, repeats per workload, aggregation, baseline and candidate seconds, speedup, and provenance. Retain raw run records. Use `null` for unavailable measurements. |
| `artifacts.other_evidence[]` | Original files or reports keyed by `id`, with a `kind`, `path`, and `sha256` when available. Resolve every `evidence_ids` entry to a file here. |

For an Agent run, use an `agent` object with `model`, `harness`, `config_revision`, `budget`, and `human_intervention`. Use `null` for unavailable values and explain any material gaps. The review record should identify who or what evaluated the run, the evaluator version or report, and whether the reviewer was independent of candidate generation. See the [Engine manifest and receipt reference](../docs/benchmark-engine.md).

### Case `README.md`

Use these headings so that people and Agents can find the same information in each case.

```markdown
# Algorithm and optimization

Outcome, timing and correctness scope, author or origin, and link to trajectory.json.

## Workload and baseline
Upstream source, tested revisions, task, input identity, command, environment, and resource allocation.

## Bottleneck evidence
Affected stage and code path, supporting profile or log, and plausible alternative explanations.

## Optimization attempts
Use the JSON step IDs. For each attempt, give the hypothesis, change or patch, trial conditions, preserved behavior, raw evidence, and decision.

## Scientific validation
Frozen criteria, verifier, output fields checked, tolerances, randomness controls, and observed differences.

## Performance and resources
Timing boundary, raw paired runs or receipt links, trial count, speedup or other measured outcome, and resource observations.

## Decision and applicability
Acceptance or failure reason, review status, hardware and workload conditions for reuse, and open questions.

### Reproduction commands
Pinned source and input locations, environment, and pinned commands to repeat the reported checks.
```

## Existing examples

- [SpatialZ manual optimization](gold/spatialz-expression-synthesis/README.md) shows how to document expert decisions, an edge case that invalidates a rewrite, and progressively larger comparisons.
- [SpatialZ batched MENDER](../skills/bioopt-auto-optimization/references/agent-trajectories/spatialz-batched-mender.md) shows how to record rejected trials, rebuild a randomized baseline, and state the timing and verification scope.

A request to an Agent can be as short as: “Read `trajectories/README.md` and prepare the trajectory for `<run path>` using the existing evidence. Choose the archive category based on the evidence and report any missing material.”
