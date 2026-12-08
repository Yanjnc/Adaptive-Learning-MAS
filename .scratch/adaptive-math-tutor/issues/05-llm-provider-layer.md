# 05: LLM provider 层（prefactor）

**Phase:** 演示范围

**What to build:** 落地 ADR-0001 的解耦硬约束：统一的 LLM provider 接口，调用方只依赖接口、不感知具体实现；DeepSeek 实现；脚本化假实现（按序返回预设响应，可编程注入超时/格式错误）；超时与最简重试；LLM 失败转为结构化异常交由调用方兜底。真实 DeepSeek API 不进自动化测试，以人工冒烟验证连通。本票是后续 06、08 的地基，为 prefactor 性质，尽早开工。

**Blocked by:** 01

**Status:** resolved

- [x] 统一 provider 接口定义清晰，DeepSeek 实现与脚本化假实现均可注入
- [x] 假实现支持按脚本返回响应与故障注入（超时、格式错误）
- [x] 超时与最简重试行为有测试（借假实现驱动）
- [x] LLM 失败以结构化异常暴露，调用方可兜底
- [ ] 真实 DeepSeek 连通性经人工冒烟验证（不进自动化测试）

## Comments

- 2026-12-07：完成于 `t05-provider-layer`，提交 `4eb67f0`，经 `31e5148` 并入 `integration/adaptive-math-tutor`。验证于集成尖端：pytest 62 passed、mypy strict（30 文件）无问题、ruff 全过。
- 末项人工冒烟待用户提供 DeepSeek API key 后执行：入口 `backend/scripts/smoke_deepseek.py`（任一 checkout 的 venv 可跑，无 key 时守卫退出），不阻塞后续工单。
