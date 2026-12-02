# Benchmark Engine reference

## Task and candidate manifests

Run `bioopt check TASK --candidate CANDIDATE` to inspect manifest structure without invoking the commands. Field definitions below refer to schema `1.0`. Use the [worked example](../examples/paired/) as a starting point.

| Task field | Value |
| --- | --- |
| `schema_version` | String `"1.0"`. |
| `case_id` | Stable identifier for this workload and evaluation contract. |
| `baseline_revision` | Baseline source identifier. Use a commit or artifact digest for research runs. |
| `claim_scope` | Timing boundary and workload description. |
| `equivalence_contract` | Scientific acceptance criteria. Record invariants, tolerances, and any randomness policy before evaluating candidates. |
| `input_sha256` | Object mapping input file paths to lowercase SHA-256 digests. An empty object is allowed for tasks with no input files. Include environment locks and evaluator files here when their exact contents matter. |
| `baseline` and `validate` | Command argument arrays. The verifier exits `0` on success and returns a nonzero code on failure. |
| `threads` | Positive thread count applied to common numerical libraries. It must fit within the current CPU affinity. |
| `timeout_seconds` | Maximum wall time per command, including verification. Defaults to 300. |
| `warmups` and `repeats` | Warmup pair count and measured pair count. Defaults are 1 and 5. Measured pairs must be positive. |
| `minimum_paired_speedup` | Optional positive target for the median of the pairwise baseline-to-candidate time ratios. Use a value greater than 1 to require a speedup. |

A candidate uses exactly `schema_version`, `case_id`, `candidate_id`, `revision`, and the `candidate` command array. The evaluator owns the task and trusted verifier. Keep candidate code, evaluator code, and final blind data in their designated workspaces and mount frozen inputs read-only when execution policy requires isolation. Revision identifiers are provenance declarations supplied by the caller. The Engine records them and hashes the manifests and files listed in the task. A trusted evaluator must enforce filesystem and permission boundaries outside the runner.

## Execution

`--workdir` selects the command working directory and the base for relative input paths. It defaults to the calling directory. Manifest and output paths are also interpreted from the calling directory. Use absolute paths or explicit paths under `--workdir` for separate source revisions.

| Token | Expansion |
| --- | --- |
| `{output}` | Output directory for the current command. The verifier receives the pair directory. |
| `{baseline}` and `{candidate}` | Output directories for the two implementations in the current pair. |
| `{pair}` | Zero-based pair number, including warmups. |

Commands are passed as argument arrays directly to the process launcher. Choose a new `--out` directory for each invocation and direct the workload's persistent outputs there. Each command receives its own `TMPDIR`. The runner works inside the current Linux allocation and sets common thread variables. CPU, memory, GPU, and I/O quotas require enforcement by the host or scheduler. The caller is responsible for data access, dependency versions, GPU assignment, and resource contention. Commands should do their work in the foreground and wait for their children.

The runner hashes inputs before launching commands and, for split manifests, rechecks them at the end of a successful sequence. Preflight hashing may warm the filesystem cache. Include cold-start controls in the workload protocol when storage performance matters. Baseline and candidate commands run serially in alternating order. Wall time includes process startup and any work performed before the command returns, such as writing outputs. Verification time is reported separately. Linux `wait4` provides the observed RSS figure for the command. Use workload-specific instrumentation for aggregate worker memory, device memory, CPU/GPU utilization, stage timings, and I/O.

## Project monitoring for agents

The engine attaches the process-tree monitor to each baseline and candidate command automatically, including Studio evaluations. Pair receipts link the resource JSONL and diagnostics for each arm. The verifier runs separately. For an individual workload, use `bioopt run --out RUN_DIR -- COMMAND`. See the [task monitoring guide](task-monitoring.md) for the output layout.

When the user authorizes a monitored run, the agent launches the workload, operates the monitor, checks progress and exit status, and delivers the results. Use [`tools/watch_user.py`](../tools/watch_user.py) from this checkout. Give the run a fresh output directory and let a single coordinator PID parent its workers, including the merge or export process. Start the monitor with `--pid` set to that coordinator before dispatching the first worker. Use repeated `--pid` for independent roots. For discovery by working directory, executable, or first file argument, use `--project DIR`. Prefer a PID when other jobs share the project directory.

Launch the monitor with `--pid`, `--interval 0.5`, and `--log RUN_DIR/resources.jsonl`. The default is the current Linux account. For a background run, redirect stdout and keep monitor stderr in the run directory. If the workload has a start gate, confirm that a frame was written before releasing it. Record the coordinator and worker PIDs, their GPU assignments, stage timestamps, and the actual sampling interval. Keep sampling through the final output and link the verification report separately from the resource trace.

Read `cpu.tracked_core_equivalents`, `memory.tracked_observed_pss_bytes`, and `gpus[].tracked_vram_mib` as project metrics when `scope.type` is `project`. `processes`, `active_threads`, and GPU process SM samples follow the selected process identities and their observed descendants. Use `io.tracked_observed_*` for task I/O and `network.tracked_tcp_*_estimate` for task TCP. The `user_*` fields cover the account, `gpu_pct` covers the entire card, and disk device and interface counters cover the host. Keep those scope labels in charts and reports. Recorded timestamps preserve gaps when a sample overruns. A process that starts and exits between samples can go unobserved. See the [task monitoring guide](task-monitoring.md) for attachment commands and coverage fields.

## Receipts and compatibility

`receipt.json` records the command templates, expanded arguments, recorded allocation context, input and manifest digests, and raw per-command measurements. Pair folders contain separate implementation outputs and logs. The receipt uses version `2.0` for split manifests. Existing combined manifests and the Skill's `paired_commands.py MANIFEST --out DIR` invocation remain supported and produce version `1.0` receipts with additive provenance fields. The packaged Skill includes the same engine source. Rebuild it with `python3 tools/package_skill.py` when the Skill support files or engine change.

A `pass` means commands and verifiers succeeded for every pair and the optional speedup threshold was met. With no declared threshold, inspect the raw times and variability before reaching a performance conclusion. The runner preserves evidence collected before command failures or interruptions and records the full summary for a threshold failure. The work product for a research claim should also include the original manifests, source revisions, dependency locks, hardware details, and the scientific validation report. Report the actual coverage of the verifier. Formal measurements should include repeatability controls and a declared resource budget.
