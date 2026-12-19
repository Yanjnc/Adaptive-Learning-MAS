# 第二阶段离线评估数据归档

本目录归档 **#21** 产出的可复现评估报告，对应规格 **#14**「第二阶段完整范围收尾」与 **#19/#20** 的离线评估能力。

- 生成日期：2026-12-19
- 代码基线：`integration/phase-2` @ `cdfbe0c`（含 #15 课本导入闭环、#16 28 知识点图谱、#17 掌握度 v2、#18 遗忘曲线复习、#19 模拟学生评估、#20 算法对比）
- 默认知识图谱：28 个知识点 / 36 条先修边
- 出题与模拟学生 provider：`offline`（离线确定性 fake provider，不访问真实 DeepSeek API）
- 固定参数：`--students 3 --level 0.8 --error-pattern random --rounds 200 --seed 42`

## 文件

| 文件 | 内容 |
| --- | --- |
| [`simulated_eval_report.json`](simulated_eval_report.json) | 单算法（默认 ELO + 遗忘曲线）完整报告：运行配置、逐学生逐轮记录、汇总指标与掌握度收敛曲线 |
| [`simulated_eval_report.md`](simulated_eval_report.md) | 同上的 Markdown 摘要，可直接引用到论文/答辩材料 |
| [`simulated_eval_comparison.json`](simulated_eval_comparison.json) | 滑动窗口 vs ELO + 遗忘曲线并行对比完整报告（同一配置、各自独立 SQLite 与 provider） |
| [`simulated_eval_comparison.md`](simulated_eval_comparison.md) | 同上的 Markdown 对比表（差值 = `elo - sliding_window`） |

## 复现命令

在 `backend/` 下使用项目虚拟环境执行（Windows 把 `./.venv/bin/python` 换成 `./.venv/Scripts/python.exe`）：

```bash
cd backend

# 单算法报告（缺省掌握度算法为集中配置里的 elo）
./.venv/bin/python scripts/evaluate_simulated_students.py \
    --students 3 --level 0.8 --error-pattern random --rounds 200 --seed 42 \
    --output-dir ../docs/evaluation/phase-2

# 并行对比 elo 与 sliding_window
./.venv/bin/python scripts/evaluate_simulated_students.py \
    --students 3 --level 0.8 --error-pattern random --rounds 200 --seed 42 \
    --algorithm compare --output-dir ../docs/evaluation/phase-2
```

报告不含真实时间戳与系统时钟依赖：评估使用固定起点与固定轮次间隔的确定性时钟，答题记录与随机种子一致时输出逐字节可复现。已验证重跑上述两条命令生成的四个文件与归档文件完全一致。

## 归档结果摘要

单算法（ELO + 遗忘曲线，3 名模拟学生、每人 200 轮）：

| 指标 | 数值 |
| --- | --- |
| 总答题数 | 600 |
| 总体正确率 | 0.8250 |
| 平均最终掌握度 | 0.8895 |
| 平均掌握率 | 1.0000 |
| 完成率 | 1.0000 |
| 平均完成轮次 | 177.0000 |
| 平均路径覆盖知识点数 | 28.0000 |
| 前置知识点违规率 | 0.0000 |
| 难度贴合度 | 0.6153 |

算法对比（同配置并行运行两种算法）：

| 指标 | ELO + 遗忘曲线 | 滑动窗口 | 差值（elo - sliding_window） |
| --- | --- | --- | --- |
| 总体正确率 | 0.8250 | 0.8217 | 0.0033 |
| 平均最终掌握度 | 0.8895 | 0.9960 | -0.1066 |
| 平均掌握率 | 1.0000 | 0.9881 | 0.0119 |
| 完成率 | 1.0000 | 0.6667 | 0.3333 |
| 平均完成轮次 | 177.0000 | 130.5000 | 46.5000 |
| 平均路径覆盖知识点数 | 28.0000 | 28.0000 | 0.0000 |
| 前置知识点违规率 | 0.0000 | 0.0000 | 0.0000 |
| 难度贴合度 | 0.6153 | 0.6218 | -0.0065 |

解读口径：ELO 掌握度会随距上次作答的时间按遗忘曲线衰减，因此需要更多轮次维持/恢复到达标线；滑动窗口只看最近 3 题正确率、不建模遗忘，所以最终掌握度与完成速度更高。上述数字只反映本仓库离线 provider 与集中配置参数下的确定性仿真结果，不代表真实 DeepSeek 出题/讲解质量；引用时应同时注明命令、种子与配置。

## 指标口径

- **掌握度收敛**：每轮结束后按学情分析重算各知识点掌握度并取全图均值；`mastery_curve` 从第 0 轮中性先验记录到最终轮，指标可由 `students[].records` 与报告内配置复算。
- **路径规划**：`path` 为首次练习的知识点顺序；前置违规为作答时仍有先修知识点未达掌握度阈值的次数。
- **难度贴合度**：难度分值低=0、中=0.5、高=1，`1 - 平均|难度分值 - 模拟学生水平|`。
- **可复现性**：每次运行使用独立临时 SQLite 与新建 provider；对比运行时两种算法互不共享答题记录与出题位。
