"""Unit and integration tests for bin/mem.py (stdlib-only unittest)."""

from __future__ import annotations

import concurrent.futures
import datetime as dt
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
MEM_SCRIPT = REPO_ROOT / "bin" / "mem.py"
MEM_CMD = REPO_ROOT / "bin" / "mem.cmd"
SKILL_DOC = REPO_ROOT / "skills" / "mem" / "SKILL.md"


def _load_mem_module():
    spec = importlib.util.spec_from_file_location("mem_cli", MEM_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _memory_md(
    name: str,
    kind: str,
    body: str = "The durable fact.",
    description: str = "why it matters",
    nested: bool = False,
    **extra: str,
) -> str:
    lines = ["---", f"name: {name}", f"description: {description}"]
    if nested:
        lines += ["metadata:", f"  type: {kind}"]
        lines += [f"  {k}: {v}" for k, v in extra.items()]
    else:
        lines += [f"type: {kind}"]
        lines += [f"{k}: {v}" for k, v in extra.items()]
    return "\n".join(lines + ["---", "", body, ""])


class MemHarness:
    """Isolated throwaway home and workspace for subprocess tests of bin/mem.py."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.home = self.root / "home"
        self.projects = self.root / "workspace"
        self.home.mkdir(parents=True)
        self.projects.mkdir(parents=True)
        self.data = self.home / ".local" / "share" / "mem"
        self.db_path = self.data / "mem.db"
        self.env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(self.home),
            "USERPROFILE": str(self.home),
            "TMPDIR": os.environ.get("TMPDIR", tempfile.gettempdir()),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }

    def run(
        self,
        *args: str,
        cwd: Path | None = None,
        stdin: str = "",
        env: dict[str, str] | None = None,
        ok: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        merged = {**self.env, **(env or {})}
        proc = subprocess.run(
            [sys.executable, str(MEM_SCRIPT), *[str(a) for a in args]],
            check=False,
            cwd=str(cwd or self.projects),
            input=stdin,
            capture_output=True,
            text=True,
            env=merged,
            timeout=60,
        )
        if ok and proc.returncode != 0:
            raise AssertionError(
                f"mem {args} exited {proc.returncode}\n"
                f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
            )
        return proc

    def git(self, *args: str, cwd: Path) -> str:
        proc = subprocess.run(
            ["git", *args],
            check=False,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            env=self.env,
            timeout=30,
        )
        if proc.returncode != 0:
            raise AssertionError(f"git {args} failed: {proc.stderr}")
        return proc.stdout

    def make_repo(self, name: str, parent: Path | None = None) -> Path:
        repo = (parent or self.projects) / name
        repo.mkdir(parents=True)
        self.git("init", "-q", "-b", "main", cwd=repo)
        self.git("commit", "-q", "--allow-empty", "-m", "initial", cwd=repo)
        return repo

    def add(
        self,
        title: str = "A fact",
        *,
        scope: str = "here",
        kind: str = "reference",
        hook: str = "one line on why it matters",
        body: str = "The whole fact.",
        slug: str | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> int:
        cmd = [
            "add",
            "--scope",
            scope,
            "--type",
            kind,
            "--title",
            title,
            "--hook",
            hook,
            "--body",
            body,
        ]
        if slug is not None:
            cmd += ["--slug", slug]
        out = self.run(*cmd, cwd=cwd, env=env).stdout
        return int(out.split("#")[1].split()[0])

    def rows(self, sql: str, *params: object) -> list[tuple]:
        conn = sqlite3.connect(str(self.db_path))
        try:
            return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def execute(self, sql: str, *params: object) -> None:
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute(sql, params)
            conn.commit()
        finally:
            conn.close()

    def make_claude_project(
        self,
        cwd: Path,
        files: dict[str, str],
        index: str | None = None,
        transcript: bool = True,
    ) -> Path:
        encoded = re.sub(r"[^A-Za-z0-9]", "-", str(cwd))
        folder = self.home / ".claude" / "projects" / encoded
        (folder / "memory").mkdir(parents=True, exist_ok=True)
        for fname, content in files.items():
            (folder / "memory" / fname).write_text(content, encoding="utf-8")
        if index is not None:
            (folder / "memory" / "MEMORY.md").write_text(index, encoding="utf-8")
        if transcript:
            records = [{"type": "summary"}, {"type": "user", "cwd": str(cwd)}]
            (folder / "session.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in records),
                encoding="utf-8",
            )
        return folder


class MemTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="mem-test-")
        self.h = MemHarness(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()


class TestCrudAndSchema(MemTestBase):
    def test_crud_roundtrip_and_wal_schema(self) -> None:
        repo = self.h.make_repo("AlphaApp")
        mid = self.h.add(
            "Use WAL mode",
            scope="here",
            kind="project",
            hook="Concurrent sessions share one SQLite file",
            body="SQLite WAL mode allows concurrent readers and writers.",
            cwd=repo,
        )
        self.assertEqual(mid, 1)

        proc = self.h.run(
            "add",
            "--scope",
            "here",
            "--type",
            "feedback",
            "--title",
            "Read stdin body",
            "--hook",
            "Avoid shell quoting bugs",
            "--body",
            "-",
            cwd=repo,
            stdin="Multi-line\nbody with 'quotes' and \"doubles\".\n",
        )
        self.assertIn("added #2 read-stdin-body (alphaapp)", proc.stdout)

        # WAL mode and UTC timestamps
        mode = self.h.rows("PRAGMA journal_mode")[0][0]
        self.assertEqual(mode.lower(), "wal")
        created, updated, verified = self.h.rows(
            "SELECT created_at, updated_at, last_verified FROM memories WHERE id = 2"
        )[0]
        self.assertRegex(created, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertEqual(created, updated)
        self.assertEqual(created, verified)

        # Get by id, #id, slug, and [[slug]]; increments fetch_count
        got = self.h.run("get", "[[read-stdin-body]]", cwd=repo).stdout
        self.assertIn("Multi-line", got)
        self.assertIn("fetched 1 time(s)", got)
        got2 = self.h.run("get", "#2", cwd=repo).stdout
        self.assertIn("fetched 2 time(s)", got2)

        # Update refreshes FTS and updated_at
        self.h.run(
            "update",
            "2",
            "--title",
            "Read stdin safely",
            "--body",
            "Updated body with zebrafacts.",
            cwd=repo,
        )
        self.assertIn(
            "Read stdin safely",
            self.h.run("search", "zebrafacts", cwd=repo).stdout,
        )
        self.assertIn(
            "no memories match",
            self.h.run("search", "Multi-line", cwd=repo).stdout,
        )

        # Verify updates last_verified only
        self.h.execute(
            "UPDATE memories SET updated_at = '2025-01-01T00:00:00Z', "
            "last_verified = '2025-01-01T00:00:00Z' WHERE id = 2"
        )
        self.h.run("verify", "2", cwd=repo)
        u_after, v_after = self.h.rows(
            "SELECT updated_at, last_verified FROM memories WHERE id = 2"
        )[0]
        self.assertEqual(u_after, "2025-01-01T00:00:00Z")
        self.assertNotEqual(v_after, "2025-01-01T00:00:00Z")

        # Remove deletes row and cascades fetches
        self.h.run("rm", "2", cwd=repo)
        self.assertEqual(
            self.h.rows("SELECT count(*) FROM memories WHERE id = 2")[0][0], 0
        )
        self.assertEqual(
            self.h.rows("SELECT count(*) FROM fetches WHERE memory_id = 2")[0][0], 0
        )

    def test_validation_and_slug_collisions(self) -> None:
        repo = self.h.make_repo("demo")
        self.h.add("Same Title", cwd=repo)
        clash = self.h.run(
            "add",
            "--scope",
            "here",
            "--type",
            "reference",
            "--title",
            "Same Title",
            "--hook",
            "hook",
            "--body",
            "body",
            cwd=repo,
            ok=False,
        )
        self.assertEqual(clash.returncode, 2)
        self.assertIn("mem update 1", clash.stderr)

        # Same slug allowed in a different scope
        self.h.add("Same Title", scope="everywhere", cwd=repo)
        self.assertEqual(self.h.rows("SELECT count(*) FROM memories")[0][0], 2)

        # Overlong title / multiline hook / bad type refused
        too_long = self.h.run(
            "add",
            "--scope",
            "here",
            "--type",
            "reference",
            "--title",
            "x" * 81,
            "--hook",
            "ok",
            "--body",
            "body",
            cwd=repo,
            ok=False,
        )
        self.assertEqual(too_long.returncode, 2)

        multiline = self.h.run(
            "add",
            "--scope",
            "here",
            "--type",
            "reference",
            "--title",
            "ok",
            "--hook",
            "line1\nline2",
            "--body",
            "body",
            cwd=repo,
            ok=False,
        )
        self.assertEqual(multiline.returncode, 2)

        bad_type = self.h.run(
            "add",
            "--scope",
            "here",
            "--type",
            "invalid",
            "--title",
            "ok",
            "--hook",
            "ok",
            "--body",
            "body",
            cwd=repo,
            ok=False,
        )
        self.assertEqual(bad_type.returncode, 2)

    def test_concurrent_writes_all_succeed(self) -> None:
        repo = self.h.make_repo("concurrent")

        def worker(i: int) -> int:
            return self.h.add(f"Concurrent fact {i}", cwd=repo)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(worker, range(8)))
        self.assertEqual(len(set(ids)), 8)
        self.assertEqual(self.h.rows("SELECT count(*) FROM memories")[0][0], 8)


class TestScopesAndWorktrees(MemTestBase):
    def test_worktree_and_subdir_resolve_to_main_repo(self) -> None:
        repo = self.h.make_repo("ServiceAPI")
        subdir = repo / "src" / "handlers"
        subdir.mkdir(parents=True)
        wt_parent = Path(self._tmp.name) / "isolated-wt-root"
        wt_parent.mkdir()
        wt = wt_parent / "job-12345"
        self.h.git("worktree", "add", "-q", "-b", "agents/wt", str(wt), cwd=repo)

        self.h.add("From main", cwd=repo)
        self.h.add("From subdir", cwd=subdir)
        self.h.add("From worktree", cwd=wt)

        scopes = [r[0] for r in self.h.rows("SELECT repo FROM memories ORDER BY id")]
        self.assertEqual(scopes, ["serviceapi", "serviceapi", "serviceapi"])

        # Index from worktree shows all three
        idx = self.h.run("index", cwd=wt).stdout
        self.assertIn("Memories (mem) for serviceapi: 3 on file", idx)

    def test_home_and_everywhere_dirs_and_mem_home_override(self) -> None:
        custom_home = Path(self._tmp.name) / "custom-mem-home"
        env = {"MEM_HOME": str(custom_home)}
        self.h.add("Home note", scope="here", cwd=self.h.home, env=env)
        self.assertTrue((custom_home / "mem.db").is_file())
        self.assertFalse(self.h.db_path.exists())

        conn = sqlite3.connect(str(custom_home / "mem.db"))
        try:
            repo_val = conn.execute("SELECT repo FROM memories").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(repo_val, "")

        # Portable named scope works with no hardcoded workspace roots
        self.h.add("Portable named", scope="brand-new-repo", cwd=self.h.home)
        self.assertEqual(
            self.h.rows("SELECT repo FROM memories WHERE slug = 'portable-named'")[0][
                0
            ],
            "brand-new-repo",
        )

        # Invalid scope characters rejected
        bad = self.h.run(
            "add",
            "--scope",
            "../escape",
            "--type",
            "reference",
            "--title",
            "Bad",
            "--hook",
            "bad",
            "--body",
            "bad",
            ok=False,
        )
        self.assertEqual(bad.returncode, 2)

        # Opt-in MEM_CODE_ROOTS typo guard
        roots = Path(self._tmp.name) / "code"
        (roots / "known-repo").mkdir(parents=True)
        root_env = {"MEM_CODE_ROOTS": str(roots)}
        self.h.add("Known", scope="known-repo", env=root_env)
        typo = self.h.run(
            "add",
            "--scope",
            "knwon-repo",
            "--type",
            "reference",
            "--title",
            "Typo",
            "--hook",
            "typo",
            "--body",
            "typo",
            env=root_env,
            ok=False,
        )
        self.assertEqual(typo.returncode, 2)
        self.assertIn("MEM_CODE_ROOTS", typo.stderr)


class TestSearchAndSql(MemTestBase):
    def test_fts5_ranking_any_scope_and_special_syntax(self) -> None:
        repo_a = self.h.make_repo("repo-a")
        repo_b = self.h.make_repo("repo-b")
        self.h.add(
            "Deployment pipeline",
            hook="Standard notes",
            body="Mentions quartz once in the body.",
            cwd=repo_a,
        )
        self.h.add(
            "Quartz scheduler",
            hook="Cron runner",
            body="Runs nightly tasks.",
            cwd=repo_b,
        )

        # Title match ranks above body match
        out = self.h.run("search", "quartz", cwd=repo_a).stdout
        lines = [line for line in out.splitlines() if line.startswith("#")]
        self.assertEqual(len(lines), 2)
        self.assertIn("Quartz scheduler", lines[0])
        self.assertIn("Deployment pipeline", lines[1])

        # Scope filter restricts matches
        scoped = self.h.run("search", "quartz", "--scope", "repo-a", cwd=repo_a).stdout
        self.assertIn("Deployment pipeline", scoped)
        self.assertNotIn("Quartz scheduler", scoped)

        # All words required unless --any
        both = self.h.run("search", "quartz", "nightly", cwd=repo_a).stdout
        self.assertIn("Quartz scheduler", both)
        self.assertNotIn("Deployment pipeline", both)

        either = self.h.run("search", "--any", "pipeline", "nightly", cwd=repo_a).stdout
        self.assertIn("Deployment pipeline", either)
        self.assertIn("Quartz scheduler", either)

        # FTS5 operator syntax treated as plain words
        special = self.h.run("search", "NOT", "OR", '"quoted"', cwd=repo_a)
        self.assertEqual(special.returncode, 0)

        # Punctuation-only query refused
        punct = self.h.run("search", "---", "!!!", cwd=repo_a, ok=False)
        self.assertEqual(punct.returncode, 2)

    def test_sql_read_only_authorizer(self) -> None:
        missing = self.h.run("sql", "SELECT 1", ok=False)
        self.assertEqual(missing.returncode, 2)

        repo = self.h.make_repo("sqldb")
        self.h.add("SQL fact", cwd=repo)

        # Read queries work
        res = self.h.run("sql", "SELECT id, repo, title FROM memories").stdout
        self.assertIn("SQL fact", res)
        schema = self.h.run("sql", "PRAGMA table_info(memories)").stdout
        self.assertIn("last_verified", schema)

        # Mutations and authorizer bypass attempts refused
        for dangerous in (
            "DELETE FROM memories",
            "UPDATE memories SET title = 'hacked'",
            "DROP TABLE memories",
            "PRAGMA query_only = OFF",
            "ATTACH DATABASE ':memory:' AS aux",
        ):
            proc = self.h.run("sql", dangerous, ok=False)
            self.assertEqual(proc.returncode, 2, f"should have refused: {dangerous}")

        self.assertEqual(self.h.rows("SELECT count(*) FROM memories")[0][0], 1)


class TestSafetyGuards(MemTestBase):
    def test_secret_rejection_and_safe_placeholders(self) -> None:
        repo = self.h.make_repo("sec")
        secrets = [
            "-----BEGIN RSA PRIVATE KEY-----\nabc",
            "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
            "glpat-" + "abcDEF1234567890_xyz",
            "xoxb-1234567890-abcdef123456",
            "sk-ant-" + "a1b2c3d4e5f6g7h8i9j0k1l2",
            "AIza" + "SyB1234567890abcdefGHIJKLMNOPQRSTUV",
            "AKIA" + "IOSFODNN7EXAMPLE",
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcDEF123456",
            "postgres://alice:SuperSecret99@prod.db.example.com:5432/app",
            "api_key = AbCdEf1234567890GhIjKl",
        ]
        for secret in secrets:
            proc = self.h.run(
                "add",
                "--scope",
                "here",
                "--type",
                "reference",
                "--title",
                "Secret test",
                "--hook",
                "hook",
                "--body",
                secret,
                cwd=repo,
                ok=False,
            )
            self.assertEqual(proc.returncode, 2, f"secret was not refused: {secret}")
            self.assertIn("secret", proc.stderr.lower())

        # Harmless placeholders and localhost URLs are accepted
        safe_bodies = [
            "postgres://dev:localpassword123@localhost:5432/testdb",
            "https://user:${API_TOKEN}@api.example.com/v1",
            "https://user:<password>@api.example.com/v1",
            "password = MY_ENV_VAR_NAME_ONLY_LETTERS",
        ]
        for idx, safe in enumerate(safe_bodies, 1):
            self.h.add(f"Safe {idx}", body=safe, cwd=repo)
        self.assertEqual(
            self.h.rows("SELECT count(*) FROM memories")[0][0], len(safe_bodies)
        )

    def test_unattended_read_only_configurable_env(self) -> None:
        repo = self.h.make_repo("worker-repo")
        mid = self.h.add("Readable fact", cwd=repo)

        # Default CLAUDETOP_TAG=dispatch- blocks writes, allows reads + logs unattended=1
        unattended_env = {"CLAUDETOP_TAG": "dispatch-job-99"}
        for cmd in (
            (
                "add",
                "--scope",
                "here",
                "--type",
                "project",
                "--title",
                "No",
                "--hook",
                "No",
                "--body",
                "No",
            ),
            ("update", str(mid), "--hook", "Changed"),
            ("verify", str(mid)),
            ("rm", str(mid)),
            ("import",),
        ):
            proc = self.h.run(*cmd, cwd=repo, env=unattended_env, ok=False)
            self.assertEqual(proc.returncode, 2, f"should refuse {cmd}")

        # Reads work and log unattended=1
        self.assertIn(
            "Readable fact",
            self.h.run("get", str(mid), cwd=repo, env=unattended_env).stdout,
        )
        self.assertIn(
            "Readable fact",
            self.h.run("search", "Readable", cwd=repo, env=unattended_env).stdout,
        )
        self.assertIn(
            "read-only", self.h.run("index", cwd=repo, env=unattended_env).stdout
        )
        self.assertEqual(
            self.h.rows("SELECT unattended FROM fetches ORDER BY id"),
            [(1,), (1,)],
        )

        # MEM_READ_ONLY=1 blocks writes even without CLAUDETOP_TAG
        ro_proc = self.h.run(
            "verify", str(mid), cwd=repo, env={"MEM_READ_ONLY": "1"}, ok=False
        )
        self.assertEqual(ro_proc.returncode, 2)

        # Custom MEM_UNATTENDED_ENV rule
        custom_env = {
            "MEM_UNATTENDED_ENV": "BOT_MODE=auto-,CI",
            "BOT_MODE": "auto-nightly",
        }
        bot_proc = self.h.run("verify", str(mid), cwd=repo, env=custom_env, ok=False)
        self.assertEqual(bot_proc.returncode, 2)

        # Explicit empty MEM_UNATTENDED_ENV disables prefix rule
        override_env = {"MEM_UNATTENDED_ENV": "", "CLAUDETOP_TAG": "dispatch-job-99"}
        self.h.run("verify", str(mid), cwd=repo, env=override_env)


class TestIndexAndBackup(MemTestBase):
    def test_index_ordering_staleness_and_budget(self) -> None:
        repo = self.h.make_repo("idxrepo")
        other = self.h.make_repo("otherrepo")

        id_proj = self.h.add("Project note", kind="project", cwd=repo)
        id_fb = self.h.add(
            "Feedback rule", scope="everywhere", kind="feedback", cwd=repo
        )
        self.h.add("Other repo note", cwd=other)

        # Make project note older than 90 days
        old_stamp = (
            dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=120)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.h.execute(
            "UPDATE memories SET last_verified = ? WHERE id = ?", old_stamp, id_proj
        )

        idx = self.h.run("index", cwd=repo).stdout
        self.assertIn(f"#{id_fb} [feedback] Feedback rule", idx)
        self.assertIn(f"#{id_proj} [project] ~{old_stamp[:7]} Project note", idx)
        self.assertNotIn("Other repo note", idx)
        # Feedback leads project
        self.assertLess(idx.index("Feedback rule"), idx.index("Project note"))
        # Index is not a fetch
        self.assertEqual(self.h.rows("SELECT count(*) FROM fetches")[0][0], 0)

        # Budget cap leaves overflow tail and never exceeds cap
        for i in range(40):
            self.h.add(
                f"Entry {i:02d}",
                hook="A reasonably long hook describing why this entry matters " * 2,
                cwd=repo,
            )
        bounded = self.h.run("index", "--budget", "900", cwd=repo).stdout.rstrip("\n")
        utf16_len = len(bounded.encode("utf-16-le")) // 2
        self.assertLessEqual(utf16_len, 900)
        self.assertIn("more: `mem search <words>`)", bounded)

    def test_backup_if_due_and_retention(self) -> None:
        repo = self.h.make_repo("bak")
        self.h.add("Keep safe", cwd=repo)

        first = self.h.run("backup", cwd=repo).stdout
        self.assertIn("backed up to", first)
        second = self.h.run("backup", "--if-due", cwd=repo).stdout
        self.assertIn("no backup due", second)

        # Seed 16 older snapshots + 1 foreign file; backup prunes own snapshots to 14
        bdir = self.h.data / "backups"
        foreign = bdir / "manual-copy.db"
        foreign.write_text("keep me", encoding="utf-8")
        for day in range(1, 17):
            (bdir / f"mem-202501{day:02d}T000000Z.db").write_bytes(b"placeholder")

        self.h.run("backup", cwd=repo)
        own = sorted(p.name for p in bdir.glob("mem-*.db"))
        self.assertEqual(len(own), 14)
        self.assertTrue(foreign.exists())

        # Newest backup is a valid SQLite DB with our row
        conn = sqlite3.connect(str(bdir / own[-1]))
        try:
            titles = [
                r[0] for r in conn.execute("SELECT title FROM memories").fetchall()
            ]
        finally:
            conn.close()
        self.assertEqual(titles, ["Keep safe"])


class TestImportAndHooks(MemTestBase):
    def test_idempotent_import_claude_and_antigravity(self) -> None:
        repo = self.h.make_repo("cross-harness")

        # Claude Code project memory files (flat + nested frontmatter, user note, secret, non-memory)
        self.h.make_claude_project(
            repo,
            files={
                "pref.md": _memory_md(
                    "editor_pref", "user", "Prefer uv over pip.", nested=True
                ),
                "arch.md": _memory_md(
                    "deploy_rule", "project", "Deploy via Ansible.", nested=False
                ),
                "leak.md": _memory_md(
                    "bad_secret",
                    "reference",
                    "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
                ),
                "scratch.md": "Just plain notes without frontmatter.\n",
            },
            index=(
                "- [Editor preference](pref.md) — Always use uv\n"
                "- [Deploy rule](arch.md) — Use Ansible playbooks\n"
            ),
        )

        # Google Antigravity memory files (root everywhere + per-repo subdir)
        agy_root = self.h.home / ".gemini" / "antigravity" / "memories"
        (agy_root / "cross-harness").mkdir(parents=True)
        (agy_root / "global_note.md").write_text(
            _memory_md("global_style", "feedback", "Keep functions concise."),
            encoding="utf-8",
        )
        (agy_root / "cross-harness" / "repo_note.md").write_text(
            _memory_md("ci_note", "reference", "CI runs on ubuntu, macos, windows."),
            encoding="utf-8",
        )

        # Dry run creates no DB and archives nothing
        dry = self.h.run("import", "--dry-run").stdout
        self.assertIn("DRY RUN", dry)
        self.assertFalse(self.h.db_path.exists())
        self.assertTrue((agy_root / "global_note.md").exists())

        # Real import
        first = self.h.run("import").stdout
        self.assertIn("4 imported", first)
        self.assertIn("1 refused", first)
        self.assertIn("1 not a memory", first)

        # Secret file stayed in place; valid files archived
        self.assertFalse((agy_root / "global_note.md").exists())
        self.assertTrue(
            (
                self.h.data
                / "archive"
                / "antigravity"
                / "antigravity"
                / "global_note.md"
            ).exists()
        )
        claude_mem = next((self.h.home / ".claude" / "projects").iterdir()) / "memory"
        self.assertTrue((claude_mem / "leak.md").exists())
        self.assertTrue((claude_mem / "MEMORY.md").exists())

        # User note landed in everywhere; repo notes in cross-harness
        rows = self.h.rows("SELECT slug, repo, type FROM memories ORDER BY slug")
        self.assertEqual(
            rows,
            [
                ("ci-note", "cross-harness", "reference"),
                ("deploy-rule", "cross-harness", "project"),
                ("editor-pref", "", "user"),
                ("global-style", "", "feedback"),
            ],
        )

        # Second import is idempotent: secret stays refused, no new rows
        (claude_mem / "leak.md").unlink()
        second = self.h.run("import").stdout
        self.assertIn("total: 0 items", second)
        self.assertEqual(self.h.rows("SELECT count(*) FROM memories")[0][0], 4)

        # Re-creating the same Antigravity file with identical text reports unchanged
        (agy_root / "global_note.md").write_text(
            _memory_md("global_style", "feedback", "Keep functions concise."),
            encoding="utf-8",
        )
        third = self.h.run("import", "--source", "antigravity").stdout
        self.assertIn("1 unchanged", third)
        self.assertEqual(self.h.rows("SELECT count(*) FROM memories")[0][0], 4)

    def test_idempotent_json_import_and_dry_run_against_existing_db(self) -> None:
        export = Path(self._tmp.name) / "export.json"
        payload = {
            "memories": [
                {
                    "title": "Prefer UTC timestamps",
                    "hook": "Store all timestamps in UTC",
                    "body": "Always store timestamps in UTC; format locally in UI.",
                    "type": "feedback",
                    "scope": "everywhere",
                },
                {
                    "content": "Uses market basket aisle layout for groceries.",
                    "type": "user",
                },
                "Prefers small composable functions.",
                {
                    "title": "Leaked key",
                    "body": "AKIAIOSFODNN7EXAMPLE",
                    "type": "reference",
                },
            ]
        }
        export.write_text(json.dumps(payload), encoding="utf-8")

        r1 = self.h.run("import", "--from", str(export)).stdout
        self.assertIn("3 imported", r1)
        self.assertIn("1 refused", r1)

        # Dry run against existing DB works cleanly
        dry = self.h.run("import", "--from", str(export), "--dry-run").stdout
        self.assertIn("3 unchanged", dry)

        # Re-running JSON import is idempotent (0 duplicates, 3 unchanged)
        r2 = self.h.run("import", "--from", str(export)).stdout
        self.assertIn("0 imported", r2)
        self.assertIn("3 unchanged", r2)
        self.assertEqual(self.h.rows("SELECT count(*) FROM memories")[0][0], 3)

    def test_idempotent_import_with_colliding_slugs(self) -> None:
        # JSON export with three items colliding on the same (scope, slug)
        export = Path(self._tmp.name) / "colliding.json"
        payload = {
            "memories": [
                {
                    "title": "Shared Rule",
                    "hook": "First rule",
                    "body": "Body one.",
                    "type": "feedback",
                    "scope": "everywhere",
                },
                {
                    "title": "Shared Rule",
                    "hook": "Second rule",
                    "body": "Body two.",
                    "type": "feedback",
                    "scope": "everywhere",
                },
                {
                    "title": "Shared Rule",
                    "hook": "Third rule",
                    "body": "Body three.",
                    "type": "feedback",
                    "scope": "everywhere",
                },
            ]
        }
        export.write_text(json.dumps(payload), encoding="utf-8")

        r1 = self.h.run("import", "--from", str(export)).stdout
        self.assertIn("3 imported", r1)
        self.assertEqual(
            self.h.rows("SELECT slug, body FROM memories ORDER BY slug"),
            [
                ("shared-rule", "Body one."),
                ("shared-rule-2", "Body two."),
                ("shared-rule-3", "Body three."),
            ],
        )

        # Dry run and real re-run must be idempotent (no shared-rule-4/5/6)
        dry = self.h.run("import", "--from", str(export), "--dry-run").stdout
        self.assertIn("0 imported", dry)
        self.assertIn("3 unchanged", dry)

        r2 = self.h.run("import", "--from", str(export)).stdout
        self.assertIn("0 imported", r2)
        self.assertIn("0 updated", r2)
        self.assertIn("3 unchanged", r2)
        self.assertEqual(
            self.h.rows("SELECT slug, body FROM memories ORDER BY slug"),
            [
                ("shared-rule", "Body one."),
                ("shared-rule-2", "Body two."),
                ("shared-rule-3", "Body three."),
            ],
        )

        # Editing the second colliding item updates shared-rule-2 in place
        payload["memories"][1]["body"] = "Body two revised."
        export.write_text(json.dumps(payload), encoding="utf-8")
        r3 = self.h.run("import", "--from", str(export)).stdout
        self.assertIn("0 imported", r3)
        self.assertIn("1 updated", r3)
        self.assertIn("2 unchanged", r3)
        self.assertEqual(
            self.h.rows("SELECT slug, body FROM memories ORDER BY slug"),
            [
                ("shared-rule", "Body one."),
                ("shared-rule-2", "Body two revised."),
                ("shared-rule-3", "Body three."),
            ],
        )

        # Unarchived directory (--no-archive) with colliding Markdown files
        folder = Path(self._tmp.name) / "unarchived"
        folder.mkdir()
        (folder / "a.md").write_text(
            _memory_md("duplicate_note", "project", "Alpha body."),
            encoding="utf-8",
        )
        (folder / "b.md").write_text(
            _memory_md("duplicate_note", "project", "Beta body."),
            encoding="utf-8",
        )

        d1 = self.h.run(
            "import", "--no-archive", "--from", str(folder), "--scope", "demo"
        ).stdout
        self.assertIn("2 imported", d1)
        self.assertEqual(
            self.h.rows(
                "SELECT slug, body FROM memories WHERE repo = 'demo' ORDER BY slug"
            ),
            [
                ("duplicate-note", "Alpha body."),
                ("duplicate-note-2", "Beta body."),
            ],
        )

        d2 = self.h.run(
            "import", "--no-archive", "--from", str(folder), "--scope", "demo"
        ).stdout
        self.assertIn("0 imported", d2)
        self.assertIn("0 updated", d2)
        self.assertIn("2 unchanged", d2)
        self.assertEqual(
            self.h.rows(
                "SELECT slug, body FROM memories WHERE repo = 'demo' ORDER BY slug"
            ),
            [
                ("duplicate-note", "Alpha body."),
                ("duplicate-note-2", "Beta body."),
            ],
        )

    def test_hook_claude_code_and_antigravity_formats(self) -> None:
        repo = self.h.make_repo("hookrepo")
        self.h.add("Hooked memory", kind="project", cwd=repo)

        # Claude Code payload -> plain text + sweeps Claude memory dir
        proj = self.h.make_claude_project(
            repo,
            files={"swept.md": _memory_md("swept_fact", "feedback", "Swept on start.")},
        )
        cc_payload = json.dumps(
            {
                "cwd": str(repo),
                "transcript_path": str(proj / "session.jsonl"),
                "session_id": "cc-123",
            }
        )
        cc_out = self.h.run("hook", stdin=cc_payload).stdout
        self.assertIn("# Memories (mem) for hookrepo:", cc_out)
        self.assertIn("Hooked memory", cc_out)
        self.assertIn("swept fact", cc_out)
        self.assertIn("swept 1 memory file(s)", cc_out)

        # Google Antigravity payload -> strict injectSteps JSON
        agy_payload = json.dumps(
            {
                "conversationId": "conv-abc",
                "workspacePaths": [str(repo)],
                "hookEventName": "SessionStart",
            }
        )
        agy_raw = self.h.run("hook", stdin=agy_payload).stdout
        parsed = json.loads(agy_raw)
        injected = parsed["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("# Memories (mem) for hookrepo:", injected)
        self.assertIn("Hooked memory", injected)

        # Unattended hook skips sweep and backup, marks read-only
        (proj / "memory" / "untouched.md").write_text(
            _memory_md("should_stay", "feedback", "Do not sweep while unattended."),
            encoding="utf-8",
        )
        ro_out = self.h.run(
            "hook",
            stdin=cc_payload,
            env={"MEM_READ_ONLY": "1"},
        ).stdout
        self.assertIn("read-only", ro_out)
        self.assertTrue((proj / "memory" / "untouched.md").exists())

        # Corrupt DB never fails SessionStart (exit 0)
        self.h.db_path.write_bytes(b"not a sqlite database")
        err_cc = self.h.run("hook", stdin=cc_payload)
        self.assertEqual(err_cc.returncode, 0)
        self.assertIn("mem hook failed:", err_cc.stdout)
        err_agy = self.h.run("hook", stdin=agy_payload)
        self.assertEqual(err_agy.returncode, 0)
        err_json = json.loads(err_agy.stdout)
        self.assertIn(
            "mem hook failed:",
            err_json["injectSteps"][0]["systemMessage"]["systemMessage"],
        )


class TestWindowsWrapper(MemTestBase):
    def test_cmd_wrapper_disables_delayed_expansion(self) -> None:
        script = MEM_CMD.read_text(encoding="utf-8")
        self.assertNotRegex(
            script,
            r"(?i)EnableDelayedExpansion",
            "bin/mem.cmd must not enable DelayedExpansion (it corrupts '!' in %*)",
        )
        self.assertRegex(
            script,
            r"(?im)^\s*setlocal\s+DisableDelayedExpansion\s*$",
            "bin/mem.cmd must explicitly disable DelayedExpansion",
        )
        self.assertNotIn(
            "!ERRORLEVEL!",
            script.upper(),
            "bin/mem.cmd must not rely on delayed-expansion !ERRORLEVEL!",
        )
        self.assertIn("%*", script)
        self.assertIn("exit /b %ERRORLEVEL%", script)

        if sys.platform == "win32":
            # Execute via cmd.exe /v:on so DelayedExpansion starts ON in the caller
            add = subprocess.run(
                [
                    "cmd.exe",
                    "/v:on",
                    "/c",
                    str(MEM_CMD),
                    "add",
                    "--scope",
                    "everywhere",
                    "--type",
                    "feedback",
                    "--title",
                    "Bang test",
                    "--hook",
                    "Preserve bangs!",
                    "--body",
                    "Watch out! Use != carefully!",
                ],
                check=False,
                cwd=str(self.h.projects),
                capture_output=True,
                text=True,
                env=self.h.env,
                timeout=60,
            )
            self.assertEqual(add.returncode, 0, add.stderr)
            sql = subprocess.run(
                [
                    "cmd.exe",
                    "/v:on",
                    "/c",
                    str(MEM_CMD),
                    "sql",
                    "SELECT body FROM memories WHERE repo != 'other'",
                ],
                check=False,
                cwd=str(self.h.projects),
                capture_output=True,
                text=True,
                env=self.h.env,
                timeout=60,
            )
            self.assertEqual(sql.returncode, 0, sql.stderr)
            self.assertIn("Watch out! Use != carefully!", sql.stdout)


class TestSkillDocParity(unittest.TestCase):
    def test_skill_doc_mentions_every_subcommand(self) -> None:
        mod = _load_mem_module()
        parser = mod.build_parser()
        subcommands: set[str] = set()
        for action in parser._actions:
            if isinstance(action, type(parser._subparsers._group_actions[0])):
                subcommands.update(action.choices.keys())
        self.assertTrue(subcommands, "expected subcommands in build_parser()")
        doc = SKILL_DOC.read_text(encoding="utf-8")
        for sub in sorted(subcommands):
            self.assertIn(
                f"mem {sub}",
                doc,
                f"skills/mem/SKILL.md is missing documentation for `mem {sub}`",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
