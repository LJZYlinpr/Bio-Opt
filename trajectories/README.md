# BioOpt trajectory archive

A trajectory records the decisions that led from an existing implementation to a tested optimization. Each record includes the scientific task, measured bottleneck, attempted changes, verification, performance scope, and conditions for reuse.

See the [ABCA-1 V100 history](abca1-v100.md) for full runs, rejected attempts and follow-up pilots with their own timing boundaries.

## Choose a tier

| Tier | Admission |
| --- | --- |
| [Gold](gold/) | A human expert led the technical optimization. The original and candidate are identifiable, the measured gains and scientific checks support the stated workload, and a human reviewer recorded approval. Describe any Agent assistance. |
| [Silver](silver/) | An Agent led candidate selection and implementation within a documented budget. An evaluator independent of candidate generation checked the original and candidate against the frozen scientific and performance criteria. Record the Agent configuration and human interventions. |
| [Failure](failure/) | An experiment was rejected or remains inconclusive. Keep its evidence and applicability as a separate record or as a failed step in a later successful trajectory. |

Find reusable cases in the [published catalog](../skills/bioopt-auto-optimization/references/trajectory-catalog.md). Historical Agent cases can serve as reference material while their eligibility for Silver is evaluated. [Agent case notes](../skills/bioopt-auto-optimization/references/agent-trajectories/README.md)

## File one record per trajectory

```text
trajectories/<gold-or-silver>/<method>/<github-login>/<short-topic>/
├── README.md          # Decision narrative and reproduction commands
├── trajectory.json    # Metadata, review, steps, comparisons and evidence references
├── task.json          # Optional frozen task manifest
├── candidate.json     # Optional candidate manifest
└── evidence/          # Optional small measured artifacts or patch
```

Reuse the method slug in the catalog. The current project methods use `spatialz`, `isost`, `spagrn`, and `spacetracer`. For a new method, propose a slug in the PR. Use lowercase letters, digits and hyphen separators. Use the submitting account's lowercase GitHub login for its directory and credit everyone who produced the result in `contributors`. A team's members can submit under their own accounts without editing each other's directories.

For example, `spatialz/alice/cache-weights`, `spatialz/alice/stage-overlap` and `spatialz/bob/batch-descriptors` are three different IDs. They can all coexist. Both tiers share the ID namespace `method/github-login/short-topic`. Amend the current record for corrections or add a new comparison for the same mechanism. Give a materially different optimization or experimental question a new topic and link related cases. Keep one archive copy of each trajectory.

## Submit a pull request

1. Fork [Bio-Opt](https://github.com/LJZYlinpr/Bio-Opt) or open a branch if you have write access. Copy both [templates](templates/) into your trajectory directory. A collaborator can create the same paths with GitHub's file editor and upload small supporting files.
2. Fill in the report, manifest, and evidence before requesting review. Link pinned code and raw timings. For large, restricted, or licensed artifacts, use an authorized stable location or an `artifact:` identifier, add an access route and SHA-256 where available, and share only the permitted evidence. Keep secrets and sensitive samples outside Git.
3. Run the draft check below. Push your branch and open a PR against `main`. Use the [trajectory PR checklist](../.github/PULL_REQUEST_TEMPLATE/trajectory.md). Set `review.status` to `pending` until the reviewer has inspected the evidence. A draft can contain multiple trajectories. Give each its own directory and review.
4. The reviewer checks the scientific contract, the matched workload and timing boundary, the accessible evidence, the scope of the claim, and its author and review provenance. Record the approved scope and link the review. The maintainer refreshes the catalog and Skill package before merge. The archive check requires approved records and up-to-date generated files.

```bash
git switch -c trajectory/spatialz-cache-weights
entry=trajectories/gold/spatialz/your-github-login/cache-weights
mkdir -p "$entry"
cp trajectories/templates/README.md trajectories/templates/trajectory.json "$entry/"
# Edit both files and add or link the supporting evidence.
python3 tools/trajectory_archive.py --allow-pending
git add -- "$entry"
git commit -m "Submit SpatialZ cache-weights trajectory"
git push -u origin HEAD
```

After the review is recorded, regenerate the shared files on the PR branch. When parallel submissions touch the catalog, update from `main` and regenerate from all records.

```bash
python3 tools/trajectory_archive.py --write-catalog
python3 tools/package_skill.py
python3 tools/trajectory_archive.py
git add -- skills/bioopt-auto-optimization/references/trajectory-catalog.md skills/bioopt-auto-optimization.skill
```

## Manifest and evidence

Version `1.2` uses the tier from the directory, the path-based trajectory ID, a title, a submitting account, and credited contributors. See the [JSON template](templates/trajectory.json) and the [accepted Gold example](gold/spatialz/ljzylinpr/expression-synthesis/trajectory.json).

| Field | Required content |
| --- | --- |
| `origin` and `decision` | `expert_led` for Gold and `agent_autonomous` for Silver. `accepted` records the scientific and performance outcome. Review records the separate archive decision. |
| `claim_scope` | The strongest directly measured claim, including the tested task, scale, output coverage and timing boundary. An extrapolation can appear as a labeled secondary result. |
| `steps[]` | Stable step ID, observed symptom in the report, hypothesis, tested change, invariants, outcome, decision and evidence IDs. Preserve causal alternatives, negative results and the experiment that distinguished them. Label retrospective reasoning. |
| `comparisons[]` | Workload, what each arm executes, hardware, parameters, scientific checks, timings or resource measurements, repeats, limitations and evidence IDs. Record any shared inputs or intermediates and whether runs were interleaved. |
| `artifacts` | Pinned patch or candidate origin and original measurements. Each step or comparison points to named items in `other_evidence`. Use repository-relative file paths, HTTPS URLs, or `artifact:` identifiers. Include digests where available. |
| `review` | Pending submissions use a null record. For approval record `reviewer`, ISO `date`, `method`, `scope`, `report` and `independent_of_candidate_generation`. Silver requires this last value to be true. A review link can be a PR comment or a checked-in report. |
| `agent` | For Silver, provide `model`, `harness`, `config_revision`, `budget`, and `human_intervention`. Give actual budget and interventions. Explain unavailable historical configuration details in the report. |

A reviewer should be able to repeat or inspect the scientific verification for the stated claim. Report exact, numerical or downstream checks with their tolerances and raw results. For performance, retain paired measurements and explain why they support the claimed gain. Use a stable baseline revision, input identifiers, and commands for inspecting both implementations. For the reusable lesson, state the precondition and the smallest experiment a new task can use to verify it.

## 中文投稿说明

按 `轨迹等级/算法/你的 GitHub 用户名/轨迹主题` 建目录。同一算法允许多人投稿，同一人也可以提交多条独立轨迹。复制 Markdown 和 JSON 两个模板，写清为什么改、依据是什么、怎么核验、实测范围及失败尝试，再向 `main` 提 PR。

Gold 需要人类专家主导及人工审核。Silver 需要 Agent 主导，保留实际预算、人工干预记录和独立验收凭据。投稿时先写 `pending`，评审确认后由维护人员更新索引并重打包 Skill。投稿前的本地检查命令为 `python3 tools/trajectory_archive.py --allow-pending`。
