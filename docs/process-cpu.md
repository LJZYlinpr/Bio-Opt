# 显式监测短 CPU 任务

这是 Linux 诊断原型。安装在本地文件系统时，可在短 CPU 任务上减少完整主机观测的干扰。命令示例如下。

```bash
CUDA_VISIBLE_DEVICES='' BIOOPT_WATCH_DEVICE_MODE=process-cpu \
  python3 -m bioopt run --out sample --threads 1 -- python3 workload.py
```

同样可用于 benchmark。除非明确设置 process-cpu，否则原有 auto 与 cpu 逻辑和默认 0.5 秒保持不变。新模式要求目标环境已显式将 CUDA_VISIBLE_DEVICES 设为空，程序不替用户设置它。默认周期 40 ms，可设 BIOOPT_WATCH_INTERVAL_SECONDS，要求有限、至少 1 ms 且低于 Python 的线程等待上界。--no-monitor 关闭后不检查这些选项。不查询 GPU、显存、TCP、系统负载、NFS 或物理设备，设备共享状态未知。主动跳过不能推出程序没有使用相关资源。

## 看回执

查看 run.json 的 resources。diagnostic_only 表示仅记录进程级诊断，即使日志存在也须检查每个指标。若启动失败或身份无法确认，可能只有 diagnostic_unavailable。写入失败为 diagnostic_partial，观察线程无法及时结束则为 diagnostic_abandoned。root 只汇总启动的进程。原生 JSONL 文件以 .process.jsonl 结尾，每行列出一次遍历取得的进程，最后另记 wait4_return 边界，空退出行没有指标。时间为相对启动的单调时钟秒。执行器仍单独提供 wait4_usage。旧版 watch-report 不读取这种新日志。

- cpu_ticks 为用户态与系统态累计时钟 tick，相邻合格观测的 observed_delta 除以 clock_ticks_hz 转成观测 CPU 秒。tick 有量化误差。wait4 是另一种口径，可能包含已回收后代。
- rss、pss 来自 smaps_rollup，转换为字节。stat_rss 是 stat 另行给出的粗粒度 RSS，不混用。sampled_peak_bytes 是实际样点最大值。RSS、PSS 和受启动器高水位影响的 wait4 最大 RSS 不能互相替代。
- read_bytes 与 write_bytes 来自 Linux 进程 I/O 记账，rchar 与 wchar 为逻辑字节。可含已等待子进程的 I/O，不提供物理设备归属、缓存命中率或网络吞吐。计数器回退的区段不计入差值。
- points 和 pairs 表示有效观察数与相邻合格区段数。covered_s 只累加前次读取结束至下次读取开始的间距。超过 1.75 个采样周期、有缺值、身份变化或计数回退的区段剔除。未覆盖时长包括读取本身、首尾和内部缺口。没有观测值返回 null，实测差值为零只表示对应区段。issues 记录不可读、跳点和扫描上限。
- 后代按 /proc/PID/task/TID/children 递归发现，逐次核对父 PID、UID 和启动 tick，使用已打开的 proc 目录描述符，在解释器支持时还检查 pidfd。短命、重挂父级、权限变化或扫描间隙的任务可能漏掉。每轮最多处理 64 个进程，每进程最多检查 64 个线程，深度不超过 8，任务最多 4096 帧。逐进程读取并非同步快照，不能把各行相加作为进程树总量。
- 工作线程在启动后尽快采样，过期跳点。主进程回收目标后发停止事件，等待观察线程至多 0.2 秒。线程超时时不生成伪退出记录，遇阻塞可能暂时存活。日志序列化、文件系统写入、模块装载等另计完整返回开销，0.2 秒不约束这些阶段。若执行器突然终止，内存中的时间线可能丢失。

此模式未生成传统全局观测摘要。AO 仍按原门槛将观测视为不足，不能据此放行运行时间优化、资源硬上限或 GPU 用量。需要完整观测时选择适用的原模式。将模块放在网络文件系统会显著增加首次启动及读取开销，建议将程序代码与临时日志部署在本地再度量。
