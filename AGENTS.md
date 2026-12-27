# AGENTS.md — Solo-Mem (onememory)

Instructions for AI coding agents (Claude Code, Codex, Cursor, Gemini CLI,
Antigravity, Copilot) working with or installing **Solo-Mem**.

## Setting up Solo-Mem for a user

If the user asked you to install or configure Solo-Mem on their machine:

```bash
# Install (pick one)
uv tool install git+https://github.com/ImaduddeenKhan/Solo-Mem.git
# or: pipx install git+https://github.com/ImaduddeenKhan/Solo-Mem.git

# Connect installed AI agents & index existing chat history
onememory setup

# Verify DB health, vector index, redaction, and tool configs
onememory doctor

# Optional: launch unified dashboard (Memory + Blind Spot Finder)
onememory ui
```

After setup, tell the user which tools were connected and remind them to
restart those agents so the new MCP server loads.

## Developing in this repository

```bash
# Setup dev environment (Windows PowerShell)
.\.venv\Scripts\pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest -v
.\.venv\Scripts\python tests\mcp_roundtrip.py

# Setup dev environment (macOS / Linux)
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -v
python tests/mcp_roundtrip.py
```

## Architecture map

- `onememory/store.py` — single SQLite DB (`~/.onememory/memory.db`, WAL, FTS5, `sqlite-vec` with numpy fallback, `blind_spots` table).
- `onememory/server.py` — stdio MCP server exposing 9 tools (`get_context`, `save_memory`, `forget_memory`, `search_memory`, `list_topics`, `link_topic`, `answer_question`, `get_raw`, `rename_topic`).
- `onememory/brief.py` — layered ~300-token context brief builder.
- `onememory/ingest/` — incremental chat-log readers (`claude`, `codex`, `cursor`, `gemini`) + `watcher.py`.
- `onememory/installers/` — atomic, idempotent, reversible MCP + rules installers (`claude`, `codex`, `cursor`, `gemini`, `antigravity`, `claude-desktop`, `windsurf`).
- `onememory/blindspot.py` — zero-extra-dependency BYOK LLM client (`gemini`, `groq`, `openrouter`, `openai`, `anthropic`, `ollama`, `custom`) + daily analysis prompt.
- `onememory/dashboard.py` + `onememory/ui/index.html` — unified local web UI (`127.0.0.1:4747`) powered by Starlette + Uvicorn.
- `onememory/redact.py` — secret redaction before local storage and before external Blind Spot Finder LLM calls.
- `onememory/cli.py` — Typer CLI (`scan`, `setup`, `doctor`, `status`, `context`, `search`, `remember`, `forget`, `topics`, `ui`, `blindspot`, `watch`, `uninstall`).

## Guardrails (do not break)

- **Never touch real user configs or `~/.onememory` in tests.** Always isolate with `ONEMEMORY_HOME` and `ONEMEMORY_DIR`.
- **Never write to stdout inside `onememory/server.py`.** Stdout is reserved for MCP JSON-RPC framing; log to `stderr`.
- **Always clean `chunks_vec` via `Store._delete_chunks()`** whenever deleting/replacing/archiving chunks or clearing sessions.
- **Never expose raw API keys** from `~/.onememory/blindspot.json` over HTTP; return `public_config()` (masked preview only).
- **Always redact secrets** (`onememory.redact.redact`) before storing chat transcripts or sending excerpts to an external LLM.
- **Bind the dashboard strictly to `127.0.0.1`**, never `0.0.0.0`.
- **Keep zero extra required dependencies** for the dashboard or Blind Spot Finder (reuse stdlib `urllib`, `starlette`, `uvicorn`).
