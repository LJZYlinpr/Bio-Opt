# From a new repository to a verified change

**Baseline → Watcher → AU → FC → 金银标准检索 → AO → 独立复测**

Run the baseline twice and inspect what it computes. Iterate on development inputs, reserve untouched inputs for confirmation and keep the original revision as the reference for the full campaign.

Install the [combined Skill](../skills/bioopt.skill) in a compatible host, or run `python3 -m pip install .` from a current checkout on Linux. The Skill host can take a request such as “Use $bioopt to reproduce this repository on these inputs and optimize wall time under a four-core budget. Preserve every output exactly.” In the unpacked Skill, use `python3 scripts/ao.py` in place of `bioopt` and omit the extra `ao` before AO subcommands.

Inspect the upstream instructions and lockfiles, reproduce the example in a suitable environment and establish task-specific acceptance criteria. Only run trusted code in an appropriate allocation. The local engine does not sandbox commands. Pin source, input, environment, expected output semantics and the evaluation budget. Treat the following shell commands as a minimal example from the BioOpt repository root.

```bash
work=$(mktemp -d)
mkdir -p "$work/examples/paired"
printf '%s\n' 1 2 3 4 5 > "$work/examples/paired/input.txt"
cp examples/paired/sum_values.py "$work/examples/paired/"
evidence=$(mktemp -d)
bioopt init --case sum-values-demo --revision demo-v1 --workdir "$work" \
    --input examples/paired/input.txt --input examples/paired/sum_values.py --result result.txt --out "$evidence/task.json" \
    -- python3 examples/paired/sum_values.py baseline examples/paired/input.txt '{output}/result.txt'
bioopt start "$evidence/task.json" --workdir "$work" --out "$evidence/check" --query "repeated computation"
bioopt au check "$evidence/check/au"
```

`init` only writes a task. The generated comparator uses `cmp` on one file. Supply a task-owned validator for scientific arrays, tolerances, multiple outputs or stochastic behavior. `start` runs two copies of the baseline, validates the pair, and only proceeds to the AU index and retrieval on success. The self-pair verifies repeatability. Compare against the actual scientific reference too. Review `handoff.json`, raw traces and missing metrics. A tiny example can finish before the first sample. A nonzero AU check indicates unfinished reviews. Read the sources and fill the [AU ledger](../skills/ao/references/source-audit.md). Use a longer representative workload with named stages for ranking.

## From measured stages to exercised features

For a real library, compare the reviewed source paths against feature coverage (FC). The following commands are templates for a trusted package, an adapter you have reviewed, and a fresh evidence directory. See [how to write an adapter](../skills/fc/SKILL.md). Keep fixtures and adapter files outside the scanned source tree. For a single entry point, verify at least the intended branch and a counterexample. For a full library, retain unexercised definitions, exceptions and blocked features in the report.

```bash
bioopt fc scan "$source_root" --package src/mypkg --out "$evidence/scan"
bioopt fc plan --scan "$evidence/scan" --out "$evidence/todo.json"
bioopt fc run --scan "$evidence/scan" --adapter "$adapter" --python "$target_python" --out "$evidence/fc"
bioopt fc report --scan "$evidence/scan" "$evidence/fc" --out "$evidence/coverage.json"
```

`start` performs an initial search automatically. Repeat the search with the operation, layout, invariants and failure modes that AU and FC actually identified. Keep the certified Gold and Silver matches separate from other leads. Record an empty result if there is no certified match.

## One AO trial and the next iteration

Resume the sum example below. The demo candidate is supplied in the repository. A real candidate needs its own frozen source and an explicit hypothesis from `bioopt ao plan`.

```bash
bioopt ao retrieve "repeated computation scalar reduction"
printf '%s\n' '{"attempts":3,"objective":"wall_s","min_gain_pct":3}' > "$evidence/policy.json"
bioopt ao trial --task "$evidence/task.json" --candidate examples/paired/candidate.json \
    --policy "$evidence/policy.json" --campaign "$evidence/study" --workdir "$work" \
    --hypothesis-id sum-demo --change "Replace scalar accumulation with built-in sum"
```

The tiny demo illustrates decisions and may not improve performance. For larger tasks use [AO planning](../skills/ao/SKILL.md), preserve the incumbent and all failed attempts, and retest on representative inputs. Inspect `decision.json`, the raw paired receipt, resource changes and output differences.

For the next round, measure the current best version again, update the source ledger and rerun affected FC cases. Use the next Watcher resource summary and the updated AU directory in this template. The campaign must already exist. The first plan can omit `--campaign`.

```bash
bioopt ao history --campaign "$evidence/study"
bioopt ao retrieve "repeated computation scalar reduction" --campaign "$evidence/study"
bioopt ao plan "$next_report" --au "$next_ledger" --budget 2 \
    --campaign "$evidence/study" --out "$evidence/round-2.json"
```

One `trial` evaluates one candidate. The host implements the next change. Repeats of unchanged code still consume attempts. Separate them from distinct implementations in the log. Preserve the original task for cumulative comparisons. Use a separately frozen task for a direct comparison with a changed incumbent and account for both against the same overall budget. See the [iteration and rollback rules](../skills/ao/references/iteration.md).

Each round, rerun affected upstream and downstream paths. For two changes, compare the original, A, B and A+B on independent copies of the same input. Check intermediate results, output order, side effects and state after interleaving calls. Inject a controlled failure and verify that cleanup and fallback leave the next call correct. Repeat these checks on the withheld workflow.

Once development stops, freeze the selected code, scope and thresholds. Compare the original and selected versions on inputs withheld from selection. If the results prompt new edits, mark those inputs as development evidence and reserve fresh confirmation inputs. Report any failed confirmation. Independent archive review is a separate step.

## Acceptance and sharing

Ask the user to accept, retest, continue or discard the change. After explicit acceptance of a passing recommendation only, run `bioopt accept ATTEMPT --condition "tested workload and reuse limits" --confirm`. Add `--origin expert` only for expert-led work. The record links to the experiment and is stored in BioOpt's private data directory. Retain the source and evidence separately. Inspect it with `bioopt memory`. Set `BIOOPT_MEMORY_DIR` to isolate users or projects. Never publish the private directory or raw commands.

Ask separately about an offline proposal. With permission, write the reviewed [public fields](../skills/ao/references/acceptance.md), then use `bioopt contribute ID --public public.json --out NEW`. Inspect all text and paired numbers, attach authorized evidence, and follow the [review process](../trajectories/README.md). Local confirmation cannot confer Gold or Silver. No command sends a submission.
