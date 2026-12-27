"""Claude Code: ~/.claude/projects/<folder-slug>/<session-id>.jsonl"""

from __future__ import annotations

from pathlib import Path

from onememory.ingest.base import Ingestor, Parsed, clean_user_text, iter_json_lines, text_parts
from onememory.paths import folder_key, home


class ClaudeCodeIngestor(Ingestor):
    tool = "claude-code"

    def roots(self) -> list[Path]:
        return [home() / ".claude" / "projects"]

    def files(self) -> list[Path]:
        root = self.roots()[0]
        return sorted(root.glob("*/*.jsonl")) if root.exists() else []

    def owns_path(self, path: Path) -> bool:
        return path.suffix == ".jsonl" and path.parent.parent == self.roots()[0]

    def parse(self, path: Path, lines: list[str], session_row) -> Parsed:
        p = Parsed(session_external_id=path.stem)
        if session_row is None:
            p.folder_key = folder_key(path.parent.name)
        for d in iter_json_lines(lines):
            if d.get("type") == "summary" and d.get("summary"):
                p.title = d["summary"]
                continue
            if d.get("type") not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
                continue
            if d.get("cwd") and not p.folder_path:
                p.folder_path = d["cwd"]
                p.folder_key = folder_key(d["cwd"])
            msg = d.get("message") or {}
            text = text_parts(msg.get("content"), accept=("text",))
            role = msg.get("role") or d["type"]
            if role == "user":
                text = clean_user_text(text)
            if text.strip():
                p.messages.append((role, text, d.get("timestamp")))
        return p
