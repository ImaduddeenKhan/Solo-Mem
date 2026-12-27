"""Tools whose config is a JSON file with an `mcpServers` map."""

from pathlib import Path

from onememory.installers.base import Installer
from onememory.paths import appdata, home


class GeminiCliInstaller(Installer):
    tool = "gemini-cli"
    name = "Gemini CLI"

    def mcp_path(self) -> Path:
        return home() / ".gemini" / "settings.json"

    def rules_path(self) -> Path:
        return home() / ".gemini" / "GEMINI.md"

    def entry(self) -> dict:
        return {**super().entry(), "timeout": 120000}


class AntigravityInstaller(Installer):
    tool = "antigravity"
    name = "Google Antigravity"

    def mcp_path(self) -> Path:
        return home() / ".gemini" / "antigravity" / "mcp_config.json"

    def rules_path(self) -> Path:
        return home() / ".gemini" / "GEMINI.md"

    def notes(self) -> str:
        return "Antigravity: open the MCP servers panel and refresh. Its chats are not readable yet, so it relies on save_memory."


class ClaudeDesktopInstaller(Installer):
    tool = "claude-desktop"
    name = "Claude Desktop"

    def mcp_path(self) -> Path:
        return appdata() / "Claude" / "claude_desktop_config.json"

    def notes(self) -> str:
        return "Claude Desktop: fully quit and reopen it. Tip: start chats with 'check my ONE MEMORY'."


class WindsurfInstaller(Installer):
    tool = "windsurf"
    name = "Windsurf"

    def mcp_path(self) -> Path:
        return home() / ".codeium" / "windsurf" / "mcp_config.json"

    def rules_path(self) -> Path:
        return home() / ".codeium" / "windsurf" / "memories" / "global_rules.md"
