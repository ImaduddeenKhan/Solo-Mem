"""Shared pieces for connecting a tool: MCP registration + a rules block."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from onememory.instructions import END, START, rules_block

SERVER_NAME = "onememory"


def server_command() -> tuple[str, list[str]]:
    """Absolute python path, so it works no matter what PATH the tool launches with."""
    return sys.executable, ["-m", "onememory", "serve"]


@dataclass
class Change:
    path: Path
    action: str  # "added" | "updated" | "unchanged" | "removed" | "skipped: <why>"

    def __str__(self) -> str:
        return f"{self.action:<10} {self.path}"


def backup(path: Path) -> None:
    bak = path.with_name(path.name + ".onememory.bak")
    if path.exists() and not bak.exists():
        shutil.copy2(path, bak)


def write_text(path: Path, text: str, dry_run: bool) -> None:
    if dry_run:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    backup(path)
    fd, tmp_name = tempfile.mkstemp(prefix=".onememory-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# ------------------------------------------------------------------ JSON "mcpServers" configs
def json_mcp_install(path: Path, entry: dict, dry_run: bool, key: str = "mcpServers") -> Change:
    data: dict = {}
    if path.exists():
        raw = path.read_text(encoding="utf-8").strip()
        if raw:
            try:
                loaded = json.loads(raw)
            except json.JSONDecodeError:
                return Change(path, "skipped: not valid JSON, edit it by hand")
            if not isinstance(loaded, dict):
                return Change(path, "skipped: top-level JSON is not an object")
            data = loaded
    existing = data.get(key)
    if existing is None:
        servers = data[key] = {}
    elif isinstance(existing, dict):
        servers = existing
    else:
        return Change(path, f"skipped: '{key}' is not a JSON object")
    if servers.get(SERVER_NAME) == entry:
        return Change(path, "unchanged")
    action = "updated" if SERVER_NAME in servers else "added"
    servers[SERVER_NAME] = entry
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry_run)
    return Change(path, action)


def json_mcp_uninstall(path: Path, dry_run: bool, key: str = "mcpServers") -> Change:
    if not path.exists():
        return Change(path, "unchanged")
    try:
        raw = path.read_text(encoding="utf-8").strip()
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return Change(path, "skipped: not valid JSON")
    if not isinstance(data, dict) or not isinstance(data.get(key), dict):
        return Change(path, "unchanged")
    if SERVER_NAME not in data[key]:
        return Change(path, "unchanged")
    del data[key][SERVER_NAME]
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry_run)
    return Change(path, "removed")


def json_mcp_present(path: Path, key: str = "mcpServers") -> bool:
    try:
        return SERVER_NAME in json.loads(path.read_text(encoding="utf-8")).get(key, {})
    except (OSError, json.JSONDecodeError, AttributeError):
        return False


# ------------------------------------------------------------------ marked text blocks
def replace_block(text: str, block: str, start: str, end: str) -> str:
    """Insert or replace the text between start/end markers."""
    s_idx = text.find(start)
    e_idx = text.find(end, s_idx + len(start)) if s_idx != -1 else -1
    if s_idx != -1 and e_idx != -1:
        return text[:s_idx] + block + text[e_idx + len(end) :]
    sep = "" if not text or text.endswith("\n\n") else ("\n" if text.endswith("\n") else "\n\n")
    return text + sep + block + "\n"


def remove_block(text: str, start: str, end: str) -> str:
    s_idx = text.find(start)
    e_idx = text.find(end, s_idx + len(start)) if s_idx != -1 else -1
    if s_idx == -1 or e_idx == -1:
        return text
    before = text[:s_idx]
    after = text[e_idx + len(end) :]
    gap = "\n\n" if before.strip() and after.strip() else ""
    joined = before.rstrip("\n") + gap + after.lstrip("\n")
    return joined.rstrip("\n") + "\n" if joined.strip() else ""


def block_install(path: Path, block: str, start: str, end: str, dry_run: bool) -> Change:
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    new = replace_block(text, block, start, end)
    if new == text:
        return Change(path, "unchanged")
    action = "updated" if start in text else "added"
    write_text(path, new, dry_run)
    return Change(path, action)


def block_uninstall(path: Path, start: str, end: str, dry_run: bool) -> Change:
    if not path.exists():
        return Change(path, "unchanged")
    text = path.read_text(encoding="utf-8")
    new = remove_block(text, start, end)
    if new == text:
        return Change(path, "unchanged")
    if not new.strip():
        if not dry_run:
            path.unlink()
    else:
        write_text(path, new, dry_run)
    return Change(path, "removed")


def rules_install(path: Path, dry_run: bool) -> Change:
    return block_install(path, rules_block(), START, END, dry_run)


def rules_uninstall(path: Path, dry_run: bool) -> Change:
    return block_uninstall(path, START, END, dry_run)


def rules_present(path: Path) -> bool:
    try:
        return START in path.read_text(encoding="utf-8")
    except OSError:
        return False


# ------------------------------------------------------------------ installer interface
class Installer:
    tool = "base"
    name = "Base"

    def mcp_path(self) -> Path:
        raise NotImplementedError

    def rules_path(self) -> Path | None:
        return None

    def entry(self) -> dict:
        cmd, args = server_command()
        return {"command": cmd, "args": args, "env": {"ONEMEMORY_CLIENT": self.tool}}

    def install(self, dry_run: bool = False) -> list[Change]:
        changes = [json_mcp_install(self.mcp_path(), self.entry(), dry_run)]
        rp = self.rules_path()
        if rp:
            changes.append(rules_install(rp, dry_run))
        return changes

    def uninstall(self, dry_run: bool = False, keep_rules: bool = False) -> list[Change]:
        changes = [json_mcp_uninstall(self.mcp_path(), dry_run)]
        rp = self.rules_path()
        if rp and not keep_rules:
            changes.append(rules_uninstall(rp, dry_run))
        return changes

    def status(self) -> dict:
        rp = self.rules_path()
        return {
            "mcp": json_mcp_present(self.mcp_path()),
            "rules": rules_present(rp) if rp else None,
        }

    def notes(self) -> str | None:
        return None
