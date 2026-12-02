# 单任务资源监控

BioOpt 在 Linux 上自动监控它启动的工作负载。任务范围用该命令的 PID 和它的子进程定义，同账号下的其他作业可以继续运行。外部已启动的任务可用 [watch_user.py](../tools/watch_user.py) 挂载监控。

## 从 BioOpt 启动

单独启动重建或其他任务时，把完整命令放在 `--` 之后。从仓库根目录运行以下命令。未安装 BioOpt 时，可用 `PYTHONPATH=src python3 -m bioopt` 替换 `bioopt`。

```bash
bioopt run --out runs/watch-demo -- sleep 3
bioopt run --out runs/new-task -- python3 /path/to/controller.py
bioopt benchmark task.json --candidate candidate.json --out runs/new-comparison
```

单任务目录保存 `task.log`、`task.resources.jsonl`、`task.monitor.log` 和 `run.json`。成对评测为 baseline 和 candidate 各留一份 `*.resources.jsonl`，并在各自的 receipt 条目里记录监控状态和路径。监控随运行结束而停，最后清理监控器的时间在命令计时之外。

资源采集为旁路，命令太短时可能来不及产生采样，receipt 会标记 `no_samples`。监控无法启动时，命令仍按自身退出状态记录。两种启动方式都可用 `--no-monitor` 做关闭采样的对照。直接从安装包启动监控器也可用 `python3 -m bioopt.monitor`。

## 监控已经启动的任务

目标 PID 选任务控制器，例如生成各层并启动合并进程的 Python 调度器。把下面两项换成你的 PID 和本轮空日志路径。在终端运行会显示实时界面，同时写入 JSONL。

```bash
task_pid=12345
run_dir=/path/to/this-run
mkdir -p "$run_dir"
python3 tools/watch_user.py \
    --pid "$task_pid" --interval 0.5 --until-exit \
    --log "$run_dir/resources.jsonl"
```

默认监控当前 Linux 账号，可用 `--user` 选择账号。方向键翻页，`t` 切换线程列表，`q` 退出监视器。`--until-exit` 会在选中的进程树结束时记录最后一帧并退出。可重复传入 `--pid`，用于一项任务的多个独立根进程。移除 `--until-exit` 可持续观察。`--once` 输出一个带增量的样本，`--count 5` 输出五帧。

## 随新任务启动

每次使用新运行目录。长任务的入口应当是持有完整工作进程树的控制器。把示例命令替换为真实入口，保持控制器运行到合并、写盘等最后一步结束。如果控制器提供开始信号，可以让它等第一帧采样落盘再派发工作。

```bash
run_dir=/path/to/new-run
mkdir -p "$run_dir"
python3 /path/to/controller.py > "$run_dir/task.log" 2>&1 &
task_pid=$!
python3 tools/watch_user.py \
    --pid "$task_pid" --interval 0.5 --until-exit \
    --log "$run_dir/resources.jsonl" >/dev/null 2>"$run_dir/monitor.err" &
monitor_pid=$!
wait "$task_pid"
task_status=$?
wait "$monitor_pid"
printf 'Task exit status %s\n' "$task_status"
```

没有可靠根 PID 时，可用 `--project /path/to/project` 发现工作目录、可执行文件或脚本属于该目录的进程。多个任务共用目录时用 `--pid`。已观测到的后代换了父进程仍会被跟踪。启动和退出都发生在两帧之间的短进程可能漏采。`--log` 使用追加写入。

## 指标归属

| 资源 | 任务级 JSONL 字段 | 读取方式 |
|---|---|---|
| CPU | `cpu.tracked_core_equivalents`、`processes`、`active_threads` | 100% 相当于一个逻辑核，线程表用于拆解进程负载 |
| RAM | `memory.tracked_observed_pss_bytes` | `smaps_rollup` 中可读取的 PSS 求和，分摊共享页 |
| GPU | `gpus[].tracked_vram_mib`、`gpus[].processes` | 逐 PID 显存和 SM 活动。`gpu_pct` 对应整张卡 |
| 磁盘 I/O | `io.tracked_observed_read_Bps`、`io.tracked_observed_write_Bps` | 按 `/proc/<pid>/task/<tid>/io` 的线程增量汇总到进程，避开父进程回收子进程时的重复计数。`tracked_io_processes` 表示有可计算增量的进程数 |
| TCP | `network.tracked_tcp_rx_Bps_estimate`、`network.tracked_tcp_tx_Bps_estimate` | 从任务可见 FD 关联 `ss` 中已建立的 TCP 连接，按连接去重。结合 `tracked_tcp_fd_observed_processes` 和 `tracked_tcp_connections` 看覆盖 |

任务 I/O 需要在相邻两帧观测到同一线程。短线程和退出前最后一段的 I/O 可能漏采。任务范围内的账号级 `user_observed_*` 使用进程原始计数，因此可能包含父进程回收子进程时产生的尖峰。整机块设备吞吐使用独立计数。任务图优先用 `tracked_*` 字段，整卡与整机曲线写明归属。

0.5 秒是目标刷新间隔，`interval_seconds` 记录实测间隔。逐 PID 的 GPU 活动通过 `nvidia-smi pmon` 异步采集，通常约每秒更新，缺测显示为 `--`。TCP 只覆盖可见的已建立连接，连接在两帧间建立又关闭时可能漏掉。监控器主体用 Python 标准库。GPU 与 TCP 分别依赖 `nvidia-smi` 和 `ss` 的本机可用性。
