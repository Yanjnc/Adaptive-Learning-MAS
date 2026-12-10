# AGENTS.md

## Agent skills

### Issue tracker

Work items live as GitHub issues at https://github.com/Yanjnc/Adaptive-Learning-MAS/issues — claim an issue before starting, and close it with a dated comment recording branch, commits and verification. The local markdown files under `.scratch/<feature-slug>/` are a frozen historical archive: read-only, no new local tickets. See `docs/agents/issue-tracker.md`.

### Triage labels

The five canonical triage roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`) are used as GitHub labels on the issue tracker. See `docs/agents/triage-labels.md`.

### Parallel work across agent tools

When several agent software work this repo at once, the tracker is the shared contract: claim by assignee plus comment, one worktree per ticket, close with a dated verification comment. See `docs/agents/cross-agent-parallel.md`.

### Domain docs

Single-context layout: `GLOSSARY.md` at the repo root plus `docs/adr/`. See `docs/agents/domain.md`.

### WorkBuddy skills

WorkBuddy loads project skills from `.workbuddy/skills/<name>/SKILL.md`; the `skills` CLI does not write there. See `docs/agents/workbuddy-skills.md`.
