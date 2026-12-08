# 09: 演示范围收尾：开题演示动线与兜底打磨

**Phase:** 演示范围

**What to build:** 面向开题演示的收尾：完整学习循环（诊断→规划→练习→答疑）的演示动线现场可跑通，全程无未处理异常；LLM 失败/异常的兜底 UX 收口（出题降级、答疑提示统一呈现）；架构图与 README——讲清五智能体、学习循环与 provider 解耦（呼应 ADR-0001，答辩讲原理用）；对照规格逐条复查演示范围验收标准。

**Blocked by:** 08

**Status:** resolved

- [x] 按演示动线从零跑到答疑，完整闭环可现场演示
- [x] LLM 不可用时系统优雅降级，兜底提示统一、可理解
- [x] 架构图与 README 覆盖五智能体、学习循环、provider 解耦
- [x] 演示范围规格全部验收标准复查通过

## Comments

**2026-12-07** · 分支 `t09-demo-polish`（`f39aac4` 代码、`a657fa5` 文档）→ 已 `--no-ff` 合入 `integration/adaptive-math-tutor`（`5873f60`）。

### 落地内容

1. **出题降级对外可见**：`Question` / `QuestionOut` 新增 `degraded`；协调者按 `generated.source == "fallback"` 置位。降级语义**未改**：仍 200、仍按出题位缓存、仍逐位自愈、不事后覆盖、503 仍只作最后防线。
2. **兜底提示统一**：前端收口到 `DEGRADED_NOTES` 一处常量，出题与答疑共用同一套样式与语气，分别说明是哪一端连不上；同一道题只提示一次，不挡作答。
3. **练习前例题区**：`App.vue` 挂载与换知识点时拉 `/api/example`（同点不重复请求），取不到安静降级、不阻塞练习——补上规格 User Story 4 的 UI 缺口。不引入新依赖、不引入状态管理。
4. **README + Mermaid 架构图**：五智能体（真实文件名）、学习循环四阶段、provider 解耦与 ADR-0001、降级契约、快速开始、演示动线、API 一览、数据模型、质量门、已知限制、目录结构、文档索引，并附演示范围 User Stories 1–12 验收对照表。
5. **规格复查补的缺口**：出题与 Tutor 提示补「人教版术语与口径」（对应 User Story 12）。

### 验证（在集成 worktree 亲自复跑）

- 后端：`pytest` **202 passed**；`mypy --strict app tests` 无问题（47 文件）；`ruff check .` 通过；`ruff format --check .` 只剩 05 遗留的三个文件（`tests/test_deepseek.py`、`test_provider_interface.py`、`test_retry.py`），本轮改动文件干净。
- 前端：`npm run build`（vue-tsc + vite）通过。
- 新增测试 3 条（先红后绿）：降级题带 `degraded=True`、LLM 题不带、缓存中的降级题标记不丢且下一位 LLM 题清掉标记；`test_generation` 的整字典断言按新契约补字段（未削弱覆盖）。
- 冒烟 A（假 provider 起真 uvicorn，不联网）：`/api/example` 有例题与讲解；`/api/question` `degraded=false`；作答判对；`/api/tutor` 回引导语 `degraded=false`；`/api/progress` 正常。
- 冒烟 B（不配 `DEEPSEEK_API_KEY`）：`/api/question` `degraded=true` 且闭环不中断（作答判对、出题位推进到下一题仍降级可答）；`/api/tutor` 回兜底提示 `degraded=true`；例题端点仍可用。两条路径都用临时 SQLite（`ADAPTIVE_MATH_DB`），未污染 `backend/data/`。

### 已知弱点（勿重复修）

- `degraded` 只标在取题响应上，**未进答题记录**：记录里看不出某次作答的题是不是降级题（演示与验收用不到，完整范围做分析时再补）。
- 例题取不到时只有一句静态提示，无重试按钮；下次取题（作答/换点）才会再拉。
- 前端「答错自动请 Tutor」与例题区都在 `App.vue` 单文件内，无组件拆分——符合演示范围单页口径。
- README 引用的 `.scratch/` 规格与工单是本地未跟踪文件，不随版本库分发。

**2026-12-07（收尾评审后补记）** · 评审修复提交 `1509c92`（集成分支）：词汇回 Glossary（生成题→变式题）、清两处过时注释、前端提交防重入、提示词断言改关键口径、README 测试口径与已知限制修正。评审另发现「答错后 Tutor 指向换过的新题 / 提交不带题目标识」的契约缺口，**未在本票内改** 07/08 语义，已立工单 15（`needs-triage`）。
