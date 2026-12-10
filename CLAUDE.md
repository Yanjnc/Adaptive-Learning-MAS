# CLAUDE.md - Adaptive Math Tutor

This file helps Claude Code understand the project structure and conventions.

## Project Overview

**Adaptive Math Tutor** - An AI-powered adaptive learning system for elementary mathematics (人教版小学数学).

- **Frontend**: Vue 3 + TypeScript + Vite, **hand-written UI** — no Element Plus, no state library, no chart library (ADR-0002). The only runtime dependency is `vue`.
- **Backend**: Python 3.11+ + FastAPI + Uvicorn, SQLite via the standard library `sqlite3` module.
- **Orchestration**: hand-written agent orchestration — no LangGraph, AutoGen or CrewAI (ADR-0001).
- **Issue Tracker**: GitHub Issues at https://github.com/Yanjnc/Adaptive-Learning-MAS/issues

## Branches

`main` is the only active branch: it carries both the spec/docs and the delivered code. `integration/adaptive-math-tutor` was merged back into `main` in `02478fe`; the historical `t*` and `integration/*` branches are all merged and are kept locally for reference only. Do not assume code lives on another branch. If you need an isolated checkout, create a fresh per-ticket worktree and remove it once the ticket is merged and closed.

## Project Structure

```
adaptive-math-tutor/
├── .vscode/              # VS Code configuration (settings, tasks, launch, keybindings)
├── backend/              # FastAPI backend
│   ├── .venv/            # Python virtual environment
│   ├── app/              # Application code
│   │   ├── api.py        # Learner-facing HTTP API (learning loop, streaming Q&A)
│   │   ├── coordinator.py# Orchestrator agent
│   │   ├── mastery.py    # 学情分析
│   │   ├── graph.py      # Knowledge graph / 路径规划 inputs
│   │   ├── question_*.py # 出题, validation and degradation
│   │   ├── tutor*.py     # Tutor agent and its guidance
│   │   ├── providers/    # LLMProvider implementations (DeepSeek, retrying, fakes)
│   │   └── data/         # config.json and knowledge_graph.json
│   ├── tests/            # pytest suite
│   └── pyproject.toml    # Python project config
├── frontend/             # Vue 3 frontend
│   ├── src/
│   │   ├── views/        # PracticeView, AnalyticsView, SettingsView, AuthView
│   │   ├── api.ts        # HTTP and SSE client
│   │   └── styles.css    # Notion-style design tokens
│   └── package.json
├── docs/
│   ├── adr/              # Architecture decision records
│   └── agents/           # Agent, domain and issue-tracker conventions
├── .scratch/             # Historical archive (read-only)
├── AGENTS.md             # Project instructions for agents
├── GLOSSARY.md           # Domain glossary — the authority on domain terms
└── CLAUDE.md
```

## Key Commands

### Frontend (run from `frontend/` directory)

```bash
# Development server
npm run dev

# Type checking
npm run type-check

# Build for production
npm run build

# Preview production build
npm run preview
```

### Backend (run from `backend/` directory)

```bash
# Activate venv first (Windows Git Bash)
source .venv/Scripts/activate

# Run development server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Run tests
pytest -q

# Type checking
mypy --strict app tests

# Linting
ruff check app tests

# Formatting
ruff format app tests
```

### Quality Gates (from project root)

```bash
# Backend quality gate
cd backend && pytest -q && mypy --strict app tests && ruff check app tests && ruff format --check app tests

# Frontend quality gate
cd frontend && npm run type-check && npm run build
```

`.github/workflows/quality.yml` runs both gates on every push to `main` and every pull request.

## VS Code Configuration

The `.vscode/` directory contains:

- **settings.json** - Editor settings for Python, TypeScript, Vue, Ruff, MyPy
- **extensions.json** - Recommended extensions
- **launch.json** - Debug configurations (Backend, Frontend, Full Stack)
- **tasks.json** - Build tasks (Quality Gates, Start/Stop servers, Tests)
- **keybindings.json** - Custom shortcuts

### Key Shortcuts

| Shortcut | Action |
|----------|--------|
| `Ctrl+Shift+B` | Build Frontend |
| `Ctrl+Shift+T` | Run All Quality Gates |
| `Ctrl+Shift+Y` | Run Backend Quality Gate |
| `Ctrl+Shift+U` | Run Frontend Quality Gate |
| `Ctrl+F5` | Start Full Stack Debug |
| `Ctrl+Alt+B` | Start Backend Server |
| `Ctrl+Alt+F` | Start Frontend Server |
| `Ctrl+Alt+R` | Run Backend Tests |
| `Ctrl+Alt+M` | Run MyPy Type Check |
| `Ctrl+Alt+L` | Run Ruff Lint |

## Development Workflow

1. **Claim an issue** from GitHub Issues before starting
2. **Create a worktree** for the issue: `git worktree add ../adaptive-math-tutor-wt/<id> <branch>`
3. **Work in the worktree** (never switch branches in main checkout)
4. **Run quality gates** before committing
5. **Close issue** with dated comment recording branch, commits, verification
6. **Remove the worktree** after merge and closure: `git worktree remove <path>` (stale merged worktrees are the main source of conflicting agent state)

Parallel work across agent tools — claiming, `wip(#N)` checkpoints, serial integration, interruption recovery — follows `docs/agents/cross-agent-parallel.md`.

## Conventions

- **Branch naming**: `t<issue-number>-<slug>` (historical branches also use `t0<number>-<slug>`), e.g. `t10-question-id`
- **Commit messages**: Conventional commits (`feat:`, `fix:`, `refactor:`, etc.)
- **Scope prefixes**: 【演示范围】 (demo scope) or 【完整范围】 (full scope) in issue titles
- **Dependencies**: `## Blocked by` section in the issue body — see `docs/agents/issue-tracker.md`
- **Domain terms**: follow `GLOSSARY.md`; use 演示范围/完整范围 rather than MVP/full product

## Important Notes

- The `.scratch/` directory is a **frozen historical archive** - read only, no new tickets
- Python virtual environment is at `backend/.venv/`
- Frontend proxies `/api` to `http://127.0.0.1:8000` (configured in `vite.config.ts`)
- Backend requires Python 3.11+
- TypeScript strict mode is enabled
- Ruff is used for Python linting/formatting (line-length: 100, target: py311)
- MyPy runs in strict mode
- LLM output is untrusted: generated questions pass a validation gate, and a provider failure degrades to a fallback hint instead of an error code

## Useful Files to Reference

- `AGENTS.md` - Project instructions for agents
- `docs/agents/domain.md` - How to consume domain docs
- `docs/agents/issue-tracker.md` - GitHub Issues conventions
- `docs/agents/triage-labels.md` - Triage label definitions
- `docs/adr/0001-handwritten-agent-orchestration.md` - Why orchestration is hand-written
- `docs/adr/0002-remove-element-plus-handwritten-ui.md` - Why the UI has no component library
- `frontend/tsconfig.json` - TypeScript configuration
- `backend/pyproject.toml` - Python project configuration
