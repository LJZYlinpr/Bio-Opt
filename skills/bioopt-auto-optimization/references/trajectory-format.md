# Optimization trajectory format

Use the same record shape for human and Agent trajectories so BioOpt can retrieve relevant evidence while profiling a new task. Index entries by algorithm or task, bottleneck mechanism, execution boundary, optimization route, evidence scope, and review status.

For each curated case, link individual decisions from the [expert decision index](expert-trajectories/index.md). Describe the observable signal before the change, plausible alternatives, the condition that makes the chosen change valid, the cheapest test that could disprove it, the result, and a failure or boundary case. Mark retrospective interpretations. Give each decision a stable section link so the Skill can retrieve the reasoning and the original comparison together.

Follow the [current contribution guide and templates](https://github.com/LJZYlinpr/Bio-Opt/blob/main/trajectories/README.md). Gold and Silver records use `<tier>/<method>/<github-login>/<short-topic>/` and a stable ID without the tier. Record contributors, origin, and approval separately. Merged cases appear in the [published catalog](trajectory-catalog.md) the next time the maintainer rebuilds the Skill. The [SpatialZ Gold case](https://github.com/LJZYlinpr/Bio-Opt/tree/main/trajectories/gold/spatialz/ljzylinpr/expression-synthesis) shows the report, decision steps, comparison scopes, and evidence links.

## What belongs in each library

- **Gold.** Target at least 15 expert-led algorithm packages. Preserve the baseline, evidence, decisions, changes, and reproducible outcome.
- **Silver.** Complete and evaluate autonomous optimization runs for at least 30 algorithm packages. Record the campaign denominator and admit only independently validated results to Silver. Preserve Agent configuration identifiers and code revisions.
- **Failure Memory.** Keep rejected and inconclusive attempts with the failure evidence, scope, and conditions under which the observation may transfer.
- **Agent Evolution Archive.** Keep versioned Agent configurations, allowed modifications, evaluation records, and promotion or rollback decisions.

Preserve source and review status for existing curated records. Label literature-only, extrapolated, and measured evidence explicitly.

## Run record

| Field | Evidence to keep |
|---|---|
| Task and provenance | Algorithm, scientific task, upstream source and paper, baseline revision, local reproduction command, inputs, outputs, environment, and actual resource limits. |
| Bottleneck and references | Stage and code path, measurements, competing explanations, and relevant expert and Agent entries, with a note on what transfers and under which assumptions. |
| Candidate decisions | Candidate ID, mechanism, why it was tried, original and modified code or commit links, results, first divergence if any, and the decision that followed. Include exploratory ideas and negative results. |
| Independent review | Frozen correctness criteria, eligibility and reason per candidate, the weighted ranking, and eligible candidates for combinations. Label automated review and human expert review separately. |
| Fusion | Compatibility hypothesis, baseline and standalone and combined run IDs, incremental effect versus the best standalone candidate, correctness, resource use, and promotion decision. Record the reason if skipped. |
| Full-workload result | Versions, commands, raw run records, output validation, timing scope, performance and resource comparisons, exact tested scale, limitations, and retained implementation. |
| Status and routing | Origin, evidence level, review status, tags, and the next suitable reuse or experiment. |

Create the complete run record in the project workspace, for example under `trajectories/runs/<task-id>.md`. Keep raw trials and evidence together and link them from the run record. Route the result by its origin and evaluation status when archive writes are authorized. Preserve the Agent origin when a human reviews or curates an Agent-generated run. If publication is unavailable, deliver the local record and proposed index entry.
