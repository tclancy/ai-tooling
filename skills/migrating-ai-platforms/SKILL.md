---
name: migrating-ai-platforms
description: Use when switching AI platforms or agent harnesses, ingesting a Claude or ChatGPT data export zip or conversations.json, organizing exported chat history and projects while dropping banter and one-off throwaways, or re-homing web chat projects and memories into local AGENTS.md workspaces and memory stores.
---

# Migrating Between AI Platforms

## Overview

Web and desktop AI exports mix durable project setups, domain decisions, and personal memories with single-turn throwaways and late-night tangents. Treating a 30 MB `conversations.json` as an ad-hoc grep problem either buries real workflows in noise or duplicates memories every time you re-export.

The repeatable approach separates **deterministic structural extraction** (`migrate.py`) from **editorial curation** (`curation.json`):

1. `migrate.py` unpacks raw export archives without modifying them, filters obvious chaff into an auditable `dropped.md`, groups threads, scaffolds `projects/<slug>/AGENTS.md` starters, and emits deduplicated `memories.jsonl`.
2. You (or the user) refine `curation.json` — adding banter `source_id`s to `drop_ids`, rescuing false drops in `keep_ids`, merging duplicate projects in `project_aliases`, and tuning `topic_rules` — then re-run `migrate.py`.
3. Because `migrate.py` keys every record by stable `source_id` and injects no wall-clock timestamps, re-runs are **byte-for-byte idempotent** and safe to repeat after future incremental exports.

## When to Use (and When Not To)

**Use when:**

- Moving projects, custom instructions, knowledge docs, and memories out of Claude web/desktop (`projects-*.zip`, `memories-*.zip`, `conversations-*.zip`, `claude_code_cloud-*.zip`) or ChatGPT (`conversations.json`) into a local `AGENTS.md` / skill / SQLite memory setup.
- Auditing an AI data export into clean topic digests with banter and trivial lookups separated out.
- Re-running an import after downloading a newer export snapshot without clobbering manual grouping decisions.

**Do not use when:**

- Mirroring already-local `AGENTS.md` or `skills/` directories between CLI coding agents on the same machine — use this repo's `install.sh` / `install.ps1` (`harnesses.tsv`) directly.

## Before Running: Verify You Have the Payloads, Not Just a Manifest

Some platforms (notably Claude's multi-part export) download a small manifest JSON first (`claude-export.json` or `manifest-*.json`) containing short-lived `export_url` links that expire after 24 hours and sit behind browser Turnstile/session cookies:

- Check file size first: a 2 KB JSON listing `data_files[].export_url` is a **manifest**, not the export.
- `curl` / `wget` against session-gated `export_url` links will receive HTTP 403 HTML challenge pages. Have the user open the URLs in their authenticated browser (`jq -r '.data_files[].export_url' manifest.json | xargs -n1 open` on macOS) so the real `.zip` archives land locally, and verify with `unzip -t` or `zipfile.is_zipfile` before ingesting.

## Tooling (`migrate.py`)

`migrate.py` lives next to this file and imports only the Python 3.11+ standard library (`dependencies = []` PEP 723 header):

- Works anywhere with Python 3.11+: `python3 path/to/migrate.py --help`
- Works directly as an executable when [`uv`](https://docs.astral.sh/uv/) is on `PATH`: `./path/to/migrate.py --help` (without `uv`, invoking the shebang directly fails with `env: uv: No such file or directory`; use `python3` instead).

### Three-pass workflow

```bash
# Pass 1: initial deterministic extraction + default curation.json
python3 ~/.agents/skills/migrating-ai-platforms/migrate.py ~/Desktop/export-dir \
  --out ~/Desktop/migrated

# Pass 2: inspect INDEX.md, groups/general.md, and dropped.md,
# edit ~/Desktop/migrated/curation.json (topic_rules, drop_ids, keep_ids,
# project_aliases, group_overrides), then re-run idempotently:
python3 ~/.agents/skills/migrating-ai-platforms/migrate.py ~/Desktop/export-dir \
  --out ~/Desktop/migrated
```

### Output layout

| Path | Purpose |
|---|---|
| `curation.json` | User-owned rules (`keep_ids`, `drop_ids`, `drop_patterns`, `project_aliases`, `group_overrides`, `topic_rules`). Created once, **never overwritten** on re-run. |
| `INDEX.md` | Counts and links across groups, scaffolded projects, dropped threads, and memory candidates. |
| `groups/<group>.md` | Chronological digest of kept conversations and channel threads in `<group>` (`source_id`, stats, opening prompt, closing summary). |
| `dropped.md` | Audit table of every excluded thread with its `source_id` and drop reason so nothing disappears silently. |
| `projects/<slug>/AGENTS.md` | Portable workspace starter combining project description, custom instructions, project memory, and links to extracted `knowledge/` and `notes/` files. |
| `memory-files/` | Raw structured memory files unpacked by path (`/areas/`, `/people/`, `/topics/`, `/preferences.md`). |
| `memories.jsonl` | Deduplicated, secret-screened memory records (`source_id`, `slug`, `scope`, `mem_type`, `title`, `hook`, `body`, `updated_at`) sorted deterministically for idempotent upsert into a local memory database. |
| `routines.md` | Scheduled/recurring prompts found in the export so habits and timers can be re-homed. |

### `curation.json` example

```json
{
  "keep_ids": ["claude:conv:00000000-0000-0000-0000-000000000001"],
  "drop_ids": ["claude:conv:00000000-0000-0000-0000-000000000002"],
  "drop_patterns": ["^(good night|hi|hello|test)$", "conspiracy theories and jokes"],
  "project_aliases": {
    "aginggracefully": "Aging Gracefully",
    "lawn project": "Lawn"
  },
  "group_overrides": {
    "claude:conv:c5d6f3a4-d417-4df6-ac49-005c5ac86af5": "cooking"
  },
  "topic_rules": [
    {"group": "cooking", "keywords": ["recipe", "chicken", "sauce", "chili", "grocery", "aisle"]},
    {"group": "homelab", "keywords": ["docker", "pihole", "radxa", "dns", "homelab"]}
  ]
}
```

## Pass 3: Wiring Workflows and Memories into the Target Platform

1. **Recover tool-generated artifacts buried in transcripts:** Platform exports often omit downloadable generated files from `projects` while preserving the exact `tool_use` commands or file contents inside `conversations.json` `chat_messages[].content`. Grep `conversations.json` for missing filenames before declaring project artifacts lost.
2. **Turn active web chat Projects into real local workspaces + skills:**
   - Place the synthesized `AGENTS.md` (and a thin `@AGENTS.md` shim if a harness still expects a vendor-named file) inside the project's real working directory or repository.
   - For workflows invoked from anywhere (e.g., cooking/meal planning, house diagnostics), pair the workspace `AGENTS.md` with a focused skill in `~/.agents/skills/<workflow>/SKILL.md` pointing at the single-source-of-truth database and notes folder.
3. **Vetted memory upsert (never blind bulk-dump):**
   - Review `memories.jsonl` against existing memory entries before inserting.
   - Drop stale pre-migration status snapshots ("currently debugging X" from six months ago when X is now solved) and merge overlapping entries by slug rather than creating duplicates.

## Common Mistakes

- **Matching topic keywords across entire 100 KB transcripts:** Long meandering chats touch ten subjects; full-body substring matching misfiles a 300-message film chat under `cooking` because someone mentioned a sandwich. `migrate.py` scores title (`3x`) + summary/opening prompt (`1x`) intentionally, and `group_overrides` handles multi-topic threads cleanly.
- **Deleting banter instead of listing it in `dropped.md`:** A 3 AM thread with a joke title often hides one real decision halfway down. Recording every drop with its `source_id` in `dropped.md` makes rescues a one-line edit to `keep_ids`.
- **Putting run timestamps in generated files:** Writing "Generated on YYYY-MM-DD HH:MM" breaks diff-based idempotency checks on every re-run. Derive dates exclusively from the export data.
