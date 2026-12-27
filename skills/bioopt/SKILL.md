---
name: bioopt
description: BioOpt unified entry for a new bioinformatics codebase. Reproduce a trusted baseline, coordinate Watcher, AU and AO, ask for result acceptance and optionally prepare a contribution. 用 BioOpt 从新代码库复现原版、诊断、迭代、验收和准备投稿。已有基线可直接调用 AO，单独源码审计用 AU。
---

# BioOpt · 从新库到验收

默认入口为本目录的 `python3 scripts/ao.py`，下称 B。包含 AO、AU 和 Watcher，不要求分别安装。日常交互只需要用户说明算法、输入和目标。宿主 Agent 负责按照已获授权的范围操作，咨询时仅提供方案。

1. **接入新库。** 看清版本、README、官方例子、依赖锁和实际入口，优先复用已有环境与数据。根据库的真实要求在隔离环境准备依赖，核实 CPU、GPU、内存、存储和预算。先读代码再运行受信任的命令。无法确定科学目标、数据访问或资源授权时只询问缺少的部分。
2. **复现原版。** 参照[任务格式](references/experiment-design.md)写出版本化 task.json，固定输入哈希、配置、线程、输出、验证器和计时范围。对于只需逐字节比对一个文件的任务可用 `B init --case CASE --revision REV --input INPUT --result result.bin --out TASK -- python3 run.py INPUT {output}/result.bin` 创建初稿。多个输入重复 --input。执行 `B start TASK --workdir WORK --source SOURCE --out NEW --query "机制词"`。NEW 放到源码外。检查两次输出是否符合教程和科学任务。A/A 一致只说明所测重复性。若不通过，先解决原版问题。已有合格回执时复用，避免花费重复预算。
3. **联合诊断。** 查看 handoff.json、baseline/receipt.json、diagnosis.json、au/ 和 retrieval.json。短窗或缺测需补观测。按[AU 规则](references/au.md)逐项读源码，填写台账与阶段绑定，说明实际覆盖。用 Gold、Silver、失败、文献和私人经验形成可证伪假设。
4. **执行 AO。** 按 [AO 流程](references/ao.md)在预算内设计、实现和验证修改。先小试再交错测量。当前最优与原始版本分别保留。每轮读取决策和剩余预算，更新热点与候选。存档失败、资源代价和输出差异。只在目标负载复核后报告对应范围的收益。
5. **用户验收。** 展示成对测量、波动、等价性、适用范围和回退方式。询问是否确认有效并保存为私人经验，或选择补测、继续优化、放弃。确认之前只保留本次实验记录。确认后按[验收与投稿](references/acceptance.md)保存，再单独询问是否准备相应等级的投稿。任何分享都要先审查公开字段，并取得外部提交授权。
