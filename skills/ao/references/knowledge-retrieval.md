# 按计算机制检索

```sh
python3 scripts/ao.py retrieve "random sampling NumPy draws preserve order"
python3 scripts/ao.py retrieve "MENDER radius neighbors" --campaign DIR
```

检索从信号、数据依赖、操作和约束出发。可用中英文关键词，并补充函数名。查询会列出命中的词和机制、来源、既有范围和单独的反例。关键词得分只用于找到待读材料，不能预测性能。未命中时换机制词并读原文。

- [正式目录](trajectory-catalog.md)列出经批准的 Gold 与独立评测 Silver。参考每项中的适用条件、尝试、反例和回退，不照搬最终补丁。
- [专家决策索引](expert-trajectories/index.md)链接到 Gold 案例内的具体决策。拒绝和暂缓步骤只作为 counterexamples 返回，不计为获批优化。
- 源码模式从仓库内六项获批轨迹生成索引。打包模式读取构建时的 knowledge.json 快照；更新目录后重建包。临时结果、未评审实验和文献线索不会自动进入正式知识库。

已批准的 SpatialZ Gold 案例记录了“先保持随机数消费顺序，再并行可分解变换”的抽样路线；迁移到初始化时，浮点矩阵和接下来的 RNG 状态都要验证。该 Gold 记录中的近邻剪枝反例说明，按类型建树可能改变全局候选集合。检索库仅由本版六项获批轨迹及其内部拒绝或暂缓反例构成，不包含独立旧稿、文献摘录或个人经验笔记。
