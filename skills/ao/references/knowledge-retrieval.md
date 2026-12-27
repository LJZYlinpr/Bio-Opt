# 按计算机制检索

```sh
python3 scripts/ao.py retrieve "random sampling NumPy draws preserve order"
python3 scripts/ao.py retrieve "MENDER radius neighbors" --campaign DIR
```

检索从信号、数据依赖、操作和约束出发。可用中英文关键词，并补充函数名。查询会列出命中的词和机制、来源、既有范围和单独的反例。关键词得分只用于找到待读材料，不能预测性能。未命中时换机制词并读原文。

- [正式目录](trajectory-catalog.md)中 Gold 来自专家主导且批准的轨迹，Silver 需要 Agent 主导和独立评测。参考各自 steps 中的依赖、尝试和失败，不照搬最终补丁。正式库为空时如实显示。
- [专家决策](expert-trajectories/index.md)与[历史 Agent 案例](agent-trajectories/README.md)保留原有证据级别。拒绝步骤、失败库和当前实验的拒绝结果给出反例。记录每个迁移前提、最小证伪试验、首次差异和适用边界。
- 文献索引提供机制与等价性类别。近似、换模型或不同科学目标的案例只提供启发，精确任务不能直接采用。记下未经验证的推断。
- 源码模式读仓库的最新可信轨迹和笔记。打包模式读取构建时的 knowledge.json 快照，更新目录后重建包。模型或人生成的临时结果无法通过本地 history 被提升为正式记录。

例子是从 SpatialZ 的抽样经验得到“先保持随机数消费顺序，再并行可分解变换”的思路。迁移到初始化时，浮点矩阵和接下来的 RNG 状态都要验证。近邻剪枝另有反例，按类型建树可能改变全局候选集合。
