# 模拟学生评估报告

## 运行配置

| 配置项 | 值 |
| --- | --- |
| 模拟学生数量 | 3 |
| 水平 | 0.80 |
| 错误模式 | random |
| 运行轮次 | 200 |
| 随机种子 | 42 |
| 出题 provider | offline |
| 模拟学生 provider | offline |
| 掌握度阈值 | 0.8 |
| 掌握度算法 | elo |
| ELO 步长 K | 64.0 |
| ELO 尺度 | 100.0 |
| ELO 初始评分 | 1000.0 |
| ELO 参考评分 | 1000.0 |
| ELO 难度评分（低/中/高） | 900.0 / 1000.0 / 1100.0 |
| 遗忘曲线半衰期（天） | 7.0 |
| 中性先验掌握度 | 0.5 |
| 连对升档阈值 | 2 |
| 答错降档阈值 | 1 |

## 汇总指标

| 指标 | 数值 |
| --- | --- |
| 模拟学生数量 | 3 |
| 总答题数 | 600 |
| 总体正确率 | 0.8250 |
| 平均最终掌握度 | 0.8895 |
| 平均掌握率 | 1.0000 |
| 完成率 | 1.0000 |
| 平均完成轮次 | 177.0000 |
| 平均掌握度增益 | 0.3895 |
| 平均路径覆盖知识点数 | 28.0000 |
| 前置知识点违规率 | 0.0000 |
| 难度贴合度 | 0.6153 |

## 难度档分布

| 难度档 | 作答数 | 正确率 |
| --- | --- | --- |
| low | 130 | 0.9538 |
| medium | 328 | 0.8140 |
| high | 142 | 0.7324 |

## 各模拟学生

| 序号 | 种子 | 答题数 | 正确率 | 掌握知识点 | 是否完成 | 完成轮次 | 难度贴合度 | 前置违规 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 42 | 200 | 0.8300 | 28/28 | 是 | 172.0000 | 0.6165 | 0 |
| 1 | 43 | 200 | 0.8350 | 28/28 | 是 | 166.0000 | 0.6345 | 0 |
| 2 | 44 | 200 | 0.8100 | 28/28 | 是 | 193.0000 | 0.5950 | 0 |

## 路径规划

- 学生 0：add-within-10 → subtract-within-10 → make-ten → add-within-20-no-carry → subtract-within-20-no-borrow → add-within-20-carry → subtract-within-20-borrow → add-subtract-relation → solve-unknown-addend → mixed-within-20 → round-ten-add-subtract → two-digit-plus-one-no-carry → two-digit-minus-one-no-borrow → two-digit-plus-one-carry → two-digit-add-two-digit-no-carry → two-digit-minus-one-borrow → two-digit-sub-two-digit-no-borrow → two-digit-add-two-digit-carry → two-digit-sub-two-digit-borrow → add-subtract-within-100 → solve-unknown-within-100 → multiplication-basic → multiplication-7-9 → solve-unknown-factor → division-basic → solve-unknown-dividend → solve-unknown-divisor → mixed-multiply-divide
- 学生 1：add-within-10 → subtract-within-10 → make-ten → add-within-20-no-carry → subtract-within-20-no-borrow → add-within-20-carry → subtract-within-20-borrow → add-subtract-relation → solve-unknown-addend → mixed-within-20 → round-ten-add-subtract → two-digit-plus-one-no-carry → two-digit-minus-one-no-borrow → two-digit-plus-one-carry → two-digit-add-two-digit-no-carry → two-digit-minus-one-borrow → two-digit-sub-two-digit-no-borrow → two-digit-add-two-digit-carry → two-digit-sub-two-digit-borrow → add-subtract-within-100 → solve-unknown-within-100 → multiplication-basic → multiplication-7-9 → solve-unknown-factor → division-basic → solve-unknown-dividend → solve-unknown-divisor → mixed-multiply-divide
- 学生 2：add-within-10 → subtract-within-10 → make-ten → add-within-20-no-carry → subtract-within-20-no-borrow → add-within-20-carry → subtract-within-20-borrow → add-subtract-relation → solve-unknown-addend → mixed-within-20 → round-ten-add-subtract → two-digit-plus-one-no-carry → two-digit-minus-one-no-borrow → two-digit-plus-one-carry → two-digit-add-two-digit-no-carry → two-digit-minus-one-borrow → two-digit-sub-two-digit-no-borrow → two-digit-add-two-digit-carry → two-digit-sub-two-digit-borrow → add-subtract-within-100 → solve-unknown-within-100 → multiplication-basic → multiplication-7-9 → solve-unknown-factor → division-basic → solve-unknown-dividend → solve-unknown-divisor → mixed-multiply-divide

## 指标口径

- 掌握度收敛：每轮结束后按学情分析重算各知识点掌握度，取全图均值；`mastery_curve` 从第 0 轮中性先验记录到最终轮。
- 路径规划：`path` 为首次练习的知识点顺序；前置违规为作答时仍有先修知识点未达掌握度阈值的次数。
- 难度贴合度：难度分值低=0、中=0.5、高=1，`1 - 平均|难度分值 - 模拟学生水平|`。
