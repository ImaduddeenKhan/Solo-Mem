"""Find AI tools on this computer.

Each ToolSpec says how to spot a tool. `installer` names the module in
onememory/installers that can connect it; tools without one are reported as
"found, not supported yet" so the list can grow towards every AI app.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from onememory.paths import appdata, home, localappdata


@dataclass
class ToolSpec:
    id: str
    name: str
    paths: list[Path] = field(default_factory=list)  # any existing -> found
    executables: list[str] = field(default_factory=list)
    installer: str | None = None
    has_chat_reader: bool = False


def tool_specs() -> list[ToolSpec]:
    h, ad, la = home(), appdata(), localappdata()
    apps = [Path("/Applications")] if sys.platform == "darwin" else []
    cursor_paths = [h / ".cursor" / "projects", ad / "Cursor", la / "Programs" / "cursor"]
    antigravity_paths = [h / ".gemini" / "antigravity", la / "Programs" / "Antigravity"]
    claude_desktop_paths = [ad / "Claude", la / "AnthropicClaude"]
    chatgpt_paths = [la / "Programs" / "ChatGPT"]
    if apps:
        cursor_paths.append(apps[0] / "Cursor.app")
        antigravity_paths.append(apps[0] / "Antigravity.app")
        claude_desktop_paths.append(apps[0] / "Claude.app")
        chatgpt_paths.append(apps[0] / "ChatGPT.app")
    return [
        ToolSpec(
            "claude-code", "Claude Code",
            [h / ".claude" / "projects", h / ".claude.json"], ["claude"],
            installer="claude", has_chat_reader=True,
        ),
        ToolSpec(
            "codex", "Codex (CLI / IDE / app)",
            [h / ".codex" / "config.toml", h / ".codex" / "sessions"], ["codex"],
            installer="codex", has_chat_reader=True,
        ),
        ToolSpec(
            "cursor", "Cursor",
            cursor_paths, ["cursor"],
            installer="cursor", has_chat_reader=True,
        ),
        ToolSpec(
            "gemini-cli", "Gemini CLI",
            [h / ".gemini" / "settings.json", h / ".gemini" / "tmp"], ["gemini"],
            installer="gemini", has_chat_reader=True,
        ),
        ToolSpec(
            "antigravity", "Google Antigravity",
            antigravity_paths, ["antigravity"],
            installer="antigravity",
        ),
        ToolSpec(
            "claude-desktop", "Claude Desktop",
            claude_desktop_paths, [], installer="claude_desktop",
        ),
        ToolSpec("windsurf", "Windsurf", [h / ".codeium" / "windsurf", ad / "Windsurf"], ["windsurf"], installer="windsurf"),
        ToolSpec("vscode", "VS Code (Copilot)", [ad / "Code", *([apps[0] / "Visual Studio Code.app"] if apps else [])], ["code"]),
        ToolSpec("chatgpt-desktop", "ChatGPT Desktop", chatgpt_paths, []),
        ToolSpec("continue", "Continue", [h / ".continue"], []),
        ToolSpec("aider", "Aider", [h / ".aider.conf.yml"], ["aider"]),
        ToolSpec("ollama", "Ollama", [h / ".ollama"], ["ollama"]),
        ToolSpec("lm-studio", "LM Studio", [h / ".lmstudio", h / ".cache" / "lm-studio"], ["lms"]),
    ]


@dataclass
class Found:
    spec: ToolSpec
    evidence: list[str]

    @property
    def found(self) -> bool:
        return bool(self.evidence)


def scan() -> list[Found]:
    out = []
    for spec in tool_specs():
        evidence = [str(p) for p in spec.paths if p.exists()]
        if not os.environ.get("ONEMEMORY_HOME"):
            evidence += [w for w in (shutil.which(e) for e in spec.executables) if w]
        out.append(Found(spec, evidence))
    return out


def chat_counts() -> dict[str, int]:
    from onememory.ingest import all_ingestors

    return {ing.tool: len(ing.files()) for ing in all_ingestors()}
