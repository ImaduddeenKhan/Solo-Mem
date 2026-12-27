import json
import tomllib
from pathlib import Path

from onememory.installers.base import (
    SERVER_NAME,
    Change,
    Installer,
    block_install,
    block_uninstall,
    rules_install,
    rules_present,
    rules_uninstall,
    server_command,
)
from onememory.paths import home

TOML_START = "# ONEMEMORY:START"
TOML_END = "# ONEMEMORY:END"


class CodexInstaller(Installer):
    """[mcp_servers.onememory] in ~/.codex/config.toml (CLI, IDE extension and desktop app)."""

    tool = "codex"
    name = "Codex"

    def mcp_path(self) -> Path:
        return home() / ".codex" / "config.toml"

    def rules_path(self) -> Path:
        return home() / ".codex" / "AGENTS.md"

    def _toml_block(self) -> str:
        cmd, args = server_command()
        # JSON string escaping is valid TOML basic-string escaping.
        return "\n".join(
            [
                TOML_START,
                f"[mcp_servers.{SERVER_NAME}]",
                f"command = {json.dumps(cmd)}",
                f"args = {json.dumps(args)}",
                "startup_timeout_sec = 30",
                "tool_timeout_sec = 120",
                f'env = {{ ONEMEMORY_CLIENT = "{self.tool}" }}',
                TOML_END,
            ]
        )

    def _defined_elsewhere(self) -> bool:
        path = self.mcp_path()
        if not path.exists():
            return False
        text = path.read_text(encoding="utf-8")
        if TOML_START in text:
            return False
        try:
            return SERVER_NAME in tomllib.loads(text).get("mcp_servers", {})
        except tomllib.TOMLDecodeError:
            return False

    def install(self, dry_run: bool = False) -> list[Change]:
        path = self.mcp_path()
        if self._defined_elsewhere():
            mcp = Change(path, "skipped: [mcp_servers.onememory] already defined by hand")
        else:
            mcp = block_install(path, self._toml_block(), TOML_START, TOML_END, dry_run)
            if not dry_run and path.exists():
                try:
                    tomllib.loads(path.read_text(encoding="utf-8"))
                except tomllib.TOMLDecodeError as exc:
                    block_uninstall(path, TOML_START, TOML_END, dry_run=False)
                    mcp = Change(path, f"skipped: config.toml would become invalid ({exc})")
        return [mcp, rules_install(self.rules_path(), dry_run)]

    def uninstall(self, dry_run: bool = False, keep_rules: bool = False) -> list[Change]:
        return [
            block_uninstall(self.mcp_path(), TOML_START, TOML_END, dry_run),
            *([] if keep_rules else [rules_uninstall(self.rules_path(), dry_run)]),
        ]

    def status(self) -> dict:
        path = self.mcp_path()
        try:
            present = SERVER_NAME in tomllib.loads(path.read_text(encoding="utf-8")).get("mcp_servers", {})
        except (OSError, tomllib.TOMLDecodeError):
            present = False
        return {"mcp": present, "rules": rules_present(self.rules_path())}

    def notes(self) -> str:
        return "Restart Codex (CLI, VS Code extension or desktop app) to load the memory tools."
