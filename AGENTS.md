# AGENTS.md

Single source of project instructions for every agent software working this repo
(WorkBuddy, Claude Code, Codex, Cursor). Read it first. The files it points at hold
detail; none of them may restate a rule this file already states. If a doc disagrees
with this file, this file wins and the doc is a bug.

## Project

**Adaptive Math Tutor** — adaptive learning system for 人教版小学数学.

- **Frontend**: Vue 3 + TypeScript + Vite. Hand-written UI — no Element Plus, no state
  library, no chart library (ADR-0002). The only runtime dependency is `vue`.
- **Backend**: Python 3.11+ + FastAPI + Uvicorn, SQLite through the stdlib `sqlite3`.
- **Orchestration**: hand-written agents — no LangGraph, AutoGen or CrewAI (ADR-0001).
- **Issue tracker**: GitHub Issues — https://github.com/Yanjnc/Adaptive-Learning-MAS/issues

## Commands

Frontend, from `frontend/`: `npm run dev`, `npm run type-check`, `npm run build`,
`npm run preview`.

Backend, from `backend/`: activate first (`source .venv/Scripts/activate`), then
`uvicorn app.main:app --reload --host 0.0.0.0 --port 8000`, `pytest -q`,
`mypy --strict app tests`, `ruff check app tests`, `ruff format app tests`.

**Quality gates** — backend: `pytest -q && mypy --strict app tests && ruff check app tests && ruff format --check app tests`;
frontend: `npm run type-check && npm run build`. `.github/workflows/quality.yml` runs
both on every push to `main` and every pull request.

## Layout

```
backend/app/    api.py (learner HTTP API + streaming Q&A), coordinator.py (orchestrator),
                mastery.py (学情分析), graph.py (knowledge graph / path planning inputs),
                question_*.py (出题 + validation + degradation), tutor*.py,
                providers/ (DeepSeek, retrying, fakes), data/ (config.json, knowledge_graph.json)
backend/tests/  pytest suite
frontend/src/   views/ (Practice, Analytics, Settings, Auth), api.ts (HTTP + SSE), styles.css
docs/adr/       architecture decisions;  docs/agents/  agent, domain and tracker conventions
.scratch/       frozen historical archive — read only
```

Frontend proxies `/api` to `http://127.0.0.1:8000` (`vite.config.ts`). TS is strict.
Ruff: line-length 100, target py311. MyPy runs in strict mode. VS Code tasks, debug
configs and keybindings are in `.vscode/` — that directory is their source of truth.

## Working a ticket

1. **Claim it** on the tracker — assignee plus a `CLAIM` comment. That comment is the
   audit trail and the stale clock; an uncommented claim is not a claim.
2. **Create a worktree** per ticket: `git worktree add ../adaptive-math-tutor-wt/<id> feature/<id>-<slug>`.
3. **Work in the worktree** — never switch branches in the `main` checkout.
4. **Run the quality gates** before reporting.
5. **Report `READY-TO-MERGE`**, or close with a dated `CLOSE` comment recording branch,
   commits and verification results. Only the integrator closes, and only after merge.
6. **Remove the worktree** after merge and closure: `git worktree remove <path>`. Stale
   merged worktrees are the main source of conflicting agent state.

Parallel work across agent tools — claiming, `wip(#N)` checkpoints, serial integration,
interruption recovery — follows `docs/agents/cross-agent-parallel.md`.

## Conventions

- **Branch naming**: `feature/<issue-number>-<slug>`, e.g. `feature/12-mastery-report`.
  Historical branches use `t<number>-<slug>`, `agent/<id>-<slug>` and `codex/<name>`; do
  not create new ones in those shapes.
  **Grandfather clause**: a branch already recorded in its issue's claim comment is not
  renamed. The branch name is a convention, not an invariant — the invariants are
  one-ticket-one-worktree-one-branch and integrator-only-writes-`main`. A review must
  not report an already-claimed branch as a violation; raise it as a note at most.
- **Commit messages**: Conventional commits (`feat:`, `fix:`, `refactor:`, `docs:`, …).
  Cross-tool checkpoint commits use `wip(#N): <what is done>` with `gates: red|green`.
- **Scope prefixes**: 【演示范围】 (demo scope) or 【完整范围】 (full scope) in issue titles.
- **Dependencies**: a `## Blocked by` section in the issue body — see
  `docs/agents/issue-tracker.md`.
- **Domain terms**: follow `GLOSSARY.md`; use 演示范围/完整范围 rather than MVP/full product.
- **LLM output is untrusted**: generated questions pass a validation gate, and a provider
  failure degrades to a fallback hint instead of an error code.

## Never

- **Never add `CLAUDE.md`, `CLAUDE.local.md` or `.claude/CLAUDE.md`.** Claude Code reads
  this file only while none of those exists; adding one silently disables every
  instruction here for Claude Code sessions. Claude Code ≥ v2.1.277 reads `AGENTS.md`
  natively (default `claude-md-or-agents-md`).
- **Never edit `.scratch/`** or create new local tickets there. Spec changes get new issues.
- **Never write `main`** unless you are the named integrator.
- **Never switch branches** under an active checkout instead of using a worktree.
- **Never commit or merge in a checkout you do not exclusively own.** The primary
  checkout (`D:/projects/adaptive-math-tutor`) is shared, and its `main` is the only
  copy of the integration branch: another tool can switch its HEAD between two of your
  commands, and your commit then lands on *their* branch, on the wrong base. Before any
  commit or merge, print `git rev-parse --abbrev-ref HEAD` and confirm it is the branch
  you expect; create a worktree for your own work and leave the primary checkout to the
  integrator. `git worktree add <path> main` fails while `main` is checked out in the
  primary checkout — that refusal is the signal to do your work in a detached worktree
  (`git worktree add --detach <path> main`) instead of borrowing the shared one.

## Agent skills

### Issue tracker

Work items live as GitHub issues — claim before starting, close with a dated comment
recording branch, commits and verification. See `docs/agents/issue-tracker.md`.

### Triage labels

The five canonical roles (`needs-triage`, `needs-info`, `ready-for-agent`,
`ready-for-human`, `wontfix`) are GitHub labels. See `docs/agents/triage-labels.md`.

### Parallel work across agent tools

When several agent software work this repo at once, the tracker plus git are the shared
contract. See `docs/agents/cross-agent-parallel.md`.

### Domain docs

Single-context layout: `GLOSSARY.md` at the repo root plus `docs/adr/`. See
`docs/agents/domain.md`.

### WorkBuddy skills

WorkBuddy loads project skills from `.workbuddy/skills/<name>/SKILL.md`; the `skills` CLI
does not write there. See `docs/agents/workbuddy-skills.md`.
