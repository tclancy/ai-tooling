#!/usr/bin/env bash
# Tests for the executable parts of skills/ and bin/ (diagnosing-house-voltage + mem).
#
# The load-bearing one is scenario_skill_md_matches_calibrate: SKILL.md quotes
# ~30 measured figures describing detect.py's failure boundaries, and a document
# like that is only worth reading if it still describes the tool. It has already
# drifted into describing a different tool twice. This makes the drift a red build
# instead of advice nobody re-runs.
#
#     /bin/bash tests/skills/run_sh_tests.sh
set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SKILL_DIR="$REPO/skills/diagnosing-house-voltage"
FAILED=0

fail() { echo "  FAIL: $*"; FAILED=1; }

scenario() { echo "== $1"; }

# Reachability control. Every numeric assertion below compares values scraped out
# of detect.py/synth.py stdout with grep, and an empty capture makes two of them
# pass for the wrong reason: `[ "" = "" ]` is true, and awk reads a bare "" as a
# string so `"" < 10` is true as well. Both are exactly what a missing `uv`, a
# changed output format, or a script that died before printing produces -- so the
# scenarios that assert the behaviour would go green having measured nothing.
# Assert the capture is a number BEFORE comparing it.
assert_number() {
  case "$2" in
    '') fail "$1 captured nothing -- the scrape found no number, so the
    comparison below would pass vacuously. Check that uv is on PATH and that
    detect.py/synth.py still print the line this scrape greps for."; return 1 ;;
  esac
  case "$2" in
    *[!0-9.]*|.|'') fail "$1 captured '$2', which is not a number"; return 1 ;;
  esac
  return 0
}

# --- synth.py's answer key agrees with detect.py on a fixture inside the good band
scenario scenario_ground_truth_round_trips
tmp="$(mktemp -d)"
truth=$(uv run --script "$SKILL_DIR/synth.py" 0.6 4 25 "$tmp/v.csv" --windows 720 \
        | grep -o '[0-9.]*% duty' | cut -d% -f1)
got=$(uv run --script "$SKILL_DIR/detect.py" "$tmp/v.csv" --hi-col '' --lo-col '' \
      | grep -o 'duty cycle: [0-9.]*%' | grep -o '[0-9.]*')
if assert_number "synth ground truth" "$truth" \
   && assert_number "detect duty cycle" "$got"; then
  [ "$truth" = "$got" ] || fail "synth said ${truth}% duty, detect reported ${got}%"
fi
rm -rf "$tmp"

# --- the documented ceiling is real: past ~70% duty, detect.py collapses downward
scenario scenario_duty_ceiling_still_collapses
tmp="$(mktemp -d)"
uv run --script "$SKILL_DIR/synth.py" 0.6 16 20 "$tmp/v.csv" --windows 720 >/dev/null
got=$(uv run --script "$SKILL_DIR/detect.py" "$tmp/v.csv" --hi-col '' --lo-col '' \
      | grep -o 'duty cycle: [0-9.]*%' | grep -o '[0-9.]*')
# True duty is 80%. If detect.py is ever fixed so this reports near 80, SKILL.md's
# whole ceiling section is stale and must be rewritten -- so failing here is correct.
if assert_number "detect duty cycle" "$got"; then
  # Two-sided on purpose. An upper bound alone passes on 0.0%, which is what
  # detect.py reports when it finds no depression at all -- a tool that detected
  # nothing is not a tool exhibiting the documented collapse. Measured at this
  # commit this fixture reports 0.8%, so the lower bound has real headroom.
  awk -v g="$got" 'BEGIN { exit !(g + 0 > 0 && g + 0 < 10) }' \
    || fail "80%-duty fixture reported ${got}% -- expected the documented collapse
    (above 0%, below 10%). A reported 0% means detect.py found nothing rather
    than collapsing; if detect.py was improved, regenerate SKILL.md's Tooling
    section from calibrate.sh"
fi
rm -rf "$tmp"

# --- SKILL.md's numbers ARE calibrate.sh's output, not a transcription of it
scenario scenario_skill_md_matches_calibrate
# /bin/bash, not `bash`: calibrate.sh generates the figures SKILL.md quotes, and
# a Homebrew bash earlier on PATH would generate them under a shell no user runs.
generated="$(/bin/bash "$SKILL_DIR/calibrate.sh")" || fail "calibrate.sh exited non-zero"

# Reachability control. The comparison below is a loop over calibrate.sh's table
# rows, and a loop over nothing passes: with no rows, FAILED is never set and
# this scenario -- the load-bearing one -- reports ALL PASS having compared
# nothing. A non-zero exit is NOT enough to catch that, because every figure
# reaches `generated` through a command substitution whose failure does not
# propagate. Assert the count before trusting the comparison.
rows="$(grep -cE '^\| ' <<<"$generated")"
[ "$rows" -ge 20 ] || fail "calibrate.sh emitted $rows markdown table rows; it
    emits well over 20. Nothing was compared, so this scenario would otherwise
    pass having measured nothing."
# SKILL.md bolds figures for emphasis; that is the only edit allowed on a pasted row.
documented="$(grep -E '^\| ' "$SKILL_DIR/SKILL.md" | sed 's/\*\*//g')"
while IFS= read -r row; do
  case "$row" in *[0-9]*) ;; *) continue ;; esac
  grep -qxF "$row" <<<"$documented" \
    || fail "calibrate.sh emits a row SKILL.md does not carry:
      $row
    Re-run ./skills/diagnosing-house-voltage/calibrate.sh and paste its output in."
done < <(grep -E '^\| ' <<<"$generated")

MIGRATE_PY="$REPO/skills/migrating-ai-platforms/migrate.py"

# --- migrate.py normalizes Claude zip bundles, drops banter/secrets, honors curation.json
scenario scenario_migrate_claude_bundle_and_curation
tmp="$(mktemp -d)"
uv run python - "$tmp" <<'PY'
import json
import sys
import zipfile
from pathlib import Path

base = Path(sys.argv[1]) / "export"
base.mkdir(parents=True)
(base / "._appledouble.json").write_bytes(b"\x00\x05\x16\x07corrupt")

with zipfile.ZipFile(base / "projects-000.zip", "w") as zf:
    zf.writestr("projects/blank.json", json.dumps({"uuid": "p-blank", "name": "", "docs": []}))
    zf.writestr("projects/p1.json", json.dumps({
        "uuid": "p-cook-1",
        "name": "Cooking",
        "description": "Kitchen workflows",
        "prompt_template": "Use chicken breast for family meals.",
        "updated_at": "2026-11-01T00:00:00Z",
        "docs": [{"uuid": "d1", "filename": "nested/house-rules.md", "content": "No bread baking."}],
    }))
    zf.writestr("projects/p2.json", json.dumps({
        "uuid": "p-cook-2",
        "name": "cooking",
        "description": "",
        "prompt_template": "Default store is Market Basket #36.",
        "updated_at": "2026-12-01T00:00:00Z",
        "docs": [],
    }))

fake_tok = "ghp_" + ("A" * 28)
with zipfile.ZipFile(base / "memories-000.zip", "w") as zf:
    zf.writestr("memories/acct.json", json.dumps({
        "conversations_memory": "Global profile summary.",
        "project_memories": {"p-cook-1": "Prefers skillet sauces over casseroles."},
        "memory_files": [
            {
                "path": "/areas/saturday-picks.md",
                "content": "---\nname: saturday-picks\ndescription: Weekly menu | aisle workflow\n---\nThree recipes plus an aisle-sorted list for Market Basket.",
                "updated_at": "2026-12-01T00:00:00Z",
            },
            {
                "path": "/projects/p-cook-1/topics/sauces.md",
                "content": "---\nname: sauces\ndescription: Sauce rescues\n---\nSalt first if flat, honey if sharp, fish sauce slowly for depth.",
                "updated_at": "2026-12-02T00:00:00Z",
            },
            {
                "path": "/../../escape.md",
                "content": "---\nname: escape\ndescription: Traversal check\n---\nMust stay inside memory-files directory and never escape out_dir.",
                "updated_at": "2026-12-02T00:00:00Z",
            },
            {
                "path": "/areas/leaked.md",
                "content": f"---\nname: leaked\ndescription: Secret token\n---\nNever import token {fake_tok} into memories.jsonl.",
                "updated_at": "2026-12-03T00:00:00Z",
            },
        ],
    }))

long_reply = "Sear tenders dry in butter and oil, then build a skillet pan veloute. " * 8
with zipfile.ZipFile(base / "conversations-000.zip", "w") as zf:
    zf.writestr("conversations.json", json.dumps([
        {
            "uuid": "c-swiss",
            "name": "Swiss chicken skillet recipe",
            "summary": "From-scratch Swiss chicken over mashed potatoes",
            "created_at": "2026-11-08T04:00:00Z",
            "updated_at": "2026-11-08T05:00:00Z",
            "chat_messages": [
                {"sender": "human", "text": "How do I rework Swiss chicken casserole without canned soup?"},
                {"sender": "assistant", "text": long_reply},
            ],
        },
        {
            "uuid": "c-chan-traversal",
            "name": "Channel traversal probe",
            "summary": "",
            "project_uuid": "channel:../../outside-group",
            "created_at": "2026-11-09T04:00:00Z",
            "updated_at": "2026-11-09T05:00:00Z",
            "chat_messages": [
                {"sender": "human", "text": "Testing untrusted project_uuid channel prefix. " * 10},
                {"sender": "assistant", "text": "Must slugify safely inside groups directory. " * 10},
            ],
        },
        {
            "uuid": "c-empty",
            "name": "Empty thread",
            "summary": "",
            "created_at": "2026-11-01T00:00:00Z",
            "updated_at": "2026-11-01T00:00:00Z",
            "chat_messages": [],
        },
        {
            "uuid": "c-short",
            "name": "Quick unit lookup",
            "summary": "",
            "created_at": "2026-11-02T00:00:00Z",
            "updated_at": "2026-11-02T00:00:00Z",
            "chat_messages": [
                {"sender": "human", "text": "grams in oz?"},
                {"sender": "assistant", "text": "28.35g."},
            ],
        },
        {
            "uuid": "c-banter",
            "name": "Good night",
            "summary": "",
            "created_at": "2026-10-30T03:00:00Z",
            "updated_at": "2026-10-30T03:10:00Z",
            "chat_messages": [
                {"sender": "human", "text": "Good night! " * 30},
                {"sender": "assistant", "text": "Sleep well! " * 30},
            ],
        },
    ]))

with zipfile.ZipFile(base / "claude_code_cloud-000.zip", "w") as zf:
    zf.writestr("claude_code_cloud/channels/channels.json", json.dumps({
        "claude_code_cloud": [{"channel_id": "chan_cook", "content": {"name": "Cooking"}}]
    }))
    zf.writestr("claude_code_cloud/channels/messages.json", json.dumps({
        "claude_code_cloud": [
            {"message_id": "m1", "channel_id": "chan_cook", "author_account_uuid": "u1", "text": "Braise dry rotisserie chicken with stock and passata." * 4, "created_at": "2026-12-14T22:39:00Z"},
            {"message_id": "m2", "channel_id": "chan_cook", "author_account_uuid": "u1", "text": "Follow-up in same hour timeline." * 4, "created_at": "2026-12-14T22:40:00Z"},
            {"message_id": "m3", "in_reply_to_message_id": "m2", "channel_id": "chan_cook", "author_account_uuid": None, "text": "Add roasted garlic paste with the stock so it will not scorch." * 4, "created_at": "2026-12-14T22:41:00Z"},
            {"message_id": "m_cron", "channel_id": "chan_cook", "author_account_uuid": None, "author_routine_id": "trig_1", "text": "Unanswered automated heartbeat ping." * 10, "created_at": "2026-12-15T07:17:00Z"},
        ]
    }))
    zf.writestr("claude_code_cloud/routines.json", json.dumps({
        "claude_code_cloud": [{"routine_id": "trig_1", "name": "Morning stretch", "enabled": True, "schedule": {"cron": "17 7 * * *"}, "prompt": "Run stretch check-in."}]
    }))
PY

# Overlapping or nested --out inside input must be refused
uv run --script "$MIGRATE_PY" "$tmp/export" --out "$tmp/export" >/dev/null 2>&1 \
  && fail "migrate.py accepted --out equal to input directory"
uv run --script "$MIGRATE_PY" "$tmp/export" --out "$tmp/export/nested" >/dev/null 2>&1 \
  && fail "migrate.py accepted --out nested inside input directory"

summary="$(uv run --script "$MIGRATE_PY" "$tmp/export" --out "$tmp/out")" || fail "migrate.py run 1 failed"
kept="$(echo "$summary" | grep -o '[0-9]* kept' | awk '{print $1}')"
dropped="$(echo "$summary" | grep -o '[0-9]* dropped' | awk '{print $1}')"
projs="$(echo "$summary" | grep -o '[0-9]* projects' | awk '{print $1}')"
mems="$(echo "$summary" | grep -o '[0-9]* memory candidates' | awk '{print $1}')"
if assert_number "migrate kept" "$kept" \
   && assert_number "migrate dropped" "$dropped" \
   && assert_number "migrate projects" "$projs" \
   && assert_number "migrate memories" "$mems"; then
  [ "$kept" = "3" ] || fail "expected 3 kept threads, got $kept ($summary)"
  [ "$dropped" = "3" ] || fail "expected 3 dropped threads, got $dropped ($summary)"
  [ "$projs" = "1" ] || fail "expected 1 merged project, got $projs ($summary)"
  [ "$mems" = "3" ] || fail "expected 3 secret-clean memory candidates, got $mems ($summary)"
fi
grep -q "Use chicken breast" "$tmp/out/projects/cooking/AGENTS.md" || fail "missing p1 instructions"
grep -q "Market Basket #36" "$tmp/out/projects/cooking/AGENTS.md" || fail "missing merged p2 instructions"
grep -q 'knowledge/nested/house-rules.md' "$tmp/out/projects/cooking/AGENTS.md" || fail "missing nested doc reference"
[ -f "$tmp/out/projects/cooking/knowledge/nested/house-rules.md" ] || fail "missing extracted nested project doc"
grep -q "Messages:\*\* 3" "$tmp/out/groups/cooking.md" || fail "coalesced timeline reply m3 missing from channel thread"
[ ! -f "$tmp/outside-group.md" ] && [ -f "$tmp/out/groups/outside-group.md" ] || fail "channel project_uuid traversal escaped groups/"
[ ! -f "$tmp/escape.md" ] && [ -f "$tmp/out/memory-files/escape.md" ] || fail "traversal path was not contained in memory-files"
grep -q '\\\\|' "$tmp/out/memories.jsonl" && fail "memories.jsonl escaped pipe outside markdown table"
[ -f "$tmp/out/routines.md" ] || fail "missing routines.md"
grep -q "ghp_" "$tmp/out/memories.jsonl" && fail "secret leaked into memories.jsonl"
grep -q "claude:conv:c-banter" "$tmp/out/dropped.md" || fail "dropped.md missing banter audit line"

# Verify unzipped directory exports (and mixed zip+unzipped dirs) deduplicate identically
uv run python - "$tmp/export" "$tmp/unzipped" <<'PY'
import sys
import zipfile
from pathlib import Path

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
dst.mkdir(parents=True, exist_ok=True)
for z in sorted(src.glob("*.zip")):
    with zipfile.ZipFile(z) as zf:
        zf.extractall(dst)
PY
uz_summary="$(uv run --script "$MIGRATE_PY" "$tmp/unzipped" --out "$tmp/uz_out")" || fail "unzipped migrate failed"
[ "$uz_summary" = "$summary" ] || fail "unzipped export summary '$uz_summary' != zipped '$summary'"

# Refine curation.json: rescue c-short and add cooking topic rule, then verify byte-identical idempotency
uv run python - "$tmp/out/curation.json" <<'PY'
import json
import sys
from pathlib import Path

p = Path(sys.argv[1])
cur = json.loads(p.read_text(encoding="utf-8"))
cur["keep_ids"] = ["claude:conv:c-short"]
cur["topic_rules"] = [{"group": "cooking", "keywords": ["swiss chicken", "recipe"]}]
p.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")
PY

summary2="$(uv run --script "$MIGRATE_PY" "$tmp/export" --out "$tmp/out")" || fail "migrate.py run 2 failed"
kept2="$(echo "$summary2" | grep -o '[0-9]* kept' | awk '{print $1}')"
if assert_number "migrate kept after curation" "$kept2"; then
  [ "$kept2" = "4" ] || fail "expected 4 kept threads after rescue, got $kept2 ($summary2)"
fi
grep -q "Swiss chicken skillet recipe" "$tmp/out/groups/cooking.md" || fail "topic_rules did not route c-swiss to cooking"

snap1="$(uv run python - "$tmp/out" <<'PY'
import hashlib
import sys
from pathlib import Path

root = Path(sys.argv[1])
for p in sorted(root.rglob("*")):
    if p.is_file():
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        print(f"{digest}  {p.relative_to(root).as_posix()}")
PY
)"
file_count="$(printf '%s\n' "$snap1" | grep -c '^[0-9a-f]')"
if assert_number "snapshot file count" "$file_count"; then
  [ "$file_count" -ge 8 ] || fail "expected >=8 output files in snapshot, got $file_count"
fi
uv run --script "$MIGRATE_PY" "$tmp/export" --out "$tmp/out" >/dev/null || fail "migrate.py run 3 failed"
snap2="$(uv run python - "$tmp/out" <<'PY'
import hashlib
import sys
from pathlib import Path

root = Path(sys.argv[1])
for p in sorted(root.rglob("*")):
    if p.is_file():
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        print(f"{digest}  {p.relative_to(root).as_posix()}")
PY
)"
[ "$snap1" = "$snap2" ] || fail "migrate.py re-run was not byte-identical"
rm -rf "$tmp"

# --- migrate.py also normalizes ChatGPT conversations.json exports
scenario scenario_migrate_chatgpt_conversations
tmp="$(mktemp -d)"
uv run python - "$tmp/conversations.json" <<'PY'
import json
import sys
from pathlib import Path

Path(sys.argv[1]).write_text(json.dumps([
    {
        "conversation_id": "gpt-1",
        "title": "Debugging DNS failover",
        "create_time": 1765000000,
        "update_time": 1765000600,
        "mapping": {
            "n1": {"message": {"author": {"role": "user"}, "create_time": 1765000000, "content": {"parts": ["How do I test secondary DNS failover cleanly on LAN? " * 6]}}},
            "n2": {"message": {"author": {"role": "assistant"}, "create_time": 1765000100, "content": {"parts": ["Stop the primary container and run dig against a blocked domain. " * 6]}}},
        },
    },
    {
        "conversation_id": "gpt-trivial",
        "title": "Hi",
        "create_time": 1765001000,
        "update_time": 1765001010,
        "mapping": {
            "n1": {"message": {"author": {"role": "user"}, "create_time": 1765001000, "content": {"parts": ["hi"]}}},
        },
    },
]), encoding="utf-8")
PY
gpt_out="$(uv run --script "$MIGRATE_PY" "$tmp/conversations.json" --out "$tmp/out")" || fail "ChatGPT migrate failed"
gpt_kept="$(echo "$gpt_out" | grep -o '[0-9]* kept' | awk '{print $1}')"
if assert_number "chatgpt kept" "$gpt_kept"; then
  [ "$gpt_kept" = "1" ] || fail "expected 1 kept ChatGPT thread, got $gpt_kept ($gpt_out)"
fi
grep -q "chatgpt:conv:gpt-1" "$tmp/out/groups/general.md" || fail "missing chatgpt:conv:gpt-1 in general.md"
grep -q "chatgpt:conv:gpt-trivial" "$tmp/out/dropped.md" || fail "missing chatgpt:conv:gpt-trivial in dropped.md"
rm -rf "$tmp"

# --- portable cross-harness memory tool (bin/mem.py) unit & integration tests
scenario scenario_mem_cli_unit_tests
if command -v python3 >/dev/null 2>&1; then
  mem_out="$(python3 -m unittest -v "$REPO/tests/skills/test_mem.py" 2>&1)" \
    || { echo "$mem_out"; fail "mem unit tests failed"; }
else
  mem_out="$(uv run --no-project python -m unittest -v "$REPO/tests/skills/test_mem.py" 2>&1)" \
    || { echo "$mem_out"; fail "mem unit tests failed"; }
fi
mem_ran="$(grep -oE 'Ran [0-9]+ tests?' <<<"$mem_out" | grep -oE '[0-9]+' || true)"
if assert_number "mem unittest count" "$mem_ran"; then
  [ "$mem_ran" -ge 10 ] || fail "expected >= 10 mem unit tests, ran $mem_ran"
fi

if [ "$FAILED" -eq 0 ]; then
  echo "RESULT: ALL PASS"
else
  echo "RESULT: FAILURES"
fi
exit "$FAILED"
