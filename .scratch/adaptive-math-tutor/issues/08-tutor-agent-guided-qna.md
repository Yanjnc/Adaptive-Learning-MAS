# 08: Tutor 智能体：引导性答疑进入学习循环

**Phase:** 演示范围

**What to build:** 学习循环的**答疑**阶段接入：作答错误后或**学习者**主动提问时，**Tutor** 以小学生能理解的口吻引导思考，引导优先、不直接给出答案。答题界面增加对话区，对话历史按**学习者**与题目落库、可回看。LLM 故障时给兜底提示，练习循环可继续。测试借假 provider 覆盖引导行为约束与故障兜底。

**Blocked by:** 05, 07

**Status:** resolved

- [x] 做错后可进入答疑，Tutor 回复为引导式而非直接给答案（借脚本化假响应验证约束）
- [x] 学习者可主动提问并收到引导性回复，对话历史可回看
- [x] LLM 故障时展示兜底提示，练习循环可继续
- [x] HTTP 级测试借假 provider 覆盖答疑阶段外部行为

## Comments

- 2026-12-07：完成于 `t08-tutor`，提交 `6541fe9`（Tutor 智能体 + 泄题判断 + 消息表）、`cdad86b`（协调者编排 + HTTP 端点）、`fb2e587`（前端气泡与答错自动触发）。合入集成于 `b2a7ecf`。
- 验证（集成 worktree，合并后全量）：`pytest` 199 passed（基线 174 + 新增 25）；`mypy --strict app tests` 无问题（47 文件）；`ruff check .` 通过；`ruff format --check` 仅剩 05 遗留的三个文件（`test_deepseek.py`、`test_provider_interface.py`、`test_retry.py`）；前端 `npm run build`（vue-tsc + vite）通过。
- 后端新模块：`app/tutor.py`（Tutor 智能体 + `fallback_hint` + `build_request`）、`app/tutor_guidance.py`（泄题启发式 `reveals_answer`）、`app/tutor_messages.py`（对话仓储）；`db.py` 幂等新增 `tutor_messages` 表；端点 `POST /api/tutor`、`GET /api/tutor`，编排全在 `Coordinator`（ADR-0001）。
- **提示词契约**：稳定结构化标记 `角色: Tutor`、`知识点:`、`题目:`、`例题:`、`例题讲解:`、`对话历史:`；假 provider 按标记分流，不解析自然语言。
- **泄题二次判定**：程序侧 `reveals_answer` 再判一次，命中即换确定性 `fallback_hint` 并标 `degraded=True`。启发式保守，宁可漏判也不误杀正常引导。
- **降级语义**：provider 报错 / 回复空白 / 泄题替换，三种情况一律 HTTP 200 + `degraded=True`，练习循环不中断——与 07 出题降级同一套思路。**09 起沿用，不得改成 4xx/5xx。**
- **历史作用域**：严格 `(learner_id, question_id)`；答错留在原题继续聊，答对换题从空白开始；重开 TestClient 仍可回看。
- **开场提示幂等**：空消息且最后一条已是 tutor 回复时直接复用，不再调 provider。
- **已知弱点**（09 及后续不再重复修，除非演示受影响）：泄题判断是规则启发式而非语义判断，隐蔽泄题可能漏判；国产模型偶发「等于 X」口头禅紧跟答案数字时可能误判（学习者看到兜底提示，仍可继续解题，不阻塞流程）；前端未做独立「问问 Tutor」按钮，靠输入框 + 答错自动触发满足验收。
- **留给 09 的接口**：前端 `DEGRADED_NOTE` 常量已集中兜底文案；09 统一各处降级口径时只改该常量与对应文案。
