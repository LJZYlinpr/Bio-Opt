# 短任务的可选 CPU 观测模式

BioOpt 默认仍以 0.5 秒为目标间隔查询 CPU、内存、磁盘、TCP 与 GPU。确定被测程序为 CPU 任务且愿意放弃 GPU 与显存观测时，可在启动前显式设置环境。

```bash
CUDA_VISIBLE_DEVICES='' BIOOPT_WATCH_DEVICE_MODE=cpu \
  BIOOPT_WATCH_INTERVAL_SECONDS=0.5 python3 -m bioopt run --out new-run -- python3 application.py
```

同样适用于 benchmark。CPU 模式要求命令环境中 CUDA_VISIBLE_DEVICES 显式为空。BioOpt 不改它，不改变 PATH，不向应用注入库，也不声明设备不存在或一定没有被使用。只要未设置模式或使用 auto，观察器仍尝试查询 GPU。将间隔设短可能使被测进程与观察器抢占同一核，应在相同条件下对照 --no-monitor，避免根据日志帧数推断速度。间隔以秒计，必须有限且至少 1 ms，低于 Python 平台定时器上限。日志时间戳精度为毫秒。极短间隔未必达到，超时会跳过计划采样点。关闭观察器时不检查两个采样选项。

进程成功启动后，回执在原有 elapsed_seconds、peak_rss_kib 和退出状态之外新增 wait4_usage。它记录被等待进程的用户态和系统态 CPU 秒、Linux 输入输出记账块数（每单位512字节）及高水位 KiB。可能包含已被工作进程回收的后代，遗漏仍存活或脱离的后代，排除同级观察器。CPU 秒是进程生命期累计量。块数无法表示文件有效字节、NFS 网络流量或特定物理设备吞吐。启动器的历史峰值甚至可能在释放内存后继续影响子进程高水位。launcher_peak_before_spawn_kib 用于标注风险，不能直接扣除。脚本套壳不足以消除继承。树内进程同时驻留的内存峰值及分摊后的 PSS 仍需另看采样和可见性。

resources.device_mode 记录请求，未启动、无采样和部分完成沿用原状态。gpu_query_frames 逐类统计 skipped_cpu、tool_unavailable、query_failed、no_visible_boards、no_tracked_devices 和 queried。仅前者为主动跳过。驱动失败、不可见、没有可归因 PID 各有不同含义。即使有板级观测，也只能以同板其他可见进程作为共享证据；device_sharing 只报告 observed_shared 或 unknown。保留旧 gpu_query_missing 等保守标记，CPU 模式下用 gpu_vram_observation 区分主动跳过。空 gpu 和 vram 字典不代表零成本。

原 summary.total 仍是首末帧间的观察报告。新增 execution_window 用命令启动至 wait4 返回的实际壁钟边界重叠计算，提供 unsampled_head_s、unsampled_tail_s、observer_after_exit_s 和 wall_minus_monotonic_s。壁钟倒退时保留原始边界并省略无效窗口。退出帧、漏点、部分可见和边界估算沿用原规则。需逐指标查看 samples、covered_s、integral 与 peak，无法观测保留 null。采样为零只描述相应时间段和指标，不能推出任务无资源消耗。无可见 TCP 连接不能排除连接过短、UDP、RDMA 或内核 NFS。新字段只作诊断，AO 仍用旧口径和门槛，不用 wait4 补覆盖或硬上限。
