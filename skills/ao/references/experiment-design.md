# 配对实验与预算

仅对用户授权、已审查的可执行命令使用 trial。它复用 BioOpt benchmark，在当前 Linux 配额中启动本地进程。隔离、验证器保护与硬件配额由外部评测环境提供。跨用户或不可信候选应交给已有的独立评测环境。

使用[配对命令说明](benchmark.md)中的版本化拆分形式。task.json 由评测方持有，candidate.json 仅提供候选命令。一个可运行的任务结构如下，替换输入、固定哈希和入口后使用。

```json
{
  "schema_version": "1.0", "case_id": "lookup",
  "baseline_revision": "pinned-revision",
  "claim_scope": "fresh process through writing result.bin",
  "equivalence_contract": "exact bytes and order",
  "input_sha256": {},
  "baseline": ["python3", "baseline.py", "{output}/result.bin"],
  "validate": ["cmp", "{baseline}/result.bin", "{candidate}/result.bin"],
  "threads": 2, "timeout_seconds": 120, "warmups": 1, "repeats": 4
}
```

```json
{
  "schema_version": "1.0", "case_id": "lookup", "candidate_id": "reuse-v1",
  "revision": "candidate-revision", "candidate": ["python3", "candidate.py", "{output}/result.bin"]
}
```

若有外部输入，在 input_sha256 中列入所有受控文件和正确摘要。把原始命令、补丁和环境固定在可复现位置。先按预算选定 policy.json，例如下列为四次候选尝试，每个候选的测量次数由 task 决定。

```json
{"attempts":4,"objective":"wall_s","min_gain_pct":3,"caps":{"pss_mib":8192},"pareto":["cpu_core_s"]}
```

```sh
python3 scripts/ao.py trial --task task.json --candidate candidate.json --policy policy.json \
  --campaign DIR --workdir WORK --hypothesis-id ID --change "reuse the neighbor table"
python3 scripts/ao.py history --campaign DIR
python3 scripts/ao.py evaluate DIR/attempt-00001/measure/receipt.json --policy policy.json
```

使用 plan 中的 hypothesis_id 和唯一 candidate_id。新目录由 trial 创建。task、workdir、policy 和资源配置冻结，脚本每个 trial 只运行一项候选。宿主负责实施后续补丁、控制总时限和费用，禁止通过另开目录绕过预算。失败也占一次。plan 的 budget 是相对小试成本，不等同于 trial 的尝试次数。保留完整实验目录，回执中的摘要路径指向评测机器。

- 可选指标为 wall_s、cpu_core_s、gpu_board_busy_s、pss_mib、vram_mib、io_mib、tcp_mib，均以低为优。板卡忙碌秒是各卡利用率积分和，显存峰值取单卡最大值，I/O 和 TCP 为收发或读写合计。非墙钟指标要求对应计数至少覆盖九成采样窗，采样上限不能替代操作系统硬限制。
- 每个正式对子先验收，再检查上限。两种顺序均要出现。按每对节省百分比的中位数筛选，并要求多数对子有收益。默认 min_gain_pct 为 0，实际阈值结合基线噪声制定。任务自身的 minimum_paired_speedup 仍生效。必要指标准确性不足时补测。Pareto 集合仅在同一配置且所选指标齐全的待复核候选中计算。
- 退出码 0 表示 review，需独立复核。2 表示 defer，3 表示 reject。调用参数错误也可能返回 2，以 decision.json 和 stderr 区分。只有查看本地记录、脚本帮助等非评测操作时，0 表示命令成功。输出均为建议，不能直接替换基线。
