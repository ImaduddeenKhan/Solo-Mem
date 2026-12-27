"""Codex: ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl (+ archived_sessions)"""

from __future__ import annotations

from pathlib import Path

from onememory.ingest.base import Ingestor, Parsed, clean_user_text, iter_json_lines, text_parts
from onememory.paths import folder_key, home


class CodexIngestor(Ingestor):
    tool = "codex"

    def roots(self) -> list[Path]:
        base = home() / ".codex"
        return [base / "sessions", base / "archived_sessions"]

    def files(self) -> list[Path]:
        out: list[Path] = []
        for root in self.roots():
            if root.exists():
                out += root.rglob("*.jsonl")
        return sorted(out)

    def owns_path(self, path: Path) -> bool:
        return path.suffix == ".jsonl"

    def parse(self, path: Path, lines: list[str], session_row) -> Parsed:
        p = Parsed()
        for d in iter_json_lines(lines):
            kind = d.get("type")
            payload = d.get("payload") or {}
            if kind == "session_meta":
                source = payload.get("source")
                if isinstance(source, dict) and "subagent" in source:
                    p.skip = True  # e.g. Codex's approval reviewer ("guardian")
                    return p
                p.session_external_id = payload.get("id") or payload.get("session_id")
                if payload.get("cwd"):
                    p.folder_path = payload["cwd"]
                    p.folder_key = folder_key(payload["cwd"])
                continue
            if kind == "turn_context" and payload.get("cwd") and not p.folder_path and session_row is None:
                p.folder_path = payload["cwd"]
                p.folder_key = folder_key(payload["cwd"])
                continue
            if kind != "response_item" or payload.get("type") != "message":
                continue
            role = payload.get("role")
            if role not in ("user", "assistant"):
                continue
            text = text_parts(payload.get("content"))
            if role == "user":
                text = clean_user_text(text)
            if text.strip():
                p.messages.append((role, text, d.get("timestamp")))
        return p
