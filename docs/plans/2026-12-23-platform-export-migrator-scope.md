# Platform Export Migrator — Scope and Plan

**Date:** 2026-12-23
**Branch:** `claude/platform-export-migrator`

## Problem

Switching from one AI platform to another (for example, from Claude web/desktop Projects and Channels to Google Antigravity, Gemini CLI, Codex, or another local agent harness) starts with a raw data export: a pile of `.zip` or `.json` archives mixing real projects, custom instructions, and durable memories with one-off throwaway lookups and late-night banter. Without a repeatable, deterministic normalizer, every platform migration becomes bespoke manual archeology that duplicates memories on re-runs and leaves non-code workflows stranded in proprietary UIs.

## Requirements and Checks

| # | Requirement | Check |
|---|---|---|
| 1 | `skills/migrating-ai-platforms/migrate.py` parses Claude multi-zip/directory exports (`conversations`, `projects`, `memories`, `claude_code_cloud`) and ChatGPT `conversations.json` exports using only the Python 3.11+ standard library. | Shell test builds synthetic Claude zip bundles and ChatGPT JSON fixtures, runs `migrate.py`, and verifies normalized counts. |
| 2 | Noise and banter threads (empty threads, single-turn throwaways below threshold, or explicit title/rule exclusions) are separated from substantive threads and recorded in `dropped.md` with their drop reason rather than silently discarded. | Test fixture containing empty, trivial, banter-matched, and substantive threads asserts exact kept vs. dropped counts and verifies `dropped.md` lists each excluded thread's reason. |
| 3 | Substantive conversations, channels, projects, and memory files are grouped deterministically into topic folders using project/channel membership first, then user-configurable `curation.json` rules (`keep_ids`, `drop_ids`, `group_overrides`, `topic_rules`). | Test writes a `curation.json` rescuing one dropped thread and remapping a conversation's topic, re-runs `migrate.py`, and verifies the override wins and `curation.json` is preserved. |
| 4 | Re-running `migrate.py` on unchanged input is byte-for-byte idempotent (no wall-clock timestamps injected into generated files) and emits deduplicated memory records (`memories.jsonl`) keyed by stable `source_id` and slug. | Test hashes the output tree after run 1 and run 2 and asserts zero byte diffs and unique slugs in `memories.jsonl`. |
| 5 | Each exported project with instructions, documents, or memories receives a portable `projects/<slug>/AGENTS.md` starter + extracted knowledge docs so any `AGENTS.md`-aware harness can pick up the workflow immediately. | Test asserts `projects/<slug>/AGENTS.md` and knowledge files are written with project instructions and memory context intact. |
| 6 | `skills/migrating-ai-platforms/SKILL.md` documents the tool-neutral 3-pass migration workflow (normalize, curate, wire into target harness + memory store) and installs cleanly via `install.sh` / `install.ps1`. | `pre-commit run --all-files` passes all 13 hooks (installer suite, skills suite, shellcheck, ruff, whitespace/EOL). |

## Plan

1. Implement `skills/migrating-ai-platforms/migrate.py` (PEP-723, stdlib-only, small composable functions).
2. Author `skills/migrating-ai-platforms/SKILL.md` following tool-neutral frontmatter and progressive disclosure conventions, and add a brief entry in `README.md`.
3. Extend `tests/skills/run_sh_tests.sh` with end-to-end scenarios covering Claude zip ingestion, ChatGPT JSON ingestion, chaff filtering + `curation.json` overrides, byte-identical idempotency, and `memories.jsonl` deduplication.
4. Run `pre-commit run --all-files` and local review on `claude/platform-export-migrator`.
