# 01: Tracer bullet：单知识点硬编码答题闭环

**Phase:** 演示范围

**What to build:** 项目骨架上打通最窄的纵向切片：一个硬编码**知识点**、一道硬编码练习题，**学习者**打开答题界面即可看到题目、提交作答、立即得到对错反馈；**答题记录**（含题目快照、作答、对错、时间）落 SQLite。免注册的匿名**学习者** ID 在此票生成，记录按 ID 归属。暂不涉及智能体与 LLM。HTTP 测试缝隙与测试惯例（HTTP 客户端驱动、fixture 组织）在此票建立，后续工单遵循。

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] 学习者打开答题界面可见一道练习题，提交后立即看到对错反馈
- [x] 答题记录持久化到 SQLite，可追溯（题目快照、作答、对错、时间）
- [x] 学习者以本地生成的匿名 ID 标识，数据按 ID 隔离
- [x] HTTP 级测试驱动整个闭环，不依赖真实 LLM（本票无 LLM）
- [x] FastAPI + SQLite 后端与 Vue 3 (Element Plus) 前端脚手架可本地一键启动

## Comments

- 2026-12-07：完成于 `main`，提交 `022c3e9`（实现）与 `544283a`（评审修复）。7 项 HTTP 测试全绿；mypy strict / ruff / vue-tsc / vite build 均通过；`start-dev.sh` 冒烟启动过后端与前端。
- 记录查询端点 `GET /api/answers` 用于让“可追溯、按 ID 隔离”在 HTTP 缝隙上可断言；答题记录暂不含难度字段（本票无难度档，留待 06/07）。
- **关单写法（后续工单照此）**：勾选验收项、`Status: resolved`、在 `## Comments` 追加日期、分支/提交指针与验证结果。
