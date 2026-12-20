# Cross-software multi-agent SOP

Several agent **software** (WorkBuddy, Claude Code, Codex, Cursor, …) work this repo at the same time. `/implement-spec` does not apply: it orchestrates subagents inside one harness and assumes a single orchestrator. Across tools there is no shared subagent channel, so the GitHub tracker plus git are the shared contract.

## Invariants

Break these and the scheme stops working:

1. One ticket → one worktree → one branch. No two tools in one worktree; no branch switching under an active checkout.
2. Only the **integrator** writes `main`. Implementers commit only to their own `feature/<id>-<slug>` branch (naming and grandfather clause in **Conventions** below). Even the integrator asks the user for explicit approval before each merge or push to `main`.
3. Only the **integrator** closes issues, and only after the merge. An implementer reports readiness; it does not close.
4. A claim is an **assignee**, not a comment. The comment is the audit trail and the stale-clock.
5. Progress is checkpointed as `wip(#N): …` commits. Uncommitted work is not a recovery point.

The primary checkout (the repo root) is shared, and its `main` is the only copy of the integration branch: another tool can switch its HEAD between two of your commands, and your commit then lands on *their* branch, on the wrong base. Before any commit or merge, print `git rev-parse --abbrev-ref HEAD` and confirm it is the branch you expect. Create a worktree for your own work and leave the primary checkout to the integrator. `git worktree add <path> main` fails while `main` is checked out in the primary checkout — that refusal is the signal to do your work in a detached worktree (`git worktree add --detach <path> main`) instead of borrowing the shared one.

## Conventions

- **Branch naming**: `feature/<issue-number>-<slug>`, e.g. `feature/12-mastery-report`. Historical branches use `t<number>-<slug>`, `agent/<id>-<slug>` and `codex/<name>`; do not create new ones in those shapes. **Grandfather clause**: a branch already recorded in its issue's claim comment is not renamed. The branch name is a convention, not an invariant — the invariants are one-ticket-one-worktree-one-branch and integrator-only-writes-`main`. A review must not report an already-claimed branch as a violation; raise it as a note at most.
- **Commit messages**: Conventional commits (`feat:`, `fix:`, `refactor:`, `docs:`, …). Cross-tool checkpoint commits use `wip(#N): <what is done>` with `gates: red|green` on its own line. Enable the repo hook once per clone with `git config core.hooksPath .githooks` to reject `wip` commits missing the gate line.
- **Scope prefixes** and **`## Blocked by`** live in issue titles and bodies — see `docs/agents/issue-tracker.md`.

## Prerequisites — verify before the first parallel run

Cross-software only works if every tool has the same skills and the same abilities:

- **Same skills, same version.** WorkBuddy reads `.workbuddy/skills/<name>/SKILL.md`, CodeBuddy Code reads `.codebuddy/skills/<name>/SKILL.md`; the `skills` CLI installs to `.agents/skills/` and links to Claude Code, Cline, Codex, Cursor and Copilot. Sync by copying, never symlinking, per `docs/agents/project-skills.md`. Verify with `npx skills@latest list --json`. A tool with an older `/implement` will not do the TDD → commit → review sequence the SOP assumes.
- **Tracker access in every tool.** `gh` is installed here; authenticate with `gh auth login` if needed (`docs/agents/issue-tracker.md`). Test one read-only call (`gh issue list -L 1`) *from inside each tool* before claiming anything — sandbox or credential isolation can make a tool unable to fetch, assign or close issues.
- **Shell and git capability.** Each tool must be able to create worktrees, commit, and run both gate suites. Some tools sandbox writes outside the workspace or block network access by default. Run `git config core.hooksPath .githooks` in the clone so `wip(#N)` commits without `gates: red|green` are rejected locally.
- **`.scratch/` is a frozen, read-only archive.** No tool may clean it up or edit the spec in place; spec changes get new tickets.
- **Shared runtime resources.** Concurrent test runs can collide on fixed ports, dev databases or build caches. Give each tool isolated config or stagger the full-suite runs. Worktrees have no `backend/.venv` or `frontend/node_modules`: reuse the primary checkout's `backend/.venv/bin/python` (or create one), run `npm ci` inside the worktree's `frontend/`, point the backend at an isolated database with `ADAPTIVE_MATH_DB=/tmp/<worktree>.sqlite3`, and expect the dev server ports (8000/5173) to be shared.
- **A backup integrator.** Name a second tool or yourself. If the sole integrator dies with ready branches waiting, nobody writes `main`.

## Phase 0 — freeze the boundary (serial, one unbroken window)

Run `/grill-with-docs` → `/to-spec` → `/to-tickets` in a single context window. This keeps the *why* as a primary source; each ticket's context is disposable afterwards.

- Spec: `.scratch/adaptive-math-tutor/spec.md`, git-versioned source of truth. Issues reference it, never duplicate it.
- Issue title starts with its number (`#12 【演示范围】…`) so a ticket can be passed as a single argument. Invocation syntax differs by tool: `@skill:implement #12` in WorkBuddy, `/implement #12` where skills are registered as slash commands. Only the number is passed — the tool fetches the body and spec itself.
- Issue body has `## Blocked by` with `- #N — <reason>` per blocker, or `- None (can start immediately)`. Ad-hoc "依赖：#1" is not parseable.
- Label `ready-for-agent` only when all blockers are closed. Treat it as a hint: at claim time re-fetch each blocker and verify it is actually `closed` via the API.
- **Freeze the spec at ticket publication.** Later spec changes get new tickets; in-flight tickets are not silently re-interpreted.
- Name one integrator (a tool or you). That is the only writer of `main`.

## Phase 1 — claim

1. Fetch the issue fresh. Require `ready-for-agent` present **and** `assignee == null`.
2. Re-verify every blocker is closed via the API.
3. Set the assignee to your tool — this is the atomic lock — then comment:

   ```text
   CLAIM <tool-name> <ISO-8601 timestamp> worktree <absolute path> branch <branch>
   ```

4. Create the worktree: `git worktree add -b feature/12-<slug> ../adaptive-math-tutor-wt/12 main`.
5. **Stale claim**: if an issue is assigned but has had no commit and no comment for 2 hours, the claim is abandoned. Post `STALE-TAKEOVER <timestamp>`, reassign to yourself, and proceed. This is what stops a quota death from parking a ticket forever.

## Phase 2 — implement, with checkpoint commits

Preflight before any edit — abort on mismatch:

```bash
git -C ../adaptive-math-tutor-wt/12 rev-parse --show-toplevel   # must be the worktree
git -C ../adaptive-math-tutor-wt/12 rev-parse --abbrev-ref HEAD  # must be feature/12-<slug>
```

Then run `/implement #12`. It fetches the ticket and spec, drives `/tdd`, runs checks and commits. Two deliberate deviations from its default:

- **Checkpoint at phase boundaries** with `wip(#12): <what is done>`, including `gates: red|green` in the message. `/implement` normally commits only once at the end; a quota loss before that leaves nothing recoverable on disk. WIP commits stay on the branch — `code-review` uses merge-base with `main`, so they are included.
- **Do not close the issue.** Post a `READY-TO-MERGE` comment instead.

Before reporting, merge the integration tip into your branch and re-run all gates. `/implement` already calls `/code-review` itself and commits fixes on top — do **not** invoke it a second time. Just make sure that call uses `main` as its fixed point.

Quality gates: run the backend and frontend gates defined in `AGENTS.md`.

## Phase 3 — integrate (serial)

The integrator merges one ticket at a time, in dependency order. Parallel merges are not allowed.

- After each merge, re-run gates on `main`.
- **Textual conflict** → integrator resolves it, then both implementers re-run gates on their branches.
- **Semantic conflict** (two tickets changed the same behaviour) → unmerge, return both to `ready-for-agent`, add a blocker edge between them, and re-slice into non-overlapping tickets. Do not paper over it with a clever merge.
- Post the dated closure comment, close the issue, remove the worktree with `git worktree remove`.

After all tickets land, run one `/code-review` on `main` with fixed point = the pre-integration `main` SHA, fix findings in one fresh implementation pass, then run `/retro` in the integrator's session before clearing context.

## Interruption handling

Do not start by talking to the model. Start with state:

```bash
git -C <worktree> status --short
git -C <worktree> log --oneline main..HEAD
git -C <worktree> diff --stat
git -C <worktree> diff --check
```

| Situation | Action |
| --- | --- |
| Same tool, session alive | Say "continue, first re-run the four state commands". Resume from the last WIP commit. |
| Session dead, quota restored | Fresh session, same worktree. Re-run `/implement #N` with the resume prompt; it re-fetches ticket and spec. Compare the diff against the last WIP commit before continuing. |
| Quota will not return soon | Apply the stale-claim rule (2 h). Another tool posts `STALE-TAKEOVER`, reassigns, resumes in the same worktree from the last WIP commit. Never hand over uncommitted WIP as if it were trustworthy. |
| Machine reboot / power loss | Treat as "session dead". WIP commits are the recovery point. If the crash happened during a commit, run `git fsck --no-reflogs`. |
| Worktree disk lost or corrupt | `git worktree prune`; re-add from the branch if the ref survived. If the branch ref is gone too, re-claim and redo from the spec — this is why tickets fit one context window. |
| GitHub / network down | Keep working locally with WIP commits. Queue the `READY-TO-MERGE` comment. **Do not merge to `main` and do not close issues** until the tracker is reachable, or the audit trail breaks. |
| Spec changes mid-flight | Freeze. Abandon affected in-flight tickets with an `ABANDONED-spec-change` comment, remove their worktrees, publish new tickets. |
| Model provider outage | Treat as a stale claim after the timeout and reassign to another tool. |
| Someone pushed `main` | Implementer merges the integration tip before reporting; if already reported, the integrator resolves it serially. |
| Integrator interrupted with ready branches waiting | No `main` write was lost — merges are serial. The backup integrator picks up from the `READY-TO-MERGE` comments, merges in dependency order, and posts the closure comments. |

## Templates

**Startup prompt** — change only the number and slug:

```text
@skill:implement #12

Worktree: ../adaptive-math-tutor-wt/12 (relative to repo root; branch feature/12-<slug>).
Before starting: fetch issue #12 fresh; require ready-for-agent and assignee == null;
verify every blocker in "## Blocked by" is closed via the API; set the assignee to
this tool, then comment "CLAIM <tool> <ISO timestamp> ...".
Run the branch/worktree preflight. Abort on mismatch.
Commit only to this branch. Do not touch main, do not close the issue, do not close
any parent issue. Checkpoint with wip(#12): ... commits at phase boundaries.
When done: merge main into this branch -> re-run the quality gates defined in
AGENTS.md. /implement
already runs /code-review and commits fixes on top; do not call it again, only
ensure its fixed point is main. Then post READY-TO-MERGE with branch, commits
and gate results. Do not close the issue.
```

**READY-TO-MERGE comment** — `READY-TO-MERGE <tool> <timestamp> branch=<branch> commits=<shas> gates=<commands and results>`.

**Closure comment** — `CLOSE <date> branch=<branch> commits=<shas> verification=<gate commands and results> merged=<merge commit>`.

## Why this shape

Cross-software tools cannot see each other's context, so every handoff must be a durable artifact: assignee, comment, branch, commit, gate result. The 2-hour stale clock and WIP checkpoints exist specifically for quota exhaustion and force majeure. The integrator serialises writes so that concurrency never turns into an unreviewed merge.
