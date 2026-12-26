#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Normalize AI platform exports into grouped Markdown, AGENTS.md starters, and JSONL.

Reads a directory (or single .zip/.json) from a Claude or ChatGPT data export,
separates substantive work from throwaway banter via deterministic rules plus a
user-owned curation.json file, and emits byte-identical output across re-runs.

    python3 skills/migrating-ai-platforms/migrate.py ./claude-export --out ./migrated
    ./skills/migrating-ai-platforms/migrate.py ./claude-export --out ./migrated
"""

from __future__ import annotations

import argparse
import dataclasses as dc
import datetime as dt
import json
import os
import re
import sys
import zipfile
from pathlib import Path

DEFAULT_CURATION = {
    "keep_ids": [],
    "drop_ids": [],
    "drop_patterns": [
        r"^(good night|hi|hello|test|testing)$",
        r"^checking account credits",
        r"^memory setting location$",
    ],
    "project_aliases": {},
    "group_overrides": {},
    "topic_rules": [],
}

SECRET_RE = re.compile(
    r"(-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|gh[pousr]_[A-Za-z0-9_]{20,}"
    r"|sk-[A-Za-z0-9_-]{20,}"
    r"|AKIA[0-9A-Z]{16})"
)


@dc.dataclass(frozen=True)
class DocFile:
    filename: str
    content: str


@dc.dataclass
class ProjectRecord:
    source_id: str
    uuid: str
    name: str
    slug: str
    description: str
    instructions: str
    memory_text: str
    updated_at: str
    docs: list[DocFile] = dc.field(default_factory=list)
    notes: list[DocFile] = dc.field(default_factory=list)


@dc.dataclass(frozen=True)
class ThreadRecord:
    source_id: str
    title: str
    created_at: str
    updated_at: str
    msg_count: int
    char_count: int
    opening: str
    closing: str
    summary: str
    project_uuid: str


@dc.dataclass(frozen=True)
class MemoryCandidate:
    source_id: str
    slug: str
    scope: str
    mem_type: str
    title: str
    hook: str
    body: str
    updated_at: str


@dc.dataclass
class ExportBundle:
    projects: dict[str, ProjectRecord] = dc.field(default_factory=dict)
    threads: list[ThreadRecord] = dc.field(default_factory=list)
    memory_files: dict[str, tuple[str, str]] = dc.field(default_factory=dict)
    global_memories: list[str] = dc.field(default_factory=list)
    routines: list[dict] = dc.field(default_factory=list)


def slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return cleaned[:64] or "untitled"


def clean_inline(text: str, limit: int = 240) -> str:
    flat = re.sub(r"\s+", " ", (text or "").strip())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "…"


def escape_cell(text: str, limit: int = 80) -> str:
    return clean_inline(text, limit).replace("|", "\\|")


def sanitize_relpath(raw_path: str) -> Path | None:
    parts = [
        p
        for p in Path(raw_path.replace("\\", "/")).parts
        if p not in ("", "/", ".", "..")
    ]
    if not parts:
        return None
    return Path(*parts)


def safe_join(base_dir: Path, raw_path: str) -> Path | None:
    rel = sanitize_relpath(raw_path)
    if rel is None:
        return None
    base_resolved = base_dir.resolve()
    candidate = (base_resolved / rel).resolve()
    if not candidate.is_relative_to(base_resolved):
        return None
    return candidate


def validate_paths(input_path: Path, out_dir: Path):
    in_res = input_path.resolve()
    out_res = out_dir.resolve()
    if in_res == out_res or in_res.is_relative_to(out_res):
        raise ValueError(f"--out ({out_dir}) must not contain input ({input_path})")
    if input_path.is_dir() and out_res.is_relative_to(in_res):
        raise ValueError(
            f"--out ({out_dir}) must not lie inside input directory ({input_path})"
        )


def iso_from_epoch(val: float | None) -> str:
    if not val:
        return "1970-01-01T00:00:00Z"
    ts = dt.datetime.fromtimestamp(float(val), tz=dt.UTC)
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def is_ignored_json_name(rel_name: str) -> bool:
    base = rel_name.rsplit("/", 1)[-1]
    return base == "curation.json" or base.startswith("._")


def decode_json_bytes(raw: bytes, label: str):
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"migrate.py: skipping unreadable JSON {label}: {exc}", file=sys.stderr)
        return None


def iter_zip_json(zpath: Path):
    with zipfile.ZipFile(zpath) as zf:
        for name in sorted(zf.namelist()):
            if name.endswith(".json") and not is_ignored_json_name(name):
                parsed = decode_json_bytes(zf.read(name), f"{zpath.name}:{name}")
                if parsed is not None:
                    yield name, parsed


def iter_json_blobs(input_path: Path):
    if input_path.is_file():
        if input_path.suffix == ".zip" and zipfile.is_zipfile(input_path):
            yield from iter_zip_json(input_path)
        elif input_path.suffix == ".json" and not is_ignored_json_name(input_path.name):
            rel = f"{input_path.parent.name}/{input_path.name}"
            parsed = decode_json_bytes(input_path.read_bytes(), str(input_path))
            if parsed is not None:
                yield rel, parsed
        return

    for zpath in sorted(input_path.glob("*.zip")):
        if zipfile.is_zipfile(zpath):
            yield from iter_zip_json(zpath)
    for jpath in sorted(input_path.rglob("*.json")):
        rel = jpath.relative_to(input_path).as_posix()
        if not is_ignored_json_name(rel):
            parsed = decode_json_bytes(jpath.read_bytes(), rel)
            if parsed is not None:
                yield rel, parsed


def normalize_doc_list(raw_docs: list[dict]) -> list[DocFile]:
    docs: list[DocFile] = []
    for idx, d in enumerate(raw_docs):
        raw_name = (d.get("filename") or "").strip()
        body = d.get("content") or ""
        if not raw_name and not body.strip():
            continue
        rel = sanitize_relpath(raw_name or f"doc-{idx + 1}.md")
        if rel is not None:
            docs.append(DocFile(rel.as_posix(), body))
    return docs


def parse_claude_project(raw: dict, aliases: dict[str, str]) -> ProjectRecord | None:
    name = (raw.get("name") or "").strip()
    desc = (raw.get("description") or "").strip()
    prompt = (raw.get("prompt_template") or "").strip()
    docs = normalize_doc_list(raw.get("docs") or [])
    if not (name or desc or prompt or docs):
        return None
    canonical = aliases.get(name.lower(), name or f"project-{raw['uuid'][:8]}")
    return ProjectRecord(
        source_id=f"claude:proj:{raw['uuid']}",
        uuid=raw["uuid"],
        name=canonical,
        slug=slugify(canonical),
        description=desc,
        instructions=prompt,
        memory_text="",
        updated_at=raw.get("updated_at") or raw.get("created_at") or "",
        docs=docs,
    )


def summarize_messages(messages: list[tuple[str, str]]) -> tuple[int, str, str]:
    chars = sum(len(text) for _, text in messages)
    humans = [text for role, text in messages if role == "human" and text.strip()]
    replies = [text for role, text in messages if role != "human" and text.strip()]
    opening = clean_inline(humans[0], 260) if humans else ""
    closing = clean_inline(replies[-1], 260) if replies else ""
    return chars, opening, closing


def parse_claude_conversation(raw: dict) -> ThreadRecord:
    msgs = [
        (m.get("sender") or "unknown", (m.get("text") or "").strip())
        for m in (raw.get("chat_messages") or [])
    ]
    non_empty = [(r, t) for r, t in msgs if t]
    chars, opening, closing = summarize_messages(non_empty)
    return ThreadRecord(
        source_id=f"claude:conv:{raw['uuid']}",
        title=(raw.get("name") or "").strip() or "(untitled)",
        created_at=raw.get("created_at") or "",
        updated_at=raw.get("updated_at") or raw.get("created_at") or "",
        msg_count=len(msgs),
        char_count=chars,
        opening=opening,
        closing=closing,
        summary=clean_inline(raw.get("summary") or "", 260),
        project_uuid=raw.get("project_uuid") or "",
    )


def extract_chatgpt_messages(mapping: dict) -> list[tuple[str, str]]:
    collected: list[tuple[float, str, str]] = []
    for node in mapping.values():
        msg = node.get("message") or {}
        role = (msg.get("author") or {}).get("role") or ""
        if role not in ("user", "assistant"):
            continue
        parts = (msg.get("content") or {}).get("parts") or []
        text = "\n".join(p for p in parts if isinstance(p, str)).strip()
        if text:
            ts = float(msg.get("create_time") or 0.0)
            collected.append((ts, "human" if role == "user" else "assistant", text))
    collected.sort(key=lambda item: item[0])
    return [(role, text) for _, role, text in collected]


def parse_chatgpt_conversation(raw: dict) -> ThreadRecord:
    cid = raw.get("conversation_id") or raw.get("id") or slugify(raw.get("title") or "")
    msgs = extract_chatgpt_messages(raw.get("mapping") or {})
    chars, opening, closing = summarize_messages(msgs)
    created = iso_from_epoch(raw.get("create_time"))
    updated = iso_from_epoch(raw.get("update_time") or raw.get("create_time"))
    return ThreadRecord(
        source_id=f"chatgpt:conv:{cid}",
        title=(raw.get("title") or "").strip() or "(untitled)",
        created_at=created,
        updated_at=updated,
        msg_count=len(msgs),
        char_count=chars,
        opening=opening,
        closing=closing,
        summary="",
        project_uuid="",
    )


def build_channel_thread(
    cid: str, root: str, label: str, cmsgs: list[dict]
) -> ThreadRecord:
    ordered = sorted(cmsgs, key=lambda m: m.get("created_at") or "")
    pairs = [
        ("human" if m.get("author_account_uuid") else "assistant", m["text"].strip())
        for m in ordered
    ]
    chars, opening, closing = summarize_messages(pairs)
    snippet = clean_inline(opening or ordered[0]["text"], 64)
    return ThreadRecord(
        source_id=f"claude:channel:{cid}:{root}",
        title=f"[{label}] {snippet}",
        created_at=ordered[0].get("created_at") or "",
        updated_at=ordered[-1].get("created_at") or "",
        msg_count=len(pairs),
        char_count=chars,
        opening=opening,
        closing=closing,
        summary=f"Channel thread in {label}",
        project_uuid=f"channel:{slugify(label)}",
    )


def resolve_reply_root(mid: str, parents: dict[str, str]) -> str:
    seen: set[str] = set()
    cur = mid
    while cur in parents and parents[cur] and cur not in seen:
        seen.add(cur)
        cur = parents[cur]
    return cur


def dedupe_channel_messages(messages: list[dict]) -> list[dict]:
    by_id: dict[str, dict] = {}
    for idx, msg in enumerate(messages):
        key = (
            msg.get("message_id")
            or f"{msg.get('channel_id')}:{msg.get('created_at')}:{idx}"
        )
        prev = by_id.get(key)
        cur_ts = msg.get("edited_at") or msg.get("created_at") or ""
        prev_ts = (
            (prev.get("edited_at") or prev.get("created_at") or "") if prev else ""
        )
        if prev is None or cur_ts >= prev_ts:
            by_id[key] = msg
    return list(by_id.values())


def parse_channel_threads(
    channels: list[dict], messages: list[dict]
) -> list[ThreadRecord]:
    names = {
        ch["channel_id"]: ((ch.get("content") or {}).get("name") or "").strip()
        for ch in channels
        if ch.get("channel_id")
    }
    unique_msgs = dedupe_channel_messages(messages)
    parents = {
        m["message_id"]: (
            m.get("thread_root_message_id") or m.get("in_reply_to_message_id") or ""
        )
        for m in unique_msgs
        if m.get("message_id")
    }
    grouped: dict[tuple[str, str], list[dict]] = {}
    last_tl: dict[str, tuple[str, str]] = {}
    for msg in sorted(unique_msgs, key=lambda m: m.get("created_at") or ""):
        cid = msg.get("channel_id")
        mid = msg.get("message_id") or msg.get("created_at") or "msg"
        if not cid:
            continue
        root = resolve_reply_root(mid, parents)
        created = msg.get("created_at") or ""
        if root == mid and not msg.get("author_routine_id"):
            prev_root, prev_hour = last_tl.get(cid, ("", ""))
            if prev_root and created[:13] == prev_hour:
                root = prev_root
                parents[mid] = prev_root
            else:
                last_tl[cid] = (mid, created[:13])
        if (msg.get("text") or "").strip():
            grouped.setdefault((cid, root), []).append(msg)
    return [
        build_channel_thread(cid, root, names.get(cid) or cid, cmsgs)
        for (cid, root), cmsgs in sorted(grouped.items())
        if any(m.get("author_account_uuid") for m in cmsgs)
    ]


def is_project_blob(name: str, data: dict) -> bool:
    parts = name.split("/")
    in_folder = len(parts) >= 2 and "projects" in parts[:-1]
    has_keys = "prompt_template" in data and "docs" in data
    return "uuid" in data and (in_folder or has_keys)


def is_memory_blob(name: str, data: dict) -> bool:
    parts = name.split("/")
    in_folder = len(parts) >= 2 and "memories" in parts[:-1]
    has_keys = "memory_files" in data or "conversations_memory" in data
    return in_folder or has_keys


def record_memory_files(bundle: ExportBundle, items: list):
    for mf in items:
        if not (isinstance(mf, dict) and mf.get("path") and mf.get("content")):
            continue
        path = mf["path"]
        updated = mf.get("updated_at") or ""
        prev = bundle.memory_files.get(path)
        if prev is None or updated >= prev[1]:
            bundle.memory_files[path] = (mf["content"], updated)


def ingest_blob(
    name: str, data, bundle: ExportBundle, aliases: dict[str, str], cloud: dict
):
    if isinstance(data, dict) and is_project_blob(name, data):
        proj = parse_claude_project(data, aliases)
        if proj:
            prev = bundle.projects.get(proj.uuid)
            if prev is None or proj.updated_at >= prev.updated_at:
                bundle.projects[proj.uuid] = proj
    elif isinstance(data, dict) and is_memory_blob(name, data):
        gm = (data.get("conversations_memory") or "").strip()
        if gm and gm not in bundle.global_memories:
            bundle.global_memories.append(gm)
        cloud.setdefault("project_memories", {}).update(
            data.get("project_memories") or {}
        )
        record_memory_files(bundle, data.get("memory_files") or [])
    elif isinstance(data, list) and data and isinstance(data[0], dict):
        if "chat_messages" in data[0]:
            bundle.threads.extend(parse_claude_conversation(item) for item in data)
        elif "mapping" in data[0]:
            bundle.threads.extend(parse_chatgpt_conversation(item) for item in data)
    elif isinstance(data, dict) and isinstance(data.get("claude_code_cloud"), list):
        payload = data["claude_code_cloud"]
        if name.endswith("channels.json"):
            cloud.setdefault("channels", []).extend(payload)
        elif name.endswith("messages.json"):
            cloud.setdefault("messages", []).extend(payload)
        elif name.endswith("routines.json"):
            bundle.routines.extend(r for r in payload if isinstance(r, dict))


def attach_project_memories(bundle: ExportBundle, project_memories: dict[str, str]):
    for puuid, text in project_memories.items():
        if puuid in bundle.projects and text.strip():
            bundle.projects[puuid].memory_text = text.strip()
    for path, (content, _) in sorted(bundle.memory_files.items()):
        m = re.match(r"^/projects/([^/]+)/(.+)$", path)
        if m and m.group(1) in bundle.projects:
            rel = sanitize_relpath(m.group(2))
            if rel is not None:
                bundle.projects[m.group(1)].notes.append(
                    DocFile(rel.as_posix(), content)
                )


def dedupe_doc_list(docs: list[DocFile]) -> list[DocFile]:
    by_name = {d.filename: d for d in docs}
    return [by_name[k] for k in sorted(by_name)]


def merge_projects_by_slug(
    projects: dict[str, ProjectRecord],
) -> dict[str, ProjectRecord]:
    merged: dict[str, ProjectRecord] = {}
    for proj in sorted(projects.values(), key=lambda p: (p.slug, p.updated_at, p.uuid)):
        if proj.slug not in merged:
            proj.docs = dedupe_doc_list(proj.docs)
            proj.notes = dedupe_doc_list(proj.notes)
            merged[proj.slug] = proj
            continue
        target = merged[proj.slug]
        for field in ("description", "instructions", "memory_text"):
            cur, new = getattr(target, field), getattr(proj, field)
            if new and new not in cur:
                setattr(target, field, f"{cur}\n\n{new}".strip() if cur else new)
        target.docs = dedupe_doc_list([*target.docs, *proj.docs])
        target.notes = dedupe_doc_list([*target.notes, *proj.notes])
        target.updated_at = max(target.updated_at, proj.updated_at)
    return merged


def load_export(input_path: Path, aliases: dict[str, str]) -> ExportBundle:
    bundle = ExportBundle()
    cloud: dict = {}
    for name, data in iter_json_blobs(input_path):
        ingest_blob(name, data, bundle, aliases, cloud)
    attach_project_memories(bundle, cloud.get("project_memories") or {})
    if cloud.get("channels") and cloud.get("messages"):
        bundle.threads.extend(
            parse_channel_threads(cloud["channels"], cloud["messages"])
        )
    return bundle


def load_curation(out_dir: Path) -> dict:
    curation_path = out_dir / "curation.json"
    if not curation_path.exists():
        out_dir.mkdir(parents=True, exist_ok=True)
        curation_path.write_text(
            json.dumps(DEFAULT_CURATION, indent=2) + "\n", encoding="utf-8"
        )
        return dict(DEFAULT_CURATION)
    loaded = json.loads(curation_path.read_text(encoding="utf-8"))
    merged = dict(DEFAULT_CURATION)
    merged.update(loaded)
    return merged


def drop_reason(
    thread: ThreadRecord,
    keep_ids: set[str],
    drop_ids: set[str],
    patterns: list[re.Pattern[str]],
    min_chars: int,
    trivial_max_msgs: int,
) -> str | None:
    if thread.source_id in keep_ids:
        return None
    if thread.source_id in drop_ids:
        return "manual-drop"
    if thread.msg_count == 0 or thread.char_count == 0:
        return "empty"
    if thread.msg_count <= trivial_max_msgs and thread.char_count < min_chars:
        return f"trivial (<{min_chars} chars, <={trivial_max_msgs} msgs)"
    for pat in patterns:
        if pat.search(thread.title):
            return f"pattern:{pat.pattern}"
    return None


def assign_thread_group(
    thread: ThreadRecord,
    projects_by_uuid: dict[str, ProjectRecord],
    overrides: dict[str, str],
    rules: list[dict],
) -> str:
    if thread.source_id in overrides:
        return slugify(overrides[thread.source_id])
    if thread.project_uuid.startswith("channel:"):
        chan_slug = slugify(thread.project_uuid.split(":", 1)[1])
        if chan_slug != "claude":
            return chan_slug
    if thread.project_uuid in projects_by_uuid:
        return projects_by_uuid[thread.project_uuid].slug
    title_l = thread.title.lower()
    lead_l = f"{thread.summary} {thread.opening}".lower()
    best_group, best_score = "general", 0
    for rule in rules:
        kws = [k.lower() for k in rule.get("keywords") or []]
        score = sum(3 for k in kws if k in title_l) + sum(1 for k in kws if k in lead_l)
        if score > best_score:
            best_group, best_score = slugify(rule["group"]), score
    return best_group


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---\n"):
        return {}, text.strip()
    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, text.strip()
    meta: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, text[end + 5 :].strip()


def classify_memory_path(path: str, slug_by_uuid: dict[str, str]) -> tuple[str, str]:
    if path.startswith("/people/") or "/people/" in path:
        return "everywhere", "user"
    if path.endswith(("preferences.md", "ways-of-working.md")):
        return "everywhere", "feedback"
    if path.endswith("profile.md"):
        return "everywhere", "user"
    m = re.match(r"^/projects/([^/]+)/", path)
    if m:
        return slug_by_uuid.get(m.group(1), "everywhere"), "project"
    if path.startswith("/areas/"):
        return "everywhere", "project"
    return "everywhere", "reference"


def build_memory_candidates(
    bundle: ExportBundle, slug_by_uuid: dict[str, str]
) -> list[MemoryCandidate]:
    by_key: dict[tuple[str, str], MemoryCandidate] = {}
    for path, (content, updated_at) in sorted(bundle.memory_files.items()):
        rel = sanitize_relpath(path)
        if rel is None or rel.name == "index.md" or SECRET_RE.search(content):
            continue
        meta, body = parse_frontmatter(content)
        if len(body) < 40:
            continue
        scope, mtype = classify_memory_path(path, slug_by_uuid)
        stem = rel.stem
        raw_title = meta.get("name") or stem.replace("-", " ")
        title = clean_inline(
            f"{scope}: {raw_title}" if scope != "everywhere" else raw_title, 76
        )
        hook = clean_inline(meta.get("description") or body.splitlines()[0], 140)
        slug = slugify(f"{scope}-{stem}" if scope != "everywhere" else stem)
        cand = MemoryCandidate(
            source_id=f"claude:memfile:/{rel.as_posix()}",
            slug=slug,
            scope=scope,
            mem_type=mtype,
            title=title,
            hook=hook,
            body=body,
            updated_at=updated_at,
        )
        prev = by_key.get((scope, slug))
        if prev is None or cand.updated_at >= prev.updated_at:
            by_key[(scope, slug)] = cand
    return [by_key[k] for k in sorted(by_key)]


def render_project_agents_md(proj: ProjectRecord) -> str:
    lines = [f"# {proj.name}", ""]
    if proj.description:
        lines.extend([proj.description, ""])
    if proj.instructions:
        lines.extend(["## Instructions", "", proj.instructions, ""])
    if proj.memory_text:
        lines.extend(["## Project Context", "", proj.memory_text, ""])
    if proj.docs or proj.notes:
        lines.extend(["## Reference Files", ""])
        for doc in sorted(proj.docs, key=lambda d: d.filename):
            lines.append(f"- `knowledge/{doc.filename}`")
        for note in sorted(proj.notes, key=lambda d: d.filename):
            lines.append(f"- `notes/{note.filename}`")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_projects(out_dir: Path, merged_projects: dict[str, ProjectRecord]):
    for slug, proj in sorted(merged_projects.items()):
        pdir = safe_join(out_dir / "projects", slugify(slug))
        if pdir is None:
            continue
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "AGENTS.md").write_text(
            render_project_agents_md(proj), encoding="utf-8"
        )
        for doc in proj.docs:
            dest = safe_join(pdir / "knowledge", doc.filename)
            if dest is not None:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(doc.content.rstrip() + "\n", encoding="utf-8")
        for note in proj.notes:
            dest = safe_join(pdir / "notes", note.filename)
            if dest is not None:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(note.content.rstrip() + "\n", encoding="utf-8")


def write_groups(out_dir: Path, grouped: dict[str, list[ThreadRecord]]):
    gdir = out_dir / "groups"
    gdir.mkdir(parents=True, exist_ok=True)
    for group, items in sorted(grouped.items()):
        safe_group = slugify(group)
        dest = safe_join(gdir, f"{safe_group}.md")
        if dest is None:
            continue
        ordered = sorted(items, key=lambda t: (t.created_at, t.source_id), reverse=True)
        lines = [f"# Group: {safe_group} ({len(ordered)} threads)", ""]
        for t in ordered:
            date_s = t.created_at[:10] or "unknown"
            lines.append(f"## {date_s} — {t.title}")
            lines.append("")
            lines.append(
                f"- **Source:** `{t.source_id}` · **Messages:** {t.msg_count} · **Chars:** {t.char_count}"
            )
            if t.summary:
                lines.append(f"- **Summary:** {t.summary}")
            if t.opening:
                lines.append(f"- **Prompt:** {t.opening}")
            if t.closing:
                lines.append(f"- **Last reply:** {t.closing}")
            lines.append("")
        dest.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def write_dropped(out_dir: Path, dropped: list[tuple[ThreadRecord, str]]):
    ordered = sorted(
        dropped, key=lambda x: (x[0].created_at, x[0].source_id), reverse=True
    )
    lines = [
        f"# Dropped Threads ({len(ordered)})",
        "",
        "Add a `source_id` to `keep_ids` in `curation.json` and re-run to rescue it.",
        "",
        "| Date | Source ID | Msgs | Chars | Reason | Title |",
        "|---|---|---:|---:|---|---|",
    ]
    for t, reason in ordered:
        title = escape_cell(t.title, 80)
        rcell = escape_cell(reason, 60)
        lines.append(
            f"| {t.created_at[:10]} | `{t.source_id}` | {t.msg_count} | {t.char_count} | {rcell} | {title} |"
        )
    (out_dir / "dropped.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_memories_and_routines(
    out_dir: Path,
    bundle: ExportBundle,
    candidates: list[MemoryCandidate],
):
    if bundle.global_memories:
        (out_dir / "global-memory.md").write_text(
            "\n\n---\n\n".join(bundle.global_memories) + "\n", encoding="utf-8"
        )
    for path, (content, _) in sorted(bundle.memory_files.items()):
        dest = safe_join(out_dir / "memory-files", path)
        if dest is not None:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content.rstrip() + "\n", encoding="utf-8")
    jsonl_lines = [json.dumps(dc.asdict(c), sort_keys=True) for c in candidates]
    (out_dir / "memories.jsonl").write_text(
        ("\n".join(jsonl_lines) + "\n") if jsonl_lines else "", encoding="utf-8"
    )
    if bundle.routines:
        seen_routines: dict[str, dict] = {}
        for idx, r in enumerate(bundle.routines):
            rid = r.get("routine_id") or f"routine-{idx}"
            seen_routines[rid] = r
        lines = ["# Exported Routines", ""]
        for rid in sorted(seen_routines):
            r = seen_routines[rid]
            sched = (r.get("schedule") or {}).get("cron") or "manual"
            state = "enabled" if r.get("enabled") else "disabled"
            lines.append(f"## {r.get('name') or rid} ({state})")
            lines.append("")
            lines.append(f"- **Schedule:** `{sched}`")
            if r.get("prompt"):
                lines.append(f"- **Prompt:** {clean_inline(r['prompt'], 500)}")
            lines.append("")
        (out_dir / "routines.md").write_text(
            "\n".join(lines).rstrip() + "\n", encoding="utf-8"
        )


def write_index(
    out_dir: Path,
    grouped: dict[str, list[ThreadRecord]],
    dropped_count: int,
    merged_projects: dict[str, ProjectRecord],
    candidates: list[MemoryCandidate],
):
    kept_count = sum(len(v) for v in grouped.values())
    lines = [
        "# AI Platform Migration Index",
        "",
        f"- **Kept threads:** {kept_count}",
        f"- **Dropped threads:** {dropped_count} (see [dropped.md](dropped.md))",
        f"- **Projects scaffolded:** {len(merged_projects)}",
        f"- **Memory candidates:** {len(candidates)} (see `memories.jsonl`)",
        "",
        "## Conversation Groups",
        "",
        "| Group | Threads | Digest |",
        "|---|---:|---|",
    ]
    for grp, items in sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        safe_grp = slugify(grp)
        lines.append(
            f"| `{safe_grp}` | {len(items)} | [groups/{safe_grp}.md](groups/{safe_grp}.md) |"
        )
    if merged_projects:
        lines.extend(
            ["", "## Projects", "", "| Project | Slug | Starter |", "|---|---|---|"]
        )
        for slug, proj in sorted(merged_projects.items()):
            lines.append(
                f"| {escape_cell(proj.name, 60)} | `{slug}` | [projects/{slug}/AGENTS.md](projects/{slug}/AGENTS.md) |"
            )
    (out_dir / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def clean_generated_outputs(out_dir: Path):
    for sub in ("groups", "projects", "memory-files"):
        target = out_dir / sub
        if target.exists():
            for child in sorted(target.rglob("*"), reverse=True):
                if child.is_file():
                    child.unlink()
                elif child.is_dir():
                    child.rmdir()
    for fname in (
        "global-memory.md",
        "routines.md",
        "memories.jsonl",
        "dropped.md",
        "INDEX.md",
    ):
        fpath = out_dir / fname
        if fpath.is_file():
            fpath.unlink()


def dedupe_threads(threads: list[ThreadRecord]) -> list[ThreadRecord]:
    by_id: dict[str, ThreadRecord] = {}
    for thread in threads:
        prev = by_id.get(thread.source_id)
        if prev is None or thread.updated_at >= prev.updated_at:
            by_id[thread.source_id] = thread
    return [by_id[k] for k in sorted(by_id)]


def run_migration(
    input_path: Path, out_dir: Path, min_chars: int, trivial_max_msgs: int
):
    validate_paths(input_path, out_dir)
    curation = load_curation(out_dir)
    aliases = {k.lower(): v for k, v in (curation.get("project_aliases") or {}).items()}
    bundle = load_export(input_path, aliases)
    merged_projects = merge_projects_by_slug(bundle.projects)
    slug_by_uuid = {u: p.slug for u, p in bundle.projects.items()}
    keep_ids = set(curation.get("keep_ids") or [])
    drop_ids = set(curation.get("drop_ids") or [])
    patterns = [
        re.compile(p, re.IGNORECASE) for p in (curation.get("drop_patterns") or [])
    ]
    overrides = curation.get("group_overrides") or {}
    rules = curation.get("topic_rules") or []

    grouped: dict[str, list[ThreadRecord]] = {}
    dropped: list[tuple[ThreadRecord, str]] = []
    for thread in dedupe_threads(bundle.threads):
        reason = drop_reason(
            thread, keep_ids, drop_ids, patterns, min_chars, trivial_max_msgs
        )
        if reason:
            dropped.append((thread, reason))
        else:
            grp = assign_thread_group(thread, bundle.projects, overrides, rules)
            grouped.setdefault(grp, []).append(thread)

    candidates = build_memory_candidates(bundle, slug_by_uuid)
    clean_generated_outputs(out_dir)
    write_projects(out_dir, merged_projects)
    write_groups(out_dir, grouped)
    write_dropped(out_dir, dropped)
    write_memories_and_routines(out_dir, bundle, candidates)
    write_index(out_dir, grouped, len(dropped), merged_projects, candidates)
    kept_total = sum(len(v) for v in grouped.values())
    print(
        f"migrated: {kept_total} kept, {len(dropped)} dropped, "
        f"{len(grouped)} groups, {len(merged_projects)} projects, "
        f"{len(candidates)} memory candidates"
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "input", type=Path, help="Export directory, .zip archive, or .json file"
    )
    ap.add_argument("--out", type=Path, required=True, help="Output directory")
    ap.add_argument(
        "--min-chars",
        type=int,
        default=300,
        help="Drop <=trivial-max-msgs threads shorter than this (default: 300)",
    )
    ap.add_argument(
        "--trivial-max-msgs",
        type=int,
        default=2,
        help="Max messages for trivial length drop (default: 2)",
    )
    return ap.parse_args(argv)


def main():
    args = parse_args()
    if not args.input.exists():
        raise SystemExit(f"migrate.py: input path not found: {args.input}")
    try:
        validate_paths(args.input, args.out)
    except ValueError as exc:
        raise SystemExit(f"migrate.py: {exc}") from exc
    os.makedirs(args.out, exist_ok=True)
    run_migration(args.input, args.out, args.min_chars, args.trivial_max_msgs)


if __name__ == "__main__":
    main()
