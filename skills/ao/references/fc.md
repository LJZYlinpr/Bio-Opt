---
name: fc
description: "BioOpt Feature Coverage. Use when asked to inventory a whole library, exercise tutorial and public API paths on synthetic fixtures, find missing scenarios and screen exact-output optimization candidates. 整库功能挖掘、合成测试、源码覆盖与加速初筛。"
---

# FC · 整库功能覆盖

从本 Skill 目录运行 `python3 scripts/ao.py fc`，或使用已安装的 `bioopt fc`。控制端使用 Linux 和 Python 3.10+，目标环境可不同。仅运行已审查的可信代码，适配器拥有当前用户权限。默认在源码之外准备全新目录。

## 先画出功能清单

固定上游版本，保留 README、教程、测试、命令行、包源码和依赖清单。以下命令中的路径需按目标仓库调整。

```sh
bioopt fc scan SRC --package src/mypkg --out scan
bioopt fc plan --scan scan --out todo.json
bioopt ao retrieve "sparse repeated lookup"
```

多包重复 `--package`。扫描复用 AU，无需导入目标库。对照 `inventory.json`、`au.json` 和教程原文，补查 unresolved、同名引用、动态分派、CLI、文档外链和扩展模块。名称命中只作线索。为每个用户可见流程、重要参数模式、共享热点、边缘输入写独立用例。登记缺依赖的入口。不要直接批量执行未知脚本。

先看 plan 的 definitions，按 parameters、caller_examples 和 mentions 确认输入来源。public_name 按命名规则识别，仍需核对实际导出。属性读写、内部函数和特殊方法优先通过调用者触发。script_only 标出常见主程序判断块下的定义，先审阅脚本的输入和副作用。空实现、声明和同名旧定义逐项复查，保留在原分母内。用新版重新扫描相同源码可补充旧清单缺失的分类。plan 只生成待办，适配器由宿主审阅后执行。

## 生成合成数据并实现适配器

宿主 Agent 根据接口要求编写可信 `adapter.py`。固定 seed，每次重新生成数据，保留行列名、类别顺序、稀疏格式、维度及依赖的元数据。先覆盖最小合法、重复值、缺失或空结果，再补有代表性的规模。用可独立检查的不变量和已知答案检验原版。错误分支单列，验证异常类型。禁止抹平差异或用模拟输出替代库函数。

```python
CASES = {
    "sorting": {"label": "排序与重复值", "features": ["sort_values"],
                "candidate": "在局部副本上排序"},
    "extra": {"label": "可选模块", "features": ["plugin"], "blocked": "缺少测试依赖"},
}

def run(case, variant, seed):
    import random
    from mypkg import sort_values
    rng = random.Random(seed)
    x = [rng.randrange(12) for _ in range(256)]
    y = sort_values(x.copy()) if variant == "baseline" else sorted(x)
    assert y == sorted(x)
    return {"input": x, "output": y}
```

将示例 API、候选及断言换成实际逻辑。省略 candidate 即只跑原版。每次调用有独立工作目录，同套件共享解释器，须恢复全局状态。返回有内容的标量、容器或 NumPy 数组。显式纳入索引、类型、排序、模型历史、关键副作用和文件内容。分别锁定适配器依赖文件。基准环境、外部数据、第三方版本、GPU 同步及子进程回收由宿主负责。

## 执行、回查和优化

```sh
bioopt fc run --scan scan --adapter adapter.py --python /path/to/python --out run1
bioopt fc report --scan scan run1 --out coverage.json
```

可重复传入 `--pin FILE`、`--case ID` 和 `--seed N`。默认种子为 42、113，每个先追踪原版并复测，再预热候选并交替 AB、BA。用偶数 `--pairs` 增加成对次数。默认开启 Watcher，`--timeout` 为整套秒数。中断后重用相同配置加 `--resume`。默认完成扫描即返回成功，CI 用 `--strict` 对已选失败或受阻用例返回 1。report 可合并多个不同名称且相同源码清单的目录。

复测时沿用原 case ID、输入、断言和输出范围。原版专测项以 reason 写明原因，候选必须有实际改动和可核查的命中条件。将复测保存到独立目录，每个 followup 目录需全部完成。新场景以普通目录传入。以下示例中 run2 只包含 run1 里原先仅跑原版的用例。

```sh
bioopt fc report --scan scan run1 --followup run2 --out merged.json
bioopt fc plan --scan scan run1 --followup run2 --out next.json
```

逐个 --followup 按顺序应用，每个 ID 需唯一匹配尚无候选的原用例。核对源码清单、全部种子和两次原版摘要，拒绝缺失和漂移。保留 replaced、prior_cases 备查。摘要相等无法证明输入和断言没有改变，仍要审查实际代码和环境。报告通过项时重新核对每次摘要、运行顺序、计时和加速判定。

按 counts 分别汇报 baseline_only、candidate_attempted、paired_exact、candidate_mismatch、candidate_error、baseline_error、blocked、unstable、untraced。候选尝试数与最终状态可能重叠。exact_pairs 是一致用例的计时对数。用例数、计时对数和源码定义数单独列出。never_observed 与 observed_without_pass 区分未追踪到与仅在未通过的用例中出现。

先看 pending、gaps、unseen_arguments 和状态。observed 只记录主进程追踪到的源码调用。verified 表示在通过用例中被调用，in_paired_case 表示在通过配对的用例中被调用。逐个查看用例真实返回值范围和未测分支。遇到 unstable、mismatch、错误或缺少追踪时先排查输入、随机状态、输出及环境。不要把调用数解释为整库行为已验证。

只有所有输出摘要逐次一致、每对都变快且配对倍数中位数至少 1.03 时标记 screen_gain。计时含适配器内部构造和断言，排除追踪轮、预热、外层哈希和解释器启动。按 Watcher 的有效观测窗与 AU 调用链排优先级，检索金银轨迹和失败记录，逐项修改后重跑受影响功能。再用 AO 的 start 和 trial 在新输入、独立进程、代表性规模复核。汇报完整范围、回退条件和未验证项，用户确认后才保存经验或另议投稿。

### 同时查看原版和候选的调用证据

解压 fc.skill 后进入 fc 目录，可运行 [适配器](../../fc/examples/paired/adapter.py) 和 [整数求和源码](../../fc/examples/paired/src/reduction.py)。示例中的输出路径应为新路径。源码仓库请改用已安装的 `bioopt fc`，示例目录为 skills/fc/examples/paired。

```sh
python3 scripts/ao.py fc scan examples/paired/src --package . --out scan-demo
python3 scripts/ao.py fc run --scan scan-demo --adapter examples/paired/adapter.py --seed 37 --seed 71 --no-monitor --strict --out run-demo
python3 scripts/ao.py fc report --scan scan-demo run-demo --out paired.json
```

在 paired.json 中查看 trace_comparison.cases。multiply 的 candidate_only 包含 dispatch 和 products，shared 含 consume。fallback 也进入 dispatch，但原算法 original 由两臂共同调用。baseline 没有候选，比较状态为 unknown。示例禁用监控，只检验功能和分支。进入函数不代表执行快路径。

- 旧 counts、functions、observed_modes 仍依原版统计。新回执 trace_version 和 digest_version 均为 2。worker_hashseed 记录工作进程入口的环境变量值。原版首轮 trace 与候选 warmup 采集 Python 调用，原版 repeat 和 AB、BA 配对关闭额外追踪。两次采样均不计入速度，trace_id 用于核对记录的一致性。
- 查看每个种子的 trace_calls、complete、observed、modes，并将其与实际分派标志对照。baseline_only 在比较字段中表示只有原版命中的函数集合，区别于无候选时的用例状态。candidate_hits 可包含失败前已经进入的函数。缺少候选、旧账、失败和任一采样未命中选区时比较为 unknown。跨线程、子进程和编译内核需要额外证据。
- NumPy 字符标量按原始 dtype、长度和字节比较，保留尾部 NUL，numpy_chars 记录出现次数。旧回执只按旧语义读取。跨版本 --followup 只允许从旧版单独基线到新记录，须逐种子完整匹配两份原版摘要，新记录不得含此类字符标量。旧摘要本身不能排除字符碰撞。若涉及字符或输入语义变化，请改用新版另建完整对照，保留原回执。

## 可选的双改动组合检查

只改一个算子时原命令照常使用。合并两种改动前，先读一遍可信的真实上游、下游和适配器代码。从源码仓库可用 examples/compose/adapter.py 练习。离线包按下列约定自备适配器。

```sh
bioopt fc compose --adapter ADAPTER.py --seed 17 --seed 23 --out NEW
```

对外部依赖文件可重复指定 `--pin FILE`。目标环境用 `--python PATH`，每个子进程的超时用 `--timeout 120`。适配器有当前用户权限。临时工作目录和新进程不能代替安全沙箱。请把实际可写文件放在工作目录中，不读写其他用户数据。

1. 声明 `FIELDS` 字典，`inputs`、`intermediate`、`final`、`effects`、`state` 各对应非空、无重复的字段名列表。用 `prepare(seed)` 创建独立上游输入，`inputs(case)` 返回全部约定输入字段。至少两个种子应产生不同输入。同一种子的各臂输入必须相同。
2. `observe()` 返回需要恢复的共享状态。明确观测随机状态、缓存内容和全局符号，避免将地址或当前时间混入结果。允许的原地行为、文件和其他副作用放到 `effects`。观测函数和验证器必须只读。
3. `run(case, arm, hit, fail)` 按 O、A、B、A+B 切换两处改动。在实际执行分支依次调用 `hit("A", "baseline")`、`hit("B", "fast")` 等。每个组件恰好记录一次，命中原版用 baseline，优化路径用 fast。根据指定版本猜测命中会使证据失效。保留真实消费者。正常返回含 intermediate、final、effects 的字典，各值均为对应字段字典。
4. 当 fail 非空，在两处实际分支命中后、必要清理之前调用 `fail()`，让异常按真实路径传播。用 `fault_effects(case)` 返回失败路径的 effects，与原版对照。每次异常后重跑 O 和受测臂。一次注入只覆盖该故障位置。
5. `validate(case, result)` 独立检验语义并明确返回 True。即使验证器漏报，程序也会比较完整的声明值。使用基本标量、列表、元组、字符串键字典或普通 NumPy 数组和标量。拆出对象列、结构字段、类别与掩码。普通 ndarray 默认比较 dtype、形状、步幅、可写性、所有权、C/F 连续标志和按逻辑 C 顺序提取的全部字节。直接返回数组，勿用复制、排序、转列表等方式抹平差异。跨字段共享、别名、底层对象类型和生命周期须额外显式观测，例如在 effects 中记录 np.shares_memory 的结果。

两次新进程反转种子顺序和 A、B 先后次序，分别运行原版自对照、单改动、组合、组合后原版、异输入交错及受控异常。Python 随机库在加载适配器前初始化为 0，自行固定其他随机库的初态。默认两个种子共 84 步。查看 NEW/compose.json 的逐步命中、摘要、首个差异和 worker 日志。退出码 0 的 verified_for_cases 仅涵盖已观测字段与测过的流程。未记录状态、未经调用的路径、强制回退和并发需要另验。缺证据、失败或未完成时返回非零。本命令不测性能，不授予等级，不写私人经验。

### 组合回执第 2 版

`bioopt-fc-compose-2` 会在正常返回和受控故障后分别重读同一个 `inputs(case)` 投影，与相同种子的对应 O 后态对齐。原版就地更新可以保留。检查器会再读一次投影，捕获验证器修改。输入、状态和故障观察函数必须只读、可重入且无外部副作用。不要在这些函数中更新缓存、清理现场或重置随机数。完整保留有意义的输入投影，避免返回不随底层对象变化的历史副本。副作用字段仍需单独覆盖外部文件、未投影属性和共享关系。

每个 intermediate 和 final 命名字段都应在至少一个种子上含实质值。仅空数组、空序列、空映射或其嵌套不算充分证据。零命中有明确语义时，同时提供命中与零命中样例，并在 validate 中验证两者。数字 0 和 False 都是实质值。Python 和 NumPy 的字符串、字节标量长度为 0 时不提供非空证据。尾部 NUL 计入长度，NumPy 字符标量还比较原始 dtype。

检查器保留紧邻的上一请求，核对下一次调用结束时可见的旧输入和返回值。需要复用可改写结果缓冲区的协议不适用于此稳定性要求。更早历史、无关缓存、短暂改写后还原、未返回的内部对象、跨字段别名和并发仍由可信适配器显式观测。至少提供两个种子。每个工作进程会保留每个种子原版的输入、后态、结果和故障快照，并额外持有上一请求及快照。内存随种子数和单例大小增长，建议使用小规模输入，按所有快照与原始对象的总大小预算内存，必要时分批。每批独立满足种子和非空见证要求。

## 警告、异常和部分写入

仅当调用者依赖警告或失败后状态时，额外运行受信行为例。解压 fc.skill 后从技能根目录执行，或在仓内 skills/fc 目录执行。示例使用 Python 标准库和两个固定种子。命令中的目录也可换为绝对路径。

```sh
python3 -I -B -S examples/warning-contract/failclosed.py
python3 -I -B -S examples/warning-contract/replay.py
```

先以两个新进程重复原版，再运行候选。每个策略内比较“原版、原版、原版”和“候选、候选、原版”。demo_same 是相同对照，其余八项必须检出预设差异。按模块或行号将警告升为异常时，警告文字相同仍可能改变后续写入。检查 first、by_policy、异常类型与参数、警告去重、输入和写入后态。接入 FC 的命令和边界见 fc 包内 examples/warning-contract/README.md。这里的时间只反映行为核验费用，不能用于速度筛选、过线或评级。真实调用需显式投影输出和副作用，未记录状态不在结论内。

## 可选的 NumPy 数组共享检查

调用者会改写返回数组时，值和步幅相同仍可能影响其他字段。先检查可信的[正例](../../fc/examples/alias/positive.py)与[反例](../../fc/examples/alias/negative.py)。从仓库的 `skills/fc` 或解压后的 `fc` 目录运行，当前 Python 需装 NumPy。每次使用新输出目录。

```sh
python3 scripts/ao.py fc compose --adapter examples/alias/positive.py --seed 17 --seed 23 --out NEW-ok
python3 examples/alias/verify.py positive NEW-ok/compose.json
python3 scripts/ao.py fc compose --adapter examples/alias/negative.py --seed 17 --seed 23 --out NEW-bad
python3 examples/alias/verify.py negative NEW-bad/compose.json
```

两例都显式选择 `ALIAS_HISTORY = 2`。每次都要运行[回执检查](../../fc/examples/alias/verify.py)，核对 `alias_contract.version=2`、`history_depth=2`、样例摘要及路径。正例应得 `verified_for_cases`。反例的 B 把独立缓冲区替换成输入视图，数值核验仍通过，关系检查以 `alias_relation` 拒绝，退出码为 1。请继续执行最后一条命令核对具体原因。旧版可能忽略 `ALIAS_PATHS` 或 `ALIAS_HISTORY` 后仍正常返回。缺字段、版本不符或深度不符时不得认定已完成所选检查。核对预期故障不表示适配器通过，更不自动获得评级。

适配器在 `ALIAS_PATHS` 中按 `inputs`、`intermediate`、`final`、`effects`、`fault_effects` 选择稳定的现场数组。路径使用字典键或非负序号，深度 1 至 16。正常声明至少两项且至少一项在输入之外。输入在调用前后各计一次，连同正常或故障输出共不超过 16 张。每次观测都应返回同一数组实例。临时新建视图也可能报 `alias_input_projection_changed`，只凭这一项无法认定校验函数进行了写操作。

按同种子原生行为比较同一对象、共同内存所有者、相对偏移、字节重叠和两个写入方向，允许调用内的原生共享。仅声明 `ALIAS_PATHS` 时默认深度为 1，要求相邻请求间的已声明数组完全独立。原生本来就复用缓冲区时需自定判据。未声明字段、更早请求和外部状态仍须另外检查。仅支持普通非对象 ndarray，基对象须可追至自行持有连续存储的 ndarray。深度 1 每步最多检查 397 对，含调用前 21、调用内 120 和相邻请求间 256 对。每对 `np.shares_memory` 限 256 单位工作量，无法判定时不通过。无此声明时沿用原有检查。

选择深度 2 时，当前请求还要与前两次请求的已声明数组分别独立，每步至多 653 对。检查上上次留下的原数组字节和布局，不核对旧容器后来是否改指向别处。保存两次请求时，逻辑字节和去重后的底层存储合计上限 64 MiB。超过上限不通过。它只限制历史数组预算，不能用来估计进程峰值。
