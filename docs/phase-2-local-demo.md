# 第二阶段本地演示与评估验收

> 对应 GitHub Issue **#21** 与规格 **#14**。本阶段验收口径为**本地演示 + 可产出量化评估数据**，不包含部署上线与真实用户试用。
>
> 演示动线：课本导入 → 新知识点登记/题包生成 → 指导者审核接受 → 新知识点进入学习循环 → 默认 28 知识点图谱 → 遗忘曲线到期复习 → 模拟学生评估与算法对比报告。

## 1. 本地启动

前置：Python 3.11+、Node 20+。仓库根目录一键启动前后端：

```bash
./start-dev.sh
```

脚本会按需创建 `backend/.venv` 并安装 `.[dev]`、`npm ci` 安装前端依赖，然后同时启动后端 `:8000` 与前端 `:5173`（Vite 把 `/api` 代理到 8000）。Ctrl-C 一起停。

手动启动：

```bash
# 后端（Linux / macOS；Windows PowerShell 把 .venv/bin/python 换成 .venv\Scripts\python.exe）
cd backend
python3 -m venv .venv
./.venv/bin/python -m pip install -e '.[dev]'
./.venv/bin/python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 前端（另一个终端）
cd frontend
npm ci
npm run dev
```

打开 <http://localhost:5173>。环境变量：

| 变量 | 作用 | 缺省 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | 课本导入 AI 草案、题包生成与真实出题/答疑需要；不配也能启动并走降级路径 | 未配置时用 `_MissingKeyProvider` |
| `ADAPTIVE_MATH_DB` | SQLite 文件路径 | `backend/data/learning.sqlite3` |
| `ADAPTIVE_MATH_CONFIG` | 集中配置路径（掌握度算法、ELO 参数、阈值等） | `backend/app/data/config.json` |

启动后确认默认图谱为 28 个知识点 / 36 条先修边：

```bash
curl -s http://127.0.0.1:8000/api/knowledge-graph \
  | python3 -c "import sys, json; g = json.load(sys.stdin); print(len(g['knowledge_points']), len(g['edges']))"
# 期望输出：28 36
```

学习分析页的「知识图谱」视图也会显示这 28 个知识点；后端 `tests/test_content.py` 断言图谱有 20–30 个知识点、每点都有例题与三档参考题，并逐点核验它们满足与导入题包相同的校验门（例题可被降级路径解析且等式有合法整数解、每道题过算式校验门、三档与难度带齐全）。基线 28 点是直接随内容骨架提交的，不是导入闭环的产物；之后可继续用第 2 节的课本导入闭环接受新知识点题包来扩充图谱。

## 2. 课本导入 → 题包启用 → 新知识点进入学习循环

完整 AI 草案与题包生成需要配置 `DEEPSEEK_API_KEY` 后重启后端；未配置 key 时上传会降级为只按标题切分教材片段（提示条会说明），题包生成返回 503，这是预期降级路径。

1. 打开 <http://localhost:5173>，点侧栏底部「指导者端」注册并登录。
2. 进入「教材语料」页，上传一份教材/课表文件（PDF 文字版、TXT 或 Markdown，单文件 ≤ 2 MB）。可把下面内容存成 `/tmp/phase2-textbook.md` 用于演示：

   ```markdown
   # 第一单元 乘法初步
   教材原文：三四十二，所以 3 × 4 = 12。二五一十，所以 2 × 5 = 10。
   本单元认识表内乘法，会计算 2~6 的乘法口诀。
   ```

3. 上传后页面列出 AI 起草的**知识点 / 先修边 / 教材片段 / 映射**草案，逐条展开核对；可直接「接受并入库」，也可先改关键字段再接受，或「拒绝」。接受新知识点只是登记到待补题列表，暂不进学习循环；涉及新点的先修边也等题包启用后合并。
4. 在页面下方「新知识点题包」区块找到刚登记的新知识点：
   - 点「生成题包」：AI 起草例题、低/中/高三档练习题与每档难度带，先过程序化校验门（整数算式、三档覆盖、难度带、例题可被降级路径解析），落为「待审核」；
   - 展开「查看题包内容」检查例题、题目与难度带；
   - 点「接受并启用」：提示题包已启用、知识点进入学习循环，图谱刷新后出现该新知识点与扩展先修边。
   - 也可以「拒绝」后「重新生成题包」；被拒绝的题包不能直接接受（409），已启用的题包不能改判拒绝或重新生成（409）。
5. 验证新知识点进入学习循环：让学习者在设置页/账号页注册并拿到 6 位邀请码，在指导者端「总览」添加绑定；到「任务」页给该学习者布置这个新知识点的学习任务（例如 1 题）。学习者端练习页会取到新知识点的题，提交后立即判分并落答题记录。
6. 在指导者端「总览」展开该学习者 →「查看掌握度」→ 展开「练习记录」，可看到答题记录明细（对错、题面、知识点、作答、时间），对应 `GET /guide/learners/{learner_id}/answers`。

无 key 或不想手工走 UI 时，用自动化测试验证同一闭环（HTTP 缝隙 + 脚本化假 provider 覆盖 上传草案 → 接受新点与边 → 生成题包 → 接受启用 → 图谱可见 → 布置任务 → 取题与判分）：

```bash
cd backend
./.venv/bin/python -m pytest -q \
    tests/test_point_package.py::test_textbook_package_closes_the_loop_into_learning
```

相关覆盖还包括 `tests/test_corpus.py`（草案起草/审核/降级）与 `tests/test_point_package.py`（题包生成/校验/拒绝重生成/合并失败回退）。

## 3. 默认图谱与掌握度 v2（ELO + 遗忘曲线）

- 集中配置 `backend/app/data/config.json` 默认 `"mastery_algorithm": "elo"`；学情分析对每个知识点维护 ELO 能力评分，按难度档更新，并用艾宾浩斯遗忘曲线对距上次作答的时间做保持率衰减：
  - `mastery = 能力评分换算值 × retention`；
  - `retention = 2 ^ (-elapsed_days / elo_half_life_days)`，默认半衰期 7 天；
  - 能力换算值曾达标、但衰减后当前掌握度跌破阈值（默认 0.8）的知识点标记 `review_due`。
- `/api/progress` 的每个知识点条目包含 `mastery`、`rating`、`retention`、`review_due` 与阈值口径；学习分析页展示掌握度与保持率，练习页显示当前知识点掌握度。
- 切换对比基线：把 `config.json` 的 `mastery_algorithm` 改为 `"sliding_window"`（最近 3 题正确率）并重启后端即可；答题记录不迁移，掌握度每次从记录重算。也可用 `ADAPTIVE_MATH_CONFIG` 指向临时配置，避免改动仓库内默认配置。

## 4. 遗忘曲线到期复习演示

确定性自动化验证（注入可控时钟，不依赖系统墙钟）：

```bash
cd backend
./.venv/bin/python -m pytest -q tests/test_forgetting_review.py
```

测试覆盖：掌握入口知识点后搁置 1 天仍继续推进新点；累计 8 天超过一个半衰期后入口点 `review_due=true`，路径规划回到该点复习；复习答对恢复达标后再继续原新点；先修链同时到期时先复习先修；未完成的学习任务仍优先于到期复习。

本地 UI 快速演示：默认半衰期 7 天，正常等待太久；可用临时配置把半衰期调短（不改仓库内 `config.json`）：

```bash
cp backend/app/data/config.json /tmp/phase2-demo-config.json
python3 - <<'PY'
import json
path = '/tmp/phase2-demo-config.json'
data = json.load(open(path, encoding='utf-8'))
data['elo_half_life_days'] = 0.005  # 约 7.2 分钟；越小衰减越快
json.dump(data, open(path, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
PY
ADAPTIVE_MATH_CONFIG=/tmp/phase2-demo-config.json ./start-dev.sh
```

然后让一个学习者连续答对 3 题掌握入口知识点（如「10以内加法」），系统会前进到下一个知识点；等待约 1–2 分钟让保持率衰减到阈值以下，刷新练习页/学习分析页，当前在学点会回到到期复习点，`/api/progress` 中该点 `review_due` 为 `true`、`retention` 明显下降；在复习点答对一题后恢复达标并继续原先的新知识点。演示结束用默认配置重启即可。

## 5. 模拟学生评估与算法对比报告

离线脚本默认使用离线 fake provider（不访问真实 API），固定种子与确定性时钟下报告可逐字节复现。归档报告位于 [`docs/evaluation/phase-2/`](evaluation/phase-2/README.md)，本次归档使用 `--students 3 --level 0.8 --error-pattern random --rounds 200 --seed 42`：

```bash
cd backend

# 单算法报告（缺省算法 elo）
./.venv/bin/python scripts/evaluate_simulated_students.py \
    --students 3 --level 0.8 --error-pattern random --rounds 200 --seed 42 \
    --output-dir ../docs/evaluation/phase-2

# 滑动窗口 vs ELO + 遗忘曲线并行对比
./.venv/bin/python scripts/evaluate_simulated_students.py \
    --students 3 --level 0.8 --error-pattern random --rounds 200 --seed 42 \
    --algorithm compare --output-dir ../docs/evaluation/phase-2
```

- 输出：单算法写 `simulated_eval_report.json` / `.md`；对比写 `simulated_eval_comparison.json` / `.md`（差值 = `elo - sliding_window`）。
- `--algorithm elo|sliding_window|compare` 可切换单算法或并行对比；`--provider fake|offline|deepseek` 中 `fake`（默认）与 `offline` 都是离线 `OfflineProvider`（报告 provider 名为 `offline`），`deepseek` 需配置 `DEEPSEEK_API_KEY`；自动化测试与归档数据默认离线。
- 归档结果摘要：单算法 ELO 完成率 1.0000、平均最终掌握度 0.8895、路径覆盖 28 个知识点；对比中滑动窗口平均最终掌握度 0.9960、完成率 0.6667，ELO 完成率 1.0000，前置知识点违规率两者均为 0。完整数字、口径与复现验证见 [`docs/evaluation/phase-2/README.md`](evaluation/phase-2/README.md)。
- 自动化覆盖：`tests/test_simulated_evaluation.py`（批量驱动真实学习循环、错误模式生效、指标可复算、固定种子可复现、算法切换与对比）。

## 6. 质量门

```bash
# 后端（在 backend/ 下）
./.venv/bin/python -m pytest -q
./.venv/bin/python -m mypy --strict app tests
./.venv/bin/python -m ruff check app tests
./.venv/bin/python -m ruff format --check app tests

# 前端（在 frontend/ 下）
npm run build
```

Windows 下把 `./.venv/bin/python` 换成 `./.venv/Scripts/python.exe`。前端质量门即 `npm run build`（含 `vue-tsc` 类型检查）。

## 7. 验收对照

| 验收标准（#21） | 验证方式 |
| --- | --- |
| 本地按文档可启动并完成完整演示动线 | 本文第 1–5 节；`./start-dev.sh` 或手动命令启动前后端 |
| 默认图谱 20–30 个知识点且新导入知识点可进入学习循环 | `GET /api/knowledge-graph` 返回 28 个知识点；`tests/test_content.py`；`tests/test_point_package.py::test_textbook_package_closes_the_loop_into_learning` |
| 掌握度 v2 与复习安排可演示，滑动窗口对比可复现 | 本文第 3–4 节；`tests/test_elo.py`、`tests/test_forgetting_review.py`、`tests/test_simulated_evaluation.py`；归档对比报告 |
| 模拟学生 JSON/Markdown 报告与算法对比报告已生成并归档 | `docs/evaluation/phase-2/` 四个报告文件与说明；固定种子重跑逐字节一致 |
| 后端 pytest/mypy/ruff 与前端 `npm run build` 全绿 | 本文第 6 节质量门命令 |
| 无部署与真实用户试用范围外的改动 | 本工单仅更新文档与归档离线评估报告，未改部署配置与运行时行为 |
