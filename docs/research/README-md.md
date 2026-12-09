# README.md 核查笔记

> **研究对象**：`README.md`（main 分支 `dd30d17`，16,147 字节，225 行）。
> **核查方法**：把 README 当作被核查文本，把规格、工单、ADR、领域文档与源码当作真相源，逐条回溯到“拥有该声明的文件”。
> **分支口径**：README L1 自称描述的是完整 MVP（`integration/adaptive-math-tutor`，尖端 `1509c92`），而当前 checkout 是 main。下文带 `integration/…:` 前缀的引用来自该分支的 worktree（`D:/projects/adaptive-math-tutor-wt/integration`，跟踪文件无改动）；不带前缀的路径来自当前 main checkout。
> **本笔记没有修改 README 或任何代码。**

## 0. 一句话结论

README 的**事实性声明几乎全部可由一手资料验证**：架构、学习循环、provider 降级、API、数据模型、202 条测试、15 个工单状态、US 1–12 验收对照都有对应源码/工单落点，且行号可追。真正需要留意的不是“写错”，而是**三个版本/口径层面的漂移**：main 与 integration 的 README 不同、规格工单的版本库归属自相矛盾、以及一份未提交的 ADR-0002 正在推翻 README 里的“Element Plus”。

---

## 1. 分支提示（README L1）

| README 声明 | 真相源 | 结论 |
| --- | --- | --- |
| L1：`main` 为早期版本，代码仅到工单 01；完整 MVP 在 `integration/adaptive-math-tutor` | `backend/app/api.py:1`（“工单 01 只有取题、提交作答与记录查询”）；`backend/app/content.py` 硬编码单题；`backend/tests/test_answer_loop.py` 仅 6 个测试；全仓无 `coordinator.py`/`mastery.py`/`graph.py`/`tutor.py`/`providers/` | ✅ 属实。main 只有工单 01 的纵向切片 |
| L1：本页 README 描述完整版本 | `integration/adaptive-math-tutor:README.md` 缺少该提示，正文与 main 版一致（HEAD `1509c92` vs `dd30d17`） | ✅ 属实，但造成两分支 README 不一致（见 §12.1） |

工单 01 的落地证据还见 `.scratch/adaptive-math-tutor/issues/01-tracer-bullet-hardcoded-loop.md:9,17-21`（`Status: resolved`，完成于 main，`022c3e9`/`544283a`）。

## 2. 架构与五个智能体（README L7、L9–49）

| README 声明 | 真相源 | 结论 |
| --- | --- | --- |
| L7：10 个知识点、五智能体、完整学习循环 | `integration/…:backend/app/data/knowledge_graph.json`（10 个知识点 / 11 条先修边 / 每点 3 道题、3 个档）；`integration/…:backend/app/coordinator.py:68-69` | ✅ |
| L11：编排手写、不引入 LangGraph；LLM 收在 provider 层 | `docs/adr/0001-handwritten-agent-orchestration.md:3,9,13`；`.scratch/adaptive-math-tutor/spec.md:47` | ✅ |
| 图 L16–28：Vue 3 + Element Plus :5173 / FastAPI :8000 / 五智能体 / SQLite 三表 / DeepSeek 或假 provider | `frontend/vite.config.ts:4-11`、`frontend/package.json:13-16`；`integration/…:backend/app/main.py:32-49`；`integration/…:backend/app/db.py:28-82`；`integration/…:backend/app/providers/base.py:25-39` | ✅（Element Plus 见 §12.3 的例外） |
| L45：协调者不保存会话状态，每次请求从答题记录重新诊断 | `integration/…:backend/app/coordinator.py:1-7,218-231`；`.scratch/…/issues/04-…-adaptive-path.md:20` | ✅ |
| L46：学情分析＝最近 3 题滑动窗口正确率 | `integration/…:backend/app/mastery.py:1-8,39-61`；`integration/…:backend/app/sliding_window.py:12-19`；`integration/…:backend/app/data/config.json:2` | ✅ |
| L47：路径规划＝先修满足且未达标者优先，达标沿先修边前进 | `integration/…:backend/app/graph.py:138-158` | ✅ |
| L48：出题过校验门、重试、降级 | `integration/…:backend/app/question_generation.py:39-61`；`integration/…:backend/app/question_validation.py:72-112`；`integration/…:backend/app/question_fallback.py:91-129` | ✅ |
| L49：Tutor 引导优先、泄题换兜底 | `integration/…:backend/app/tutor.py:24-31,52-75`；`integration/…:backend/app/tutor_guidance.py:53-64` | ✅ |

## 3. 学习循环（README L51–69）

- L53“四阶段由协调者按请求驱动、无长驻会话状态”→ `integration/…:coordinator.py:1-7,80-102,218-231`；工单 04 Comments `:20`。✅
- L64“入口知识点、中性先验 0.5、不做诊断题组”→ `config.json:3-4`；`mastery.py:39-61`；`coordinator.py:227-231`（兜底时取 `knowledge_point_order(graph)[0]`）；`spec.md:49,94`。✅
- L65“阈值 0.8；全达标则完成并留最后练过的点温故”→ `config.json:3`；`coordinator.py:204-216,227-231`。✅
- L66“连对 2 升档、答错 1 降档”→ `config.json:5-6`；`integration/…:difficulty.py:24-57`。✅
- L69“阈值集中在 config.json”→ `integration/…:backend/app/config.py`（读取 `data/config.json`）；该文件 7 个键即全部阈值。✅

## 4. provider 解耦与降级（README L71–84）

| README 声明 | 真相源 | 结论 |
| --- | --- | --- |
| L73 统一接口 `LLMProvider.complete(LLMRequest)`；生产 `DeepSeekProvider` + 最简重试；测试 `ScriptedProvider`/`ReferenceVariantProvider`；自动化测试不联网 | `integration/…:providers/base.py:25-39`、`deepseek.py:24-75`（用 `httpx2.MockTransport`，无真实网络）、`retry.py:8-23`、`fake.py:10-26`；`integration/…:backend/tests/fake_questions.py:31`；`spec.md:69-72` | ✅ |
| L79 出题 3 次重试耗尽→例题变形、200、`degraded:true` | `config.json:7`；`question_generation.py:46-61`；`coordinator.py:104-135,95-102`；`schemas.py:87-111`；工单 07 Comments `:18-24` | ✅ |
| L80 连降级都失败→503 + 中文原因 | `integration/…:main.py:44-47`；`question_fallback.py:118-122`；`.scratch/…/issues/07-…:18`（`6c7792f` 契约测试） | ✅ |
| L81 答疑故障/泄题/空回复→兜底、200、`degraded:true` | `integration/…:tutor.py:52-75`；`coordinator.py:147-192`；`api.py:89-109`；工单 08 Comments `:22-23` | ✅ |
| L82 前端两套降级提示统一、同一题只提示一次 | `integration/…:frontend/src/App.vue:61-68`（`DEGRADED_NOTES`）、`:102`（`degradedVisible`）、`:276,312` | ✅ |
| L84 降级逐位固化、下一位重试、provider 恢复自愈 | `coordinator.py:104-116`；`integration/…:backend/app/generated.py:32-75`；工单 07 Comments `:23` | ✅ |

## 5. 快速开始（README L86–109）

- L88–94 `start-dev.sh` 一键起前后端、建 venv、装 `.[dev]`、`npm ci`、Vite 代理 `/api`、Ctrl-C 同停 → `start-dev.sh:1-31`、`frontend/vite.config.ts:4-11`、`backend/pyproject.toml:7-35`。✅（venv“按需”的确切条件见 §12.6）
- L99–102 手动启动命令使用 `./.venv/Scripts/python.exe` → `backend/pyproject.toml:7`（`requires-python >=3.11`）；Windows 路径与 `start-dev.sh:5-12` 的一致。✅
- L108 无 `DEEPSEEK_API_KEY` 时用 `_MissingKeyProvider`、应用照常启动 → `integration/…:main.py:21-29,52-57`。✅
- L109 `ADAPTIVE_MATH_DB` 默认 `backend/data/learning.sqlite3` → `integration/…:db.py:13-17`。✅

## 6. 演示动线（README L111–118）

| README 声明 | 真相源 | 结论 |
| --- | --- | --- |
| L113 例题卡 / 练习卡 / Tutor 对话 / 进度四块 | `integration/…:frontend/src/App.vue:245-373` | ✅ |
| L114 答对「答对啦！」、连对 2 题难度“中→高”；答错「再想想看」+自动引导 | `App.vue:89`（`feedbackTitle`）、`:91-94`（标题含难度）；`difficulty.py:31-57`（中起步、连对 2→高）；`App.vue:182`（答错 `askTutor('')`） | ✅ |
| L115 追问保留同题对话、换题开新段 | `App.vue:179-180,204-225`；`coordinator.py:147-157,194-197`（`messages_for(learner_id, question.id)`） | ✅ |
| L116 进度条与「正在学」沿先修边前进 | `App.vue:350-372`；`coordinator.py:199-231`；`graph.py:138-158` | ✅ |
| L117 刷新凭匿名 ID 续上 | `frontend/src/learner.ts:1-17`（localStorage `learnerId`）；`coordinator.py:218-231` | ✅ |
| L118 无 key 时两端统一「暂时连不上」提示、闭环不中断 | `App.vue:61-68,276,312`；`main.py:21-29`；工单 09 Comments `:33`（冒烟 B） | ✅ |

注：本笔记为**静态核查**，未现场跑演示、未用真实 key 冒烟；“现场可演示”属于代码可支撑的推论，非本次实测。

## 7. API 与数据模型（README L120–145）

- API 表 L124–134 的 8 个端点与 `X-Learner-Id` 头 → `integration/…:api.py:29-111`（`GET /knowledge-graph` `:33`、`GET /example` `:52`、`GET /question` `:62`、`POST /answers` `:67`、`GET /progress` `:75`、`GET /answers` `:82`、`POST /tutor` `:89`、`GET /tutor` `:101`）。✅
- L128“含 `difficulty`/`degraded`、不含答案” → `integration/…:schemas.py:87-111`。✅
- L139–143 三张表及字段 → `integration/…:db.py:28-82`；缓存唯一键 `(knowledge_point_id, difficulty, slot)` 见 `generated.py:51-75`；答疑消息归属见 `integration/…:backend/app/tutor_messages.py`（按 `(learner_id, question_id)` 查询）。✅
- L141“掌握度与难度档都由答题记录推演、不另存状态” → `mastery.py:1-8`、`difficulty.py:1-5`、`records.py:1-4`。✅
- L142“内容公共、学习者共享同一道题；缓存是判分不错位前提” → `generated.py:1-7`。✅
- L145“10 知识点 / 11 边 / 每点三档参考题与例题” → `integration/…:backend/app/data/knowledge_graph.json`（脚本统计 10 / 11，每点 3 题、3 档，均有例题）。✅

## 8. 测试与质量门（README L147–158）

- L151“202 条” → **实测复核**：在 integration worktree 用 main 的 venv 跑 `pytest --collect-only -q`，输出 `202 tests collected`；与工单 09 Comments `:30` 的“202 passed”一致。✅
- L152–155 命令 `mypy --strict app tests` / `ruff check .` / `ruff format --check .` / `npm run build` → `backend/pyproject.toml:26-35`、`frontend/package.json:6-12`。命令存在；工单 09 Comments `:30` 记录 `mypy` 47 文件无问题、`ruff check` 通过、前端 build 通过，但 `ruff format --check` 仍有 3 个遗留文件不通过（见 §12.5）。
- L158 测试口径（主缝隙 HTTP、两处辅助纯函数缝隙、真实 DeepSeek 不进自动化测试） → `spec.md:67-73`；辅助缝隙实现见 `integration/…:backend/tests/test_sliding_window.py`、`test_graph.py`；LLM 假实现见 `test_deepseek.py:34,76`（`MockTransport`）。✅ 工单 06 Comments `:19` 说明超出规格点名的两处属有意扩展，README 已如实标注。

## 9. 已知限制（README L160–170）

| README 条目 | 真相源 | 结论 |
| --- | --- | --- |
| L162 无 key 内容质量单一 | `question_fallback.py:91-129`；工单 07 Comments `:26` | ✅ |
| L163 答错后 Tutor 讲新题、提交不带题目标识、前端防重入、工单 15 待评审 | `issues/15-…:1-44`（现象与三种候选方案，倾向 B）；`App.vue:86-87,158-162,186`（`submitting`）；`coordinator.py:137-145`（按当前题判分） | ✅ |
| L164 泄题判定是规则启发式，可能漏判/误判 | `tutor_guidance.py:1-22,53-64`；工单 08 Comments `:26` | ✅ |
| L165 掌握度仅滑动窗口；ELO/遗忘曲线属正赛 | `mastery.py:1-8`；`spec.md:43,56`；`issues/12-…-mastery-v2-elo-forgetting.md` | ✅ |
| L166 不做诊断题组 | `spec.md:49,94` | ✅ |
| L167 调参偏紧（连对 3 题含一题高档） | `config.json:2-6`；工单 04 Comments `:23` | ✅ |
| L168 单机单实例、无并发/移动端 | `db.py:1,20-25`；`spec.md:82` | ✅ |
| L169 无独立“问问 Tutor”按钮、换学习者需清 localStorage | 工单 08 Comments `:26`；`learner.ts:1-17`（`STORAGE_KEY='learnerId'`） | ✅ |
| L170 人教版口径需真实 key 人工冒烟，自动化测试只验结构与降级契约 | `question_generation.py:19-24`、`tutor.py:24-31`；`spec.md:72`；工单 05 Comments `:19`（人工冒烟待 key） | ✅ |

## 10. 目录结构 / 文档索引（README L172–206）

- L174–198 目录树与 integration 分支实际文件一致（简写版，未列 `generated.py`、`tutor_messages.py`、`config.py` 与多数测试文件，但不构成错误）。✅
- L202–205 `GLOSSARY.md`、`docs/adr/0001`、`docs/agents/*`、`AGENTS.md` 均存在于 main checkout（也存在于 integration）。✅
- L206“`.scratch/…` 已纳入版本库；01–09 `resolved`、10–15 `needs-triage`” → main 上 `git ls-files .scratch` 返回 16 个文件（spec + 15 工单），15 个 `Status:` 行逐一核对：01–09 `resolved`（各文件 `:9`）、10–14 `needs-triage`（各 `:9`）、15 `needs-triage`（`:5`）。✅ —— 但与工单 09 自己的说法冲突，见 §12.2。

## 11. MVP 规格验收对照（README L208–225）

README 称“US 1–12 为 MVP，13–21 属正赛” → `spec.md:21`（标注规则）、`:23-34`（US1–12 无正赛标记）、`:35-43`（13–21 均标 `(正赛)`）。✅

| # | README 落点 | 真相源 | 结论 |
| --- | --- | --- | --- |
| 1 | `frontend/src/learner.ts` 生成匿名 ID | `learner.ts:1-17` | ✅ |
| 2 | `mastery.analyse` + `neutral_prior_mastery` | `mastery.py:39-61`；`config.json:4` | ✅（按 MVP 口径，无诊断题组） |
| 3 | `graph.select_knowledge_point` | `graph.py:138-158` | ✅ |
| 4 | `/api/example` + App.vue 例题区（随换点重取） | `api.py:52-60`；`App.vue:110-144,247-260` | ✅ |
| 5 | `question_generation` / `question_fallback` | `question_generation.py:46-61`；`question_fallback.py:91-129` | ✅ |
| 6 | `difficulty.difficulty_after` | `difficulty.py:31-57` | ✅ |
| 7 | `POST /api/answers` | `api.py:67-73`；`coordinator.py:137-145` | ✅ |
| 8 | 答错自动 `POST /api/tutor` + 泄题判定 | `App.vue:182`；`tutor_guidance.py:53-64` | ✅ |
| 9 | `POST /api/tutor` + 按题归属历史 | `api.py:89-109`；`coordinator.py:147-197` | ✅ |
| 10 | `/api/progress` + 进度卡 | `api.py:75-80`；`App.vue:350-372` | ✅ |
| 11 | 状态全由答题记录推演、匿名 ID 续上 | `coordinator.py:1-7,218-231`；`learner.ts:1-17` | ✅ |
| 12 | 提示词要求人教版术语；真实效果需有 key 冒烟（⚠️） | `question_generation.py:19-24`；`tutor.py:24-31`；工单 05 Comments `:19` | ✅（README 已标 ⚠️，属实） |

---

## 12. 漂移与矛盾

### 12.1 main 与 integration 的 README 不一致（已提交，确定存在）
main `dd30d17` 的 README 有 L1 ⚠️ 分支提示，integration `1509c92` 的同名文件没有（首行即 `# 自适应 AI 学习系统`）。这是 HEAD 提交刻意只改 main 的结果（`git show dd30d17` 提交说明：“仅改 main 的 README，不动代码、不合分支、不改默认分支”）。影响：在 integration 分支上阅读 README 的访客看不到“当前分支才是完整版”的反向说明；反过来，从 main 点进 integration 的人会看到同一份正文但缺提示。

### 12.2 规格/工单“是否纳入版本库”自相矛盾
- README `README.md:206`（main `dd30d17`）写“**已纳入版本库**”；`git ls-files .scratch` 实测 16 个文件，确实已跟踪，该句对 main 成立。
- 但拥有该事实的工单 `.scratch/…/issues/09-mvp-demo-polish.md:41` 仍写“README 引用的 `.scratch/` 规格与工单是本地未跟踪文件，不随版本库分发”。HEAD 提交把 README 改了，没有同步改工单 09，工单注释已过时。
- 更关键：integration 分支（`git ls-tree -r integration/… -- .scratch` 为空）**根本不含** spec/issues。README 描述的“完整版本”里，L206 与 L210 引用的那些路径并不存在；随 integration 分发的 README 也没有 L206 这一行。也就是说，README 的这两处引用只在 main 上可点开。

### 12.3 Element Plus：README 与一份未提交 ADR 冲突（进行中）
README L16、L94、L191 仍写“Vue 3 + Element Plus”，`frontend/package.json:14` 也确有 `element-plus ^2.14.9`，`App.vue:247-372` 使用 `<el-card>`/`<el-button>` 等。但 integration worktree 里有**未跟踪**的 `docs/adr/0002-remove-element-plus-handwritten-ui.md:1-15`：决定移除 Element Plus、全部手写 UI，并明确说 spec 实现决策 3/14 需修订。main 上还有未跟踪原型 `frontend/prototype/notion-ui.html`。该 ADR 尚未提交，因此 README 目前**不算写错**，但属于即将发生的漂移——若 0002 落地，需同步改 README L16/L94/L191、`App.vue` 与 `package.json`。

### 12.4 main 的 GLOSSARY 缺“难度档”定义
README L5/L48/L66 等大量使用加粗术语**难度档**，并声明“领域用语以 GLOSSARY.md 为准”（L7、L202）。main 的 `GLOSSARY.md:49-56` 只定义例题/变式题，没有“难度档”；integration 的 `GLOSSARY.md:51-54` 才补上该词条。由于 README 描述的是 integration 版本，这不算 README 的错，但 main 访客按索引查词会查不到。

### 12.5 质量门只列命令，未披露 `ruff format --check` 的已知失败
README L152–154 列出 4 条后端质量门命令，未说明当前状态。工单 09 Comments `:30`（以及 06/07/08 的对应行）明确：`ruff format --check .` 仍有 3 个 05 遗留文件不通过（`tests/test_deepseek.py`、`test_provider_interface.py`、`test_retry.py`）。其余门（pytest 202、mypy strict 47 文件、ruff check、npm run build）均通过。这是“完整性”层面的漂移，不是断言错误。

### 12.6 `start-dev.sh` 的“按需装依赖”条件比 README 字面更窄
README L94 写“脚本会按需创建 `backend/.venv` 并装 `.[dev]`、`npm ci` 装前端依赖”。实际 `start-dev.sh:9-20` 只在 **venv 不存在**时创建并装 `.[dev]`，只在 **`node_modules/.bin/vite` 不存在**时 `npm ci`；venv 已存在但缺依赖时不会补装。属于轻微措辞不精确。

## 13. 未能从一手资料验证的声明

1. **US 12“贴合人教版教材表述”的实际效果**（README L170、L225 ⚠️）：只能验证提示词里写了术语要求（`question_generation.py:19-24`、`tutor.py:24-31`），真实输出质量依赖真实 DeepSeek key；工单 05 Comments `:19` 的人工冒烟仍“待用户提供 key”。README 已自行标 ⚠️，没有夸大。
2. **“现场可演示”**（README L7、L111–118）：本次为静态代码核查，未启动前后端做现场演示；所有动线步骤都有代码/测试/工单冒烟记录支撑（工单 09 Comments `:33-34`），但没有本次独立实测。
3. **无 key 降级演示的端到端体验**（L118）：代码路径与工单冒烟 B（工单 09 Comments `:34`）可佐证，本次未复跑。

除此之外，README 的每条可证伪声明都找到了归属源文件，未发现“凭空宣称”的内容。

## 14. 关于“正赛”（呼应该主题的来源梳理）

- `spec.md:21` 定义标注规则：MVP＝6 天×4h 开题演示，正赛＝4 个月；`spec.md:35-43` 将 US 13–21 全部标为 `(正赛)`；`spec.md:93` 规划正赛＝“不做项 + 模拟学生仿真 + 真人试用 + 论文”。
- README 只在两处使用该词：L165（“ELO/遗忘曲线……那是正赛的模型演进对比”）与 L210（“13–21 属正赛”），两处均与 spec 一致。
- 工单层面，10–15 号均为正赛/遗留：`10` 指导者门户、`11` 题模板与 RAG、`12` ELO+遗忘曲线、`13` 模拟学生、`14` 部署与真人试用、`15` 答错定位口径（`needs-triage`，MVP 收尾遗留、正赛前必修，见 `issues/15-…:3`）。这解释了“正赛”为何高频出现：它是 spec 的阶段标签，不是某个具体功能名。

## 15. 本笔记的落点说明

Repo 现有约定：`AGENTS.md:5-13` 与 `docs/agents/issue-tracker.md:5-13` 规定 issue/spec 放 `.scratch/<feature-slug>/`，`docs/agents/domain.md:5-15` 规定领域文档是根 `GLOSSARY.md` + `docs/adr/`，`docs/agents/issue-tracker.md:20-25` 的 wayfinder 约定把 `Type: research` 的调研票放 `.scratch/<effort>/issues/NN-<slug>.md`。本笔记是**针对 README 的一次性研究产物**，不是 issue/spec，也不是 ADR，且仓库没有 `docs/research/` 或同类目录，因此新建 `docs/research/README-md.md` 存放；未修改任何既有文件。
