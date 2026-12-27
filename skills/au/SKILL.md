---
name: au
description: AU, the BioOpt source audit. Review a source library script by script and function by function for optimization opportunities. Use when BioOpt gains stall, when asked to audit the whole algorithm or trace relationships across functions, or to find work missed by profiling. Includes a read-only Python and notebook indexer and a review ledger. 逐个遍历源码脚本和函数，追踪调用关系、算法原理和数据依赖，提出可验证的优化方案。
---

# AU · BioOpt 源码审计

Deliver a coverage ledger, an explanation of the executed algorithm and a ranked set of falsifiable experiments. An audit alone authorizes no code changes to the target, benchmark launches or external submission.

## Establish the comparison

Identify the source root and revision, actual entry command, flags, data sizes, resource budget, required outputs and equivalence rules. Compare upstream with the strongest working version, including wrappers, patches and native extensions. If a run is unavailable, proceed with a static audit and label reachability and costs as unverified. Keep separate ledgers for separate source roots.

## Build the work list

Use Python 3.10+ from the directory containing this file. Choose a fresh output directory outside the source. The helper reads files without importing or executing them.

```sh
python3 scripts/audit.py scan /path/to/source /path/to/audit
python3 scripts/audit.py check /path/to/audit
```

- `inventory.json` lists file status, source hashes, module bodies, class bodies, methods, nested functions, async definitions and lambdas. Unit IDs include relative path, line, column and qualified name. Notebook lines refer to concatenated code cells with one `# cell N` header per code cell. Read the original cell sources, including the listed magic and shell lines. Ignore saved outputs.
- Inspect file statuses before claiming coverage. Check `other` for unrecognized code and `excluded` for relevant vendored sources. The helper skips VCS metadata, .venv, node_modules and __pycache__. It does not follow links. For native code, other languages or parse failures, enumerate functions separately in `manual.md` with file, span and the same review fields. Record inaccessible files and unresolved boundaries. Report manual coverage separately even if the Python check stays nonzero.
- `calls` and reverse `callers` are lexical suggestions. A class call points to the class. Trace construction, inheritance, callbacks, dispatch tables, star imports, decorators, autograd and native calls by reading the source. An unresolved call or missing caller says nothing about runtime reachability. Loop depth is syntactic. Operation hints can be false positives.
- Fill `reviews.json` incrementally, preserving its keys. Start with the entry path, then work through the remaining modules, including tests, configuration, helpers and alternate modes. Use `check` to resume from the next missing IDs. If files change, scan a fresh directory and revisit changed definitions and their callers.

## Reason about each unit

Read every body and its consumers. For each entry supply all four nonempty fields in the user's language.

| Field | What to record |
|---|---|
| `logic` | The transformation or equation, input and output constraints, state changes and side effects. |
| `flow` | Producer → unit → consumer. Include branch conditions, repetition, shapes, device, lifetime or order when relevant. Cite source lines or run evidence. |
| `decision` | `candidate` for a remaining opportunity, `covered` for an existing optimization, `keep` for required work with no justified change, `off-path` for an excluded workload branch, `uncertain` for missing evidence. |
| `reason` | Explain what work could disappear, what already removed it, what rules it out, or what measurement is missing. |

For notebook directives also fill `manual_lines_review`. For each `candidate` add `change`, `invariants` and `test`. Describe one isolated change, the specific outputs and semantics at risk, and a small paired test with a rejection condition. Record shared ideas once and link related entries. Avoid marking an entire file reviewed based on its name or an operation count.

## Reconcile across boundaries

1. Trace each important tensor or table from creation to last use. Compare mathematically equivalent expressions in different functions. Check repeated reads, materialization, invariant work inside loops, disabled branches, redundant statistics, serial barriers, hidden synchronization, and changes in representation. Account for mutability, random draws, reduction order, numerical precision and fallback modes.
2. For every proposed removal, name the consumer that might still need it. For example, an unused validation matrix may still be touched by stream bookkeeping. Check the wrapper and alternate configurations before suggesting an alias or lazy allocation.
3. Match findings to the current implementation and previous failed attempts. Use BioOpt Watch and stage receipts for overlap, memory and idle intervals. Only attribute time to functions with matching timing or profiler evidence. Keep cumulative worker time separate from elapsed time. Rank by observed critical-path exposure, risk and cost of testing. Separate memory savings from time savings.
4. Run `check` again. A zero exit verifies populated fields and index consistency only. A nonzero exit flags pending work, empty coverage, manual gaps, stale inputs or errors. Report remaining gaps explicitly. Include at least one cross-function explanation when supported, even when no optimization survives.

Write `report.md` beside the ledger with scope, coverage counts, a call/data path with source locations, hypotheses ranked against the current best, contrary evidence and the smallest next test. Link prior measurements. Return the ledger and proposed tests to `$ao` when available. Preserve the existing scientific acceptance criteria and timing boundary. Claim gains only from paired measurements.

## 交给 AO

当优化任务需要交给 AO，给每条 `candidate` 补充 `stage`，精确匹配 Watch 报告的阶段名。指定父窗口时只写相对名，如 `041/init`。在 `flow` 标明定位依据。未测量或关系未确认的函数不填阶段，AO 将列为待补证据。可选 `pilot_cost` 为正整数，相对成本默认 1。先执行 `check`，交付源目录、版本、台账路径和未覆盖边界。离线 AO 包中使用 `python3 scripts/ao.py au scan` 及 `python3 scripts/ao.py au check`，参数与独立 AU 相同。
