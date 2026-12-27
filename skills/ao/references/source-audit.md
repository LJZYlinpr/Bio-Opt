# AU 交接

使用独立的 $au 或包内[审计规则](au.md)。索引不会导入目标源码。

```sh
python3 scripts/ao.py au scan SOURCE LEDGER
python3 scripts/ao.py au check LEDGER
```

先读 inventory.json 与原文件，再逐条填写 reviews.json。保持单元 ID 不变。候选示例给出了逻辑与观测的分工。

```json
{
  "logic": "六个递增半径在同一坐标上逐次建图",
  "flow": "radius 的尺度循环经 spatial_neighbors 生成类别直方图，见绑定的阶段计时",
  "decision": "candidate",
  "reason": "同一批点可能只需查询一次，边界和方向需要核查",
  "stage": "Micro-environment measurement",
  "change": "按最大半径取候选并按距离分箱",
  "invariants": "自邻居、边界点、方向、类型和行顺序",
  "test": "先核对三份描述符与边界样例，再核对完整输出",
  "pilot_cost": 1
}
```

`stage` 用精确名称。指定父窗时去掉父窗前缀。多次出现同一阶段时用唯一 ID。未绑定阶段留空。人工审查项与不完整记录分别报告。plan 会校验源码和清单的一致性，排除未填写、过期或缺失阶段的候选。资源目标和风险需要宿主 Agent 再判断。源码版本改变后新建台账，逐条复核受影响的调用者。
