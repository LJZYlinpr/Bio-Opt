# 私人验收与投稿

使用 `python3 scripts/ao.py`，或安装后的 `bioopt`，后接相同子命令。

1. `accept DIR/attempt-00001 --condition "核验过的输入规模、精度与失效边界" --confirm` 只用于用户明确确认的结果。默认来源是 Agent，专家主导时加 `--origin expert`。接受前复查固定任务、回执摘要、验证器状态、预算策略和重复对照。旧版无摘要的实验需重新验证。私人记录保存机制、条件、版本、指标和证据位置。保留原始目录与补丁以便复查。
2. `memory` 查看个人条目。默认存于 `$XDG_DATA_HOME/bioopt/memory` 或 `~/.local/share/bioopt/memory`。可用绝对路径 `BIOOPT_MEMORY_DIR` 隔离项目。AO 后续按机制检索，标为 personal。个人记录和实验目录可能含内部信息，不得直接分享。
3. 默认不投稿。用户愿意贡献时单独拟定 public.json，只用审核后可公开的文字。必填 method、submitter、topic、workload、scope、contract、signal、change、condition、baseline_revision、candidate_revision。前三项用小写英文数字和连字符。Agent 主导的 Silver 另填 model、harness、config_revision、budget、human_intervention。全部字段为非空字符串。专家主导走 Gold。
4. `contribute ID --public public.json --out DIR` 在本机新建待审草稿，自动带入的仅有指标名、数值和节省比例。审核这些数字和所有手填文本，补齐有权公开的源码、失败案例及依据。命令不会联网。通过仓库的草稿检查后按用户的授权提交 PR。Gold 需要人工审核，Silver 需要独立于生成者的评测。禁止自行批准。
