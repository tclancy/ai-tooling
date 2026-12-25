#!/usr/bin/env python3
"""mem: portable cross-harness agent memory in one local SQLite database.

Standard library only (Python 3.9+), works on Linux, macOS, and Windows.
Stores durable memories in ``~/.local/share/mem/mem.db`` (``MEM_HOME`` override)
so every AI coding harness reads and writes the same store idempotently.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

TYPES = ("user", "feedback", "project", "reference")
EVERYWHERE = ""

TITLE_MAX = 80
HOOK_MAX = 150

BUSY_TIMEOUT_MS = 30_000
HOOK_BUSY_TIMEOUT_MS = 5_000

INDEX_BUDGET = 9_500
INDEX_LINES = 150
STALE_AFTER = dt.timedelta(days=90)
STANDING_TYPES = ("feedback", "user")

BACKUP_EVERY = dt.timedelta(hours=24)
BACKUPS_KEPT = 14
BACKUP_STAMP = "%Y%m%dT%H%M%SZ"

DEFAULT_UNATTENDED_ENV = "CLAUDETOP_TAG=dispatch-"
TRUTHY = frozenset({"1", "true", "yes", "on"})

IMPORTER = "import"
LARGE_BODY = 20_000
HOOK_NOTES = 4
HOOK_NOTE_LENGTH = 300

SCHEMA_VERSION = 1

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS memories (
    id              INTEGER PRIMARY KEY,
    slug            TEXT NOT NULL CHECK (trim(slug) <> ''),
    repo            TEXT NOT NULL DEFAULT '',
    type            TEXT NOT NULL CHECK (type IN {TYPES!r}),
    title           TEXT NOT NULL CHECK (trim(title) <> ''),
    hook            TEXT NOT NULL CHECK (trim(hook) <> ''),
    body            TEXT NOT NULL CHECK (trim(body) <> ''),
    session_id      TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    updated_by      TEXT NOT NULL,
    last_verified   TEXT NOT NULL,
    fetch_count     INTEGER NOT NULL DEFAULT 0,
    last_fetched_at TEXT,
    UNIQUE (repo, slug)
);
CREATE TABLE IF NOT EXISTS fetches (
    id         INTEGER PRIMARY KEY,
    memory_id  INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    at         TEXT NOT NULL,
    session_id TEXT NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('get', 'search')),
    unattended INTEGER NOT NULL CHECK (unattended IN (0, 1))
);
CREATE INDEX IF NOT EXISTS fetches_memory ON fetches (memory_id);
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    title, hook, body, content='memories', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS memories_after_insert AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts (rowid, title, hook, body)
    VALUES (new.id, new.title, new.hook, new.body);
END;
CREATE TRIGGER IF NOT EXISTS memories_after_delete AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts (memories_fts, rowid, title, hook, body)
    VALUES ('delete', old.id, old.title, old.hook, old.body);
END;
CREATE TRIGGER IF NOT EXISTS memories_after_update
AFTER UPDATE OF title, hook, body ON memories BEGIN
    INSERT INTO memories_fts (memories_fts, rowid, title, hook, body)
    VALUES ('delete', old.id, old.title, old.hook, old.body);
    INSERT INTO memories_fts (rowid, title, hook, body)
    VALUES (new.id, new.title, new.hook, new.body);
END;
"""


class MemError(Exception):
    """A refusal the caller can act on. Printed as ``mem: <text>``, exit 2."""


# --- paths and environment -----------------------------------------------


def _split_env_paths(var: str) -> list[Path]:
    raw = os.environ.get(var, "").strip()
    if not raw:
        return []
    return [Path(p).expanduser().resolve() for p in raw.split(os.pathsep) if p.strip()]


def data_home() -> Path:
    """Folder holding the database, backups, and imported-file archive."""
    override = os.environ.get("MEM_HOME", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".local" / "share" / "mem"


def db_path() -> Path:
    return data_home() / "mem.db"


def claude_projects() -> Path:
    """Where Claude Code keeps per-project transcripts and memory folders."""
    override = os.environ.get("MEM_CLAUDE_PROJECTS", "").strip()
    if override:
        return Path(override).expanduser()
    claude_home = os.environ.get("CLAUDE_HOME", "").strip()
    base = Path(claude_home).expanduser() if claude_home else Path.home() / ".claude"
    return base / "projects"


def antigravity_memory_dirs() -> list[Path]:
    """Candidate directories where Google Antigravity stores memory markdown."""
    override = os.environ.get("MEM_AGY_DIRS", "").strip()
    if override:
        return [Path(p).expanduser() for p in override.split(os.pathsep) if p.strip()]
    gemini_home = os.environ.get("GEMINI_HOME", "").strip()
    base = Path(gemini_home).expanduser() if gemini_home else Path.home() / ".gemini"
    return [
        base / "antigravity" / "memories",
        base / "antigravity-cli" / "memories",
        base / "antigravity-ide" / "memories",
        base / "config" / "memories",
    ]


def code_roots() -> list[Path]:
    """Optional workspace root folders configured via ``MEM_CODE_ROOTS``."""
    return _split_env_paths("MEM_CODE_ROOTS")


def everywhere_dirs() -> set[Path]:
    """Folders that belong to no single project: sessions there are everywhere."""
    dirs = {Path.home().resolve()}
    dirs.update(_split_env_paths("MEM_EVERYWHERE_DIRS"))
    dirs.update(code_roots())
    return dirs


def _chmod_private(path: Path) -> None:
    if os.name != "nt":
        os.chmod(str(path), 0o600)


def _mkdir_private(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)


# --- identity, time, and read-only guard ---------------------------------


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def utc_text(moment: dt.datetime) -> str:
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now() -> str:
    """Current UTC timestamp formatted to the second."""
    return utc_text(utc_now())


def session_id(payload: dict[str, Any] | None = None) -> str:
    """Identifier of the active harness session, or ``manual``."""
    for var in (
        "MEM_SESSION_ID",
        "CLAUDE_CODE_SESSION_ID",
        "ANTIGRAVITY_CONVERSATION_ID",
        "CODEX_SESSION_ID",
        "GEMINI_SESSION_ID",
    ):
        value = os.environ.get(var, "").strip()
        if value:
            return value
    if payload:
        for key in ("conversationId", "session_id", "sessionId"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return "manual"


def is_unattended() -> bool:
    """True when the session is flagged read-only or unattended."""
    if os.environ.get("MEM_READ_ONLY", "").strip().lower() in TRUTHY:
        return True
    spec = os.environ.get("MEM_UNATTENDED_ENV")
    if spec is None:
        spec = DEFAULT_UNATTENDED_ENV
    for rule in spec.split(","):
        rule = rule.strip()
        if not rule:
            continue
        if "=" in rule:
            var, prefix = rule.split("=", 1)
            var = var.strip()
            if var and os.environ.get(var, "").startswith(prefix):
                return True
        else:
            if os.environ.get(rule, "").strip():
                return True
    return False


def refuse_if_unattended(action: str) -> None:
    if is_unattended():
        raise MemError(
            f"unattended/read-only sessions read memories and do not write them; "
            f"{action} was refused"
        )


# --- SQLite database -----------------------------------------------------


def _set_wal(conn: sqlite3.Connection) -> None:
    """Switch journal mode to WAL, retrying because WAL ignores busy_timeout."""
    for attempt in range(50):
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError:
            if attempt == 49:
                raise
            time.sleep(0.1)


def connect(path: Path, busy_ms: int = BUSY_TIMEOUT_MS) -> sqlite3.Connection:
    """Open the database for reading and writing, initializing schema if needed."""
    _mkdir_private(path.parent)
    conn = sqlite3.connect(str(path), timeout=busy_ms / 1000, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout={int(busy_ms)}")
    conn.execute("PRAGMA foreign_keys=ON")
    if conn.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
        _set_wal(conn)
        conn.executescript(
            f"BEGIN IMMEDIATE;{SCHEMA}PRAGMA user_version={SCHEMA_VERSION};COMMIT;"
        )
        _chmod_private(path)
    return conn


_SCHEMA_PRAGMAS = {
    "table_info",
    "table_xinfo",
    "table_list",
    "index_list",
    "index_info",
    "index_xinfo",
    "foreign_key_list",
}
_REPORTING_PRAGMAS = {
    "user_version",
    "journal_mode",
    "page_count",
    "page_size",
    "data_version",
}
_SQLITE_RECURSIVE = getattr(sqlite3, "SQLITE_RECURSIVE", 33)


def _reads_only(
    action: int, first: Any, second: Any, database: Any, source: Any
) -> int:
    """Allow-list SQLite authorizer: permits reads and schema/info pragmas only."""
    if action in (
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        _SQLITE_RECURSIVE,
    ):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA and (
        first in _SCHEMA_PRAGMAS or (first in _REPORTING_PRAGMAS and second is None)
    ):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def connect_read_only(path: Path) -> sqlite3.Connection:
    """Open the database strictly read-only with an allow-list authorizer."""
    if not path.is_file():
        raise MemError(f"there is no database yet at {path}")
    try:
        conn = sqlite3.connect(
            f"{path.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None
        )
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
    except sqlite3.OperationalError:
        conn = sqlite3.connect(str(path), isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.set_authorizer(_reads_only)
    return conn


@contextlib.contextmanager
def write(conn: sqlite3.Connection) -> Iterator[None]:
    """Acquire the write lock up front so concurrent writers queue cleanly."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


# --- scope resolution ----------------------------------------------------

_VALID_SCOPE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")


def main_checkout(folder: Path) -> Path | None:
    """Main checkout path of the git repo containing *folder*, if any.

    Uses ``--git-common-dir`` so every worktree resolves to the main repository
    it was cut from, without assuming any workspace layout.
    """
    try:
        done = subprocess.run(
            ["git", "-C", str(folder), "rev-parse", "--git-common-dir"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    common = done.stdout.strip()
    if done.returncode != 0 or not common:
        return None
    common_path = Path(common)
    if not common_path.is_absolute():
        common_path = (folder / common_path).resolve()
    else:
        common_path = common_path.resolve()
    return common_path.parent if common_path.name == ".git" else common_path


def _repo_name(path: Path) -> str:
    name = path.name.lower()
    if name.endswith(".git") and len(name) > 4:
        name = name[:-4]
    return name


def scope_for_dir(folder: Path) -> str:
    """Scope string for a session working in *folder*."""
    resolved = folder.resolve()
    everywhere = everywhere_dirs()
    if resolved in everywhere:
        return EVERYWHERE
    checkout = main_checkout(resolved)
    if checkout is None:
        return resolved.name.lower()
    checkout = checkout.resolve()
    return EVERYWHERE if checkout in everywhere else _repo_name(checkout)


def scope_exists(conn: sqlite3.Connection, name: str, cwd: Path) -> bool:
    """Whether *name* already exists in the DB, matches *cwd*, or lives in code roots."""
    if name == scope_for_dir(cwd):
        return True
    if conn.execute(
        "SELECT 1 FROM memories WHERE repo = ? LIMIT 1", (name,)
    ).fetchone():
        return True
    for root in code_roots():
        if not root.is_dir():
            continue
        if any(
            child.is_dir() and child.name.lower() == name for child in root.iterdir()
        ):
            return True
    return False


def resolve_scope(conn: sqlite3.Connection, wanted: str, cwd: Path) -> str:
    """Resolve ``here``, ``everywhere``, or an explicit repo name."""
    name = wanted.strip().lower()
    if name == "here":
        return scope_for_dir(cwd)
    if name == "everywhere":
        return EVERYWHERE
    if not name or name in (".", "..") or not _VALID_SCOPE.fullmatch(name):
        raise MemError(
            f"invalid scope {wanted!r}: use `here`, `everywhere`, or a repository "
            "name (letters, digits, '.', '_', '-')"
        )
    roots = code_roots()
    if roots and not scope_exists(conn, name, cwd):
        listed = ", ".join(str(root) for root in roots)
        raise MemError(
            f"unknown scope {wanted!r}: no memories are filed under it and no folder "
            f"of that name exists under MEM_CODE_ROOTS ({listed}). "
            "Use `here`, `everywhere`, or a known repo name."
        )
    return name


def scope_label(repo: str) -> str:
    return repo or "everywhere"


# --- validation and secret rejection -------------------------------------

_PLACEHOLDER = re.compile(
    r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|<[^<>]*>|\{[^{}]*\}|[*xX.•]+|.*…+.*"
)
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")

_URL_WITH_CREDENTIALS = re.compile(
    r"[a-z][a-z0-9+.-]*://[^/\s:@]+:([^/\s@]+)@([^\s/]+)", re.IGNORECASE
)
_ASSIGNMENT = re.compile(
    r"(?i)\b(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)\b"
    r"\s*[:=]\s*[\"']?([A-Za-z0-9_\-+/=.]{20,})"
)
_SECRET_SHAPES = [
    ("a private key block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    (
        "a GitHub token",
        re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}|\bgithub_pat_[A-Za-z0-9_]{22,}"),
    ),
    ("a GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("a Slack token", re.compile(r"\bxox[abeoprs]-[A-Za-z0-9-]{10,}")),
    ("an API key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}|\bsk-[A-Za-z0-9]{32,}")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("an AWS key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "an AWS secret key",
        re.compile(
            r"(?i)aws.{0,20}secret.{0,20}[\"'=:\s][A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])"
        ),
    ),
    (
        "a JWT",
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    ),
]


def _url_credential(text: str) -> bool:
    for match in _URL_WITH_CREDENTIALS.finditer(text):
        password, host = match.group(1), match.group(2).lower()
        if len(password) < 8 or _PLACEHOLDER.fullmatch(password):
            continue
        if host.split(":")[0] in _LOCAL_HOSTS or host.startswith("[::1]"):
            continue
        return True
    return False


def _assigned_secret(text: str) -> bool:
    for match in _ASSIGNMENT.finditer(text):
        value = match.group(1)
        if re.search(r"[A-Za-z]", value) and re.search(r"[0-9]", value):
            return True
    return False


def secret_in(text: str) -> str | None:
    """Return the kind of secret *text* appears to contain, or None."""
    for kind, shape in _SECRET_SHAPES:
        if shape.search(text):
            return kind
    if _url_credential(text):
        return "credentials in a URL"
    if _assigned_secret(text):
        return "a password or token assignment"
    return None


def refuse_secrets(*texts: str) -> None:
    for text in texts:
        kind = secret_in(text)
        if kind:
            raise MemError(
                f"refused: the text looks like it holds a secret ({kind}). "
                "Memories are read into every session; remove it and note where it lives."
            )


def check_line(name: str, text: str, limit: int) -> str:
    text = text.strip()
    if not text:
        raise MemError(f"the {name} is blank")
    if len(text.splitlines()) > 1:
        raise MemError(f"the {name} must be one line, because it goes into the index")
    if len(text) > limit:
        raise MemError(f"the {name} is {len(text)} characters; the limit is {limit}")
    return text


def check_body(text: str) -> str:
    text = text.strip()
    if not text:
        raise MemError("the body is blank")
    return text


def check_type(kind: str) -> str:
    if kind not in TYPES:
        raise MemError(f"unknown type {kind!r}: choose one of {', '.join(TYPES)}")
    return kind


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-")


# --- row lookup and rendering --------------------------------------------


def _describe(row: sqlite3.Row) -> str:
    return f"#{row['id']} [{row['type']}] ({scope_label(row['repo'])}) {row['title']}"


def find(conn: sqlite3.Connection, ref: str, here: str) -> sqlite3.Row:
    """Resolve an id (``12``, ``#12``) or slug (``foo``, ``[[foo]]``)."""
    ref = ref.strip()
    if ref.lstrip("#").isdigit():
        row = conn.execute(
            "SELECT * FROM memories WHERE id = ?", (int(ref.lstrip("#")),)
        ).fetchone()
        if row is None:
            raise MemError(f"there is no memory {ref}")
        return row
    slug = ref.strip("[]").strip().lower()
    rows = conn.execute(
        "SELECT * FROM memories WHERE slug = ? ORDER BY id", (slug,)
    ).fetchall()
    if not rows:
        raise MemError(f"there is no memory with the slug {slug!r}; try `mem search`")
    for scope in (here, EVERYWHERE):
        for row in rows:
            if row["repo"] == scope:
                return row
    if len(rows) == 1:
        return rows[0]
    candidates = "\n".join(f"  {_describe(row)}" for row in rows)
    raise MemError(
        f"the slug {slug!r} is in several scopes; name one by id:\n{candidates}"
    )


def render_entry(row: sqlite3.Row) -> str:
    fetched = f"fetched {row['fetch_count']} time(s)"
    if row["last_fetched_at"]:
        fetched += f", last {row['last_fetched_at']}"
    return "\n".join(
        [
            f"#{row['id']} [{row['type']}] {row['title']}",
            f"scope: {scope_label(row['repo'])}   slug: {row['slug']}",
            f"created {row['created_at']} by {row['session_id']}",
            f"updated {row['updated_at']} by {row['updated_by']}",
            f"last verified {row['last_verified']}; {fetched}",
            f"hook: {row['hook']}",
            "",
            row["body"],
        ]
    )


def record_fetches(conn: sqlite3.Connection, ids: Sequence[int], kind: str) -> None:
    if not ids:
        return
    stamp, who, unattended = now(), session_id(), int(is_unattended())
    with write(conn):
        for memory_id in ids:
            conn.execute(
                "UPDATE memories SET fetch_count = fetch_count + 1, last_fetched_at = ?"
                " WHERE id = ?",
                (stamp, memory_id),
            )
            conn.execute(
                "INSERT INTO fetches (memory_id, at, session_id, kind, unattended)"
                " VALUES (?, ?, ?, ?, ?)",
                (memory_id, stamp, who, kind, unattended),
            )


# --- CRUD commands -------------------------------------------------------


def read_text(arg: str) -> str:
    return sys.stdin.read() if arg == "-" else arg


def cmd_add(args: argparse.Namespace) -> int:
    refuse_if_unattended("add")
    title = check_line("title", args.title, TITLE_MAX)
    hook = check_line("hook", args.hook, HOOK_MAX)
    body = check_body(read_text(args.body))
    kind = check_type(args.type)
    slug = slugify(args.slug or title)
    if not slug:
        raise MemError(
            "the title has no letters or digits to build a slug from; pass --slug"
        )
    refuse_secrets(title, hook, body)
    conn = connect(db_path())
    repo = resolve_scope(conn, args.scope, Path.cwd())
    stamp, who = now(), session_id()
    with write(conn):
        clash = conn.execute(
            "SELECT id FROM memories WHERE repo = ? AND slug = ?", (repo, slug)
        ).fetchone()
        if clash:
            raise MemError(
                f"{scope_label(repo)} already has a memory with the slug {slug!r} "
                f"(#{clash['id']}). Change it with `mem update {clash['id']}`, "
                "or pass a different --slug."
            )
        new_id = conn.execute(
            "INSERT INTO memories (slug, repo, type, title, hook, body, session_id,"
            " created_at, updated_at, updated_by, last_verified)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (slug, repo, kind, title, hook, body, who, stamp, stamp, who, stamp),
        ).lastrowid
    print(f"added #{new_id} {slug} ({scope_label(repo)})")
    return 0


def cmd_get(args: argparse.Namespace) -> int:
    conn = connect(db_path())
    found = find(conn, args.ref, scope_for_dir(Path.cwd()))
    record_fetches(conn, [found["id"]], "get")
    row = conn.execute("SELECT * FROM memories WHERE id = ?", (found["id"],)).fetchone()
    print(render_entry(row))
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    refuse_if_unattended("update")
    conn = connect(db_path())
    here = scope_for_dir(Path.cwd())
    row = find(conn, args.ref, here)
    changes: dict[str, str] = {}
    if args.title is not None:
        changes["title"] = check_line("title", args.title, TITLE_MAX)
    if args.hook is not None:
        changes["hook"] = check_line("hook", args.hook, HOOK_MAX)
    if args.body is not None:
        changes["body"] = check_body(read_text(args.body))
    if args.type is not None:
        changes["type"] = check_type(args.type)
    if args.scope is not None:
        changes["repo"] = resolve_scope(conn, args.scope, Path.cwd())
    if not changes:
        raise MemError(
            "nothing to change: pass --title, --hook, --body, --type or --scope"
        )
    refuse_secrets(
        *(changes[key] for key in ("title", "hook", "body") if key in changes)
    )
    stamp = now()
    changes.update(updated_at=stamp, updated_by=session_id(), last_verified=stamp)
    assignments = ", ".join(f"{column} = ?" for column in changes)
    with write(conn):
        try:
            conn.execute(
                f"UPDATE memories SET {assignments} WHERE id = ?",
                (*changes.values(), row["id"]),
            )
        except sqlite3.IntegrityError as error:
            raise MemError(
                f"{scope_label(changes.get('repo', row['repo']))} already has a memory "
                f"with the slug {row['slug']!r}"
            ) from error
    print(f"updated #{row['id']} {row['slug']}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    refuse_if_unattended("verify")
    conn = connect(db_path())
    row = find(conn, args.ref, scope_for_dir(Path.cwd()))
    with write(conn):
        conn.execute(
            "UPDATE memories SET last_verified = ? WHERE id = ?", (now(), row["id"])
        )
    print(f"verified #{row['id']} {row['slug']}")
    return 0


def cmd_rm(args: argparse.Namespace) -> int:
    refuse_if_unattended("rm")
    conn = connect(db_path())
    row = find(conn, args.ref, scope_for_dir(Path.cwd()))
    with write(conn):
        conn.execute("DELETE FROM memories WHERE id = ?", (row["id"],))
    print(f"removed {_describe(row)}")
    return 0


# --- search and read-only SQL --------------------------------------------


def fts_query(words: Sequence[str], match_any: bool) -> str:
    usable = [word for word in words if any(ch.isalnum() for ch in word)]
    if not usable:
        raise MemError(
            "nothing to search for: give at least one word with a letter or digit"
        )
    quoted = ['"' + word.replace('"', '""') + '"' for word in usable]
    return (" OR " if match_any else " ").join(quoted)


def cmd_search(args: argparse.Namespace) -> int:
    query = fts_query(args.words, args.any)
    conn = connect(db_path())
    params: list[Any] = [query]
    scope_clause = ""
    if args.scope is not None:
        raw_scope = args.scope.strip().lower()
        if raw_scope == "here":
            target = scope_for_dir(Path.cwd())
        elif raw_scope == "everywhere":
            target = EVERYWHERE
        else:
            target = raw_scope
        scope_clause = " AND m.repo = ?"
        params.append(target)
    params.append(max(1, args.limit))
    hits = conn.execute(
        "SELECT m.id, m.type, m.repo, m.title, m.hook,"
        " snippet(memories_fts, 2, '', '', ' … ', 16) AS excerpt"
        " FROM memories_fts JOIN memories m ON m.id = memories_fts.rowid"
        f" WHERE memories_fts MATCH ?{scope_clause}"
        " ORDER BY bm25(memories_fts, 5.0, 3.0, 1.0), m.id LIMIT ?",
        params,
    ).fetchall()
    if not hits:
        print("no memories match")
        return 0
    record_fetches(conn, [hit["id"] for hit in hits], "search")
    for hit in hits:
        print(f"{_describe(hit)} — {hit['hook']}")
        print(f"    {' '.join(hit['excerpt'].split())}")
    return 0


def cmd_sql(args: argparse.Namespace) -> int:
    conn = connect_read_only(db_path())
    cursor = conn.execute(args.query)
    if cursor.description:
        print("\t".join(column[0] for column in cursor.description))
    for row in cursor:
        print("\t".join("" if value is None else str(value) for value in row))
    return 0


# --- budgeted session index ----------------------------------------------


def units(text: str) -> int:
    """Length in UTF-16 code units (matching common JS/JSON hook size limits)."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def is_stale(last_verified: str, stamp: str) -> bool:
    try:
        then = dt.datetime.strptime(last_verified[:10], "%Y-%m-%d").replace(
            tzinfo=dt.timezone.utc
        )
        today = dt.datetime.strptime(stamp[:10], "%Y-%m-%d").replace(
            tzinfo=dt.timezone.utc
        )
    except ValueError:
        return True
    return today - then > STALE_AFTER


def index_line(row: sqlite3.Row, stamp: str) -> str:
    mark = (
        f"~{row['last_verified'][:7]} " if is_stale(row["last_verified"], stamp) else ""
    )
    return f"- #{row['id']} [{row['type']}] {mark}{row['title']} — {row['hook']}"


def index_header(repo: str, total: int, unattended: bool) -> list[str]:
    lines = [f"# Memories (mem) for {scope_label(repo)}: {total} on file"]
    if unattended:
        lines.append(
            "This session is read-only: `mem get <id>` and `mem search <words>` work, "
            "writes are refused."
        )
    else:
        lines.append(
            "Read one with `mem get <id>`, find others with `mem search <words>`, "
            "save with `mem add`, change with `mem update <id>`."
        )
    lines.append(
        "`~YYYY-MM` before a title: not re-checked since then. Check it before relying "
        "on it" + ("." if unattended else ", then `mem verify <id>`.")
    )
    return lines


def render_index(
    rows: Sequence[Any],
    repo: str,
    stamp: str,
    unattended: bool,
    budget: int = INDEX_BUDGET,
) -> str:
    lines = index_header(repo, len(rows), unattended)

    def tail(left: int) -> str:
        return f"({left} more: `mem search <words>`)"

    room = budget - sum(units(line) + 1 for line in lines) - units(tail(len(rows))) - 1
    shown = 0
    for row in rows:
        if len(lines) >= INDEX_LINES - 1:
            break
        line = index_line(row, stamp)
        cost = units(line) + 1
        if cost > room:
            continue
        lines.append(line)
        room -= cost
        shown += 1
    if shown < len(rows):
        lines.append(tail(len(rows) - shown))
    return "\n".join(lines)


def index_rows(conn: sqlite3.Connection, repo: str) -> list[sqlite3.Row]:
    standing = ", ".join("?" for _ in STANDING_TYPES)
    return conn.execute(
        "SELECT id, type, repo, title, hook, last_verified FROM memories"
        " WHERE repo IN (?, '')"
        f" ORDER BY type IN ({standing}) DESC, repo = ? DESC, fetch_count DESC,"
        " updated_at DESC, id DESC",
        (repo, *STANDING_TYPES, repo),
    ).fetchall()


def build_index(conn: sqlite3.Connection, repo: str, budget: int = INDEX_BUDGET) -> str:
    return render_index(index_rows(conn, repo), repo, now(), is_unattended(), budget)


def cmd_index(args: argparse.Namespace) -> int:
    conn = connect(db_path())
    repo = (
        args.repo.strip().lower()
        if args.repo is not None
        else scope_for_dir(Path.cwd())
    )
    if repo == "everywhere":
        repo = EVERYWHERE
    budget = args.budget if args.budget is not None else INDEX_BUDGET
    print(build_index(conn, repo, budget=max(200, budget)))
    return 0


# --- backups -------------------------------------------------------------


def backup_folder() -> Path:
    return data_home() / "backups"


def _backup_age(snapshot: Path) -> dt.timedelta:
    try:
        taken = dt.datetime.strptime(
            snapshot.stem[len("mem-") :], BACKUP_STAMP
        ).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return dt.timedelta.max
    return utc_now() - taken


_SNAPSHOT_NAME = re.compile(r"mem-\d{8}T\d{6}Z\.db")


def own_snapshots(folder: Path) -> list[Path]:
    return sorted(
        p for p in folder.glob("mem-*.db") if _SNAPSHOT_NAME.fullmatch(p.name)
    )


def take_backup(conn: sqlite3.Connection, if_due: bool = False) -> Path | None:
    """Snapshot the database using SQLite's online backup API and prune old ones."""
    folder = backup_folder()
    _mkdir_private(folder)
    snapshots = own_snapshots(folder)
    if if_due and snapshots and _backup_age(snapshots[-1]) < BACKUP_EVERY:
        return None
    snapshot = folder / f"mem-{utc_now().strftime(BACKUP_STAMP)}.db"
    partial = snapshot.with_suffix(".partial")
    target = sqlite3.connect(str(partial))
    try:
        conn.backup(target)
    finally:
        target.close()
    _chmod_private(partial)
    partial.replace(snapshot)
    for old in own_snapshots(folder)[:-BACKUPS_KEPT]:
        old.unlink()
    return snapshot


def cmd_backup(args: argparse.Namespace) -> int:
    snapshot = take_backup(connect(db_path()), if_due=args.if_due)
    if snapshot:
        print(f"backed up to {snapshot}")
    else:
        print("no backup due: the newest is under a day old")
    return 0


# --- importing vendor memory files and exported JSON ---------------------

_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
_FIELD = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*):[ \t]*(.*?)[ \t]*$")
_INDEX_LINE = re.compile(r"^- \[(.+?)\]\(([^)]+)\)\s*(?:[—–-]+\s*(.*?))?\s*$")
_BARE_SLUG = re.compile(r"[A-Za-z0-9]+(?:[_-][A-Za-z0-9]+)+")


def parse_memory_file(text: str) -> tuple[dict[str, str], str] | None:
    """Extract frontmatter fields and body from a Markdown memory file."""
    match = _FRONTMATTER.match(text)
    if match is None:
        return None
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        field = _FIELD.match(line)
        if field and field.group(2):
            fields.setdefault(field.group(1), field.group(2).strip("\"'"))
    return fields, text[match.end() :].strip()


def read_memory_index(memory_dir: Path) -> dict[str, tuple[str, str]]:
    index_file = memory_dir / "MEMORY.md"
    if not index_file.is_file():
        return {}
    lines: dict[str, tuple[str, str]] = {}
    for line in index_file.read_text(encoding="utf-8", errors="replace").splitlines():
        match = _INDEX_LINE.match(line)
        if match:
            lines[match.group(2)] = (
                match.group(1).strip(),
                (match.group(3) or "").strip(),
            )
    return lines


def one_line(text: str) -> str:
    return " ".join(text.split())


def title_from_name(name: str) -> str:
    name = one_line(name)
    return re.sub(r"[_-]", " ", name) if _BARE_SLUG.fullmatch(name) else name


def parse_timestamp(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return f"{value}T00:00:00Z"
    try:
        moment = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return utc_text(moment)


def _file_time(seconds: float) -> str:
    return utc_text(dt.datetime.fromtimestamp(seconds, dt.timezone.utc))


def plan_file(path: Path, index: dict[str, tuple[str, str]]) -> tuple[str, Any]:
    """Classify one Markdown file as memory, refused, or not-a-memory."""
    parsed = parse_memory_file(path.read_text(encoding="utf-8", errors="replace"))
    if parsed is None:
        return "not-a-memory", "no frontmatter"
    fields, body = parsed
    kind = fields.get("type", "")
    if kind not in TYPES:
        return "refused", f"its type is {kind!r}, not one of {', '.join(TYPES)}"
    if not body:
        return "refused", "it has no body"
    name = fields.get("name") or fields.get("title") or path.stem
    index_title, index_hook = index.get(path.name, ("", ""))
    if index_title and index_title not in (path.name, path.stem):
        title = one_line(index_title)
    else:
        title = title_from_name(name)
    hook = one_line(
        index_hook or fields.get("hook") or fields.get("description") or title
    )
    slug = slugify(fields.get("slug") or name) or slugify(path.stem)
    if not slug or not title:
        return "refused", "it has no usable name"
    secret = secret_in(f"{title}\n{hook}\n{body}")
    if secret:
        return "refused", f"it looks like it holds a secret ({secret})"
    stat = path.stat()
    updated = parse_timestamp(
        fields.get("modified", "") or fields.get("updated_at", "")
    ) or _file_time(stat.st_mtime)
    born = parse_timestamp(fields.get("created_at", "")) or _file_time(
        getattr(stat, "st_birthtime", stat.st_mtime)
    )
    explicit_scope = fields.get("scope") or fields.get("repo") or ""
    return "memory", {
        "slug": slug,
        "type": kind,
        "title": title,
        "hook": hook,
        "body": body,
        "scope": explicit_scope.strip().lower(),
        "session_id": fields.get("originSessionId")
        or fields.get("session_id")
        or IMPORTER,
        "created_at": min(born, updated),
        "updated_at": updated,
    }


def _existing_row(
    conn: sqlite3.Connection | None, repo: str, slug: str
) -> sqlite3.Row | None:
    if conn is None:
        return None
    return conn.execute(
        "SELECT id, type, title, hook, body FROM memories WHERE repo = ? AND slug = ?",
        (repo, slug),
    ).fetchone()


def place(
    conn: sqlite3.Connection | None, repo: str, slug: str, seen: set[tuple[str, str]]
) -> tuple[str, sqlite3.Row | None]:
    """Resolve the target slug and existing row (if updating) within one import run."""
    candidate = slug
    number = 2
    while (repo, candidate) in seen:
        candidate = f"{slug}-{number}"
        number += 1
    return candidate, _existing_row(conn, repo, candidate)


def _row_matches(existing: sqlite3.Row, memory: dict[str, Any]) -> bool:
    return (
        existing["type"] == memory["type"]
        and existing["title"] == memory["title"]
        and existing["hook"] == memory["hook"]
        and existing["body"] == memory["body"]
    )


def store_imported(
    conn: sqlite3.Connection,
    repo: str,
    memory: dict[str, Any],
    existing: sqlite3.Row | None,
) -> str:
    """Persist one imported memory; return ``imported``, ``updated``, or ``unchanged``."""
    if existing is not None and _row_matches(existing, memory):
        return "unchanged"
    with write(conn):
        if existing is None:
            conn.execute(
                "INSERT INTO memories (slug, repo, type, title, hook, body, session_id,"
                " created_at, updated_at, updated_by, last_verified)"
                " VALUES (:slug, :repo, :type, :title, :hook, :body, :session_id,"
                " :created_at, :updated_at, :updated_by, :updated_at)",
                {**memory, "repo": repo, "updated_by": IMPORTER},
            )
            return "imported"
        conn.execute(
            "UPDATE memories SET type = :type, title = :title, hook = :hook,"
            " body = :body, updated_at = :updated_at, updated_by = :updated_by,"
            " last_verified = :updated_at WHERE id = :id",
            {**memory, "updated_by": IMPORTER, "id": existing["id"]},
        )
        return "updated"


def archive(path: Path, bucket: str) -> Path:
    """Move an imported file into the archive without ever deleting it."""
    folder = data_home() / "archive" / bucket
    _mkdir_private(folder)
    target = folder / path.name
    count = 0
    while target.exists():
        count += 1
        stamp = utc_now().strftime(BACKUP_STAMP)
        extra = f"-{count}" if count > 1 else ""
        target = folder / f"{path.stem}.{stamp}{extra}{path.suffix}"
    shutil.move(str(path), str(target))
    return target


class Tally:
    """Counts and notes for an import or sweep run."""

    KINDS = (
        "imported",
        "updated",
        "unchanged",
        "refused",
        "not a memory",
        "left behind",
    )

    def __init__(self) -> None:
        self.counts = {kind: 0 for kind in self.KINDS}
        self.notes: list[str] = []

    def count(self, kind: str, note: str = "") -> None:
        self.counts[kind] += 1
        if note:
            self.notes.append(note)

    def add(self, other: Tally) -> None:
        for kind in self.KINDS:
            self.counts[kind] += other.counts[kind]

    @property
    def files(self) -> int:
        return sum(self.counts.values())

    def summary(self) -> str:
        return ", ".join(f"{self.counts[kind]} {kind}" for kind in self.KINDS)


def _import_memory_record(
    conn: sqlite3.Connection | None,
    memory: dict[str, Any],
    default_repo: str,
    seen: set[tuple[str, str]],
    tally: Tally,
    label: str,
    dry_run: bool,
) -> None:
    if memory["type"] == "user":
        scope = EVERYWHERE
    elif memory.get("scope"):
        scope = EVERYWHERE if memory["scope"] == "everywhere" else memory["scope"]
    else:
        scope = default_repo
    original_slug = memory["slug"]
    slug, existing = place(conn, scope, original_slug, seen)
    memory["slug"] = slug
    seen.add((scope, slug))
    if dry_run or conn is None:
        if existing is None:
            outcome = "imported"
        elif _row_matches(existing, memory):
            outcome = "unchanged"
        else:
            outcome = "updated"
    else:
        outcome = store_imported(conn, scope, memory, existing)
    if slug != original_slug and outcome != "unchanged":
        tally.notes.append(
            f"{label}: the slug {original_slug!r} was taken in this run; "
            f"{outcome} as {slug!r}"
        )
    if len(memory["body"]) > LARGE_BODY and outcome != "unchanged":
        tally.notes.append(
            f"{label}: {outcome}, though its body is "
            f"{len(memory['body']):,} characters; is it a memory?"
        )
    tally.count(outcome)


def sweep_folder(
    conn: sqlite3.Connection | None,
    memory_dir: Path,
    repo: str,
    seen: set[tuple[str, str]],
    dry_run: bool = False,
    do_archive: bool = True,
    archive_bucket: str | None = None,
) -> Tally:
    """Import every Markdown memory file in *memory_dir* under *repo*."""
    tally = Tally()
    bucket = archive_bucket or memory_dir.parent.name
    index = read_memory_index(memory_dir)
    for path in sorted(memory_dir.glob("*.md")):
        if path.name == "MEMORY.md":
            continue
        outcome, detail = plan_file(path, index)
        if outcome == "refused":
            tally.count("refused", f"{path.name}: refused, {detail}; left in place")
            continue
        if outcome == "not-a-memory":
            tally.count(
                "not a memory",
                f"{path.name}: not a memory ({detail}); "
                + ("archived only" if do_archive else "skipped"),
            )
        else:
            _import_memory_record(
                conn, dict(detail), repo, seen, tally, path.name, dry_run
            )
        if not dry_run and do_archive:
            archive(path, bucket)
    index_file = memory_dir / "MEMORY.md"
    if (
        not dry_run
        and do_archive
        and not tally.counts["refused"]
        and index_file.is_file()
    ):
        archive(index_file, bucket)
    return tally


def _normalize_json_item(item: Any, idx: int) -> tuple[str, Any]:
    """Convert one JSON entry (portable or chat-export shape) into a memory dict."""
    stamp = now()
    if isinstance(item, str):
        body = item.strip()
        if not body:
            return "refused", "empty entry"
        first = one_line(body)
        title = first[:TITLE_MAX].strip()
        hook = first[:HOOK_MAX].strip()
        slug = slugify(title) or f"memory-{idx}"
        kind = "user"
        scope = EVERYWHERE
        session = IMPORTER
        created_at = updated_at = stamp
    elif isinstance(item, dict):
        raw_body = (
            item.get("body")
            or item.get("content")
            or item.get("text")
            or item.get("fact")
            or item.get("memory")
            or ""
        )
        body = str(raw_body).strip()
        if not body:
            return "refused", "it has no body"
        raw_type = (
            str(item.get("type") or item.get("category") or "reference").strip().lower()
        )
        kind = raw_type if raw_type in TYPES else "reference"
        raw_title = str(item.get("title") or item.get("name") or "").strip()
        title = one_line(raw_title) if raw_title else one_line(body)[:TITLE_MAX].strip()
        raw_hook = str(item.get("hook") or item.get("description") or "").strip()
        hook = one_line(raw_hook) if raw_hook else one_line(title)[:HOOK_MAX].strip()
        raw_slug = str(item.get("slug") or "").strip()
        slug = slugify(raw_slug or title) or f"memory-{idx}"
        raw_scope = str(item.get("scope") or item.get("repo") or "").strip().lower()
        scope = raw_scope
        session = str(item.get("session_id") or IMPORTER).strip() or IMPORTER
        updated_at = parse_timestamp(str(item.get("updated_at") or "")) or stamp
        created_at = parse_timestamp(str(item.get("created_at") or "")) or updated_at
    else:
        return "refused", "unsupported JSON entry type"

    if not slug or not title:
        return "refused", "it has no usable title or slug"
    secret = secret_in(f"{title}\n{hook}\n{body}")
    if secret:
        return "refused", f"it looks like it holds a secret ({secret})"
    return "memory", {
        "slug": slug,
        "type": kind,
        "title": title,
        "hook": hook,
        "body": body,
        "scope": scope,
        "session_id": session,
        "created_at": min(created_at, updated_at),
        "updated_at": updated_at,
    }


def import_json_payload(
    conn: sqlite3.Connection | None,
    raw_text: str,
    default_repo: str,
    seen: set[tuple[str, str]],
    dry_run: bool = False,
) -> Tally:
    """Import memories from an exported JSON list or ``{"memories": [...]}`` object."""
    try:
        data = json.loads(raw_text)
    except ValueError as error:
        raise MemError(f"invalid JSON: {error}") from error
    if isinstance(data, dict):
        items = data.get("memories") or data.get("items")
        if not isinstance(items, list):
            raise MemError("JSON object must contain a 'memories' or 'items' list")
    elif isinstance(data, list):
        items = data
    else:
        raise MemError(
            "JSON input must be a list of memories or an object with 'memories'"
        )

    tally = Tally()
    for idx, item in enumerate(items, 1):
        label = f"item #{idx}"
        outcome, detail = _normalize_json_item(item, idx)
        if outcome == "refused":
            tally.count("refused", f"{label}: refused, {detail}")
            continue
        _import_memory_record(conn, detail, default_repo, seen, tally, label, dry_run)
    return tally


def encode_path(path: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def _transcript_folders(project: Path) -> Iterator[Path]:
    transcripts = sorted(
        project.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    for transcript in transcripts[:5]:
        try:
            with transcript.open(encoding="utf-8", errors="replace") as lines:
                for _, line in zip(range(200), lines):
                    if '"cwd"' not in line:
                        continue
                    try:
                        folder = json.loads(line).get("cwd")
                    except (ValueError, AttributeError):
                        continue
                    if isinstance(folder, str) and folder:
                        yield Path(folder)
                        break
        except OSError:
            continue


def _folder_named(project_name: str) -> Path | None:
    candidates = set(everywhere_dirs())
    for root in code_roots():
        if root.is_dir():
            candidates.update(child for child in root.iterdir() if child.is_dir())
    for candidate in sorted(candidates):
        if encode_path(candidate) == project_name:
            return candidate
    return None


def locate(project: Path) -> Path | None:
    for folder in _transcript_folders(project):
        if folder.is_dir():
            return folder
    return _folder_named(project.name)


def _sweep_claude_projects(
    conn: sqlite3.Connection | None,
    seen: set[tuple[str, str]],
    dry_run: bool,
    do_archive: bool,
) -> Tally:
    total = Tally()
    root = claude_projects()
    projects = sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    for project in projects:
        memory_dir = project / "memory"
        if not memory_dir.is_dir():
            continue
        files = [f for f in memory_dir.glob("*.md") if f.name != "MEMORY.md"]
        if not files:
            continue
        folder = locate(project)
        if folder is None:
            tally = Tally()
            tally.counts["left behind"] = len(files)
            print(
                f"claude/{project.name}: {len(files)} left behind, its directory is gone"
            )
        else:
            repo = scope_for_dir(folder)
            tally = sweep_folder(
                conn,
                memory_dir,
                repo,
                seen,
                dry_run=dry_run,
                do_archive=do_archive,
                archive_bucket=f"claude/{project.name}",
            )
            print(f"claude/{project.name} -> {scope_label(repo)}: {tally.summary()}")
            for note in tally.notes:
                print(f"    {note}")
        total.add(tally)
    return total


def _sweep_antigravity_dirs(
    conn: sqlite3.Connection | None,
    seen: set[tuple[str, str]],
    dry_run: bool,
    do_archive: bool,
) -> Tally:
    total = Tally()
    for base in antigravity_memory_dirs():
        if not base.is_dir():
            continue
        tag = base.parent.name
        root_files = [f for f in base.glob("*.md") if f.name != "MEMORY.md"]
        if root_files:
            tally = sweep_folder(
                conn,
                base,
                EVERYWHERE,
                seen,
                dry_run=dry_run,
                do_archive=do_archive,
                archive_bucket=f"antigravity/{tag}",
            )
            print(f"antigravity/{tag} -> everywhere: {tally.summary()}")
            for note in tally.notes:
                print(f"    {note}")
            total.add(tally)
        for sub in sorted(p for p in base.iterdir() if p.is_dir()):
            sub_files = [f for f in sub.glob("*.md") if f.name != "MEMORY.md"]
            if not sub_files:
                continue
            repo = EVERYWHERE if sub.name.lower() == "everywhere" else sub.name.lower()
            tally = sweep_folder(
                conn,
                sub,
                repo,
                seen,
                dry_run=dry_run,
                do_archive=do_archive,
                archive_bucket=f"antigravity/{tag}/{sub.name}",
            )
            print(
                f"antigravity/{tag}/{sub.name} -> {scope_label(repo)}: {tally.summary()}"
            )
            for note in tally.notes:
                print(f"    {note}")
            total.add(tally)
    return total


def _import_explicit_source(
    conn: sqlite3.Connection | None,
    source_arg: str,
    default_repo: str,
    seen: set[tuple[str, str]],
    dry_run: bool,
    do_archive: bool,
) -> Tally:
    if source_arg == "-":
        tally = import_json_payload(conn, sys.stdin.read(), default_repo, seen, dry_run)
        print(f"stdin (json) -> {scope_label(default_repo)}: {tally.summary()}")
        for note in tally.notes:
            print(f"    {note}")
        return tally
    target = Path(source_arg).expanduser()
    if not target.exists():
        raise MemError(f"import path does not exist: {target}")
    if target.is_file():
        if target.suffix.lower() == ".json":
            raw = target.read_text(encoding="utf-8", errors="replace")
            tally = import_json_payload(conn, raw, default_repo, seen, dry_run)
            print(f"{target.name} -> {scope_label(default_repo)}: {tally.summary()}")
            for note in tally.notes:
                print(f"    {note}")
            return tally
        if target.suffix.lower() == ".md":
            tally = Tally()
            outcome, detail = plan_file(target, {})
            if outcome == "refused":
                tally.count("refused", f"{target.name}: refused, {detail}")
            elif outcome == "not-a-memory":
                tally.count("not a memory", f"{target.name}: not a memory ({detail})")
            else:
                _import_memory_record(
                    conn, dict(detail), default_repo, seen, tally, target.name, dry_run
                )
            print(f"{target.name} -> {scope_label(default_repo)}: {tally.summary()}")
            for note in tally.notes:
                print(f"    {note}")
            return tally
        raise MemError(
            f"unsupported import file type: {target.name} (expected .json or .md)"
        )

    tally = sweep_folder(
        conn,
        target,
        default_repo,
        seen,
        dry_run=dry_run,
        do_archive=do_archive,
        archive_bucket=f"manual/{target.name}",
    )
    print(f"{target} -> {scope_label(default_repo)}: {tally.summary()}")
    for note in tally.notes:
        print(f"    {note}")
    return tally


def cmd_import(args: argparse.Namespace) -> int:
    refuse_if_unattended("import")
    dry_run = args.dry_run
    do_archive = not args.no_archive
    conn: sqlite3.Connection | None
    if dry_run:
        conn = connect_read_only(db_path()) if db_path().is_file() else None
        print("DRY RUN: nothing is changed. This is what `mem import` would do.")
    else:
        conn = connect(db_path())

    seen: set[tuple[str, str]] = set()
    total = Tally()

    if args.source_path is not None:
        if args.scope is not None:
            raw_scope = args.scope.strip().lower()
            if raw_scope == "here":
                default_repo = scope_for_dir(Path.cwd())
            elif raw_scope == "everywhere":
                default_repo = EVERYWHERE
            else:
                default_repo = raw_scope
        else:
            default_repo = EVERYWHERE
        total.add(
            _import_explicit_source(
                conn, args.source_path, default_repo, seen, dry_run, do_archive
            )
        )
    else:
        if args.source in ("all", "claude"):
            total.add(_sweep_claude_projects(conn, seen, dry_run, do_archive))
        if args.source in ("all", "antigravity"):
            total.add(_sweep_antigravity_dirs(conn, seen, dry_run, do_archive))

    print(f"total: {total.files} items: {total.summary()}")
    return 0


# --- SessionStart hook adapter -------------------------------------------


def read_hook_payload() -> dict[str, Any]:
    if sys.stdin.isatty():
        return {}
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _is_antigravity_payload(payload: dict[str, Any]) -> bool:
    return any(
        key in payload
        for key in (
            "conversationId",
            "workspacePaths",
            "transcriptPath",
            "artifactDirectoryPath",
            "hookEventName",
        )
    )


def _hook_folder(payload: dict[str, Any]) -> Path:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return Path(cwd)
    workspaces = payload.get("workspacePaths")
    if isinstance(workspaces, list) and workspaces:
        first = workspaces[0]
        if isinstance(first, str) and first.strip():
            return Path(first)
    return Path.cwd()


def hook_sweep(
    conn: sqlite3.Connection, payload: dict[str, Any], repo: str, agy_mode: bool
) -> list[str]:
    notes: list[str] = []
    swept = 0
    seen: set[tuple[str, str]] = set()

    transcript = payload.get("transcript_path")
    if isinstance(transcript, str) and transcript:
        memory_dir = Path(transcript).expanduser().parent / "memory"
        if memory_dir.is_dir() and any(memory_dir.glob("*.md")):
            try:
                tally = sweep_folder(
                    conn,
                    memory_dir,
                    repo,
                    seen,
                    archive_bucket=f"claude/{memory_dir.parent.name}",
                )
            except sqlite3.OperationalError as error:
                return [
                    (
                        f"mem: sweep skipped, the database is busy ({error}); "
                        "it runs at the next start"
                    )
                ]
            notes.extend(f"mem: {note}" for note in tally.notes)
            swept += tally.counts["imported"] + tally.counts["updated"]

    if agy_mode:
        for base in antigravity_memory_dirs():
            if not base.is_dir():
                continue
            tag = base.parent.name
            if any(f.name != "MEMORY.md" for f in base.glob("*.md")):
                try:
                    tally = sweep_folder(
                        conn,
                        base,
                        EVERYWHERE,
                        seen,
                        archive_bucket=f"antigravity/{tag}",
                    )
                except sqlite3.OperationalError as error:
                    notes.append(f"mem: sweep skipped, the database is busy ({error})")
                    break
                notes.extend(f"mem: {note}" for note in tally.notes)
                swept += tally.counts["imported"] + tally.counts["updated"]

    if swept:
        notes.insert(
            0,
            f"mem: swept {swept} memory file(s) written the old way into the "
            "database. Save with `mem add`, not by writing files.",
        )
    return notes


def trim_notes(notes: list[str]) -> list[str]:
    kept = [
        note if len(note) <= HOOK_NOTE_LENGTH else note[: HOOK_NOTE_LENGTH - 1] + "…"
        for note in notes[:HOOK_NOTES]
    ]
    if len(notes) > HOOK_NOTES:
        kept.append(
            f"mem: {len(notes) - HOOK_NOTES} more note(s); "
            "`mem import --dry-run` lists them all"
        )
    return kept


def format_hook_output(text: str, fmt: str) -> str:
    if fmt == "antigravity":
        return json.dumps(
            {"injectSteps": [{"systemMessage": {"systemMessage": text}}]},
            ensure_ascii=False,
        )
    return text


def run_hook(payload: dict[str, Any], agy_mode: bool) -> str:
    folder = _hook_folder(payload)
    conn = connect(db_path(), busy_ms=HOOK_BUSY_TIMEOUT_MS)
    repo = scope_for_dir(folder)
    notes: list[str] = []
    if not is_unattended():
        notes += hook_sweep(conn, payload, repo, agy_mode=agy_mode)
        try:
            take_backup(conn, if_due=True)
        except (sqlite3.Error, OSError) as error:
            notes.append(f"mem: backup skipped ({error})")
    notes = trim_notes(notes)
    room = INDEX_BUDGET - sum(units(note) + 1 for note in notes)
    return "\n".join([build_index(conn, repo, room), *notes])


def cmd_hook(args: argparse.Namespace) -> int:
    """Print the session-start index. Never fails a session start."""
    payload = read_hook_payload()
    fmt = args.format
    if fmt == "auto":
        fmt = "antigravity" if _is_antigravity_payload(payload) else "text"
    elif fmt == "agy":
        fmt = "antigravity"
    try:
        output = run_hook(payload, agy_mode=(fmt == "antigravity"))
    except Exception as error:  # noqa: BLE001 - a broken hook must not block a session
        output = f"mem hook failed: {type(error).__name__}: {error}"
    print(format_hook_output(output, fmt))
    return 0


# --- CLI parser ----------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise MemError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="mem",
        description="Portable cross-harness agent memory in one local SQLite database.",
    )
    commands = parser.add_subparsers(dest="command", parser_class=_Parser)
    commands.required = True

    add = commands.add_parser("add", help="store a new memory")
    add.add_argument("--scope", required=True, help="here, everywhere, or a repo name")
    add.add_argument("--type", required=True, help=", ".join(TYPES))
    add.add_argument(
        "--title", required=True, help=f"one line, up to {TITLE_MAX} characters"
    )
    add.add_argument("--hook", required=True, help=f"one line on why, up to {HOOK_MAX}")
    add.add_argument(
        "--body", required=True, help="the full fact, or - to read standard input"
    )
    add.add_argument("--slug", help="key for links; derived from the title by default")
    add.set_defaults(run=cmd_add)

    get = commands.add_parser("get", help="print one full entry")
    get.add_argument("ref", help="an id or a slug")
    get.set_defaults(run=cmd_get)

    update = commands.add_parser("update", help="change an entry")
    update.add_argument("ref", help="an id or a slug")
    for flag in ("--scope", "--type", "--title", "--hook", "--body"):
        update.add_argument(flag)
    update.set_defaults(run=cmd_update)

    verify = commands.add_parser(
        "verify", help="record that an entry was re-checked today"
    )
    verify.add_argument("ref", help="an id or a slug")
    verify.set_defaults(run=cmd_verify)

    remove = commands.add_parser("rm", help="delete an entry")
    remove.add_argument("ref", help="an id or a slug")
    remove.set_defaults(run=cmd_rm)

    search = commands.add_parser("search", help="full-text search across every repo")
    search.add_argument("words", nargs="+")
    search.add_argument(
        "--any", action="store_true", help="match any word instead of all"
    )
    search.add_argument("--scope", help="restrict to here, everywhere, or a repo name")
    search.add_argument("--limit", type=int, default=10)
    search.set_defaults(run=cmd_search)

    index = commands.add_parser("index", help="print what a session start would see")
    index.add_argument(
        "--repo", help="a repo name, or everywhere; current folder's repo by default"
    )
    index.add_argument(
        "--budget",
        type=int,
        help=f"maximum UTF-16 code units (default {INDEX_BUDGET})",
    )
    index.set_defaults(run=cmd_index)

    sql = commands.add_parser("sql", help="run a read-only SQLite query")
    sql.add_argument("query")
    sql.set_defaults(run=cmd_sql)

    importer = commands.add_parser(
        "import", help="idempotently import vendor memory files or exported JSON"
    )
    importer.add_argument(
        "--dry-run", action="store_true", help="report planned actions without writing"
    )
    importer.add_argument(
        "--source",
        choices=("all", "claude", "antigravity"),
        default="all",
        help="vendor source to sweep when --from is omitted (default: all)",
    )
    importer.add_argument(
        "--from",
        dest="source_path",
        help="explicit JSON file, Markdown file, directory, or - for JSON on stdin",
    )
    importer.add_argument(
        "--scope",
        help="default scope for --from imports (default: everywhere)",
    )
    importer.add_argument(
        "--no-archive",
        action="store_true",
        help="leave imported Markdown files in place instead of moving to archive/",
    )
    importer.set_defaults(run=cmd_import)

    backup = commands.add_parser("backup", help="snapshot the database")
    backup.add_argument(
        "--if-due", action="store_true", help="only if the newest is over a day old"
    )
    backup.set_defaults(run=cmd_backup)

    hook = commands.add_parser(
        "hook", help="SessionStart hook adapter; reads harness JSON on stdin"
    )
    hook.add_argument(
        "--format",
        choices=("auto", "text", "antigravity", "agy"),
        default="auto",
        help="output format (default: auto-detect from stdin JSON)",
    )
    hook.set_defaults(run=cmd_hook)

    return parser


def _use_utf8() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def main(argv: Sequence[str] | None = None) -> int:
    _use_utf8()
    try:
        args = build_parser().parse_args(argv)
        return args.run(args)
    except MemError as error:
        print(f"mem: {error}", file=sys.stderr)
        return 2
    except sqlite3.Error as error:
        print(f"mem: database error: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"mem: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
