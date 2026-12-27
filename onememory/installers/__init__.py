"""One installer per tool: registers the MCP server and adds the short rules block."""

from onememory.installers.base import Change, Installer
from onememory.installers.claude import ClaudeCodeInstaller
from onememory.installers.codex import CodexInstaller
from onememory.installers.cursor import CursorInstaller
from onememory.installers.others import (
    AntigravityInstaller,
    ClaudeDesktopInstaller,
    GeminiCliInstaller,
    WindsurfInstaller,
)

INSTALLERS: dict[str, type[Installer]] = {
    "claude-code": ClaudeCodeInstaller,
    "codex": CodexInstaller,
    "cursor": CursorInstaller,
    "gemini-cli": GeminiCliInstaller,
    "antigravity": AntigravityInstaller,
    "claude-desktop": ClaudeDesktopInstaller,
    "windsurf": WindsurfInstaller,
}


def get_installer(tool: str) -> Installer | None:
    cls = INSTALLERS.get(tool)
    return cls() if cls else None


__all__ = ["Change", "Installer", "INSTALLERS", "get_installer"]
