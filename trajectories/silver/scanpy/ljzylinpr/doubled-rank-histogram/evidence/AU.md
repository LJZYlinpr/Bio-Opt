# R02 正确性修复 R2

本次依据 4×3 长度不变的常量列例，见 reproducer.py 和 reproducer.log。v2 在 R02.py 第 53 行发出 RuntimeWarning，Scanpy 1.10.2 位于 tools/_rank_genes_groups.py 第 358 行。按模块或该行过滤为 error，原版只留下 de.params，旧版已写完整结果。旧记录保留，不拿旧速度证明新版本。登记和资格见 R02.repair.json 和 engine/R2/accepted/R02.json。

上游 _ranks 自第 45 行按块排序并生成秩帧，_tiecorrect 第 83 行以浮点立方和为每列生成校正量。_RankGenes.wilcoxon 第 277 行起在 rest 分支为每组重复同一秩块校正，在第 358 行进行标准化。新入口保留此代码对象和上游计算顺序，局部命名空间绑定一份按秩对象身份缓存的 _correction。校正逻辑沿用 v2 的两倍秩计数和原宽度零填充，超界或非有限值回上游。trace.log 在 84×37 三组输入中实测原方法 3 次 _tiecorrect，候选 3 次 cached、1 次 _correction，含 NaN 时调用 1 次原 _tiecorrect。该日志只作 Python 调用证据，生成器每次恢复也有 call。

仅 CPython 3.10.16、Scanpy 1.10.2、导入时原生模块、单线程无外部修改警告配置或并发改同一对象的公开关键字路径在范围内。已有 registry 共享，首次 CPython 实际创建后才在 yield、异常与最外层 finally 进行 setdefault，同名现有对象优先。无警告不提前创建。非主线程、自定义 showwarning 或非标准警告接收器、NumPy 自定义 errcall、指定参考组、旧别名及非适用选项均走公共 API。不能承诺任意重写私有警告内部实现、traceback 的全部栈帧、日志调用栈、其他版本或并发写入过滤器。无全局方法替换，无永久缓存。

warning_tests.py 的 11 种策略 × copy 两值 × 三种同版本或混版本顺序共 66 组，比较异常类型、消息、上游帧、部分写入、来源文件与行号、注册键、随机状态、输入和后续消费。自定义 showwarning 主动重入原生，另两工作线程 4 次仅执行回退。clean 例未生成 registry。该环境中 default 下 3 次调用有 6 条警告，两臂一致，未强求去重成 1 条。consumer.py 另在 28 条开发对照使用真正的 sc.tl.rank_genes_groups 原入口，包含有无复本、稀疏、NaN、mask、层、raw、非标准关键词、拒绝项。消费 sc.get.rank_genes_groups_df 后筛正分值的头部基因，回到矩阵做列和，是筛选下游表达子矩阵的真实数据依赖。成功和失败均比较返回、输入和完整结果。

BENCH_PATH fast 表示分派进入局部核心，参数异常可能先于校正，非有限秩可能内部调用上游，不等于一定命中校正或加速。旧入口的 Paul/PBMC 结果不可转用。独立调用者与留出仅按登记实现，未自行执行。au-complete 同哈希人工补审，初始空缺原样留在 dev/initial/start/au。
