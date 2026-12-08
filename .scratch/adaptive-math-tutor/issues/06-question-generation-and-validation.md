# 06: 出题智能体：变式题生成 + 程序化校验

**Phase:** 演示范围

**What to build:** **出题**智能体按**知识点**+难度档+**例题**结构，经 provider 层生成**变式题**；LLM 输出必须过程序化校验门（算式正确性、数值范围、难度档相符）才进入练习流，不合格则重试。练习流切换为生成的**变式题**，题目快照照旧落库。本票覆盖 happy path 与校验重试；连续失败降级与故障注入留待 07。测试借假 provider 脚本响应驱动。

**Blocked by:** 04, 05

**Status:** resolved

- [x] 练习中拿到的是 LLM 生成且通过校验的**变式题**
- [x] 校验门拒绝算式错误、数值越界、档位不符的输出（构造坏输出验证），不合格触发重试
- [x] 题目快照照旧落库
- [x] HTTP 级测试在假 provider 缝隙边界断言调用与呈现的题目

## Comments

- 2026-12-07：完成于 `t06-question-generation`，提交 `bc11b19`（出题智能体与校验门）、`4b5ff93`（档位区分度与格式化）、`06e88be`（失败文案）。合入集成于 `3f65c5c`。
- 验证（集成 worktree，合并后全量）：`pytest` 157 passed；`mypy --strict app` 无问题；`ruff check .` 通过；`ruff format --check` 仅剩 05 遗留的 `test_deepseek.py` / `test_provider_interface.py` / `test_retry.py` 三处，本票新增文件全部干净；前端 `npm run build`（含 vue-tsc）通过。
- **出题 LLM 只输出 `{"stem": "...", "answer": 13}`**，容忍 ```json 围栏。`stem` 是学习者看到的题面，`answer` 是整数——07 及后续不要改字段名。
- **校验门是纯函数** `app/question_validation.py::validate_question(stem, answer, band)`，不合法抛 `QuestionInvalid`。它自己重算题面，支持三种题型：A 求值（左结合）、B 求未知加数、C 加减法关系。后续任何程序化产题（含 07 的降级变形）都必须过这道门。
- **生成题落库缓存** `app/generated.py` + `generated_questions` 表，键 `(knowledge_point_id, difficulty, slot)`，id `gen:{point}:{difficulty}:{slot}`，带 `source` 列（本票只写 `'llm'`）。这是内容缓存而非学习者状态：同一出题位所有学习者共享同一道题。
- **失败路径接入点**：`QuestionGenerator` 尝试 `question_generation_attempts` 次（默认 3）后抛 `QuestionGenerationError`，`app/main.py` 的 `exception_handler` 转 503。07 的降级接在这里。
- **已知弱点**：`difficulty_bands` 只能表达数值范围（`terms` / `max_operand` / `max_result`）与项数，题型语义的正确性靠 prompt 约束而非程序校验。若后续出现"结构合法但题型跑偏"的坏输出，需要扩展校验门的结构判定，而不是放宽 band。
