# I01 R1 正确性修复

旧冻结 I01.v1 在 return_input=False 时把 count 包装成由 dict 构建的 Int64 列，调用者获得 OWNDATA=True；Bioframe 0.8.0 ops.py:1379 count_overlaps 对 groupby 结果以 values 构造表，获得视图。实际差异见 reproducer.log 及原件 I01-compatibility.md。R1 的 supported 与 eligible 在任何非默认返回场景交还原版，并在 edge 同时包含正常和返回单列用例。公开输出布局另由 check.py 校验，未借助值排序或误差容忍。默认路径保持旧版 v1 的逐组半开端点差法，点扩一，索引原地重置。不会移植到需要匹配身份或长度的任务。垂直扩展边界限定普通列、可用默认元数据、ASCII 键及受限端点。未知附加列、特殊扩展字符串、非默认参数、缺失值、有符号极端坐标、复制写模式和非法请求直接走原生。

保留 preflight-a.log 输入 pickle 变化、preflight-b.log 单点 NUL 校验器失败及 validator-a.log。前者由 pandas 读取 dtype 元数据时延迟填充；R1 在 prepare 明确检查 Int64Dtype 类型描述，并用可丢弃副本执行断言，无排序、答案或候选专用索引。后者由 NumPy 将尾 NUL 视为空字符，改为此单行原生语义的 Python 字符串真值。string 与 category 输出按内容、掩码、类别、顺序和 codes 拆出。警告类别、原始报错信息、列布局同时保留。旧冻结文件未改。局部核读上游，非全库审计。
