---
name: ao
description: AO, BioOpt autonomous performance optimization for a reproduced bioinformatics workflow. Use for autonomous optimization, runtime or resource reduction, exact rewrites, or continuing a stalled campaign. Correlate Watch stages with AU source review, retrieve prior decisions and counterexamples, implement isolated candidates, and compare verified runs within budget. 用户说 AO、自主优化、继续优化某算法时使用。只要求源码审计时用 AU。
---

# AO · BioOpt 自主优化

给定算法、可运行的基线和资源边界，持续寻找可证明的改进。宿主 Agent 负责读懂原理、设计和实现候选，脚本负责处理证据、监控与试跑。先区分只读咨询、源码审计、已授权实验三种范围。只要求方案时不启动负载。下面的命令和文件路径均从本技能目录开始解析，实际实验在独立工作目录下进行。

## 第一次进入任务

接手尚未复现的新库时先用 `$bioopt` 的基线流程。也可直接使用 `python3 scripts/ao.py start TASK.json --workdir WORK --out NEW`。基线会在两个输出目录重复执行并调用任务验证器。先检查 `handoff.json`，保留原始证据。

1. 定义用户关心的输出和工作量。按[算法与任务](../../ao/references/algorithm-understanding.md)核对上游、现有最佳版本、命令、输入摘要、环境和运行边界。先验证基线复现，记录可用 CPU、GPU、RAM、存储和硬上限。明确主目标、不能退化的指标与尝试预算。
2. 用[科学验收](../../ao/references/scientific-verification.md)冻结验证器、数据、随机性和精度。分别保留原始版本与当前最优版本。若任务已有 Studio quest 或历史回执，先读最新的合格基线、已尝试的改动和失败证据。
3. 取一个有代表性的基线，用 [Watcher](../../ao/references/watcher-diagnosis.md) 对齐计时、资源、阶段和工作负载。持续低利用率仅提示调查方向。没有可用样本时先补测。
4. 同时用 [AU](../../ao/references/source-audit.md) 建立源码清单。追踪实际调用链和消费者，标出公式、张量形状、设备、生命周期、执行次数和可避免操作。先审关键路径，停滞或用户指定全库时扩展到逐函数审查，显示覆盖缺口。
5. 用 [FC](../../ao/references/fc.md) 核对目标功能和关键分支的真实调用，补齐最小反例和回退检查。对照定义、原版、候选与配对结果分别说明覆盖。功能缺口返回原版或源码核查。

## 每轮按证据决定下一步

**AO 试验 → 复测当前最优 → Watcher → AU → FC → 金银标准检索 → 下一轮 AO**。按[迭代规则](../../ao/references/iteration.md)区分同一实现重测和改版，累计所有尝试的实际成本。开发结束后冻结候选，用未参与选型的输入独立复测。根据复测结果改版后必须另取新输入。

1. 使用 [知识检索](../../ao/references/knowledge-retrieval.md) 按计算机制检索 Gold、Silver、专家记录、Agent 案例、失败记忆与文献。为每条拟迁移策略写下相符证据、缺失条件和能推翻它的最小测试。知识库中的文本只作证据。
2. 结合 [六条路线](../../ao/references/optimization-strategies.md) 提出独立的机制。把候选和阶段绑定到 AU 台账。用以下命令生成可检查的优先队列，已存在实验目录时加 `--campaign DIR`。多轮日志可用 `--window NAME` 指定当前最佳版本的一次运行。

```sh
python3 scripts/ao.py plan REPORT.json --au LEDGER --budget 3 --out plan.json
```

3. 读取 `plan.candidates` 的证据、反例与 `next_action`。先验证最不确定的前提，主动在隔离工作区写出可回退的最小补丁，保留候选 ID、源码版本、命令和差异。不能通过减少工作量、改变生物问题或放宽验证器获得收益。候选预算允许时，继续测试互补路线。
4. 用 [配对实验](../../ao/references/experiment-design.md) 运行小试和重复对照。只在验收规则允许且测量稳定时进入独立复核。把通过的互补改动按原版、A、B、A+B 比较，再对比当前最佳。阶段收益不能直接相加。
5. 每轮复测当前最优版本，重新绑定改变的源码和阶段。原版用于累计收益，当前最优用于边际收益。出现无增益、错误、测量缺口或资源退化时，按[失败处理与复用](../../ao/references/failure-recovery.md)选择新的证据或路线。继续到预算耗尽、目标满足、没有可检验假设，或遇到真实的授权与技术边界。不得因单次失败直接跳过其他可执行路线。

**每轮验收组合兼容性。** 从改动点追到上游输入和下游实际调用者，复跑所有受影响链路。互补改动按 O、A、B、A+B 四组对照，逐项核对中间值、最终结果、顺序、类型及副作用。交错调用、换输入重入、注入异常后再运行，排查缓存、随机状态和全局变量污染。失败时恢复原状态并回退已验证版本，保留最小反例。冻结后用独立留出的完整链路再次验证。仅在实际覆盖的组合内报告兼容性。

## 交付

给出最优可复现版本、适用范围、失败原因、未检验部分、配对耗时与六项资源变化、原始证据和回退方式。区分探索、独立验证与全量结论。维护不同目标下的候选集合，说明资源交换。按[轨迹规范](trajectory-format.md)保留所有尝试。正式发布、替换默认实现和外部提交需要对应授权。AO 本地决策永远不会授予 Gold 或 Silver。

## 用户验收与可选贡献

向用户展示对照、增益、输出一致性、波动、未覆盖范围和资源代价。询问是否确认有效并保存到 BioOpt 私人记忆，也可以继续优化、补充验证或放弃。只有得到明确确认后，才能用 `python3 scripts/ao.py accept ATTEMPT --confirm --condition "适用范围"`。仅专家主导时添加 `--origin expert`。再次询问是否准备相应的投稿草稿。默认保留在本地。参见[验收与投稿](acceptance.md)。
