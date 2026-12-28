# Wilcoxon 并列校正的双倍秩直方图

**Silver 已由 Codex GPT-6 Luna xhigh 于 2026-12-28 范围受限批准。** 限 Scanpy 1.10.2 及本次单线程 Wilcoxon 条件。相对原生的两组合成新进程为 3.322×、2.052×。另一批保持共享秩块的对照中，稠密和稀疏输入的额外收益为 1.099×、1.398×。

[原生整程](evidence/independent/REPORT.md)包括导入、构造、调用、验证和写出。4673×1583 的十组 CSR 主测、热态、换核分别为 3.322×、17.068×、3.229×（见[舍入勘误](evidence/independent/ROUNDING.md)）。3539×1421 的七组稠密表及公开逐组读取分别为 2.052×、9.372×、2.092×。新进程均胜 6/6。Linux wait4 是直接子进程的峰值，预热进程由两臂共享。无 GPU 观测。

## 相同秩块只校正一次后，双倍秩计数还有多少收益

旧题 scanpy/ljzylinpr/reuse-tie-corrections 只涉及复用。新题保留复用与警告处理，衡量校正函数替换的增量。A 为原生，C 为同一局部绑定与守卫、每秩块缓存一次原生校正，H 为本题完整实现。C/H 含装配，不代表纯内核。[合成对照](evidence/increment/REPORT.md)与[逐组数据](evidence/increment/blocks.tsv)未直接测 A/H。

|输入|A/C 整程|C/H 整程|C/H 热态|C/H 换核|C/H 监控单对|
|---|---:|---:|---:|---:|---:|
|稠密 2101×913|1.321×|1.099×，5/6|2.195×|1.092×，7/8|1.010×|
|CSR 5101×2017|3.185×|1.398×，6/6|3.897×|1.430×，8/8|1.435×|

稠密 C/H 最慢一对 0.953×。两类规模、稀疏度和组数同时变化，收益差不能单独归因于稀疏度。四个对照 [368 个历史摘要](evidence/increment/strict.tsv) 均相同，去重后 52 个场景与输入。

[公开数据对原生](evidence/real-R2/README.md)把原生记为 O、H 记为 R。Paul15 和 PBMC3k 依次 5.510×、7.264×。另批[同输入 C/H](evidence/R2-marginal/README.md)分别 1.225× 和 1.734×，均 8/8。全程含归一化、log1p、Wilcoxon、稳定选择、原生聚合和检出率，技术复测不增加样本数。合成主测、分步对照、公开数据各为不同批次。全程与装配开销均按本批实测，不跨批相乘。

## 旧版升级提醒

初版 1dd776fc… 会将 RuntimeWarning 来源挪到本地，按模块或第 358 行升错时，[是否抛错及部分写入](evidence/reproducer.log)可改变。新实现保留原生函数位置与警告登记策略。[独立 60 组](evidence/independent/warning-fixed.json) 故障和正常调用均匹配。限 CPython 3.10.16、Scanpy 1.10.2 主线程的受支持关键字，method=wilcoxon、reference=rest、tie_correct=True。非标准警告接收器、旧接口、指定参考组等走原生。秩不满足 float64、有限和 2 至 100000 行时调用原生校正。fast 只证明已进入局部分派。不承诺并发改写、任意警告内部钩子及额外包装栈帧相同。详见[源码审阅](evidence/AU.md)。

## 独立 Silver 评审

- 评审人：Codex GPT-6 Luna xhigh independent evaluator
- 日期：2026-12-28
- 方法：Independent recalculation of frozen paired raw rows against the preregistered new-process, warm and core-swap gates; fresh-seed caller strict-equality check; verification of source, operator, caller and freeze hashes.
- 批准范围：Scanpy 1.10.2 and CPython 3.10.16; main-thread Wilcoxon, method=wilcoxon, reference=rest, tie_correct=True; finite float64 rank blocks with supported dimensions.
- 评审报告：[Luna xhigh 独立报告](../../../../campaigns/omics-depth-20261228/silver/review/R02.md)
- 独立性：评测者未参与候选选择、实现、门槛设置或冻结；`trajectory.json` 中 `independent_of_candidate_generation` 为 `true`。这是范围受限的 Silver 技术批准，不等于人工专家审核或外部发布授权。

## 可移动功能复放

本题复放包为 [`five-v1.zip`](../../../../campaigns/omics-depth-20261228/silver/README.md)，包摘要见同目录 `SHA256SUMS`；manifest 的 `portable-replay` 项记录其仓库相对路径和 SHA-256。包提供候选代码、调用者、冻结清单、严格复放脚本和直接依赖版本表，不包含第三方依赖、编译扩展或数据。依赖应安装在隔离 Python 环境中。

从 Bio-Opt 仓库根目录运行以下命令；两个 `--out` 目录都必须是尚不存在的新路径。小样本复放只核功能，不复算历史性能。

```sh
BIOOPT_REPLAY_DIR=$(mktemp -d)
unzip -q trajectories/campaigns/omics-depth-20261228/silver/five-v1.zip -d "$BIOOPT_REPLAY_DIR"
cd "$BIOOPT_REPLAY_DIR/bioopt-five"
sha256sum -c SHA256SUMS
python3 -I -B supplements/strict/pair_r2.py R02 small --series R2 --out NEW-R02-small
python3 -I -B supplements/strict/pair_r2.py R02 caller --series R2 --out NEW-R02-caller
```
