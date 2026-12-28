# 五项 Silver 独立评审与功能复放

本目录只为本轮五个新题提供复放包、摘要和评审材料，不涵盖本 campaign 其余封存题。五个结果均由独立评测者 Codex GPT-6 Luna xhigh 于 2026-12-28 范围受限批准；每题报告、复算 TSV、决定和 source-copy 映射见 [`review/README.md`](review/README.md)。批准仅适用于各题报告列明的软件版本、输入域和回退条件，不扩大为一般负载或全流程提速。

| ID | 本地记录 | 范围摘要 |
| --- | --- | --- |
| I01 | [Bioframe strand-point-count-coverage](../../../silver/bioframe/ljzylinpr/strand-point-count-coverage/README.md) | 两组合成高容量请求过门槛；GENCODE 四列为 1.069×、4/6，未过门槛；带额外元数据的九列回退，筛选后 native coverage 为 0.965×、2/6。 |
| N02 | [SciPy repeated-radius-annuli](../../../silver/scipy/ljzylinpr/repeated-radius-annuli/README.md) | 四半径精确查询；只在无可复用中心 ID、重复可由前 4096 行提示的两类合成请求适用。固定 `np.unique` 对照未证明稳定新进程收益，PBMC 全回退。 |
| D03 | [scikit-bio threshold-overlap-bray-curtis](../../../silver/scikit-bio/ljzylinpr/threshold-overlap-bray-curtis/README.md) | 两种登记的高维稀疏非负整数矩阵；集中列负例和真实小表回退保留。 |
| R02 | [Scanpy doubled-rank-histogram](../../../silver/scanpy/ljzylinpr/doubled-rank-histogram/README.md) | 固定 Scanpy 1.10.2 主线程 Wilcoxon 条件；保留警告和稠密 C/H 的边界。 |
| SqR2 | [Squidpy directed-csr-counter](../../../silver/squidpy/ljzylinpr/directed-csr-counter/README.md) | 两组单核合成负载相对原生过门槛；冷态 C/H 增量对照未过。 |

`five-v1.zip` 是原样验证包，SHA-256 在 `SHA256SUMS`。从本目录运行：

```sh
sha256sum -c SHA256SUMS
BIOOPT_REPLAY_DIR=$(mktemp -d)
unzip -q five-v1.zip -d "$BIOOPT_REPLAY_DIR"
cd "$BIOOPT_REPLAY_DIR/bioopt-five"
sha256sum -c SHA256SUMS
```

包内包含候选代码、调用者、冻结清单、严格功能复放脚本和直接依赖版本表；不包含第三方依赖、编译扩展、样本数据或封存留出种子。依赖须在隔离 Python 环境中按包内 `requirements.txt` 准备。`small` 和 `caller` 命令见各题 README；复放验证功能，不重算历史速度。
