# 自适应 AI 学习系统（小学数学）

面向小学数学自学的多智能体学习系统：**学习者**打开即用（免注册），系统沿**知识图谱**诊断水平、规划下一步该练的**知识点**，由**出题**智能体按当前**难度档**生成**变式题**；作答后立即判分，**掌握度**随之更新，难度与路径自适应调整；答错或主动提问时，**Tutor** 以引导优先的方式陪学习者自己想出答案。

本仓库为本科毕业设计（完整范围收尾）：默认**知识图谱**含 28 个**知识点**（20 以内加减法、100 以内加减法与表内乘除法），五个智能体驱动完整学习循环（诊断→规划→练习→答疑）。在演示范围之上已补齐可选账号与**邀请码**、流式答疑、**指导者端**（任务、留言、变式题审核、教材语料与题包审核、答题记录明细、Token 统计、系统日志）、课本导入闭环、**掌握度** v2（ELO + 遗忘曲线）、遗忘曲线到期复习安排、**模拟学生**离线评估与掌握度算法对比。领域用语以 [`GLOSSARY.md`](GLOSSARY.md) 为准，编排架构见 [`docs/adr/0001-handwritten-agent-orchestration.md`](docs/adr/0001-handwritten-agent-orchestration.md)。

本地演示动线、评估数据归档与复现命令见 [`docs/phase-2-local-demo.md`](docs/phase-2-local-demo.md) 与 [`docs/evaluation/phase-2/README.md`](docs/evaluation/phase-2/README.md)。

## 架构

五个智能体由**协调者**编排；编排逻辑手写，LLM 调用统一收在 provider 层之下（ADR-0001：不用 LangGraph，答辩要能讲清原理）。

```mermaid
flowchart LR
    L["学习者<br/>浏览器 · 免注册匿名 ID"]
    subgraph FE["前端 Vue 3 · 组件手写 · :5173"]
        UI["例题讲解 / 答题卡 / Tutor 对话 / 看板摘要"]
    end
    subgraph BE["后端 FastAPI · :8000"]
        API["HTTP 端点<br/>app/api.py"]
        C["协调者（agent）<br/>app/coordinator.py"]
        A1["学情分析（agent）<br/>app/mastery.py"]
        A2["路径规划（agent）<br/>app/graph.py"]
        A3["出题（agent）<br/>app/question_generation.py"]
        A4["Tutor（agent）<br/>app/tutor.py"]
        P["provider 层<br/>app/providers/"]
        DB[("SQLite<br/>answer_records · generated_questions · tutor_messages")]
    end
    LLM["DeepSeek API<br/>或注入的假 provider"]

    L --> UI --> API
    API --> C
    C -->|"诊断"| A1
    C -->|"规划"| A2
    C -->|"练习"| A3
    C -->|"答疑"| A4
    A3 --> P
    A4 --> P
    P --> LLM
    C --> DB
```

| 智能体 | 职责 | 实现 |
| --- | --- | --- |
| **协调者** | 驱动学习循环的阶段流转，不保存会话状态；每次请求都从答题记录重新诊断 | `backend/app/coordinator.py` |
| **学情分析** | 依据答题记录估计各**知识点**的**掌握度**：默认 ELO 能力评分 × 遗忘曲线保持率，可切换最近 N 题滑动窗口基线；标出到期复习点 | `backend/app/mastery.py`、`elo.py`、`sliding_window.py` |
| **路径规划** | 在**知识图谱**上选点：先修已满足的到期复习点优先，其次未达标知识点沿先修顺序推进；全部达标则完成 | `backend/app/graph.py`（`select_knowledge_point`） |
| **出题** | 按**知识点** + **难度档**生成**变式题**，输出必须过程序化校验门；失败重试，重试耗尽降级为例题变形 | `backend/app/question_generation.py`、`question_validation.py`、`question_fallback.py` |
| **Tutor** | 引导优先的答疑：只问小问题、不直接给答案；回复泄题则换成兜底提示 | `backend/app/tutor.py`、`tutor_guidance.py` |

## 学习循环

四个阶段由协调者按请求驱动，循环往复（**没有**长驻会话状态：中断后凭匿名 ID 回来即自然接上）。

```mermaid
flowchart LR
    D["诊断<br/>学情分析刷新掌握度"] --> P["规划<br/>路径规划选点"]
    P --> Q["练习<br/>出题 → 作答 → 判分 → 升降档"]
    Q -->|"该点达标 / 需换点"| D
    Q -->|"答错或主动提问"| T["答疑<br/>Tutor 引导，不泄露答案"]
    T --> Q
```

- **诊断**：从答题记录重算各**知识点**的**掌握度**；默认 ELO + 遗忘曲线（久未练习保持率衰减），可配置滑动窗口作为对比基线；新**学习者**以入口**知识点**、中性先验 0.5 起步（演示范围不做诊断题组）。
- **规划**：先修依赖已满足、**掌握度**未达阈值（默认 0.8）的**知识点**优先；到期复习点（曾经达标但遗忘后跌破阈值）排在新知识点之前，多个到期点按保持率低者优先；全部达标则标记完成，留在最后练过的点上温故。
- **练习**：**出题**按**知识点**与当前**难度档**生成**变式题** → 学习者作答 → 程序判分 → **掌握度**更新 → 难度档升降（连对 2 题升档、答错 1 题降档）。
- **答疑**：答错自动触发或学习者主动提问；**Tutor** 一次只问一个小问题，不公布答案。答错即降档换题，但引导钉在**刚作答的那道题**上（提交与答疑都带 `question_id`），右栏会标明「正在讲上一题」。

阈值、掌握度算法、ELO 参数与遗忘半衰期都在 [`backend/app/data/config.json`](backend/app/data/config.json)，改配置不用改代码。

## provider 解耦与降级

所有 LLM 调用走 `backend/app/providers/` 的统一接口（`LLMProvider.complete(LLMRequest)`），生产实现是 `DeepSeekProvider`（外套最简重试），测试注入 `ScriptedProvider` / `ReferenceVariantProvider`，**自动化测试绝不联网**。换模型只换 provider 这一层。

降级不是异常兜底，而是契约的一部分：

| 场景 | 行为 |
| --- | --- |
| 出题：provider 超时 / 坏输出耗尽 3 次重试 | 用**例题**程序化变形出一道题，同样过校验门、同样按出题位缓存；`/api/question` 仍回 **200**，响应带 `degraded: true` |
| 出题：连降级都做不出（内容配置异常） | 回 **503** + 中文原因，不泄露成 500——最后一道防线 |
| 答疑：provider 故障 / 回复泄题 / 空回复 | 换成确定性兜底提示，照常 **200**，消息带 `degraded: true` |
| 前端 | 出题降级与答疑降级共用一套提示样式与语气，分别说明是哪一端连不上；同一道题只提示一次，不阻塞作答 |

降级是**逐位**的：出错题位固化降级题（不事后覆盖，否则取题与判分会错位），下一个出题位重新尝试 LLM，provider 恢复即自愈。

## 快速开始

前置：Python 3.11+、Node 20+。仓库根目录一键起前后端：

```bash
./start-dev.sh
```

脚本会按需创建 `backend/.venv` 并装 `.[dev]`、`npm ci` 装前端依赖，然后同时起后端 `:8000` 与前端 `:5173`（Vite 把 `/api` 代理到 8000，前端只访问一个源）。Ctrl-C 一起停。

手动起也可以（Linux / macOS；Windows PowerShell 把 `.venv/bin/python` 换成 `.venv\Scripts\python.exe`）：

```bash
cd backend && python3 -m venv .venv && ./.venv/bin/python -m pip install -e '.[dev]'
./.venv/bin/python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
cd frontend && npm ci && npm run dev
```

环境变量：

| 变量 | 作用 | 缺省 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | 生产 provider 的 key。**不配也能启动并练习**，只是题目来自例题变形、答疑走兜底提示；课本导入会降级为只按标题切片段、题包生成回 503 | 未配置时用 `_MissingKeyProvider`，应用照常启动 |
| `ADAPTIVE_MATH_DB` | SQLite 文件路径 | `backend/data/learning.sqlite3` |
| `ADAPTIVE_MATH_CONFIG` | 集中配置路径 | `backend/app/data/config.json` |

## 演示动线（开题现场）

1. 打开 <http://localhost:5173> —— 左侧栏：练习、学习分析、任务、留言、设置、账号可用；练习页从上到下：💡 例题讲解（没练过的知识点默认展开）、题目块与答题卡、📊 看板摘要，右栏是 Tutor 对话。默认匿名，无需登录。
2. 看例题讲解 → 在答题卡输入答案 → 提交。**答对**：绿色 callout「答对啦！」并换下一题；连续答对 2 题，题面「难度」标签从「中」升到「高」。**答错**：红色 callout「再想想看」+ 反馈详情（上一题题面 / 我的作答 / 知识点 / 档位），例题块自动收起，Tutor 自动出现引导语（真流式：后端 SSE 逐片下发、界面边收边长，只提问、不给答案）。
3. 在 Tutor 输入框追问「为什么要先凑十？」——得到针对屏幕上这道题的进一步引导；同一道题的对话会保留，换题才开新一段。
4. 展开 📊 看板摘要：当前知识点掌握度与 80% 达标线；「学习分析」页看全部知识点的掌握度视图，「正在学」沿先修边前进。
5. 刷新页面 —— 凭浏览器里的匿名 ID 回到同一进度，题目与对话不重来。
6. 现场无网 / 无 key 时的降级演示：不配 `DEEPSEEK_API_KEY` 重启后端，全程仍能做题与答疑，题目上方与 Tutor 区各出现一句「暂时连不上」的统一提示，闭环不中断。
7. 完整范围账号动线（可选）：设置页或侧栏「登录 / 注册」注册后，账号页显示 6 位邀请码；点侧栏底部「指导者端」注册指导者，输入邀请码添加学习者并查看掌握度。换设备用账号登录即可续上原进度，不注册的匿名路径完全不受影响。

## 第二阶段本地演示动线（完整范围）

详细步骤、命令与验收对照见 [`docs/phase-2-local-demo.md`](docs/phase-2-local-demo.md)。要点：

1. **课本导入闭环**：`./start-dev.sh` 启动后进入指导者端「教材语料」上传教材/课表（AI 草案与题包生成需 `DEEPSEEK_API_KEY`；无 key 时上传降级为只切片段、题包生成回 503）→ 逐条审核接受知识点/先修边/教材片段/映射 → 为新知识点生成题包（例题 + 低/中/高三档题 + 难度带）→ 审核接受后新知识点合并进图谱并进入学习循环（指导者端「任务」可布置给已绑定学习者；总览可查看答题记录明细）。
2. **默认 28 知识点图谱**：`GET /api/knowledge-graph` 返回 28 个知识点 / 36 条先修边，覆盖 20 以内、100 以内加减法与表内乘除法。基线 28 点随内容骨架提交，入库前与导入题包走同一套校验门（例题可被降级路径解析且等式有合法整数解、每道题过算式校验门、三档题与难度带齐全）；后续可继续通过课本导入闭环接受新知识点题包来扩充图谱，`tests/test_content.py` 逐点核验这套规则。
3. **掌握度 v2 与到期复习**：默认 ELO + 遗忘曲线；`/api/progress` 每个知识点带 `rating`、`retention`、`review_due`。搁置超过半衰期（默认 7 天）后掌握度跌破阈值的知识点进入复习安排并优先被路径规划选中；本地快速演示可用 `ADAPTIVE_MATH_CONFIG` 临时调小 `elo_half_life_days`，确定性验证见 `tests/test_forgetting_review.py`。
4. **模拟学生评估与算法对比**：运行下方离线 CLI，归档报告位于 [`docs/evaluation/phase-2/`](docs/evaluation/phase-2/README.md)。

## API 一览

所有学习者端点用 `X-Learner-Id` 头标识匿名学习者（前端首次访问生成并存在 localStorage）；**已登录时会话 Cookie 优先**，请求头被忽略，所以换设备登录能接回原进度。指导者端点在 `/guide` 区，用独立的 `guide_session` Cookie。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/knowledge-graph` | 公共内容：知识点、例题、先修边 |
| GET | `/api/example` | 当前**知识点**的**例题**讲解（练习前可见） |
| GET | `/api/question` | 当前**知识点**在**当前档**的下一道**变式题**（含 `difficulty`、`degraded`，不含答案） |
| POST | `/api/answers` | 提交作答（带 `question_id`），立即返回对错；答对时一并带回**解题步骤**，答错不带；题目已翻页回 **409** 且不落记录；是否换点由协调者按掌握度重新规划 |
| GET | `/api/questions/{question_id}/solution` | 某道题的**解题步骤**（答错后点「看步骤」才请求）；**仅本人已作答的题可取**，未作答、题不存在或旧题没有步骤回 **404** |
| GET | `/api/answers` | 本人的答题记录（题目快照、难度、对错、时间） |
| GET | `/api/progress` | 当前在练的知识点、已掌握数、各点掌握度。每个点的掌握度都带估计口径：`prior`（中性先验）、`threshold`（达标线）、`window_size`（窗口 N）、`sample_sufficient`（该点答题数是否够 N）、`recent_attempts`（窗口内逐条 `{question_id, correct, ts}`，旧→新）——口径由后端下发，前端不写死 0.8/3 |
| GET | `/api/tasks` | 布置给本人的**学习任务**与进度（任务页；已撤销的不显示，布置人已解绑的也只在做完后保留） |
| GET | `/api/messages` | **指导者**写给本人的留言，只读，按写下先后 |
| POST | `/api/tutor` | 答疑；`message` 为空表示「我答错了，引导我」，`question_id` 指定答疑对象（缺省为当前题） |
| POST | `/api/tutor/stream` | 同上，但走 SSE：`delta` 事件逐片下发正文，`done` 事件带最终正文与 `degraded`；客户端以 `done.text` 为准 |
| GET | `/api/tutor` | 某道题上的答疑历史（刷新后回看），`?question_id=` 缺省为当前题 |
| POST | `/api/learners/register` | 可选注册：把当前匿名 ID 绑定为账号并下发 `learner_session`，原答题记录不搬 |
| POST | `/api/learners/login` | 学习者登录；换设备凭账号取回原 ID 下的进度 |
| GET | `/api/learners/session` | 当前身份：匿名只回本地 ID，注册后才回账号与邀请码 |
| POST | `/api/learners/logout` | 退出登录；匿名 ID 与答题记录保留 |
| POST | `/guide/register` | 指导者注册并下发 `guide_session` |
| POST | `/guide/login` | 指导者登录 |
| GET | `/guide/session` | 当前指导者；未登录回 401 |
| POST | `/guide/logout` | 指导者退出 |
| GET | `/guide/learners` | 已绑定的学习者列表（含当前知识点与掌握数量） |
| POST | `/guide/learners` | 凭 6 位邀请码添加学习者；错误码 404，重复绑定 409 |
| DELETE | `/guide/learners/{learner_id}` | 解除绑定 |
| GET | `/guide/learners/{learner_id}/progress` | 查看已绑定学习者的掌握度，仍由答题记录推演（与 `/api/progress` 同一模型，含上面的估计口径字段） |
| GET | `/guide/learners/{learner_id}/answers` | 已绑定学习者的练习记录明细，与学习者自己的 `/api/answers` 是同一份记录 |
| GET | `/guide/trace` | **agent 轨迹时间线**（trace v0，见下文「可观测性」）：新行在前；`limit` 默认 50、上限 500；`?learner_id=` 可选，只看一位**已绑定**学习者，未绑定回 404；鉴权复用指导者会话 `guide_session` Cookie（无凭证 401） |
| GET | `/guide/tasks` | 自己布置的任务与进度（最近布置在前，已撤销的带撤销时间） |
| POST | `/guide/learners/{learner_id}/task-draft` | 任务 AI 建议草案，**不落库**；provider 不可用时回确定性草案并标 `degraded`（AI 建议、人拍板） |
| POST | `/guide/tasks` | 布置任务（指导者确认后才生效）；同知识点已有进行中的任务回 409 |
| POST | `/guide/tasks/{task_id}/cancel` | 撤销任务；已做完回 409 |
| POST | `/guide/learners/{learner_id}/messages` | 给已绑定学习者写一条留言；空留言回 422 |
| GET | `/guide/messages` | 自己写过的留言，最近写的在前 |
| POST | `/guide/corpus/uploads` | 上传教材/课表（base64 JSON），AI 起草待审核草案；模型不可用时降级为按标题切片段 |
| GET | `/guide/corpus/uploads` | 历次上传与草案处理情况 |
| GET | `/guide/corpus/uploads/{upload_id}/drafts` | 某次上传抽出的知识点/先修边/片段/映射草案 |
| POST | `/guide/corpus/drafts/{draft_id}/accept` | 接受草案（请求体平铺覆盖字段）；涉及图谱的变更会触发协调者重载图谱 |
| POST | `/guide/corpus/drafts/{draft_id}/reject` | 拒绝草案；已接受的不能改判拒绝（409） |
| GET | `/guide/corpus/fragments` | 已入库教材片段与知识点映射，可按 `knowledge_point_id` 过滤 |
| GET | `/guide/corpus/knowledge-points` | 已登记新知识点及题包状态（缺失/待审/已启用/已拒绝） |
| POST | `/guide/corpus/knowledge-points/{point_id}/package` | 为新知识点生成题包（例题 + 三档题 + 难度带），落为待审核；provider 异常或输出不合规重试一次，仍失败记系统日志并回 503 |
| POST | `/guide/corpus/knowledge-points/{point_id}/package/accept` | 接受并启用题包；已拒绝的题包需先重新生成（409）；成功后新知识点进入图谱与学习循环 |
| POST | `/guide/corpus/knowledge-points/{point_id}/package/reject` | 拒绝待审题包；已启用的不能改判拒绝（409） |

系统组其余端点：变式题审核 `GET /guide/questions`、`GET /guide/questions/stats`、`POST /guide/questions/{question_id}/review`；Token 统计 `GET /guide/token-stats`；系统日志 `GET /guide/logs`。

响应模型见 `backend/app/schemas.py`（教材语料与题包响应模型在 `backend/app/corpus_api.py`）。口令用 PBKDF2-HMAC-SHA256 加盐慢哈希，明文不落库；会话令牌存 SQLite、经 HttpOnly + SameSite=Lax Cookie 传递。

## 可观测性（agent 轨迹）

系统在 **LLM 调用的边界**上把每次调用记成一行结构化轨迹（**trace v0**），落 `agent_traces` 表，经 `GET /guide/trace` 只读下发，供导师评审时核对「哪个智能体、就哪道题、用哪个 provider、成功还是降级、花了多久、产出了什么」。**行由后端生成，前端零拼装、零补全**——「可解释性」拿得出可核对的行，而不是界面上编出来的说明。

轨迹覆盖 provider 调用边界（出题、Tutor 非流式与流式），**外加两条兜底行**：出题重试耗尽改用例题变形时，协调者补记一行 `provider=fallback`；**Tutor 故障**（调用失败、空回复）换成兜底提示时同样补一行 `provider=fallback`，摘要就是学习者看到的那条兜底提示——让时间线不只留一串失败、而无「最后用了兜底」的记录。泄题护栏那行本身已经记了兜底提示，不重复记第二行。除此之外不是全链路日志；Token 用量不记（属完整范围的 `llm_calls`，见 #8）。

### trace v0 的 13 字段（+ 自增主键 `id`）

| 字段 | 含义 |
| --- | --- |
| `id` | 自增主键；时间线按它倒序，前端据此高亮最新一行 |
| `ts` | 写入时刻（UTC，ISO 8601） |
| `learner_id` | 归属**学习者**（匿名 ID 或已注册账号绑定的同一 ID） |
| `agent` | 字符串：v0 只有 `question_gen` / `tutor` |
| `question_id` | 稳定题 ID（由出题位决定，见实现决策 17），据此与屏幕上的那道题对齐 |
| `knowledge_point` | **知识点** ID；显示名称由前端取图谱数据补，轨迹行不冗余存 |
| `difficulty` | **难度档**：`low` / `medium` / `high` |
| `attempt` | 重试序号，0 起；出题每次尝试一行，兜底行接在最后一次尝试之后（如 3 次重试后为 3）；Tutor 每次调用一行、固定 0，故障兜底行接在其后为 1 |
| `outcome` | `ok` / `failed` / `degraded`，语义见下 |
| `degraded_reason` | 降级或拒绝的原因，`outcome=degraded` 时必填 |
| `provider` | 产出这一行的来源：`deepseek`（真实调用）/ `missing_key`（缺 key 的占位实现）/ `fallback`（出题重试耗尽后的例题变形、Tutor 故障换上的兜底提示——都不是一次 provider 调用）；测试注入的假实现记为 `scripted` |
| `latency_ms` | 调用边界耗时（毫秒） |
| `input_kind` | 输入形态：`question_generation` / `tutor_reply` / `tutor_stream` |
| `output_summary` | 产出摘要，由后端截断（正文 120 字、原因 200 字） |

`id` 是自增主键，其余 13 项即契约所说的「trace v0 的 13 字段」；表宽 14 列，完整率按这 13 项数。

**三条约束**（锁定契约，改表前先改规格）：

1. `output_summary` **只由后端生成**——前端不参与、不补全；
2. `outcome=degraded` ⇒ `degraded_reason` **必填**；
3. `agent` 是**字符串**而非库枚举：4 个月后加 `mastery_analysis` / `path_planning` 不用改表。

### outcome 三种语义

| outcome | 含义 | 与响应契约的关系 |
| --- | --- | --- |
| `ok` | provider 产出了可用结果 | 正常路径 |
| `failed` | provider 有输出，但被校验门或解析拒绝（会重试） | 该次尝试失败，仍可回 200 |
| `degraded` | 系统走了兜底：provider 不可用（缺 key、超时、故障、空回复），或模型回复被护栏换掉（Tutor 泄题），或出题耗尽重试改用例题变形、Tutor 故障换成兜底提示（这两条是兜底行） | 对应响应/消息里的 `degraded: true`；兜底行的 `output_summary` 是实际下发给学习者的兜底内容 |

`outcome` 描述的是**学习者实际拿到的东西是怎么来的**：`ok` = 模型原话，`failed` = 这次尝试作废（会重试），`degraded` = 后端换上了兜底内容（兜底提示或例题变形）。因此 `degraded` 行与响应里的 `degraded: true` 一一对应；看轨迹时不必再从响应反推「学习者到底看到了模型还是兜底」。

### 写入策略：绝不阻断答题

独立 SQLite 连接、同步写、**50ms 超时**；任何 sqlite 异常一律吞掉，只累加失败计数并打一行 warning 日志，既不让作答等轨迹，也不因此回 5xx。代价是极端并发下可能少一行——所以轨迹完整率要实测，不能假定 100%。

### 怎样核对一份轨迹

```bash
# 1) 登录指导者端，把会话 Cookie 存到文件（无凭证回 401）
curl -s -c /tmp/guide.txt -o /dev/null -w '%{http_code}\n' \
  -X POST http://127.0.0.1:8000/guide/login \
  -H 'Content-Type: application/json' -d '{"username":"导师","password":"…"}'
# 2) 取最近 20 行（limit 默认 50，上限 500）
curl -s -b /tmp/guide.txt 'http://127.0.0.1:8000/guide/trace?limit=20' | python -m json.tool
# 3) 只看一位学习者（必须已绑定，否则 404）
curl -s -b /tmp/guide.txt 'http://127.0.0.1:8000/guide/trace?learner_id=<匿名 ID>'
```

鉴权口径已实测（2026-12-09）：无凭证 401、注册/登录后 200、`?learner_id=` 未绑定 404、绑定后 200——与 `/guide` 区其余端点共用同一道 `require_guide` 闸门，**没有**另一套 `X-Guide-Token` 头。

看一份轨迹时对三件事：① 最新一行的 `ts`、`question_id` 是不是刚才那次调用、屏幕上那道题；② 有 key 时 `provider=deepseek` + `outcome=ok`，不配 key 时 `provider=missing_key` + `outcome=degraded` 且 `degraded_reason` 有内容；③ **字段完整率**——按**适用字段**统计：逐行数 13 个字段，`degraded_reason` 只在 `outcome=degraded` 时适用，`output_summary` 在 provider 未产出任何内容时（缺 key / 故障 / 空回复）不适用、不计入分母；其余字段一律要求非空。完整率 = 非空字段数 / 适用字段数。有 key 与无 key 各录一轮再报数字；**具体数值以评审前实测为准**，本工单不写死。

## 评审当天 runbook（导师评审包 D4）

1. **起后端**：`cd backend && ./.venv/Scripts/python.exe -m uvicorn app.main:app --reload --port 8000`；或仓库根目录 `./start-dev.sh` 一起起前后端。没配 `DEEPSEEK_API_KEY` 也能起，直接走降级路径（见下）。
2. **造轨迹**：<http://localhost:5173> 上做一题（出题落一行）、答错让 Tutor 引导或主动追问一次（答疑落一行）。
3. **看轨迹**：指导者端注册/登录 → 凭**邀请码**绑定该学习者 → 总览页的轨迹时间线（评委区）；要直取原始数据也有一旁路：下面 curl 打 `/guide/trace`。
4. **要重来时**：见「重置两法」。
5. **演示没有 key / 断网的降级**：见「无 key 切换命令」。
6. **视频**：由使用者在本地录制（纯**无声**录屏，画面含后端终端或浏览器网络面板，按三观察点组织：可解释性证据、MAS 必要性话术收敛为「可解释性 + 工程兜底」、工程兜底不白屏）。本工单只交付这两段操作说明，**不含录屏文件**。

### 重置两法（复用现有机制，零新代码）

| 做法 | 效果 | 注意 |
| --- | --- | --- |
| 设置页「清空本地数据」 | 浏览器丢掉当前匿名 ID，刷新后拿到新匿名 ID，进度从零开始 | 旧记录仍在库里、按旧 ID 隔离，不影响演示；要连库一起清看下一行 |
| 删 `backend/data/learning.sqlite3` 后重启后端 | 答题记录、账号、绑定、任务、留言、**轨迹**一并清零 | 先停后端再删；表结构在启动时自动重建。若改过 `ADAPTIVE_MATH_DB`，删它指向的那个文件 |

### 无 key 切换命令

```bash
# 入降级路径：不设 DEEPSEEK_API_KEY 重启后端（bash）
unset DEEPSEEK_API_KEY
cd backend && ./.venv/Scripts/python.exe -m uvicorn app.main:app --reload --port 8000
# 回到真实 provider
DEEPSEEK_API_KEY=sk-... ./.venv/Scripts/python.exe -m uvicorn app.main:app --reload --port 8000
```

降到降级路径后：题目来自**例题**程序化变形（响应 `degraded: true`）、答疑走确定性兜底提示，闭环不中断；轨迹里新行是 `provider=missing_key` + `outcome=degraded`，原因写明「未配置 DEEPSEEK_API_KEY」。Key 配回来后新出题位重新尝试 LLM，无需清库。

## 数据模型

SQLite 表（`backend/app/db.py`）：

- `answer_records`：答题记录——学习者 ID、题目快照（ID/题面/知识点/难度档）、作答、对错、时间。**学习者的掌握度与难度档都由它推演，不另存状态。**
- `generated_questions`：变式题缓存——按（知识点, 难度档, 档内第几题）唯一，含题面、答案、解题步骤、来源（`llm` / `fallback`）与审核状态（`review_status` / `reviewed_at`）。内容是公共的，学习者之间共享同一道题；缓存是判分不错位的前提（LLM 输出不可复现）。
- `tutor_messages`：答疑消息——按（学习者, 题目）归属，含角色、正文、是否降级、时间。
- `learners`：可选学习者账号——以原匿名 ID 为主键，加账号名、口令摘要与 6 位邀请码；注册不复制答题记录。
- `guide_accounts`：指导者账号，与学习者 ID 空间隔离。
- `guide_learners`：指导者↔学习者绑定关系，按（指导者, 学习者）唯一。
- `sessions`：两种主体的会话令牌与有效期，30 天过期。
- `learning_tasks`：**学习任务**——指导者、学习者、**知识点**、题量、截止时间、撤销时间，外加布置那一刻的答题游标（之后同知识点的作答才算任务进度）。进度不落库，每次从答题记录数出来。
- `guide_messages`：**指导者**留言——指导者、学习者、正文、时间；学习者只读。
- `agent_traces`：**agent 轨迹 v0**——13 字段（`id`、`ts`、`learner_id`、`agent`、`question_id`、`knowledge_point`、`difficulty`、`attempt`、`outcome`、`degraded_reason`、`provider`、`latency_ms`、`input_kind`、`output_summary`），`(learner_id, id)` 建索引供 `GET /guide/trace` 倒序取。**`agent` 存字符串、不用库枚举**（4 个月后加 `mastery_analysis` / `path_planning` 不改表）；不存 Token 用量（属 #8 完整范围）。
- `llm_calls`：每次 provider 调用一行（含失败），记录 Token 统计；上游未上报 usage 时留 NULL，不伪造 0。
- `system_logs`：结构化系统日志——降级事件、provider 错误、5xx、`corpus_extract`、`point_package`、`graph_merged_failed` 等。
- 教材语料与课本导入闭环：`corpus_uploads`（上传原文）、`corpus_drafts`（待审/已接受/已拒绝草案）、`corpus_fragments`（已入库教材片段）、`knowledge_fragment_links`（知识点↔片段映射）、`extra_knowledge_points`（只登记的新知识点）、`extra_graph_edges`（扩展先修边）、`extra_point_packages`（新知识点题包：`pending` / `accepted` / `rejected`）。**只有 `accepted` 题包会由图谱加载合并进 `KnowledgeGraph`**，拒绝或损坏题包不影响基线图谱。

内容骨架是人工整理的 28 个**知识点** / 36 条先修边 / 每点三档参考题、例题与难度带：`backend/app/data/knowledge_graph.json`。这 28 个点入库时按与导入题包相同的校验门校验（例题可降级且等式有合法整数解、每题过算式校验门、三档与难度带齐全），之后也可继续用课本导入闭环扩充。

## 离线模拟学生评估与掌握度算法对比

离线脚本驱动真实学习循环（诊断→规划→练习→判分），用可注入 provider 扮演**模拟学生**，
默认走离线 fake provider、不访问真实 API；固定随机种子与确定性时钟下报告可复现：

```bash
cd backend
# 单算法报告（缺省掌握度算法为集中配置里的 elo）：输出 simulated_eval_report.json / .md
./.venv/bin/python scripts/evaluate_simulated_students.py \
    --students 3 --level 0.8 --error-pattern random --rounds 200 --seed 42 \
    --output-dir ../docs/evaluation/phase-2
# 并行对比滑动窗口与 ELO + 遗忘曲线：输出 simulated_eval_comparison.json / .md
./.venv/bin/python scripts/evaluate_simulated_students.py \
    --students 3 --level 0.8 --error-pattern random --rounds 200 --seed 42 \
    --algorithm compare --output-dir ../docs/evaluation/phase-2
```

Windows 下把 `./.venv/bin/python` 换成 `./.venv/Scripts/python.exe`。

- `--algorithm elo | sliding_window | compare`：指定单算法或并行对比；缺省沿用集中配置。
- `--provider fake | offline | deepseek`：`fake`（默认，兼容旧用法）与 `offline` 都构造离线 `OfflineProvider`（报告里的 provider 名为 `offline`）；`deepseek` 需配置 `DEEPSEEK_API_KEY`。
- 对比报告在同一批模拟学生（相同数量、水平、错误模式、轮次与种子）上分别运行两种算法，
  每次运行使用独立 SQLite 与新建 provider；包含运行配置、算法参数、汇总指标对比
  （差值 = `elo - sliding_window`）与各模拟学生对比，指标可由逐轮记录复算。
- 已归档的离线评估报告与复现说明见 [`docs/evaluation/phase-2/`](docs/evaluation/phase-2/README.md)：3 名模拟学生、水平 0.8、`random` 错误模式、200 轮、种子 42，固定种子重跑逐字节一致。

## 测试与质量门

```bash
cd backend
./.venv/bin/python -m pytest -q                       # 508 条：主缝隙 HTTP，另有纯函数与 provider 缝隙
./.venv/bin/python -m mypy --strict app tests
./.venv/bin/python -m ruff check app tests
./.venv/bin/python -m ruff format --check app tests
cd ../frontend && npm run build                       # vue-tsc 类型检查 + vite 构建
```

Windows 下把 `./.venv/bin/python` 换成 `./.venv/Scripts/python.exe`。

测试口径（见 `.scratch/adaptive-math-tutor/spec.md` 的 Testing Decisions）：**主缝隙是 HTTP API 层**，断言学习者看到的题、反馈、进度与落库快照；LLM 由脚本化假 provider 驱动并可注入超时/坏输出，真实 DeepSeek 不进自动化测试。规格授权的两处辅助缝隙（滑动窗口**掌握度**、图谱选点）做函数级测试；校验门、例题变形、泄题判定、难度档另有纯函数测试——都是无 I/O 的确定性算法，边界用例在 HTTP 层构造代价过高（略超出规格点名的两处，属有意扩展）。流式答疑在 HTTP 缝隙断言**事件序列**（`delta` 拼起来等于 `done` 正文、降级与泄题截断路径），真实首片时机交给人工冒烟：

```bash
cd backend
# 端点口径（推荐）：起好后端，量「发出请求 → 第一条 delta」，含题目定位与出题
ADAPTIVE_MATH_BASE_URL=http://127.0.0.1:8000 ./.venv/Scripts/python.exe scripts/smoke_deepseek_stream.py
# provider 口径：只量上游，用来区分「上游慢」还是「我们慢」
DEEPSEEK_API_KEY=sk-... ./.venv/Scripts/python.exe scripts/smoke_deepseek_stream.py
```

## 已知限制（如实说明）

- **无 key 时的内容质量**：降级题来自例题程序化变形，题型单一；答疑是固定兜底提示。系统保证「闭环不中断」，不保证「讲解质量」。
- **泄题判定是规则启发式**（`tutor_guidance.reveals_answer`）：隐蔽泄题可能漏判；模型偶发「等于 X」紧跟答案数字时可能误判，学习者会看到兜底提示但仍可继续解题。
- **掌握度默认是 ELO + 遗忘曲线**（能力评分 × 按半衰期衰减的记忆保持率，参数在 `config.json`），滑动窗口（最近 3 题正确率）保留为可配置对比基线；ELO 参数是演示默认值，未按真实学生数据标定。
- **课本导入闭环的 AI 草案与题包生成依赖真实 provider**：未配置 `DEEPSEEK_API_KEY` 时上传只降级为按标题切片段、题包生成返回 503（学习循环本身仍可走降级题与兜底提示）；完整闭环由自动化测试与配置 key 后的本地演示覆盖。
- **离线评估只衡量学习循环与算法**：默认 provider 是离线 `OfflineProvider`（确定性出题变形与模拟学生作答），不代表真实 LLM 出题/讲解质量；固定种子下可逐字节复现。
- **遗忘复习的本地 UI 演示需要缩短半衰期**：默认半衰期 7 天，正常使用时到期复习不会立刻出现；可按 [`docs/phase-2-local-demo.md`](docs/phase-2-local-demo.md) 用临时配置调小 `elo_half_life_days`，或直接运行确定性时钟测试 `tests/test_forgetting_review.py`。
- **不做诊断题组**：新学习者从入口知识点、中性先验起步，前几题的表现决定后面去哪。
- **调参偏紧**：窗口 3 / 阈值 0.8 / 连对 2 升档 ⇒ 掌握一个知识点要连对 3 题且含一道高档题；演示前可按需放宽 `config.json`。
- **单机单实例**：SQLite、无部署/并发优化/移动端适配；这是演示范围明确排除的。
- **前端无独立「问问 Tutor」按钮**：靠输入框 + 答错自动触发满足验收；换学习者在设置页「清空本地数据」，刷新后获得新匿名 ID。
- **Tutor 流式是「分片 + 收尾校准」**：`POST /api/tutor/stream` 用 SSE 逐片下发（DeepSeek `stream=true` 透传），前端边收边追加；泄题护栏逐片复查**整段已收到的文本**，并把末尾正在报出的那截（「答案是 1」这种还没说完的数字）先压住不发，命中就停止下发、把整段换成兜底提示，客户端以 `done.text` 覆盖已收到的分片。所以学习者可能先看到半句话再被换掉，但答案（含多位数）不会流出去。
- **流式回复不落半句**：学习者中途关页面（客户端断流）时这条回复不落库——宁可没有，也不把截断的讲解留在历史里；刷新后可以重新提问。
- **右栏 Tutor 默认显示当前题的对话**：答错后会切到刚答错的那道题（带「正在讲上一题」标注），答对或刷新页面回到当前题；同一道题上默认只留最近一轮，更早的消息用「展开更早的 N 条对话」按题展开。
- **答题记录里没有 `question_id` 的唯一约束**：重复提交靠「题已翻页」的 409 拦住（同一道题第二次提交必然翻页），不是数据库层去重。
- **账号是轻量实现**：PBKDF2 迭代次数固定、无改密/找回、无 CSRF 令牌（靠 SameSite=Lax + 同源 JSON 请求），面向毕设演示而非公网生产；邀请码只回答「绑定谁」，不是第二重身份认证。
- **邀请码只给已登录的学习者看**：设置页/账号页在会话成立后才展示；指导者输入错码回 404，不泄露该码对应谁。
- **口径调整只对真实 provider 有意义**：提示词已要求按人教版术语（如「进位」「退位」「凑十法」）表述，实际效果需用真实 key 人工冒烟，自动化测试只验证提示结构与降级契约。
- **轨迹只埋 provider 调用边界（+ 出题与 Tutor 兜底行）**：出题与 Tutor 的每次 LLM 调用各记一行，出题降级、Tutor 故障换兜底时各多一行 `provider=fallback`，不是全链路日志；埋点写失败吞掉只计数，极端并发下可能少一行——故完整率按评审前实测报，不假定 100%。不记 Token 用量（属 #8）。
- **`/guide/trace` 只回答「这次调用发生了什么」**：没有 trace JSON 导出、没有固定种子/预置画像、不做 UI 回放与快照、不做反事实对照——评审包 4 天内明确不做；要更强的可解释性证据须另行立项。

## 目录结构

```
backend/
  app/
    api.py                  HTTP 端点（只做适配）
    coordinator.py          协调者：学习循环阶段流转 + 答疑编排
    mastery.py  elo.py  sliding_window.py   学情分析：ELO + 遗忘曲线 / 滑动窗口基线
    graph.py                路径规划选点 + 内容骨架校验
    difficulty.py           难度档与出题位推演
    question_generation.py  出题：调 provider、过校验门、重试
    question_validation.py  校验门：算式正确性、数值范围、档位相符
    question_fallback.py    出题降级：例题程序化变形
    tutor.py  tutor_guidance.py     Tutor 与泄题判定
    corpus.py  corpus_api.py        教材语料与图谱构建（上传/草案审核/片段映射）
    point_package.py        新知识点题包：AI 起草、校验、审核启用与合并
    review.py  review_api.py        变式题审核
    simulated_evaluation.py  simulated_student.py  evaluation_cli.py    离线评估与报告
    providers/              provider 层（deepseek / fake / offline / retry）
    db.py  models.py  records.py  content.py  config.py  schemas.py
    security.py            口令哈希、会话令牌、6 位邀请码
    accounts.py            学习者/指导者账号、绑定关系、会话仓储
    identity.py            学习者身份解析：会话优先，匿名请求头兜底
    account_api.py  guide_api.py    账号端点与 /guide 区
    task_api.py  message_api.py  tasks.py  guide_messages.py    学习任务与留言
    agent_traces.py         agent 轨迹埋点（trace v0）：写一行、读时间线
    llm_calls.py  usage_api.py  usage_stats.py    Token 统计
    system_log.py  log_api.py  log_query.py       结构化系统日志
    data/                   config.json、knowledge_graph.json
  scripts/
    evaluate_simulated_students.py  离线模拟学生评估 / 算法对比 CLI
  tests/                    HTTP 缝隙测试 + 假 provider
frontend/
  src/App.vue               壳：可收起侧栏 + 顶栏三档字号 + 两端切换
  src/views/                PracticeView 练习页（块模型 + Tutor 真流式）、AnalyticsView 学习分析、SettingsView 设置、AuthView 学习者账号
  src/views/guide/          指导者端：教材语料、变式题审核、任务、留言、评委区、Token 统计、系统日志
  src/GuideApp.vue          指导者端：登录注册 + 总览（凭邀请码添加学习者、掌握度与练习记录）
  src/styles.css            Notion 令牌与基础件（块 / callout / 按钮 / 输入 / 条形）
  src/fontScale.ts          三档字号（html[data-fs] + localStorage）
  src/learner.ts            匿名学习者 ID（localStorage）
  src/auth.ts               账号会话状态与 API 适配（不用状态库）
docs/
  adr/0001-…                手写编排 / provider 解耦的决策
  adr/0002-…                移除 Element Plus、UI 组件全部手写的决策
  phase-2-local-demo.md     第二阶段本地演示动线与验收对照
  evaluation/phase-2/       模拟学生评估与算法对比归档报告
  agents/                   agent 协作约定（工单、triage、领域文档）
GLOSSARY.md                 领域词汇表（写文档与命名先查它）
start-dev.sh                一键起前后端
```

## 文档索引

- [`GLOSSARY.md`](GLOSSARY.md)：领域用语，文档与代码命名以此为准
- [`docs/phase-2-local-demo.md`](docs/phase-2-local-demo.md)：第二阶段本地演示动线、遗忘复习与评估 CLI 复现、验收对照
- [`docs/evaluation/phase-2/README.md`](docs/evaluation/phase-2/README.md)：第二阶段离线模拟学生评估与算法对比归档报告说明
- [`docs/adr/0001-handwritten-agent-orchestration.md`](docs/adr/0001-handwritten-agent-orchestration.md)：为什么手写编排、为什么 provider 要解耦
- [`docs/adr/0002-remove-element-plus-handwritten-ui.md`](docs/adr/0002-remove-element-plus-handwritten-ui.md)：为什么移除 Element Plus、UI 组件全部手写
- [`docs/agents/issue-tracker.md`](docs/agents/issue-tracker.md)、[`docs/agents/triage-labels.md`](docs/agents/triage-labels.md)、[`docs/agents/domain.md`](docs/agents/domain.md)：agent 协作与工单约定
- `AGENTS.md`：仓库级协作约定（工单走 GitHub Issues）
- GitHub Issues（https://github.com/Yanjnc/Adaptive-Learning-MAS/issues）：后续工单的权威载体，认领与关单约定见 `AGENTS.md`
- `.scratch/adaptive-math-tutor/spec.md`：规格（v2.2，已纳入版本库；决策 20 即 trace v0 的埋点契约）；`.scratch/adaptive-math-tutor/issues/01…15-*.md`：本地工单历史档案（01–09 `resolved`，10–15 `needs-triage`；已冻结，不再新增）

## 演示范围规格验收对照

对照 `.scratch/adaptive-math-tutor/spec.md` 的 User Stories 1–12（演示范围，13–31 属完整范围）：

| # | 验收标准 | 现状 | 落点 |
| --- | --- | --- | --- |
| 1 | 免注册直接开始 | ✅ | `frontend/src/learner.ts` 生成匿名 ID |
| 2 | 先了解水平再开始 | ✅（按演示范围口径：中性先验起步，不做诊断题组） | `mastery.analyse` + `config.json` 的 `neutral_prior_mastery` |
| 3 | 系统决定下一步练哪个知识点 | ✅ | `graph.select_knowledge_point` |
| 4 | 练习前看到例题讲解 | ✅ | `/api/example` + `PracticeView` 例题讲解块（随换点重取） |
| 5 | 拿到围绕例题的变式题 | ✅（LLM 或降级变形） | `question_generation` / `question_fallback` |
| 6 | 难度随表现升降 | ✅ | `difficulty.difficulty_after`（连对 2 升、答错 1 降） |
| 7 | 提交后立即知道对错 | ✅ | `POST /api/answers` |
| 8 | 答错时 Tutor 引导 | ✅ | 答错自动 `POST /api/tutor/stream`，真流式下发 + 逐片泄题判定 |
| 9 | 向 Tutor 追问 | ✅ | `POST /api/tutor/stream` + 按题归属的历史 |
| 10 | 看到各知识点掌握度 | ✅ | `/api/progress` + `PracticeView` 看板摘要、`AnalyticsView` 掌握度视图 |
| 11 | 中断后回来接着练 | ✅ | 状态全由答题记录推演，匿名 ID 续上 |
| 12 | 贴合人教版教材表述 | ⚠️ 提示词已要求人教版术语与口径；真实效果依赖真实 provider，需有 key 人工冒烟 | `question_generation.SYSTEM_PROMPT`、`tutor.SYSTEM_PROMPT` |
