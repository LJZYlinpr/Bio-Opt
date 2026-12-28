# nhood_R2 Silver 独立评审

**决定：APPROVE（范围受限）**。本决定是 Silver 技术评审结论，不是发布或合并授权。  
**评审人：** Codex GPT-6 Luna xhigh，独立评测方  
**日期：** 2026-12-28  
**轨迹：** `squidpy/ljzylinpr/directed-csr-counter`

## 锁定与来源

- 轨迹清单：`trajectories/silver/squidpy/ljzylinpr/directed-csr-counter/trajectory.json`，SHA-256 `04d61e86490e297c211ff03c7ca46fa0bb3c6136a59dc1639b49094b914f4821`；原记录仍为 `review=pending`。本评审没有改主仓。
- 算子 SHA-256 `73ffbb56eb28cd68e58e1db60d6f894ca006e27e78a5d871a926677ddd022edf`；caller SHA-256 `06021df8a6452b14c09107a3803aea5b7eb1a4d348446d741fc38314373e3dba`。候选与 caller 的原件已按字节复制到 `source/nhood_R2/`，逐项映射见 `source-map.tsv`。
- 冻结依据：nhood_R2.freeze.json and caller freeze pin matching source; R2/SqR2 registration and locked SHA agree.
- 验证包 `five-v1.zip` SHA-256 `dde2cb9db6c10a91afb9625704c713e5976035c17e745723dca969002af4047f`；本次对包内 `SHA256SUMS` 的完整核验通过。历史封存种子未读取或重用。

## 独立复算与新 caller 检查

全进程墙钟范围是进程启动至完整 typed output 验证/序列化退出，按原版时间除以候选时间；每个新进程输入类 6 对 AB/BA，热态 8 对，换核 8 组 ABBA/BAAB。锁定门槛为新进程至少 5/6 胜、热态与换核各至少 7/8 胜；三档中位比至少 1.05、节时至少 3%，相反执行顺序各自中位比大于 1；新进程和换核还须满足每臂 RSS 4 GiB 与逐对 1.5×+128 MiB 上限。

- **合成留出：** 新进程 1.334×、6/6 胜（AB 1.398×，BA 1.291×）；热态 1.555×、8/8 胜；换核 1.313×、8/8 胜（ABBA 1.311×，BAAB 1.315×）。三档均复算过门槛，RSS 与逐对余量门槛（新进程/换核）均过。
- **合成 caller：** 新进程 1.287×、6/6 胜（AB 1.353×，BA 1.243×）；热态 1.582×、8/8 胜；换核 1.270×、8/8 胜（ABBA 1.252×，BAAB 1.280×）。三档均复算过门槛，RSS 与逐对余量门槛（新进程/换核）均过。
- **本评审新种子 caller：** 全新调用者检查：seed 82120265（不是封存留出种子），strict_equal，baseline/candidate 分支 baseline:baseline / fixed:fast；两臂均 1,993,258 bytes，摘要相同（b12d48eebbf6217e…），cmp=0。
- 数字由原始逐对记录复算，AB/BA 与 ABBA/BAAB 分组中位数、胜数、节时率、RSS 和精确输出门槛见 `recalculated.tsv`；对应原始行和原表 SHA 见 `pair-evidence.tsv`。本复算与 `engine/joint/v3/joint.tsv` 记载一致。

## 科学保真、强对照与适用边界

- **通过范围：** Squidpy 1.6.5, single main thread, in-memory AnnData/CSR, complete string categories (2..64), safe count range, supported copy=True/False and native warning source. Only the two synthetic scopes.
- **输出检查：** Caller performs copy=False write then reads labeled matrices from AnnData.uns; strict output includes state and layout. Existing warning/filter evidence is 60/60; this review did not rerun all permutations. Public embryo splits are same specimen technical checks, not independent biological replication.
- **较强对照/负例：** Full cold process vs native passes, but the stronger C/H mechanism comparison failed cold full-process gate (0.991x on public embryo scope; 1.018x on a synthetic graph), while warm calls passed. C/H ownership differs from native/H (NumPy-owned versus Numba _MemInfo), so it is not a drop-in ownership-equivalent baseline. Do not claim standalone new-counter cold speedup.
- **必须保留的回退：** Delegate alternate keys, unsupported objects/shapes/version, library_key, custom warning hooks, non-main thread, nested call, progress/parallel or unsupported options to native. No concurrent writes or arbitrary third-party patch guarantee.


## 独立性与限制

候选原始记录将开发 Agent 记为 GPT-6.3 Astra / medium；本评审由 Codex GPT-6 Luna xhigh 独立执行，未参与候选选择、实现、阈值设置或冻结。独立复算按 `pair-evidence.tsv` 的原始逐对 `a_ns/b_ns` 完成，另以新种子做了一个 caller 端功能复核；旧独立批次只作为已归档证据单列，未合并成新复测次数。只审本报告明列的库版本、输入域、主线程条件与回退；不推断生物学效应、其他库版本、硬件、并行或全工作流收益。没有人类维护者或用户审批被虚构为已发生。
