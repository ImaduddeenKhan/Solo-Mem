"""Shared logic for reading each tool's chat history into the memory store."""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from onememory.brief import clip
from onememory.paths import data_dir, folder_key
from onememory.redact import redact
from onememory.store import Store
from onememory.topics import topic_for_session

log = logging.getLogger("onememory")

CHUNK_CHARS = 1000
MAX_CHUNKS_PER_MESSAGE = 6
MAX_MESSAGE_CHARS = 20000

_QUERY = re.compile(r"<user_query>\s*(.*?)\s*</user_query>", re.S)
# Known wrapper blocks tools inject around user text (do NOT strip arbitrary HTML/JSX tags).
_NOISE_TAGS = (
    "environment_context",
    "system_reminder",
    "system-reminder",
    "user_instructions",
    "command_message",
    "command-message",
    "command-name",
    "local-command-stdout",
    "local-command-stderr",
    "local-command-caveat",
    "ide_opened_file",
    "ide_selection",
    "attached_files",
    "additional_data",
    "task-notification",
    "timestamp",
    "user_info",
    "open_and_recently_viewed_files",
    "cursor_commands",
    "git_status",
)
_NOISE_BLOCK = re.compile(r"<(" + "|".join(_NOISE_TAGS) + r")\b[^>]*>.*?</\1>", re.S | re.I)
_IMAGE_TAG = re.compile(r"</?image\b[^>]*>", re.I)
_NOISE_PREFIXES = (
    "# AGENTS.md instructions",
    "Caveat: The messages below were generated",
    "<command-name>",
    "<local-command",
)


_MY_REQUEST = "## My request:"
_FILES_HEADER = "# Files mentioned by the user:"


def clean_user_text(text: str) -> str:
    m = _QUERY.search(text)
    if m:
        return m.group(1).strip()
    text = _IMAGE_TAG.sub("", _NOISE_BLOCK.sub("", text)).strip()
    if _MY_REQUEST in text:  # Codex: "# Files mentioned ... ## My request: <the ask>"
        return text.split(_MY_REQUEST, 1)[1].strip()
    if text.startswith(_FILES_HEADER) or text.startswith(_NOISE_PREFIXES):
        return ""
    return text


def norm_ts(ts: str | None) -> str | None:
    """Store every timestamp as the same UTC ISO format so they sort correctly."""
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return ts
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def chunk(text: str) -> list[str]:
    text = text.strip()
    if len(text) <= CHUNK_CHARS:
        return [text] if text else []
    out, start = [], 0
    while start < len(text) and len(out) < MAX_CHUNKS_PER_MESSAGE:
        end = start + CHUNK_CHARS
        if end < len(text):
            cut = text.rfind("\n", start + CHUNK_CHARS // 2, end)
            end = cut if cut > 0 else end
        out.append(text[start:end].strip())
        start = end
    return [c for c in out if c]


def mtime_iso(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")


@dataclass
class Parsed:
    """What one read of a log file produced."""

    session_external_id: str | None = None
    folder_path: str | None = None
    folder_key: str | None = None
    title: str | None = None
    messages: list[tuple[str, str, str | None]] = field(default_factory=list)
    skip: bool = False  # e.g. a tool's internal sub-agent, not the user's chat


SKIPPED = "(skipped)"


def _ignored_keys() -> list[str]:
    """Load folder patterns from ~/.onememory/ignore (one folder path per line)."""
    ignore_file = data_dir() / "ignore"
    if not ignore_file.exists():
        return []
    keys = []
    try:
        for line in ignore_file.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            k = folder_key(stripped)
            if k:
                keys.append(k)
    except OSError:
        return []
    return keys


def is_ignored_folder(folder_path: str | None, fkey: str | None) -> bool:
    ignored = _ignored_keys()
    if not ignored:
        return False
    target = folder_key(folder_path) or fkey
    if not target:
        return False
    return any(target == k or target.startswith(k + "-") for k in ignored)


class Ingestor:
    tool = "base"
    whole_file = False  # True for formats that are rewritten instead of appended

    def roots(self) -> list[Path]:
        raise NotImplementedError

    def files(self) -> list[Path]:
        raise NotImplementedError

    def owns(self, path: Path) -> bool:
        resolved = path.resolve()
        return any(f.resolve() == resolved for f in self.files())

    def owns_path(self, path: Path) -> bool:
        """Fast check without globbing every file on disk."""
        return self.owns(path)

    def parse(self, path: Path, lines: list[str], session_row) -> Parsed:
        raise NotImplementedError

    def session_id(self, path: Path, parsed: Parsed) -> str:
        return f"{self.tool}:{parsed.session_external_id or path.stem}"

    # ------------------------------------------------------------------
    def ingest_all(self, store: Store) -> set[int]:
        touched: set[int] = set()
        for path in self.files():
            try:
                tid = self.ingest_file(store, path)
            except Exception as exc:
                log.warning("failed to read %s: %s", path, exc)
                continue
            if tid is not None:
                touched.add(tid)
        return touched

    def ingest_file(self, store: Store, path: Path) -> int | None:
        """Read whatever is new in `path`. Returns the topic id if anything was added."""
        key = str(path)
        try:
            st = path.stat()
        except OSError:
            return None
        state = store.ingest_state(key)
        if state and state["size"] == st.st_size and state["mtime"] == st.st_mtime:
            return None

        offset = state["offset"] if state else 0
        restart = self.whole_file or st.st_size < offset
        if restart:
            offset = 0

        with open(path, "rb") as fh:
            fh.seek(offset)
            data = fh.read()
        if self.whole_file:
            lines, consumed = [data.decode("utf-8", "replace")], len(data)
        else:
            consumed = data.rfind(b"\n") + 1
            lines = data[:consumed].decode("utf-8", "replace").splitlines()

        if state and state["session_id"] == SKIPPED and not restart:
            store.set_ingest_state(key, offset + consumed, st.st_size, st.st_mtime, SKIPPED)
            return None

        session_row = None
        if state and state["session_id"]:
            session_row = store.session(state["session_id"])

        parsed = self.parse(path, lines, session_row)
        if parsed.skip or is_ignored_folder(parsed.folder_path, parsed.folder_key):
            store.set_ingest_state(key, offset + consumed, st.st_size, st.st_mtime, SKIPPED)
            return None
        sid = session_row["id"] if session_row else self.session_id(path, parsed)

        if restart and store.session(sid):
            store.clear_session(sid)

        topic_id = self._save(store, sid, path, parsed)
        # If this read had no messages and no DB session exists yet (e.g. only
        # session_meta written so far), keep offset unchanged so the next append
        # re-reads metadata together with the first messages.
        next_offset = offset + consumed if (topic_id is not None or session_row is not None) else offset
        store.set_ingest_state(key, next_offset, st.st_size, st.st_mtime, sid if session_row or topic_id is not None else None)
        return topic_id

    def _save(self, store: Store, sid: str, path: Path, parsed: Parsed) -> int | None:
        file_ts = mtime_iso(path)
        msgs = [
            (r, redact(t)[:MAX_MESSAGE_CHARS], norm_ts(ts) or file_ts)
            for r, t, ts in parsed.messages
            if t.strip()
        ]
        row = store.session(sid)
        if row is None:
            if not msgs:
                return None
            first_user = next((t for r, t, _ in msgs if r == "user"), msgs[0][1])
            topic_id = topic_for_session(
                store,
                parsed.folder_key,
                parsed.folder_path,
                fallback_name=clip(parsed.title or first_user, 60),
                ts=msgs[0][2],
            )
            store.upsert_session(
                id=sid,
                tool=self.tool,
                topic_id=topic_id,
                folder_key=parsed.folder_key,
                folder_path=parsed.folder_path,
                title=clip(parsed.title or first_user, 120),
                started_at=msgs[0][2],
                updated_at=msgs[-1][2],
            )
        else:
            topic_id = store.resolve_topic(row["topic_id"])
            if parsed.title and not row["title"]:
                store.x("UPDATE sessions SET title=? WHERE id=?", (clip(parsed.title, 120), sid))
            if not msgs:
                return None
        updated = msgs[-1][2]
        store.add_messages(sid, msgs)
        store.x("UPDATE sessions SET updated_at=MAX(COALESCE(updated_at, ''), ?) WHERE id=?", (updated, sid))
        items = []
        for role, text, ts in msgs:
            for piece in chunk(text):
                items.append((topic_id, role, None, sid, piece, ts))
        store.add_chunks(items)
        if topic_id is not None:
            store.touch_topic(topic_id, updated)
        return topic_id


def iter_json_lines(lines: list[str]) -> Iterator[dict]:
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue


def text_parts(content, accept=("text", "input_text", "output_text")) -> str:
    """Join the plain-text parts of a message content (string or list of parts)."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    out = []
    for part in content:
        if isinstance(part, str):
            out.append(part)
        elif isinstance(part, dict) and part.get("type") in accept and isinstance(part.get("text"), str):
            out.append(part["text"])
    return "\n".join(out)


def env_path(var: str, default: Path) -> Path:
    v = os.environ.get(var)
    return Path(v) if v else default
