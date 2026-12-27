"""The short instruction every agent gets, in its rules file and from the MCP server."""

START = "<!-- ONEMEMORY:START -->"
END = "<!-- ONEMEMORY:END -->"

RULES = """## ONE MEMORY (shared memory across all AI agents)
You have the `onememory` MCP tools. The user switches between Claude Code, Codex, Cursor and Gemini, so:
1. At the start of every new task, call `get_context` with `cwd` set to the current project folder (and `hint` = the user's request in a few words). Read the short brief it returns before doing anything else. If it contains a QUESTION, ask the user and call `answer_question`.
2. While working, call `save_memory` for things the next agent must know. Use `kind`: goal, scope, next, done, decision, fact, note. Keep each memory to one sentence. When a `next` item is finished, save it as `done` with `replaces_id` set to that item's id.
3. Before you stop (or if you are close to a usage limit), save what is done and what is next.
4. Need more detail? Use `search_memory`. Do not dump the whole memory. Use `get_raw` only for a specific session."""


def rules_block() -> str:
    return f"{START}\n{RULES}\n{END}"
