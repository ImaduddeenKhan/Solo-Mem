"""Gemini CLI: ~/.gemini/tmp/<sha256 of project folder>/chats/session-*.json

These files are rewritten as a whole, so each change re-reads the full session.
"""

from __future__ import annotations

import json
from pathlib import Path

from onememory.ingest.base import Ingestor, Parsed, clean_user_text, text_parts
from onememory.paths import home


class GeminiCliIngestor(Ingestor):
    tool = "gemini-cli"
    whole_file = True

    def roots(self) -> list[Path]:
        return [home() / ".gemini" / "tmp"]

    def files(self) -> list[Path]:
        root = self.roots()[0]
        return sorted(root.glob("*/chats/*.json")) if root.exists() else []

    def owns_path(self, path: Path) -> bool:
        return path.suffix == ".json" and path.parent.name == "chats"

    def parse(self, path: Path, lines: list[str], session_row) -> Parsed:
        try:
            data = json.loads(lines[0]) if lines else {}
        except json.JSONDecodeError:
            return Parsed()
        project_hash = data.get("projectHash") or path.parent.parent.name
        p = Parsed(
            session_external_id=data.get("sessionId") or path.stem,
            folder_key=f"gemini:{project_hash}",
        )
        for m in data.get("messages") or []:
            kind = m.get("type")
            role = "user" if kind == "user" else "assistant" if kind in ("gemini", "model") else None
            if role is None:
                continue
            content = m.get("content")
            text = content if isinstance(content, str) else text_parts(content)
            if role == "user":
                text = clean_user_text(text)
            if text.strip():
                p.messages.append((role, text, m.get("timestamp")))
        return p
