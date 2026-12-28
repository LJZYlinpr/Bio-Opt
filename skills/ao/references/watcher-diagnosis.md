# Watcher 观测与定位

```sh
python3 scripts/ao.py engine run --threads 4 --workdir WORK --out NEW -- python3 run.py
python3 scripts/ao.py diagnose NEW/task.resources.summary.json
python3 scripts/ao.py engine watch-report RAW.jsonl --stages STAGES.jsonl --out REPORT.json
```

使用 `from bioopt.watch import stage` 与 `with stage("init"):` 包裹边界。源码版把仓库的 src 目录、离线版把 AO 的 scripts 目录加入目标进程的 PYTHONPATH。可选 `cuda=True` 只对当前 PyTorch 设备做分配器快照。已有时钟可直接给出 name、start、end 的 Unix 秒数组。异步操作用 CUDA event 或受控短窗口追踪确认，正式计时移除深度剖析。

| 观测 | 优先核查 |
|---|---|
| CPU 核数、可运行队列等待、线程状态、亲和性 | 单线程热点、线程超配、序列化与等待 |
| GPU 板卡利用率、功耗、PID SM 采样和同卡进程 | 区分主机提交空档、拷贝、启动开销与核函数成本 |
| 显存峰值及分配器快照 | 缓存和碎片、并存张量、批大小与峰值发生阶段 |
| PSS、主次缺页 | 复制、重复加载、工作集与分块 |
| 逻辑读写、存储读写、队列与 IOPS | 页缓存、管道、压缩、随机访问和文件布局 |
| 可见 TCP、RTT、重传、主机 NFS | 重复传输、预取和访问位置。无连接不能推出零网络流量 |

每次诊断只选一个版本的一次运行。多轮日志以父窗口和 `父窗口/阶段名` 组织。AO 以各窗口内独占的主机秒数排序，重叠的区间不重复计入。嵌套计时建议选择同一层级。独占秒数仅用于筛查，阶段时间归到具体函数仍需函数计时或剖析证据。短窗口、缺测和共享 GPU 需重测。原始 Watch 标志与各指标 covered_s 保留在报告中。

## 短任务与 CPU 模式

默认 auto 仍观察 GPU 和显存，目标间隔 0.5 秒。只在确认被测任务为 CPU 任务且接受 GPU、显存缺测时显式切换。以下在解压后的技能根目录运行，将 NEW-CPU 换成未使用的目录。

```sh
CUDA_VISIBLE_DEVICES='' BIOOPT_WATCH_DEVICE_MODE=cpu BIOOPT_WATCH_INTERVAL_SECONDS=0.1 \
  python3 scripts/ao.py engine run --threads 1 --out NEW-CPU -- python3 -c 'import time; time.sleep(1)'
```

CPU 模式要求被测命令环境显式设 CUDA_VISIBLE_DEVICES 为空，不保证程序从未用 GPU。设置的采样间隔须有限且至少为 0.001 秒，并低于平台定时器上限。短间隔可能扰动运行，另用同条件 --no-monitor 对照。示例只验证采样，不能用作速度证据。

在 NEW-CPU/run.json 查看 resources.device_mode、gpu_query_frames 和 gpu_vram_observation。skipped_cpu 表示主动跳过，缺工具、查询失败和没有可归属设备分别记录。缺测项不得填零或据此通过资源上限。execution_window 的首尾缺口和各指标 covered_s 描述实际覆盖。wait4_usage 给出生命周期 CPU 秒、记账块和峰值，可能包含已回收后代且受启动器历史峰值影响。不能把记账块当作网络或实际有效字节，也不能用它填补缺失样本。默认评测仍使用原汇总与门槛。


## 短进程诊断

Linux 上确认只需观察目标进程时，可显式使用 process-cpu。默认周期 40 ms，与 auto、cpu 的 0.5 秒分开。解压后在技能根目录执行，输出须用新目录。

```sh
CUDA_VISIBLE_DEVICES='' BIOOPT_WATCH_DEVICE_MODE=process-cpu \
  python3 scripts/ao.py engine run --threads 1 --out NEW-PROCESS -- python3 -c 'print(sum(i*i for i in range(3000000)))'
```

看 NEW-PROCESS/run.json 的 resources.status、issues 和 root。diagnostic_only 仅描述模式，不能保证有样本。points 为 0 时没有样点，pairs 为 0 时没有可用区段。查看 covered_s、unsampled_s 和 sampled_peak_bytes。采样权限不足、进程退出过快、已有同名日志和观察线程超时都会限制证据。只有正常写出的本轮 .process.jsonl 才适合逐帧检查。不要读取目录里上一次遗留的文件来补缺。

只汇总根进程。遍历后代可能遗漏短命或已重挂进程，最多 64 个进程、每进程 64 个线程、深度 8、4096 帧。不能把各进程相加当作整机峰值。GPU、显存、网络、设备争用和主机资源均缺测。该模式不产生完整的 watch-report 观测，不能用来满足 AO 的资源目标、硬上限或通过速度评审。正式评审须另采完整观测。
