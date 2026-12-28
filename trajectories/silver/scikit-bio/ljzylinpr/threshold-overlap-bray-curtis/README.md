# 低计数稀疏整数表的 Bray–Curtis 距离及 PERMANOVA 消费

**Silver 已由 Codex GPT-6 Luna xhigh 于 2026-12-28 范围受限批准。** 仅两组预先登记的高维稀疏合成整数矩阵相对 scikit-bio 0.7.0 原生实现。整程配对中位数 1.718×、1.653×，各胜 6/6。Paul15、PBMC 和小表均回退。

**不要仅凭守卫选用。** 2048×8、每行只有同一列为 1 时仍命中，独立单次 API 观测为原生 47.5 ms、v2 166.3 ms、cityblock 强对照 74.9 ms，进程 VmHWM 为 225 / 258 / 240 MiB。另一个合成例最大值为 2 时，整程相对原生和 cityblock 分别 1.122×、1.058×。同矩阵只把一个值改为 32，分别降到 1.022×、1.036×。每高一层都会增加一次稀疏乘积。[47 例边界与 36 个三联组](evidence/review/REPORT.md) 仅证已测输入的行为。

| 输入 | 整程 | 胜对 | 热态 | 换核 | RSS 原生 / v2，KiB |
| --- | ---:| ---:| ---:| ---:| ---:|
| 1277 × 2641，非均匀泊松计数 | 1.718× | 6/6 | 17.879× | 1.718× | 246752 / 246496 |
| 1129 × 3017，五组和 29 次 PERMANOVA 置换 | 1.653× | 6/6 | 10.362× | 1.642× | 230516 / 234228 |
| Paul15 计数及最近项查询，全部回退 | 1.019× | 3/6 | 0.988× | 未测 | 1003264 / 1005236 |

Paul15 的表达量只作整数计算输入。另测公开 PBMC3k 96×32738 的原始 float32 和 8×10 小计数表也均回退。PBMC 中，热态独立精确 cityblock 比 v2 快，六次全胜。未证实真实群落或一般表达矩阵能加速。

整程含启动、导入、构造、执行、校验和完整结果写出。以每对原生时间除以 v2 时间取中位数。换核按每个 ABBA/BAAB 区组两臂平均耗时之比。RSS 为新进程 wait4 峰值，可能含继承开销。监控不能证明 GPU 或网络节省。

## 机制与复核

[冻结实现](evidence/D03.py) 的 v2 保留公开入口与 DistanceMatrix，按每个整数阈值对非零位置求行间交集，再由行和还原 Bray–Curtis。下游 [调用者](evidence/D03_caller.py) 检验 ID、完整距离矩阵、置换返回序列和随机数状态。仅限单核，scikit-bio 0.7.0、SciPy 1.14.1、NumPy 1.26.4。

实现守卫限非负整数，两维为 32–4096 行、8–16384 列，总单元至多 1600 万，最大值至多 32，总量至多 400 万，非零比例至多 20%，最多一行全零。性能结论只限表中前两组。旧题 scikit-bio/ljzylinpr/richness-bucket-reduction 处理 α 丰富度。本题处理成对距离，另批 D04 特征倒排与 D05 成本分派不在此稿。

[开发 4 次 AO](evidence/ao.tsv) 中 v2 为 1.508×、review。v3 对 v2 为 0.943×、reject。初扫与[同摘要审查](evidence/audit.tsv) 分列。[逐对结果](evidence/pairs.tsv) · [独立复查](evidence/independent.tsv) · [强对照](evidence/review/summary.tsv) · [摘要来源](evidence/original-hashes.json)

## 独立 Silver 评审

- 评审人：Codex GPT-6 Luna xhigh independent evaluator
- 日期：2026-12-28
- 方法：Independent recalculation of frozen paired raw rows against the preregistered new-process, warm and core-swap gates; fresh-seed caller strict-equality check; verification of source, operator, caller and freeze hashes.
- 批准范围：scikit-bio 0.7.0; only the two registered high-dimensional sparse, nonnegative integer synthetic matrices (1277 x 2641 and 1129 x 3017 caller), density <=20%, at most one empty row. Full DistanceMatrix and downstream PERMANOVA result/state.
- 评审报告：[Luna xhigh 独立报告](../../../../campaigns/omics-depth-20261228/silver/review/D03.md)
- 独立性：评测者未参与候选选择、实现、门槛设置或冻结；`trajectory.json` 中 `independent_of_candidate_generation` 为 `true`。这是范围受限的 Silver 技术批准，不等于人工专家审核或外部发布授权。

## 可移动功能复放

本题复放包为 [`five-v1.zip`](../../../../campaigns/omics-depth-20261228/silver/README.md)，包摘要见同目录 `SHA256SUMS`；manifest 的 `portable-replay` 项记录其仓库相对路径和 SHA-256。包提供候选代码、调用者、冻结清单、严格复放脚本和直接依赖版本表，不包含第三方依赖、编译扩展或数据。依赖应安装在隔离 Python 环境中。

从 Bio-Opt 仓库根目录运行以下命令；两个 `--out` 目录都必须是尚不存在的新路径。小样本复放只核功能，不复算历史性能。

```sh
BIOOPT_REPLAY_DIR=$(mktemp -d)
unzip -q trajectories/campaigns/omics-depth-20261228/silver/five-v1.zip -d "$BIOOPT_REPLAY_DIR"
cd "$BIOOPT_REPLAY_DIR/bioopt-five"
sha256sum -c SHA256SUMS
python3 -I -B supplements/strict/pair.py D03 small --series primary --out NEW-D03-small
python3 -I -B supplements/strict/pair.py D03 caller --series primary --out NEW-D03-caller
```
