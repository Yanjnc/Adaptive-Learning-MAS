# Issue tracker: GitHub Issues

Work items for this repo live on GitHub: https://github.com/Yanjnc/Adaptive-Learning-MAS/issues

The local markdown files under `.scratch/<feature-slug>/` are a **frozen historical archive** (spec v2.0 plus tickets 01–15 of the adaptive-math-tutor effort). Read them for context; do not create new local tickets and do not reopen archived ones. The spec (`.scratch/adaptive-math-tutor/spec.md`) remains the source of truth for product decisions and is versioned in git — issues reference it rather than duplicate it.

## Conventions

- One work item = one GitHub issue. Every issue **title starts with its number** (`#12 【演示范围】…`) so it can be grabbed with `@skill:implement #12`. Scope prefixes stay: 【演示范围】 or 【完整范围】.
- Every issue body carries a `## Blocked by` section: one `- #N — <reason>` per blocking issue, or `- None (can start immediately)`. A dependency whose issue is closed is not a blocker; note it in prose if useful. Ad-hoc lines such as "依赖：#1" are not a substitute — they are not parseable by agents.
- Label an issue `ready-for-agent` when all its blockers are closed. That label is the frontier: agents pick work from it, and one agent takes one issue at a time in its own worktree.
- Claim before you start: assign yourself and/or leave a comment saying you are taking it. Work happens in a per-ticket worktree (`D:\projects\adaptive-math-tutor-wt\<id>`), never by switching branches under an active checkout. After the ticket is merged into `main` and closed, remove that worktree with `git worktree remove` so stale checkouts do not accumulate.
- Close with a dated comment recording the branch, the commits and the verification results (which quality gates were run and what they reported). An issue without a closure comment is not done.
- Quality gates: backend `pytest -q` + `mypy --strict` + `ruff check` + `ruff format --check`; frontend `npm run build`.

## When a skill says "publish to the issue tracker"

Create a GitHub issue. `gh` is not installed on this machine — authenticate via `printf "protocol=https\nhost=github.com\n\n" | git credential fill` (the stored PAT works for the REST API) and POST to `https://api.github.com/repos/Yanjnc/Adaptive-Learning-MAS/issues`.

## When a skill says "fetch the relevant ticket"

Fetch the issue by number from the tracker (REST API as above, or `https://github.com/Yanjnc/Adaptive-Learning-MAS/issues/<n>`). If the user passes a `.scratch/...` path, they mean an archived ticket — read it read-only.

## Wayfinding operations

`/wayfinder` scratch maps stay local: the **map** is `.scratch/<effort>/map.md` and child exploration tickets live at `.scratch/<effort>/issues/NN-<slug>.md` (numbered from `01`, with `Type:` and `Status:` lines, `Blocked by:` edges, resolution appended under `## Answer`). Scratch exploration is not tracked work — promote a conclusion to a GitHub issue when it becomes an actionable work item.
