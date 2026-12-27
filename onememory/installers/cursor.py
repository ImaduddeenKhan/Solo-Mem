from pathlib import Path

from onememory.installers.base import Change, Installer, block_install, block_uninstall, rules_present
from onememory.instructions import END, RULES, START
from onememory.paths import home

MDC_HEADER = """---
description: ONE MEMORY shared memory across AI agents
alwaysApply: true
---
"""


class CursorInstaller(Installer):
    """Global MCP server in ~/.cursor/mcp.json.

    Cursor keeps global "User Rules" in its settings database, not a file, so the
    rules reach Cursor through the MCP server's instructions, plus an optional
    per-project rule file from `onememory init-project`.
    """

    tool = "cursor"
    name = "Cursor"

    def mcp_path(self) -> Path:
        return home() / ".cursor" / "mcp.json"

    def notes(self) -> str:
        return (
            "Cursor: open Settings > MCP and make sure 'onememory' is enabled. "
            "For the strongest effect, paste the text from `onememory rules` into "
            "Settings > Rules > User Rules, or run `onememory init-project` inside a project."
        )


def project_rule_path(project: Path) -> Path:
    return project / ".cursor" / "rules" / "onememory.mdc"


def install_project_rule(project: Path, dry_run: bool = False) -> Change:
    path = project_rule_path(project)
    block = f"{START}\n{RULES}\n{END}"
    if not path.exists() and not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(MDC_HEADER, encoding="utf-8")
    return block_install(path, block, START, END, dry_run)


def uninstall_project_rule(project: Path, dry_run: bool = False) -> Change:
    path = project_rule_path(project)
    change = block_uninstall(path, START, END, dry_run)
    if not dry_run and path.exists() and path.read_text(encoding="utf-8").strip() == MDC_HEADER.strip():
        path.unlink()
    return change


def project_rule_present(project: Path) -> bool:
    return rules_present(project_rule_path(project))
