# SciPy 重复二维查询的四半径计数和环带排名

**Silver 已由 Codex GPT-6 Luna xhigh 于 2026-12-28 范围受限批准。** 仅比较两组预设合成请求与 SciPy 原生批量调用。入口只有坐标、没有可复用的中心 ID 映射，前 4096 行能提示重复。整程中位数 1.398× 和 1.551×，各胜 5/6。与固定 np.unique 比较的 8 种情形均未证明稳定的新进程增益。PBMC 的二维嵌入全回退，整程仅 0.682×。

**固定去重对照。** [八个独立场景](evidence/strong/comparisons.tsv) 的 V1/V3 新进程时钟没有一个达到预登记门槛。对照报告的 360 臂均等值，其中 336 臂用于计时比较，另有 24 臂热身。重复 75% 且前置或随机时，整程分别 1.124×（4/6）和 0.965×（3/6），热态分别 1.106× 和 1.082×。后置则整程和热态均全败，分别 0.748× 和 0.353×。原生对比包含去重和顺序变化的共同收益，不能全部归因于分派。[逐对耗时](evidence/strong/pairs.tsv) 中 A 为直接批量，V 为 v1，F 为 v3。

**先查是否适合。** 生成器从参考点按索引抽样，但函数入口只给坐标。若实际系统已知中心 ID，先比较 ID 去重和预建逆映射。75% 重复前置时，v3 27.73 ms，按 ID 去重 26.85 ms，已有逆映射并排序 25.23 ms。仅有坐标且 75% 重复后置时，v3 回退用 83.21 ms，v1 只需 31.42 ms。相同比例前置则为 27.59 / 31.36 ms。以上为独立[附加对照](evidence/context.md)，不能据此选择一般空间数据的默认算法。

| 测试 | 整程 | 胜对 | 热态 | 换核 | 另测本地盘 | 峰值 RSS 原生 / v3，KiB |
| --- | ---:| ---:| ---:| ---:| ---:| ---:|
| 71017 参考点，123113 次查询，四半径 | 1.398× | 5/6 | 2.240× | 1.791× | 1.852× | 72612 / 73728 |
| 47639 参考点，111587 次查询，四半径及环带排名 | 1.551× | 5/6 | 2.487× | 1.342× | 1.656× | 108780 / 104448 |
| PBMC3k 处理版 2638 个互不重复的二维嵌入，三半径，全部回退 | 0.682× | 2/6 | 1.018× | 未测 | 未测 | 679840 / 679876 |

三组按对计算原生时间除以 v3 时间，取中位数。整程包含启动、导入、构造、计算、校验到完整落盘。换核为 ABBA/BAAB 组内两臂平均值之比，热态不含进程启动。RSS 为 wait4 的进程峰值，可能含父进程继承开销。短窗采样不完整，不作 GPU 或网络主张。PBMC 是同一公开数据的技术重复，仅检验数值空间。

## 版本和调用

SciPy 1.14.1，CPU 单线程。两臂使用同一 cKDTree 精确欧氏搜索，四个递增半径，返回计数。v3 对不少于 256 行的有限 float64 二维查询，取前 min(4096, 行数) 个坐标按字节判断。重复数至少为 4 与样本数整除 200 中较大者时，对全部坐标排序精确核对，计算不同位置的计数，再按原序展开。环带逐半径相减，每个环带按平均并列秩排名。范围不含列表、近似搜索、其他度量或多线程。

## 开发与复核

开发共 [5 次 AO](evidence/ao.tsv)，共 [20 对](evidence/ao-pairs.tsv)。v3 对原生首次 1.350×，观察不足，[原判 defer](evidence/initial.json)。相同源码摘要 CPU 补测 1.315×，[后续 review](evidence/repeat.json)。该轮 **4/4 对均有 short_window**，并记录 partial_exited、no_tracked_gpu_samples 和 tcp_visibility_unknown。只筛选墙钟时间，无资源上限和 Pareto 轴，不能据此声称资源完整可见。v3 对 v1 开发中位数 0.951×，判 reject。未用补测改写前次判断。

[冻结实现](evidence/N02.py) · [调用者](evidence/N02_caller.py) · [同版 AU](evidence/audit.tsv) · [独立结果](evidence/independent.tsv) · [逐对结果](evidence/pairs.tsv) · [附加强对照](evidence/context-pairs.tsv) · [来源摘要](evidence/original-hashes.json)

## 独立 Silver 评审

- 评审人：Codex GPT-6 Luna xhigh independent evaluator
- 日期：2026-12-28
- 方法：Independent recalculation of frozen paired raw rows against the preregistered new-process, warm and core-swap gates; fresh-seed caller strict-equality check; verification of source, operator, caller and freeze hashes.
- 批准范围：SciPy 1.14.1; exact Euclidean cKDTree radius queries, four fixed radii, repeated query centers exposed only as coordinates, no reusable center-ID map, and repeats detectable within the first min(4096,n) queries. Caller computes annuli and average tie ranks.
- 评审报告：[Luna xhigh 独立报告](../../../../campaigns/omics-depth-20261228/silver/review/N02.md)
- 独立性：评测者未参与候选选择、实现、门槛设置或冻结；`trajectory.json` 中 `independent_of_candidate_generation` 为 `true`。这是范围受限的 Silver 技术批准，不等于人工专家审核或外部发布授权。

## 可移动功能复放

本题复放包为 [`five-v1.zip`](../../../../campaigns/omics-depth-20261228/silver/README.md)，包摘要见同目录 `SHA256SUMS`；manifest 的 `portable-replay` 项记录其仓库相对路径和 SHA-256。包提供候选代码、调用者、冻结清单、严格复放脚本和直接依赖版本表，不包含第三方依赖、编译扩展或数据。依赖应安装在隔离 Python 环境中。

从 Bio-Opt 仓库根目录运行以下命令；两个 `--out` 目录都必须是尚不存在的新路径。小样本复放只核功能，不复算历史性能。

```sh
BIOOPT_REPLAY_DIR=$(mktemp -d)
unzip -q trajectories/campaigns/omics-depth-20261228/silver/five-v1.zip -d "$BIOOPT_REPLAY_DIR"
cd "$BIOOPT_REPLAY_DIR/bioopt-five"
sha256sum -c SHA256SUMS
python3 -I -B supplements/strict/pair.py N02 small --series primary --out NEW-N02-small
python3 -I -B supplements/strict/pair.py N02 caller --series primary --out NEW-N02-caller
```
