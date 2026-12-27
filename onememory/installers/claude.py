from pathlib import Path

from onememory.installers.base import Installer
from onememory.paths import home


class ClaudeCodeInstaller(Installer):
    """User-scope MCP server in ~/.claude.json (used by the CLI and the IDE extensions)."""

    tool = "claude-code"
    name = "Claude Code"

    def mcp_path(self) -> Path:
        return home() / ".claude.json"

    def rules_path(self) -> Path:
        return home() / ".claude" / "CLAUDE.md"

    def entry(self) -> dict:
        return {"type": "stdio", **super().entry()}

    def notes(self) -> str:
        return "Restart Claude Code (or reload the VS Code window) to load the memory tools."
