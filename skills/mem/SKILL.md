---
name: mem
description: Use when reading, searching, saving, verifying, updating, or importing durable cross-session memories with the `mem` CLI instead of writing vendor-specific memory files.
---

# mem — Portable Cross-Harness Memory

`mem` stores durable facts for every repository in one local SQLite database
(`~/.local/share/mem/mem.db`, overridden by `MEM_HOME`) so any AI coding
harness — Claude Code, Google Antigravity, Codex CLI, Gemini CLI, or another
CLI agent — shares the same memory store.

## Rules for agents

- **Use `mem`, not vendor memory folders.** Never write to harness-specific
  memory directories (such as `~/.claude/projects/*/memory/` or local scratch
  memory folders). Save with `mem add`, change with `mem update`, delete with
  `mem rm`.
- **Search before adding.** Run `mem search <words>` first to see if an entry
  already covers the fact; update that entry instead of creating a duplicate.
- **Read before relying.** Session indexes show only one-line summaries. Run
  `mem get <id|slug>` before acting on an entry.
- **Re-check stale entries.** An index line prefixed with `~YYYY-MM` has not
  been verified in over 90 days. Verify it against the code or live system
  first, then run `mem verify <id>` (or `mem update <id>` if facts changed).
- **Never store secrets.** Tokens, API keys, private keys, JWTs, and URL
  passwords are refused on write and import. Record *where* the secret lives
  instead of its value.
- **Respect read-only sessions.** Unattended or automated worker sessions
  (flagged via `MEM_READ_ONLY=1` or `MEM_UNATTENDED_ENV`) may run `mem get`,
  `mem search`, `mem index`, and `mem sql`; write commands exit 2.

## Scopes and types

| Scope | Meaning |
|---|---|
| `here` | Current repository's main checkout name, lowercased — git worktrees automatically resolve to the main repository they were cut from. Outside a git repo, uses the folder name (or `everywhere` for `$HOME` and `MEM_EVERYWHERE_DIRS`). |
| `everywhere` | Applies across all repositories (user preferences, global rules, personal context). |
| `<repo>` | Explicit repository name (e.g. `--scope ai-tooling`). |

| Type | Store here |
|---|---|
| `user` | User preferences, background, working style (always filed under `everywhere` on import). |
| `feedback` | Behavioral guidance, corrections, and workflow rules. |
| `project` | Active project state, architectural decisions, constraints, deadlines. |
| `reference` | Pointers to external docs, dashboards, issue trackers, or tools. |

## Core commands

```bash
# Inspect what a session start sees for the current repo
mem index
mem index --repo everywhere

# Search across all repos (FTS5; all words must match unless --any)
mem search sqlite wal
mem search --any postgres mysql --scope my-app --limit 5

# Read one full entry by id (#12 or 12) or slug (foo or [[foo]])
mem get 12
mem get my-slug

# Add a memory (--body - reads standard input to avoid quoting issues)
mem add --scope here --type feedback \
  --title "Run pre-commit before pushing" \
  --hook "Local hooks run ruff, shellcheck, and both test suites" \
  --body - <<'EOF'
Always run `pre-commit run --all-files` locally before pushing changes.
EOF

# Update, verify, or remove
mem update 12 --hook "Updated one-line summary"
mem verify 12
mem rm 12

# Read-only SQL inspection (allow-listed; writes/PRAGMA mutations denied)
mem sql "SELECT id, repo, type, title FROM memories ORDER BY fetch_count DESC LIMIT 10"

# Online SQLite backup (keeps newest 14 snapshots under $MEM_HOME/backups/)
mem backup --if-due
```

## Importing existing memories

`mem import` is idempotent: matching `(scope, slug)` entries with identical
text are left unchanged, changed entries are updated, and new entries are
inserted. Secrets are refused without aborting the rest of the batch.

```bash
# Preview sweeping vendor memory folders (Claude Code + Antigravity)
mem import --dry-run

# Sweep and archive vendor memory folders into $MEM_HOME/archive/
mem import
mem import --source claude
mem import --source antigravity

# Import from an exported JSON file (portable or chat-export format) or stdin
mem import --from memories-export.json --scope everywhere
cat memories.json | mem import --from - --scope everywhere

# Import a Markdown directory without moving the originals
mem import --from ./notes/ --scope here --no-archive
```

## Harness integration

After installing `ai-tooling` (`./install.sh` or `.\install.ps1`), ensure
`~/.local/bin` is on your `PATH`, then wire your harness's startup hook or
global instructions:

### Claude Code (`~/.claude/settings.json`)

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "mem hook",
            "timeout": 15
          }
        ]
      }
    ]
  },
  "permissions": {
    "allow": ["Bash(mem:*)"]
  }
}
```

### Google Antigravity (`~/.gemini/config/hooks.json`)

`mem hook` auto-detects Antigravity's camelCase `SessionStart` payload and
emits the required `{"injectSteps": [...]}` JSON contract:

```json
{
  "mem-index": {
    "SessionStart": [
      {
        "type": "command",
        "command": "mem hook",
        "timeout": 15
      }
    ]
  }
}
```

### Codex CLI, Gemini CLI, and other harnesses

Add a short block to your global instruction file (`~/.codex/AGENTS.md`,
`~/.gemini/GEMINI.md`, `~/.claude/CLAUDE.md`, or `~/.gemini/config/AGENTS.md`):

```markdown
## Memory (`mem`)
Durable memories live in one SQLite store accessed via `mem`.
- Run `mem index` (or read the injected SessionStart index) and `mem get <id>`
  before relying on an entry. Re-check `~YYYY-MM` entries and run `mem verify <id>`.
- Run `mem search <words>` before `mem add`; prefer `mem update <id>` over duplicates.
- Never write vendor-specific memory files or store secrets in `mem`.
```

## Configuration environment variables

| Variable | Default | Purpose |
|---|---|---|
| `MEM_HOME` | `~/.local/share/mem` | Directory for `mem.db`, `backups/`, and `archive/`. |
| `MEM_READ_ONLY` | unset | Set to `1`/`true` to force read-only mode. |
| `MEM_UNATTENDED_ENV` | `CLAUDETOP_TAG=dispatch-` | Comma-separated `VAR=PREFIX` or `VAR` rules marking unattended read-only sessions. Set to `""` to disable. |
| `MEM_CODE_ROOTS` | unset | `PATH`-separated workspace roots; when set, explicit `--scope <repo>` validates against existing scopes or folders in these roots. |
| `MEM_EVERYWHERE_DIRS` | unset | `PATH`-separated folders treated as `everywhere` in addition to `$HOME`. |
| `MEM_SESSION_ID` | unset | Explicit session identifier (falls back to harness session env vars or `manual`). |
| `MEM_CLAUDE_PROJECTS` | `~/.claude/projects` | Override Claude Code project memory root for `mem import`. |
| `MEM_AGY_DIRS` | `~/.gemini/*/memories` | `PATH`-separated Antigravity memory directories for `mem import`. |
