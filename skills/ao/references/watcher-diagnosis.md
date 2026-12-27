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
