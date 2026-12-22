# AGENTS.md

Single source of project instructions for every agent software working this repo
(WorkBuddy, Claude Code, Codex, Cursor, CodeBuddy Code). Read it first. The files it
points at hold detail; none of them may restate a rule this file already states. If a doc
disagrees with this file, this file wins and the doc is a bug.

## Project

**Adaptive Math Tutor** — adaptive learning system for 人教版小学数学.

- **Frontend**: Vue 3 + TypeScript + Vite. Hand-written UI — no Element Plus, no state
  library, no chart library (ADR-0002). The only runtime dependency is `vue`.
- **Backend**: Python 3.11+ + FastAPI + Uvicorn, SQLite through the stdlib `sqlite3`.
- **Orchestration**: hand-written agents — no LangGraph, AutoGen or CrewAI (ADR-0001).
- **Issue tracker**: GitHub Issues — https://github.com/Yanjnc/Adaptive-Learning-MAS/issues
- **Domain terms**: follow `GLOSSARY.md`; use 演示范围/完整范围 rather than MVP/full product.
  Before UI or interaction changes, read `docs/adr/` and record any conflict or
  re-evaluation trigger as a new ADR.

## Commands

Frontend, from `frontend/`: `npm run dev`, `npm run lint`, `npm run type-check`,
`npm run build`, `npm run preview`, `npm run check:browser` (needs the dev server and
backend running — see `frontend/e2e/README.md`).

Backend, from `backend/`: activate first (`source .venv/bin/activate`), then
`uvicorn app.main:app --reload --host 0.0.0.0 --port 8000`, `pytest -q`,
`mypy --strict app tests`, `ruff check app tests`, `ruff format app tests`.

**Quality gates** — backend: `pytest -q && mypy --strict app tests && ruff check app tests && ruff format --check app tests`;
frontend: `npm run build` (runs `lint` then type-check then build). `.github/workflows/quality.yml` runs
both on every push to `main` and every pull request.

**Commit hook** — enable once per clone: `git config core.hooksPath .githooks`; `wip(#N)`
commits must include a `gates: red|green` line (see `docs/agents/cross-agent-parallel.md`).

## Layout

```
backend/app/    api.py (learner HTTP API + streaming Q&A), coordinator.py (orchestrator),
                mastery.py (学情分析), graph.py (knowledge graph / path planning inputs),
                question_*.py (出题 + validation + degradation), tutor*.py,
                providers/ (DeepSeek, retrying, fakes), data/ (config.json, knowledge_graph.json)
backend/tests/  pytest suite
frontend/src/   views/ (Practice, Analytics, Settings, Auth), api.ts (HTTP + SSE), styles.css
frontend/e2e/   Playwright 浏览器走查夹具（见其 README）
frontend/scripts/  check-ui-tokens.mjs（样式令牌与术语守卫）
docs/adr/       architecture decisions;  docs/agents/  agent, domain and tracker conventions
.scratch/       frozen phase-1 archive — read only
```

Frontend proxies `/api` to `http://127.0.0.1:8000` (`vite.config.ts`). TS is strict.
Ruff: line-length 100, target py311. MyPy runs in strict mode. VS Code tasks, debug
configs and keybindings are in `.vscode/` — that directory is their source of truth.

## Invariants

- **LLM output is untrusted**: generated questions pass a validation gate, and a provider
  failure degrades to a fallback hint instead of an error code.
- **`AGENTS.md` is the only steering file**: never add `CLAUDE.md`, `CLAUDE.local.md` or
  `.claude/CLAUDE.md`. Claude Code reads this file only while none of those exists;
  Claude Code ≥ v2.1.277 reads `AGENTS.md` natively.
- **Only the integrator writes `main`.** Work happens in a per-ticket worktree; never
  commit or merge in a checkout you do not exclusively own. When the current session is
  the integrator, writing `main` still needs the user's explicit approval for that
  merge or push. See `docs/agents/cross-agent-parallel.md`.
- **`.scratch/` is a frozen archive**: read only; new work items go to GitHub Issues.

## Agent skills

### Issue tracker

Work items live as GitHub issues — claim before starting, close with a dated comment
recording branch, commits and verification. See `docs/agents/issue-tracker.md`.

### Triage labels

The five canonical roles (`needs-triage`, `needs-info`, `ready-for-agent`,
`ready-for-human`, `wontfix`) are GitHub labels. See `docs/agents/triage-labels.md`.

### Parallel work across agent tools

When several agent software work this repo at once, the tracker plus git are the shared
contract. Ticket workflow, branch naming, commit conventions, worktrees and integration
follow `docs/agents/cross-agent-parallel.md`.

### Domain docs

Single-context layout: `GLOSSARY.md` at the repo root plus `docs/adr/`. See
`docs/agents/domain.md`.

### Project skills

Agent skills live in `.agents/skills/` and are copied into each tool's own directory
(`.workbuddy/skills/`, `.codebuddy/skills/`). See `docs/agents/project-skills.md`.
