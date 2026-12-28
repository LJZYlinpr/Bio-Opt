# SqR2 局部计数器的源审查

## 目标与基线

问题来自已复现错误。旧版 48e0f1e1 的 repaired.py:105 在自身模块计算标准分，导致原本由 squidpy.gr._nhood 触发的按模块或按行号过滤失效。4 节点、两类的完全有向图产生全零方差，旧版在原生会报错的策略下仍返回。见 reproducer.py、reproducer.log 和独立登记回执。修复入口在 nhood_R2.py，官方对照为 Squidpy 1.6.5 的 squidpy/gr/_nhood.py，文件 SHA256 f97447141dbe9a2280417d4c97a00d0bcac184bde432dc7f5c90fb9af1660f34。旧实现只作为故障证据。计时对照直接运行原包。

## 受审查调用路径

1. 官方 _nhood.py:122–171 根据 AnnData、分类键和连接键检查 obs 分类、obsp 图及正置换次数。gr/_utils.py 的 _assert_categorical_obs:142、_assert_connectivity_key:150、_assert_positive:186 各自保留原异常路径。类别映射顺序取自 pandas categories，空类别保留。_pkg_constants.py:204 将缺省连接键解释为 spatial_connectivities。_nhood.py:172–182 按原生方式转成 uint32 索引、行指针和标签代码。边仅按结构计数，显式零、重复条目、自环也各计一次。不得稠密化、对称化或去重。
2. 官方 _create_function:68–116 在首次遇到类别数和并行参数时生成函数并编译，后续复用模块全局。模板 _nhood.py:35–65 先建 n×k 的 uint32 数组累计邻接，随后按行标签再收集为 k×k 计数表。观察值一次、每轮置换一次。少于两个类别会原生报错。新路径 _directed_counts 直接建 k×k 表，边的增量按行再按存储顺序加到同一 uint32 目标。入选请求 n 和边总数小于 2^32，计数不会越界。@lru_cache 仅存储代码调度器，按调用创建闭包捕获当前 k。输出每次新分配，存储类型、顺序和写权限另核对。
3. _nhood.py:184–202 保留官方 parallelize。squidpy/_utils.py:165–217 按 n_jobs 分派、决定是否生成队列，连接 _nhood_enrichment_helper:417。锁定快路径只有 n_jobs=1、show_progress_bar=False、默认 backend、无 library_key。上游 _nhood_enrichment_helper 复制标签，以 seed 加首置换索引初始化 RandomState，逐次原地打乱并填入浮点三维表。绝不通过复用上一次打乱的计数省略计算。分组置换、并行、进度和其他复杂参数走上游。
4. _nhood.py:202 的总体标准差、按项相减除法及 204–213 返回和写入保持上游原码。copy=False 经 gr/_utils.py:201 将结果写入 uns 并记录日志，浮点除法异常发生在写入前。临时命名空间保留同一 __name__ 和原函数 code，唯一替换的计算绑定是 _create_function。已有警告 registry 与上游共享，第一次新建的 registry 即使在升错时也由 finally 交回。没有修改原库方法、警告筛选或 NumPy 策略。非主线程、当前线程重入、已识别自定义展示/浮点回调、版本或文件不匹配时调用原生。假定合法输入、标准 Python 模块加载方式及无并发修改，不能保证任意运行期猴子补丁、恶意重入或无效内存状态。
5. 观察上游 _nhood.py:218–415 中央性和 interaction_matrix 函数均未参与本次求解。未审计 Squidpy 全库、Numba 原生二进制或第三方线程后端。索引器仅扫描本次独立工作负载单文件，au-source 内容与提交文件同摘要，17 个模块和函数条目均单独填写于 au-complete/reviews.json。最初自动 AU 留有 pending，补核结果独立保存。FC 默认跟踪的是基线，候选实际命中以 BENCH_PATH 复核。

## 优先级与停止条件

最高优先级为保持原生警告行为。先执行四点全连反例，要求原生模块与行号、异常、重复调用、写入和输出全部相符。第二优先级为仅替换计数工厂的同一版本冷启动与热态测量，任何一臂的位模式、状态不符均不能转成合格结论。不同类别数下首次编译与重复调用费用差异很大，须分列真实完整新进程与常驻进程。暂不实施第三个设想即更换置换表的在线算法，原生均值和标准差归约次序将改变，缺乏位级保真依据。调用者和留出不参与本组选择。
