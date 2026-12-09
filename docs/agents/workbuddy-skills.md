# WorkBuddy skills in this repo

How to make agent skills available to WorkBuddy without disturbing the other agents' skill wiring.

## When WorkBuddy loads skills

WorkBuddy scans project skills at **session start** from:

```
.workbuddy/skills/<skill-name>/SKILL.md
```

A skill dropped there is not live in the current session; start a new session to pick it up.

## The `skills` CLI does not target WorkBuddy

`npx skills@latest add <source>` installs into `.agents/skills/` and links to Claude Code, Cline, Codex, Cursor and GitHub Copilot. It never writes `.workbuddy/skills/`. After any `skills add`, `skills update` or `skills sync`, sync WorkBuddy explicitly.

## Isolated sync procedure

Use when the requirement is "no impact on other paths or software" — which is the standing rule for this repo.

1. Create the target: `mkdir -p .workbuddy/skills`.
2. Copy, do not link: `cp -R .agents/skills/. .workbuddy/skills/`. A symlink or junction would let WorkBuddy write through to the other agents' copies.
3. Verify before declaring done:
   - `diff -rq .agents/skills .workbuddy/skills` prints nothing.
   - `find .workbuddy/skills -type l` prints nothing.
   - Every `.workbuddy/skills/*/SKILL.md` exists.
4. Leave `.agents/skills/`, `skills-lock.json`, `~/.agents/skills/` and per-agent directories untouched.

## Running the `skills` CLI here

The CLI's spinner writes hundreds of KB of output and can sit in "Installing skills" for minutes on Windows, making progress unobservable.

- Pass `-q` or `--json` to suppress the spinner.
- Restrict agents with `-a <agent>`; use `--copy` when asking for real files rather than links.
- If a run is killed mid-install, all skills may already be present — check `npx skills@latest list --json` before retrying.
- Only after confirming no `node`/`npx` process remains, remove leftover `skills-lock.json.lock` and `skills-lock.json.lock.*.stale` files from the repo root.
