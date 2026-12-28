# 保留原生警告来源的有向 CSR 邻域计数

**Silver 已由 Codex GPT-6 Luna xhigh 于 2026-12-28 范围受限批准。** 仅两组单核合成负载相对 Squidpy 1.6.5 原生。完整新进程配对中位数 1.334×、1.287×，各胜 6/6。

|场景|新进程|热态|换核|CPU 监控单对|
|---|---:|---:|---:|---:|
|返回标准化分数及计数|1.334×|1.555×|1.313×|1.278×|
|原地写入及按标签读取|1.287×|1.582×|1.270×|1.208×|

[逐对证据](evidence/independent/pair-public.tsv)及[复核边界](evidence/independent/REPORT.md)。Linux wait4 峰值受父进程继承及短时分配影响，预热进程共享峰值另列。GPU 未测，TCP 无可见样本，监控存在退出尾段缺测。

## 版本与调用约束

旧题 squidpy/ljzylinpr/permuted-neighbor-counts 采用展开边和 bincount。旧档与 48e0f1e1… 均可因警告模块过滤改变是否抛错，后者见[反例](evidence/independent/warning-original.json)。本题研究私有计数工厂和定向 CSR 直计，保留原生标准化位置。两种 copy 共 [60 组](evidence/independent/warning-fixed.json) 一致。全部速度只对原生，不归为新计数器相对旧思路的增量。

单主线程，CPython 3.10、NumPy 1.26.4、内存中的 AnnData、CSR、完整字符串分类、2 至 64 类及安全计数范围。自定义警告钩子、非默认键、非主线程、重入、并行、进度条等见回退约定。不保证任意并发或第三方改写。详见[冻结范围](evidence/nhood_R2.freeze.json)和[源码审阅](evidence/AU.md)。

[编译缓存核查](evidence/CACHE.md)显示，首次原生调用按 k 在 _nhood 建立编译模板，修复版首次仅填充私有计数缓存。改回原生时仍可能首次编译。8 次交错的科学输出、警告、函数钩子和随机状态一致，未承诺解释器私有缓存相同。

## 增量对照只在预热后过时间门槛

[另批 C/H 对照](evidence/counter/REPORT.md)保留相同警告、守卫和原生邻域流程。C 在一次请求中展开 CSR 源行、按轮调用 bincount。H 为本次直计。C 返回的计数由 NumPy 自持，A 与 H 的计数基对象是 Numba _MemInfo，故 C 只作为机制对照。值相同不足以保证所有权等价。

|输入|新进程 6 对|预热后完整请求 8 对|平衡换核 8 组|
|---|---:|---:|---:|
|seqFISH 同一胚胎分层图|0.991×，0 胜|1.140×，7 胜|0.972×，0 胜|
|48,019 点合成图|1.018×，6 胜|1.920×，8 胜|1.022×，7 胜|

首轮换核每类 8 组均为 CHHC，完整保留作诊断。[登记补测](evidence/counter/SWAP2.md)每类 CHHC、HCCH 各 4 组。表内仅后者参与换核对比。[读回核对](evidence/counter/raw-recheck.tsv)使用原始 188 臂做 126 次比较，未新增执行次数。编译与进程开销未单独消融。不可用 C/H 热态代替 C/H 冷态，或将 A/H 总收益全部归因于计数替换。

## 公开空间链

[同一 embryo1 的 19,416 条观测](evidence/observed/REPORT.md)按 z2、z5 后缀分别建图，50 次全局置换。O 为全原生，A 仅替换外部投票打包，B 仅本项，AB 同时启用。新进程 O/B 1.391×（7/8），B/AB 0.995×（3/8），O/AB 1.380×（8/8）。热态计算与桥接分别为 1.235×、2.273×、2.813×。公共数据限同一胚胎按 z2、z5 后缀分层的技术复测。未观察到额外投票稳定改善新进程总时长。不能扩展为完整投票对象替换或生物学验证。

## 独立 Silver 评审

- 评审人：Codex GPT-6 Luna xhigh independent evaluator
- 日期：2026-12-28
- 方法：Independent recalculation of frozen paired raw rows against the preregistered new-process, warm and core-swap gates; fresh-seed caller strict-equality check; verification of source, operator, caller and freeze hashes.
- 批准范围：Squidpy 1.6.5, single main thread, in-memory AnnData/CSR, complete string categories (2..64), safe count range, supported copy=True/False and native warning source. Only the two synthetic scopes.
- 评审报告：[Luna xhigh 独立报告](../../../../campaigns/omics-depth-20261228/silver/review/nhood_R2.md)
- 独立性：评测者未参与候选选择、实现、门槛设置或冻结；`trajectory.json` 中 `independent_of_candidate_generation` 为 `true`。这是范围受限的 Silver 技术批准，不等于人工专家审核或外部发布授权。

## 可移动功能复放

本题复放包为 [`five-v1.zip`](../../../../campaigns/omics-depth-20261228/silver/README.md)，包摘要见同目录 `SHA256SUMS`；manifest 的 `portable-replay` 项记录其仓库相对路径和 SHA-256。包提供候选代码、调用者、冻结清单、严格复放脚本和直接依赖版本表，不包含第三方依赖、编译扩展或数据。依赖应安装在隔离 Python 环境中。

从 Bio-Opt 仓库根目录运行以下命令；两个 `--out` 目录都必须是尚不存在的新路径。小样本复放只核功能，不复算历史性能。

```sh
BIOOPT_REPLAY_DIR=$(mktemp -d)
unzip -q trajectories/campaigns/omics-depth-20261228/silver/five-v1.zip -d "$BIOOPT_REPLAY_DIR"
cd "$BIOOPT_REPLAY_DIR/bioopt-five"
sha256sum -c SHA256SUMS
python3 -I -B supplements/strict/pair_sqr2.py nhood_R2 small --series SqR2 --out NEW-SqR2-small
python3 -I -B supplements/strict/pair_sqr2.py nhood_R2 caller --series SqR2 --out NEW-SqR2-caller
```
