# Bioframe 同链零宽点计数、筛选与原生覆盖

**Silver 已由 Codex GPT-6 Luna xhigh 于 2026-12-28 范围受限批准。** AO 原判 review。

仅 Bioframe 0.8.0、pandas 2.2.3、NumPy 1.26.4，CPU 单核，默认返回。合成留出全进程中位加速 1.316×，独立合成调用链 1.265×，每组 6/6。小型 GENCODE 注释节选的新进程结果均未达标。

## 与旧问题的关系

旧案 `bioframe/ljzylinpr/sorted-endpoints`（须在完整仓库查看本地 `trajectories/silver/bioframe/ljzylinpr/sorted-endpoints/README.md`） 仅研究正宽、无链分层。这里保留同一端点差思想，另验两表零宽点、同链、左表索引原地重置、筛选和原生 coverage。旧案未改。本轮 I01 初版缺少同一 SHA 的完整 AO，且 [最小反例](evidence/reproducer.log) 显示 return_input=False 时由视图变为自有数组。R1 先检查版本及输入，非默认返回、额外元数据、NUL、缺值、极端坐标及不合规请求交还原生。详见 [代码](evidence/I01.py) 与 [审核范围](evidence/AU.md)。

## 全进程、热态与换核分列

全进程包含导入、构造、执行、校验与完整输出。数字为各对原版耗时除以候选耗时的中位数。热态已导入，换核用 ABBA 或 BAAB 组内两臂总时间。两份合成留出各 6 对均命中，换核各 8 组。热态峰值为两臂共享进程。新进程 RSS 为 Linux wait4 对各臂直接子进程报告的峰值，单位 KiB。初始峰值可能受父进程继承内存影响，50 ms 的主进程抽样也可能遗漏短时占用。76009 是原生覆盖参考表的行数，筛选后的查询数随输入而变。

|范围|全进程|胜对|热态|换核|新进程 RSS 原版 / R1|
|---|---:|---:|---:|---:|---:|
|7 个主染色体组和查询侧 absent 哨兵，138013 × 227009|1.316×|6/6|2.980×|1.326×|330632 / 232080|
|5 个主染色体组和查询侧 absent 哨兵，91033 × 161103，筛选后对 76009 行参考表调用原生覆盖|1.265×|6/6|2.028×|1.276×|293964 / 266172|
|GENCODE 470 × 2470 最小列计数|1.069×|4/6|3.571×|未测|未列|
|同一节选筛选后原生覆盖|0.965×|2/6|1.544×|未测|未列|

[公开样本](evidence/public.md) 仅是同一节选的技术重复。四列坐标和链可用快速路径，原始九列带五列额外元数据时回退，回退仅验正确性。小输入新进程两项均未过线。两类调用者均以 count≥2 筛选再调用原生 coverage，不含 I02 优化。结论不涉及 GPU、I/O 或网络改善。

## 复查入口

[开发 AO](evidence/ao.tsv) 与 [脱敏回执](evidence/receipt-projection.json) 保留 review。初始 AU 18 项待查，后补同摘要复核 18 项，见 [审计表](evidence/audit.tsv)。独立 [451 个边界案例](evidence/matrix.jsonl) 含 200 次快速执行和 251 次回退。逐对数据见 [合成留出](evidence/pairs.tsv)、[公开样本](evidence/public-pairs.tsv) 与 [原始记录摘要](evidence/original-hashes.json)。

## 独立 Silver 评审

- 评审人：Codex GPT-6 Luna xhigh independent evaluator
- 日期：2026-12-28
- 方法：Independent recalculation of frozen paired raw rows against the preregistered new-process, warm and core-swap gates; fresh-seed caller strict-equality check; verification of source, operator, caller and freeze hashes.
- 批准范围：Bioframe 0.8.0, pandas 2.2.3, NumPy 1.26.4; single CPU; plain frames and complete int64/Int64, canonical ASCII labels, ordinary coordinates under 2^31, default return; strand-aware point counts and filtering followed by native coverage on the two tested high-volume synthetic shapes.
- 评审报告：[Luna xhigh 独立报告](../../../../campaigns/omics-depth-20261228/silver/review/I01.md)
- 独立性：评测者未参与候选选择、实现、门槛设置或冻结；`trajectory.json` 中 `independent_of_candidate_generation` 为 `true`。这是范围受限的 Silver 技术批准，不等于人工专家审核或外部发布授权。

## 可移动功能复放

本题复放包为 [`five-v1.zip`](../../../../campaigns/omics-depth-20261228/silver/README.md)，包摘要见同目录 `SHA256SUMS`；manifest 的 `portable-replay` 项记录其仓库相对路径和 SHA-256。包提供候选代码、调用者、冻结清单、严格复放脚本和直接依赖版本表，不包含第三方依赖、编译扩展或数据。依赖应安装在隔离 Python 环境中。

从 Bio-Opt 仓库根目录运行以下命令；两个 `--out` 目录都必须是尚不存在的新路径。小样本复放只核功能，不复算历史性能。

```sh
BIOOPT_REPLAY_DIR=$(mktemp -d)
unzip -q trajectories/campaigns/omics-depth-20261228/silver/five-v1.zip -d "$BIOOPT_REPLAY_DIR"
cd "$BIOOPT_REPLAY_DIR/bioopt-five"
sha256sum -c SHA256SUMS
python3 -I -B supplements/strict/pair.py I01 small --series R1 --out NEW-I01-small
python3 -I -B supplements/strict/pair.py I01 caller --series R1 --out NEW-I01-caller
```
