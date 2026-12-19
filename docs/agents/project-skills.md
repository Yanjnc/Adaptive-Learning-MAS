# Project skills in this repo

How agent skills are installed and wired for every agent software working here, without disturbing the other tools' copies.

## Where each tool reads skills

- **Canonical source**: `.agents/skills/<name>/SKILL.md`, installed by `npx skills@latest add <source>`.
- **WorkBuddy**: `.workbuddy/skills/<name>/SKILL.md`
- **CodeBuddy Code**: `.codebuddy/skills/<name>/SKILL.md`
- **Claude Code / Cline / Codex / Cursor / GitHub Copilot**: linked by the `skills` CLI.

WorkBuddy and CodeBuddy Code scan project skills at **session start**; a skill copied there is not live in the current session — start a new session to pick it up.

## The `skills` CLI does not target WorkBuddy or CodeBuddy

`npx skills@latest add <source>` installs into `.agents/skills/` and links to Claude Code, Cline, Codex, Cursor and GitHub Copilot. It never writes `.workbuddy/skills/` or `.codebuddy/skills/`. After any `skills add`, `skills update` or `skills sync`, sync those two directories explicitly.

## Isolated sync procedure

Use when the requirement is "no impact on other paths or software" — which is the standing rule for this repo. Run once per target directory (`.workbuddy/skills` and `.codebuddy/skills`).

1. Create the target: `mkdir -p <target>`.
2. Copy, do not link: `cp -R .agents/skills/. <target>/`. A symlink or junction would let the target tool write through to the other agents' copies.
3. Verify before declaring done:
   - `diff -rq .agents/skills <target>` prints nothing.
   - `find <target> -type l` prints nothing.
   - Every `<target>/*/SKILL.md` exists.
4. Leave `.agents/skills/`, `skills-lock.json`, `~/.agents/skills/` and per-agent directories untouched.

`.gitignore` ignores `.agents/`, `.workbuddy/`, `.codebuddy/` and `skills-lock.json`.

## Running the `skills` CLI here

The CLI's spinner writes hundreds of KB of output and can sit in "Installing skills" for minutes on Windows, making progress unobservable.

- Pass `-q` or `--json` to suppress the spinner.
- Restrict agents with `-a <agent>`; use `--copy` when asking for real files rather than links.
- If a run is killed mid-install, all skills may already be present — check `npx skills@latest list --json` before retrying.
- Only after confirming no `node`/`npx` process remains, remove leftover `skills-lock.json.lock` and `skills-lock.json.lock.*.stale` files from the repo root.
