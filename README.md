# Solo-Mem (ONE MEMORY)

One local memory shared by all your AI coding agents. When Claude Code hits its
limit, open Codex, Cursor, Gemini CLI, or Antigravity in the same folder and it
already knows what was done, what is next, and the scope — in ~300 tokens.

## Demo

> Demo video and screenshots coming soon (`docs/`).

## Quick start (Windows, macOS, Linux)

Pick **one** installer:

```bash
# Option A: uv (fastest)
uv tool install git+https://github.com/ImaduddeenKhan/Solo-Mem.git

# Option B: pipx
pipx install git+https://github.com/ImaduddeenKhan/Solo-Mem.git
```

(Or clone the repo and run `uv tool install .` / `pipx install .`.)

Then run one command:

```bash
onememory setup      # finds your AI tools, connects them, reads old chats
onememory doctor     # verifies DB health, model cache, and connected tools
```

Restart your agents. That's it!

If you reinstall in a different environment (for example moving from a dev venv
to `pipx`/`uv`), run `onememory setup` again so every agent points at the right
Python executable.

## How it works

- **One local file:** Everything lives in `~/.onememory/memory.db` (SQLite,
  WAL mode): topics, saved facts, chat history, an FTS5 keyword index, and a
  `sqlite-vec` vector index (with automatic numpy fallback).
- **MCP server (stdio):** Every agent connects to the same 9 tools:
  `get_context`, `save_memory`, `forget_memory`, `search_memory`,
  `list_topics`, `link_topic`, `answer_question`, `get_raw`, `rename_topic`.
- **Automatic rules:** Setup adds a short marked block to
  `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.gemini/GEMINI.md`, and
  `~/.codeium/windsurf/memories/global_rules.md` telling agents to call
  `get_context` first and `save_memory` as they work. Cursor receives the
  rules via MCP server instructions; for stronger enforcement paste
  `onememory rules` into Cursor > Settings > Rules, or run
  `onememory init-project` inside a repo.
- **Chat history reader:** Incrementally reads Claude Code, Codex, Cursor, and
  Gemini CLI logs so nothing is lost even if an agent hits its limit before
  saving. Agents catch up automatically on `get_context`; `onememory watch`
  keeps it live in the background.
- **Smart topics:** Same project folder = same topic across every tool (plus
  SHA-256 project hash matching for Gemini CLI). Chats without a folder are
  compared by meaning, and possible duplicates trigger a `"same work?"` prompt.
- **Token-efficient:** Agents start with a ~300-token brief (goal, scope, next,
  done, last activity, recent requests). Details come from `search_memory`, and
  full transcripts only from `get_raw`.

## Privacy & safety

- **100% local:** Nothing leaves your machine (except the one-time ~70 MB
  download of `BAAI/bge-small-en-v1.5` from Hugging Face on first setup).
- **Secret redaction (on by default):** Common API keys, tokens, and private
  key blocks are masked as `[REDACTED:...]` before storage. Set
  `ONEMEMORY_REDACT=0` to disable.
- **Ignore sensitive folders:** Add folder paths (one per line) to
  `~/.onememory/ignore` to skip indexing them.
- **Safe config edits:** Configs are written atomically with a one-time
  `<file>.onememory.bak` backup. `onememory uninstall` removes only the
  entries ONE MEMORY added (and preserves shared rules files like `GEMINI.md`
  while another tool still uses them).

## Commands

| Command | What it does |
| --- | --- |
| `onememory scan` | List AI tools found and connection status |
| `onememory setup [--tools a,b] [--dry-run] [--no-ingest]` | Connect tools and read history |
| `onememory doctor` | Check Python, SQLite integrity, vectors, redaction, and tool configs |
| `onememory status` | Show memory size, indexes, and connected tools |
| `onememory context [folder]` | Show the ~300-token brief an agent gets |
| `onememory search "query"` | Hybrid search (keyword + meaning) |
| `onememory remember "text" --kind next` | Save a memory yourself |
| `onememory forget <id>` | Archive a memory (also removes it from search) |
| `onememory topics` / `topics ask` / `topics link A B` / `topics rename ID NAME` | Manage topics |
| `onememory watch` | Keep reading chat logs live |
| `onememory rules` | Print the agent instruction block |
| `onememory init-project [folder]` | Add a `.cursor/rules/onememory.mdc` project rule |
| `onememory uninstall [--tools a,b] [--dry-run] [--delete-data]` | Remove everything ONE MEMORY added |

## Supported tools

| Tool | Connect (MCP + rules) | Reads chat history |
| --- | --- | --- |
| Claude Code (CLI & IDE) | yes | yes |
| Codex (CLI, IDE, desktop) | yes | yes |
| Cursor | yes | yes |
| Gemini CLI | yes | yes |
| Google Antigravity | yes | not yet |
| Claude Desktop | yes | not yet |
| Windsurf | yes | not yet |

The scanner also detects VS Code (Copilot), ChatGPT Desktop, Continue, Aider,
Ollama, and LM Studio as "not yet". See [CONTRIBUTING.md](CONTRIBUTING.md) to
add a new tool.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `ONEMEMORY_HOME` | system home | Override home directory (used for sandboxing/tests) |
| `ONEMEMORY_DIR` | `~/.onememory` | Override where `memory.db`, models, and `ignore` live |
| `ONEMEMORY_EMBEDDER` | `auto` | `auto`, `fastembed`, or `hash` (skip 70 MB model download) |
| `ONEMEMORY_REDACT` | `1` | Set to `0` to disable automatic secret redaction |

## Development

```bash
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest -v
.\.venv\Scripts\python tests/mcp_roundtrip.py

# macOS / Linux
source .venv/bin/activate
pip install -e ".[dev]"
pytest -v
python tests/mcp_roundtrip.py
```

## Roadmap

- **v0.2:** PyPI release (`uv tool install` / `pipx install`), multilingual
  embedding option, project rules for Claude/Codex/Gemini in `init-project`.
- **v0.3:** Local web/tray UI to browse, edit, and merge topics; ChatGPT &
  Claude web export importers.
- **v0.4:** Browser extension for chatgpt.com and claude.ai.

## License

[MIT](LICENSE)
