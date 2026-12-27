"""Cursor: ~/.cursor/projects/<folder-slug>/agent-transcripts/<id>/<id>.jsonl"""

from __future__ import annotations

from pathlib import Path

from onememory.ingest.base import (
    Ingestor,
    Parsed,
    clean_user_text,
    iter_json_lines,
    mtime_iso,
    text_parts,
)
from onememory.paths import folder_key, home, resolve_slug

NO_FOLDER_SLUGS = {"empty-window"}


class CursorIngestor(Ingestor):
    tool = "cursor"

    def __init__(self) -> None:
        self._slug_paths: dict[str, str | None] = {}

    def roots(self) -> list[Path]:
        return [home() / ".cursor" / "projects"]

    def files(self) -> list[Path]:
        root = self.roots()[0]
        if not root.exists():
            return []
        out = []
        for f in root.glob("*/agent-transcripts/**/*.jsonl"):
            parent = f.parent
            # main chats only: <id>.jsonl directly in agent-transcripts or in <id>/<id>.jsonl
            if parent.name == "agent-transcripts" or parent.name == f.stem:
                out.append(f)
        return sorted(out)

    def _project_slug(self, path: Path) -> str:
        parts = path.parts
        # Use the last occurrence in case a parent folder is named "agent-transcripts".
        i = len(parts) - 1 - parts[::-1].index("agent-transcripts")
        return parts[i - 1]

    def owns_path(self, path: Path) -> bool:
        parts = path.parts
        if path.suffix != ".jsonl" or "agent-transcripts" not in parts:
            return False
        return path.parent.name == "agent-transcripts" or path.parent.name == path.stem

    def parse(self, path: Path, lines: list[str], session_row) -> Parsed:
        p = Parsed(session_external_id=path.stem)
        if session_row is None:
            slug = self._project_slug(path)
            if slug in NO_FOLDER_SLUGS:
                # chats with no folder open: each one is its own topic until linked
                slug = None
            elif slug not in self._slug_paths:
                self._slug_paths[slug] = resolve_slug(slug)
            if slug:
                p.folder_path = self._slug_paths[slug]
                p.folder_key = folder_key(p.folder_path or slug)
        ts = mtime_iso(path)
        for d in iter_json_lines(lines):
            role = d.get("role")
            if role not in ("user", "assistant"):
                continue
            text = text_parts((d.get("message") or {}).get("content"), accept=("text",))
            if role == "user":
                text = clean_user_text(text)
            if text.strip():
                p.messages.append((role, text, ts))
        return p
