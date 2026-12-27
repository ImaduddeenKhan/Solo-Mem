import json
import tomllib

from onememory.installers import get_installer
from onememory.installers.cursor import install_project_rule, project_rule_present, uninstall_project_rule
from onememory.instructions import START

CODEX_TOML = """model = "gpt-5"

[projects.'c:\\users\\me\\app']
trust_level = "trusted"

[mcp_servers.node_repl]
command = "node"

[mcp_servers.node_repl.env]
A = "1"
"""


def test_codex_install_is_valid_idempotent_and_reversible(env):
    cfg = env / ".codex" / "config.toml"
    cfg.parent.mkdir()
    cfg.write_text(CODEX_TOML)
    inst = get_installer("codex")
    assert [c.action for c in inst.install()] == ["added", "added"]
    data = tomllib.loads(cfg.read_text())
    assert set(data["mcp_servers"]) == {"node_repl", "onememory"}
    assert data["mcp_servers"]["onememory"]["env"]["ONEMEMORY_CLIENT"] == "codex"
    assert [c.action for c in inst.install()] == ["unchanged", "unchanged"]
    inst.uninstall()
    assert cfg.read_text() == CODEX_TOML
    assert not (env / ".codex" / "AGENTS.md").exists()


def test_json_installers_keep_other_settings(env):
    claude = env / ".claude.json"
    claude.write_text(json.dumps({"userID": "u", "mcpServers": {"other": {"command": "x"}}}))
    rules = env / ".claude" / "CLAUDE.md"
    rules.parent.mkdir()
    rules.write_text("# My rules\nBe nice.\n")
    inst = get_installer("claude-code")
    inst.install()
    data = json.loads(claude.read_text())
    assert data["userID"] == "u" and set(data["mcpServers"]) == {"other", "onememory"}
    assert data["mcpServers"]["onememory"]["type"] == "stdio"
    assert START in rules.read_text() and "Be nice." in rules.read_text()
    assert inst.status() == {"mcp": True, "rules": True}
    inst.uninstall()
    assert set(json.loads(claude.read_text())["mcpServers"]) == {"other"}
    assert rules.read_text() == "# My rules\nBe nice.\n"


def test_invalid_json_is_left_alone(env):
    cfg = env / ".cursor" / "mcp.json"
    cfg.parent.mkdir()
    cfg.write_text("{ not json")
    change = get_installer("cursor").install()[0]
    assert change.action.startswith("skipped")
    assert cfg.read_text() == "{ not json"


def test_cursor_project_rule(tmp_path):
    install_project_rule(tmp_path)
    assert project_rule_present(tmp_path)
    assert "alwaysApply: true" in (tmp_path / ".cursor" / "rules" / "onememory.mdc").read_text()
    uninstall_project_rule(tmp_path)
    assert not (tmp_path / ".cursor" / "rules" / "onememory.mdc").exists()


def test_dry_run_changes_nothing(env):
    get_installer("gemini-cli").install(dry_run=True)
    assert not (env / ".gemini").exists()
