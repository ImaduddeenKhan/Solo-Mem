<div align="center">

# Solo-Mem

**One local memory shared by all your AI coding agents — plus a built-in Blind Spot Finder.**

When Claude Code hits its usage limit, open Codex, Cursor, Gemini CLI, or Antigravity in the same folder and it already knows what was done, what is next, and the scope — in **~300 tokens**.

[![CI](https://github.com/ImaduddeenKhan/Solo-Mem/actions/workflows/ci.yml/badge.svg)](https://github.com/ImaduddeenKhan/Solo-Mem/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-3ddc97.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-7c8cff.svg)](pyproject.toml)
[![MCP Ready](https://img.shields.io/badge/MCP-stdio%20%7C%209%20tools-7c8cff.svg)](#mcp-tools)
[![Local First](https://img.shields.io/badge/privacy-100%25%20local%20SQLite-3ddc97.svg)](SECURITY.md)

[Quick Start](#quick-start) · [Let Your Agent Install It](#-give-this-to-your-ai-agent) · [Architecture](#architecture) · [Dashboard & Blind Spot Finder](#unified-dashboard--blind-spot-finder) · [Supported Tools](#supported-tools) · [For Agents (`AGENTS.md` / `llms.txt`)](AGENTS.md)

</div>

---

## Demo

<p align="center">
  <img src="docs/demo.gif" alt="Solo-Mem unified dashboard and Blind Spot Finder walkthrough" width="100%" />
</p>

<p align="center">
  <a href="docs/demo.mp4">Download full HD walkthrough (MP4)</a>
</p>

| Overview & Connected Agents | Memory, ~300-Token Briefs & Hybrid Search |
| :---: | :---: |
| ![Solo-Mem Overview](docs/screenshots/overview.png) | ![Solo-Mem Memory and Topics](docs/screenshots/memory.png) |
| **Blind Spot Finder (BYOK Daily Insights)** | **One-Prompt Agent Setup** |
| ![Blind Spot Finder](docs/screenshots/blindspot.png) | ![Agent Setup](docs/screenshots/agent-setup.png) |

<sub>Screenshots captured from a synthetic demo environment (`ONEMEMORY_HOME` sandbox) — zero personal chat data.</sub>

---

## 🤖 Give this to your AI agent

Using **Claude Code, Cursor, Codex, Gemini CLI, or Antigravity**? Paste this single prompt and let your agent set everything up for you:

```text
Set up Solo-Mem (onememory) on my machine from https://github.com/ImaduddeenKhan/Solo-Mem.
Read AGENTS.md if you need details.
1. Install with `uv tool install git+https://github.com/ImaduddeenKhan/Solo-Mem.git`
   (or `pipx install git+https://github.com/ImaduddeenKhan/Solo-Mem.git`).
2. Run `onememory setup` to connect my installed AI agents and index chat history.
3. Run `onememory doctor` and verify all checks pass.
4. Tell me which tools were connected and remind me to restart them.
```

Machine-readable docs are also included right in the repo: [`AGENTS.md`](AGENTS.md) · [`CLAUDE.md`](CLAUDE.md) · [`llms.txt`](llms.txt).

---

## Quick Start

**Windows, macOS, and Linux** — pick one installer:

```bash
# Option A: uv (fastest)
uv tool install git+https://github.com/ImaduddeenKhan/Solo-Mem.git

# Option B: pipx
pipx install git+https://github.com/ImaduddeenKhan/Solo-Mem.git
```

Connect all your AI agents and verify everything in two commands:

```bash
onememory setup      # finds installed tools, connects MCP + rules, reads old chats
onememory doctor     # checks Python, SQLite integrity, vectors, redaction, and configs
```

Launch the **unified dashboard** (Memory Browser + Blind Spot Finder):

```bash
onememory ui         # opens http://127.0.0.1:4747
```

Restart your AI agents — you're done!

---

## Architecture

```mermaid
flowchart LR
    subgraph Agents["Your AI Coding Agents"]
        CC["Claude Code"]
        CX["Codex"]
        CU["Cursor"]
        GM["Gemini CLI"]
        AG["Antigravity / Windsurf / Claude Desktop"]
    end

    subgraph Core["Solo-Mem (100% Local)"]
        MCP["MCP Server (stdio, 9 tools)"]
        ING["Incremental Chat Readers + Redaction"]
        DB[("~/.onememory/memory.db<br/>SQLite · FTS5 · sqlite-vec")]
        UI["Unified Web UI<br/>127.0.0.1:4747"]
        BSF["Blind Spot Finder<br/>Daily / Weekly Analysis"]
    end

    subgraph BYOK["Your Choice of LLM (Optional)"]
        LLM["Gemini / Groq / OpenRouter<br/>OpenAI / Anthropic / Ollama"]
    end

    Agents <--> MCP
    Agents -. chat logs .-> ING
    MCP <--> DB
    ING --> DB
    UI <--> DB
    UI <--> BSF
    BSF -->|"redacted excerpts"| LLM
    LLM -->|"blind spots & daily plan"| BSF
```

---

## Unified Dashboard & Blind Spot Finder

Run **`onememory ui`** to open one clean local dashboard combining:

- **Overview:** KPI cards, connected agent status, recent sessions, and one-click chat sync.
- **Memory & Topics:** Hybrid keyword + semantic search, inspect ~300-token agent briefs, save/archive facts, and merge duplicate `"same work?"` topic suggestions.
- **Blind Spot Finder (BYOK):** Plug in an API key for **any LLM** — including free tiers or 100% local **Ollama** (no key required) — and analyze your recent conversations (last 24 hours, 3, 7, 14, or 30 days) for:
  - **Best Finds:** highest-leverage insights or wins buried in your chats
  - **Blind Spots:** hidden assumptions, scope creep, missed tests/security, repeated mistakes
  - **Contradictions:** *what you said your goal was* vs *what you actually spent time on*
  - **Recurring Patterns & Tomorrow's Action Plan** + reflection prompt
  - Optional **auto-run daily** mode while the dashboard is open, or run headless with `onememory blindspot run --days 1`
- **Agent Setup:** One-click copy for the agent install prompt and Cursor rules block.

<details>
<summary><b>Supported Blind Spot Finder Providers (Free Tiers Included)</b></summary>

| Provider | API Key Required? | Default Model | Notes |
| --- | --- | --- | --- |
| **Google Gemini** | Yes ([free tier](https://aistudio.google.com/app/apikey)) | `gemini-2.0-flash` | Fast, great for daily summaries |
| **Groq** | Yes ([free tier](https://console.groq.com/keys)) | `llama-3.3-70b-versatile` | Very fast OpenAI-compatible API |
| **OpenRouter** | Yes ([free & paid](https://openrouter.ai/keys)) | `meta-llama/llama-3.3-70b-instruct:free` | Access dozens of models with one key |
| **OpenAI** | Yes | `gpt-4o-mini` | Affordable daily summaries |
| **Anthropic Claude** | Yes | `claude-3-5-haiku-latest` | Strong reasoning over code chats |
| **Ollama** | **No (100% local)** | `llama3.2` | Zero cost, zero data leaves your PC |
| **Custom** | Optional | Any | Any OpenAI-compatible base URL (LM Studio, vLLM, LocalAI) |

Your API key is stored locally in `~/.onememory/blindspot.json` (permissions `0600` on macOS/Linux) and **never** returned raw over HTTP. Common secrets inside your chats are automatically redacted before any external LLM call.

</details>

---

## Supported Tools

| Tool | Connect (MCP + rules) | Reads chat history |
| --- | :---: | :---: |
| **Claude Code** (CLI & IDE) | Yes | Yes |
| **Codex** (CLI, IDE, desktop) | Yes | Yes |
| **Cursor** | Yes | Yes |
| **Gemini CLI** | Yes | Yes |
| **Google Antigravity** | Yes | Not yet |
| **Claude Desktop** | Yes | Not yet |
| **Windsurf** | Yes | Not yet |

The scanner also detects VS Code (Copilot), ChatGPT Desktop, Continue, Aider, Ollama, and LM Studio. Want to add another tool? See [CONTRIBUTING.md](CONTRIBUTING.md) or open a [Tool Support request](.github/ISSUE_TEMPLATE/new_tool_support.yml).

---

<details>
<summary><b>CLI Command Reference</b></summary>

| Command | What it does |
| --- | --- |
| `onememory scan` | List detected AI tools and connection status |
| `onememory setup [--tools a,b] [--dry-run] [--no-ingest]` | Connect tools and read chat history |
| `onememory doctor` | Verify Python, SQLite integrity, vectors, redaction, and tool configs |
| `onememory ui [--port 4747] [--no-browser]` | Launch unified Solo-Mem + Blind Spot Finder dashboard |
| `onememory blindspot` | Show Blind Spot Finder provider config & report count |
| `onememory blindspot config --provider ... --api-key ...` | Configure BYOK LLM provider |
| `onememory blindspot run [--days 1]` | Generate a daily/weekly Blind Spot summary |
| `onememory blindspot history` | List past Blind Spot summaries |
| `onememory status` | Show memory size, indexes, and connected tools |
| `onememory context [folder]` | Show the ~300-token brief an agent gets |
| `onememory search "query"` | Hybrid search (FTS5 keyword + vector similarity) |
| `onememory remember "text" --kind next` | Save a memory yourself |
| `onememory forget <id>` | Archive a memory (removes from brief & search) |
| `onememory topics` / `topics ask` / `topics link A B` / `topics rename ID NAME` | Manage topics |
| `onememory watch` | Keep indexing live in the background |
| `onememory rules` | Print the agent instruction block |
| `onememory init-project [folder]` | Add a `.cursor/rules/onememory.mdc` project rule |
| `onememory uninstall [--tools a,b] [--dry-run] [--delete-data]` | Remove only what Solo-Mem added |

</details>

<details>
<summary id="mcp-tools"><b>MCP Tools (9 shared tools)</b></summary>

- `get_context(cwd, hint, budget_tokens)` — short ~300-token brief (goal, scope, next, done, last activity)
- `save_memory(text, kind, cwd, topic_id, replaces_id)` — save `goal | scope | next | done | decision | fact | note`
- `forget_memory(fact_id)` — archive a wrong or outdated memory
- `search_memory(query, cwd, all_topics, limit)` — hybrid FTS5 + vector search
- `list_topics(limit)` — list topics newest first
- `link_topic(topic_id, cwd)` — merge current folder into an existing topic
- `answer_question(question_id, same)` — resolve `"same work?"` duplicate prompts
- `get_raw(session_id, last)` — raw transcript messages on demand
- `rename_topic(topic_id, name)` — rename a topic

</details>

<details>
<summary><b>Privacy, Security & Environment Variables</b></summary>

- **100% local by default:** All memory lives in `~/.onememory/memory.db`. The only network call during core usage is the one-time ~70 MB download of `BAAI/bge-small-en-v1.5` from Hugging Face on first setup (skip with `ONEMEMORY_EMBEDDER=hash`).
- **Automatic secret redaction:** High-confidence API keys, tokens, and private keys are masked as `[REDACTED:...]` before storage and before any Blind Spot Finder LLM call.
- **Ignore sensitive folders:** Add folder paths (one per line) to `~/.onememory/ignore` to exclude private repos.
- **Safe atomic config edits:** Every edited config is backed up once to `<file>.onememory.bak`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ONEMEMORY_HOME` | system home | Override home directory (sandboxing / tests) |
| `ONEMEMORY_DIR` | `~/.onememory` | Override where `memory.db`, models, `ignore`, and `blindspot.json` live |
| `ONEMEMORY_EMBEDDER` | `auto` | `auto`, `fastembed`, or `hash` |
| `ONEMEMORY_REDACT` | `1` | Set to `0` to disable secret redaction |
| `ONEMEMORY_LLM_API_KEY` | *(unset)* | Optional env-var API key for Blind Spot Finder |

Read more in [SECURITY.md](SECURITY.md).

</details>

<details>
<summary><b>Development</b></summary>

```bash
git clone https://github.com/ImaduddeenKhan/Solo-Mem.git
cd Solo-Mem
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest -v
.\.venv\Scripts\python tests\mcp_roundtrip.py

# macOS / Linux
source .venv/bin/activate
pip install -e ".[dev]"
pytest -v
python tests/mcp_roundtrip.py
```

</details>

---

## Roadmap

- **v0.2:** PyPI release (`uv tool install onememory`), project rules for Claude/Codex/Gemini in `init-project`, multilingual embedding option.
- **v0.3:** Chat readers for Antigravity, Claude Desktop & Windsurf; ChatGPT & Claude web export importers; scheduled OS daily Blind Spot notifications.
- **v0.4:** Optional browser extension for passive activity insights + `chatgpt.com` / `claude.ai` sync.

---

## Community

- [AGENTS.md](AGENTS.md) — Guide for AI coding agents
- [CONTRIBUTING.md](CONTRIBUTING.md) — Add new tools, readers, or UI features
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) — Contributor Covenant v2.1
- [SECURITY.md](SECURITY.md) — Privacy model & vulnerability reporting

Licensed under the [MIT License](LICENSE).
