"""Locations on disk and helpers for turning folder paths into stable keys."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path


def home() -> Path:
    """User home. ONEMEMORY_HOME overrides it so tests never touch real agent configs."""
    override = os.environ.get("ONEMEMORY_HOME")
    return Path(override) if override else Path.home()


def data_dir() -> Path:
    override = os.environ.get("ONEMEMORY_DIR")
    d = Path(override) if override else home() / ".onememory"
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return data_dir() / "memory.db"


def appdata() -> Path:
    """Platform config directory (Windows AppData/Roaming, macOS Application Support, Linux ~/.config)."""
    if sys.platform == "darwin":
        return home() / "Library" / "Application Support"
    if sys.platform != "win32":
        if os.environ.get("ONEMEMORY_HOME"):
            return home() / ".config"
        return Path(os.environ.get("XDG_CONFIG_HOME", str(home() / ".config")))
    if os.environ.get("ONEMEMORY_HOME"):
        return home() / "AppData" / "Roaming"
    return Path(os.environ.get("APPDATA", str(home() / "AppData" / "Roaming")))


def localappdata() -> Path:
    """Platform local app-data directory."""
    if sys.platform == "darwin":
        return home() / "Library" / "Application Support"
    if sys.platform != "win32":
        if os.environ.get("ONEMEMORY_HOME"):
            return home() / ".local" / "share"
        return Path(os.environ.get("XDG_DATA_HOME", str(home() / ".local" / "share")))
    if os.environ.get("ONEMEMORY_HOME"):
        return home() / "AppData" / "Local"
    return Path(os.environ.get("LOCALAPPDATA", str(home() / "AppData" / "Local")))


_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def folder_key(path: str | os.PathLike | None) -> str | None:
    """Normalize a folder path (or a tool's slug of it) into one comparable key.

    Claude Code stores `c:\\Users\\me\\app` as `c--Users-me-app`, Cursor as
    `c-Users-me-app`. Lowercasing and collapsing every non-alphanumeric run to a
    single dash makes all of them `c-users-me-app`.
    """
    if not path:
        return None
    key = _NON_ALNUM.sub("-", str(path).lower()).strip("-")
    return key or None


def folder_name(path: str | None) -> str:
    if not path:
        return "untitled"
    return Path(str(path).rstrip("\\/")).name or str(path)


def resolve_slug(slug: str) -> str | None:
    """Turn a dash-joined slug like `c-Users-me-my-app` or `Users-me-my-app` back into a real folder.

    Dashes are ambiguous (they replace path separators, `_`, `-` and spaces), so walk the
    filesystem one level at a time and match directory names by their key.
    """
    target = folder_key(slug)
    if not target:
        return None
    parts = target.split("-")

    def walk(base: Path, remaining: str, depth: int) -> Path | None:
        if not remaining:
            return base
        if depth > 25:
            return None
        try:
            children = [c for c in base.iterdir() if c.is_dir()]
        except OSError:
            return None
        for child in children:
            k = folder_key(child.name)
            if not k:
                continue
            if remaining == k:
                return child
            if remaining.startswith(k + "-"):
                found = walk(child, remaining[len(k) + 1 :], depth + 1)
                if found:
                    return found
        return None

    # Windows drive-letter slug (e.g. "c-users-me-app")
    if len(parts[0]) == 1 and sys.platform == "win32":
        root = Path(parts[0].upper() + ":\\")
        if root.exists():
            found = walk(root, "-".join(parts[1:]), 0)
            return str(found) if found else None
        return None

    # POSIX root slug (e.g. "users-me-app" or "home-me-app")
    if sys.platform != "win32":
        root = Path("/")
        if root.exists():
            found = walk(root, target, 0)
            return str(found) if found else None
    return None
