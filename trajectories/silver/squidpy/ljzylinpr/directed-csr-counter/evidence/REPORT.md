# Squidpy 邻域统计 R2 的兼容性与测量记录

锁定模块 73ffbb56eb28cd68e58e1db60d6f894ca006e27e78a5d871a926677ddd022edf。旧版、原生和本次修复分别保留。旧版 48e0f1e1… 将标准分除法移至自身文件，模块过滤会改变程序是否抛错。4 节点完全图见 reproducer.py 与 reproducer.log。在本机 Squidpy 1.6.5、CPython 3.10.16 与 NumPy 1.26.4 下修复保留原生函数和 helper，适用输入只替换私有命名空间的计数工厂。原模块计数器与入口保持原对象。Numba 直接统计有向边，保留重复条目、自环、显式零和类序；见 AU.md。

- 正式开发仅一次，dev/initial 含 A/A repeat 通过、源码扫描、检索、原生 FC 和 AO。FC 4 场景、两种子、16 组配对全部逐字节相同，4 场景均判为 no_clear_gain。原自动 AU 17 项 pending，au-complete 另册同摘要手审 17/17、零待核。FC 官方调用追踪只针对 baseline，10/16 函数自动触达；实际候选分支另有 BENCH_PATH、edges2.jsonl、mixed.jsonl 与真实调用证据。基线对候选的新进程 AO 4/4 更快，节省时间比例中位数 27.56%，决策 review，须独立复测。未领取正式等级。
- strict/fc.json、strict/trial.json 以相同开发源和真实 PYTHONHASHSEED 42、17 重放，旧摘要一致，BOPT-ARR-2 两臂严格相同。独立测试由另组负责，没有用独立输入进行筛选。
- edges2.py 32 项双臂检查覆盖原生 copy 两种模式、警告升错和反向豁免、默认、once、module、ignore、精确行号、图和 uns 状态、重复与显式零边、空类别、单类别、缺失、library、非法键和置换数、非主线程、k=65 等。自定义钩子与线程局部重入触发回退，故障后正常恢复。mixed.py 在纯原生顺序和交替顺序间对照，6 种过滤策略 × 5 组顺序相同；检查首次 registry 创建、异常后注册、默认去重、内容无警告时不创建。隔离测试进程会按测试协议清理自身警告注册表，修复模块本身不重置注册表。
- 初版 edges.py 顺序检查并行参数时首臂多一次 NumbaPerformanceWarning，原错误日志保留。parallel.py 在相同初始状态下用两个独立新进程验证，原生与回退都在首次生成并行模板出现相同警告，第二次均消失。输出摘要、状态、两次警告及来源完全对应。edges2.py 先独立记录编译再比较同缓存状态。所有并行参数仅测分派与原库兼容，NUMBA_NUM_THREADS=1。
- 真实公开数据组合另列 observed/REPORT.md。O/B 完整进程中位比 1.391（7/8），B/AB 为 0.995（3/8）。B 的冷态优势没有证实额外叠加投票也能让完整进程更快。热态解算两项分别有改善。真实用例的注释和图、输出、全部警告路径与行号及数值位都做了完整核验，数据只代表同一 embryo1 的技术复测。A 限于归档投票的外部打包协议，不能据此替换用户持有的完整 AnnotationResult。
