"""ONE MEMORY MCP server: the live connection every agent talks to (stdio)."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer

from onememory.brief import DEFAULT_BUDGET, build_brief, clip, format_hits
from onememory.ingest import ingest_all
from onememory.instructions import RULES
from onememory.paths import home
from onememory.store import FACT_KINDS, Store
from onememory.topics import refresh_suggestions, suggest_for_text, topic_for_folder

log = logging.getLogger("onememory")

CATCH_UP_EVERY_SECONDS = 15

mcp = MCPServer("onememory", instructions=RULES)

_store: Store | None = None
_store_lock = threading.Lock()
_last_catch_up = 0.0
_background: threading.Thread | None = None


def store() -> Store:
    global _store
    with _store_lock:
        if _store is None:
            _store = Store()
        return _store


def catch_up() -> None:
    """Read any chat history written since last time (e.g. by the tool that just hit its limit).

    Text is searchable immediately; vectors and "same topic?" checks run in a
    background thread so the agent is never kept waiting.
    """
    global _last_catch_up, _background
    if time.time() - _last_catch_up < CATCH_UP_EVERY_SECONDS:
        return
    _last_catch_up = time.time()
    s = store()
    try:
        ingest_all(s, embed_limit=0, suggest=False)
    except Exception as exc:
        log.warning("catch-up ingest failed: %s", exc)
    if s.pending_embeddings() and (_background is None or not _background.is_alive()):
        _background = threading.Thread(target=_embed_in_background, daemon=True)
        _background.start()


def _embed_in_background() -> None:
    try:
        s = store()
        if s.embed_pending():
            refresh_suggestions(s)
    except Exception as exc:
        log.warning("background embedding failed: %s", exc)


def _cwd(cwd: str) -> str | None:
    if cwd:
        return cwd
    here = os.getcwd()
    boring = {
        str(home()),
        os.environ.get("SystemRoot", ""),
        os.environ.get("ProgramFiles", ""),
        os.environ.get("ProgramFiles(x86)", ""),
        str(Path(sys.executable).parent),
        "/Applications",
        "/usr",
        "/System",
        "/opt",
    }
    if here in boring or Path(here).parent == Path(here):
        return None
    if here.startswith(("/Applications/", "/System/")):
        return None
    return here


def _topic(cwd: str, topic_id: int, create: bool = True) -> int | None:
    s = store()
    if topic_id:
        return s.resolve_topic(topic_id)
    folder = _cwd(cwd)
    return topic_for_folder(s, folder, create=create) if folder else None


@mcp.tool()
def get_context(cwd: str = "", hint: str = "", budget_tokens: int = DEFAULT_BUDGET) -> str:
    """Short brief of everything known about the current work (~300 tokens).

    Call this first in every new task. cwd = absolute path of the project folder.
    hint = the user's request in a few words (helps find related work from other tools).
    """
    catch_up()
    s = store()
    folder = _cwd(cwd)
    if folder is None:
        if not hint:
            return "ONE MEMORY: pass cwd (project folder) or a hint. Topics: " + _topic_list(s, 8)
        if s.get_meta("embedder") is None:
            return "ONE MEMORY: no indexed memory yet. Topics: " + _topic_list(s, 8)
        matches = suggest_for_text(s, hint)
        if not matches:
            return "ONE MEMORY: no related memory yet. Topics: " + _topic_list(s, 8)
        return build_brief(s, matches[0][0], budget_tokens)

    tid = topic_for_folder(s, folder)
    is_new = not s.facts(tid) and not s.sessions_for_topic(tid, 1)
    if s.get_meta("embedder") is not None:
        if hint and is_new:
            for other, _, score in suggest_for_text(s, hint):
                if other != tid and not s.is_rejected(tid, other):
                    s.add_suggestion(tid, other, score)
        else:
            refresh_suggestions(s, [tid])
    return build_brief(s, tid, budget_tokens)


@mcp.tool()
def save_memory(
    text: str, kind: str = "fact", cwd: str = "", topic_id: int = 0, replaces_id: int = 0
) -> str:
    """Save one short memory for the next agent.

    kind: goal | scope | next | done | decision | fact | note.
    goal/scope replace the previous one. replaces_id archives an older item
    (e.g. a finished `next`).
    """
    s = store()
    tid = _topic(cwd, topic_id)
    if tid is None:
        return "Pass cwd (project folder) or topic_id."
    kind = kind.lower().strip()
    if kind not in FACT_KINDS:
        kind = "fact"
    note = ""
    if replaces_id:
        old = s.fact(replaces_id)
        if old is None or s.resolve_topic(old["topic_id"]) != tid:
            note = f" (Note: replaces_id #{replaces_id} was not found in this topic.)"
    fid = s.add_fact(
        tid,
        text.strip(),
        kind,
        source=os.environ.get("ONEMEMORY_CLIENT"),
        replaces=replaces_id or None,
    )
    return f"Saved {kind} #{fid} to topic #{tid} \"{s.topic(tid)['name']}\".{note}"


@mcp.tool()
def forget_memory(fact_id: int) -> str:
    """Archive a wrong or outdated memory by id so it no longer appears in context or search."""
    if store().archive_fact(fact_id):
        return f"Archived memory #{fact_id}."
    return f"Memory #{fact_id} was not found or already archived."


@mcp.tool()
def search_memory(query: str, cwd: str = "", all_topics: bool = False, limit: int = 5) -> str:
    """Find specific details (past decisions, errors, code choices) without loading everything.

    Searches the current project's topic by default; all_topics=true searches everything.
    """
    catch_up()
    s = store()
    tid = None if all_topics else _topic(cwd, 0, create=False)
    cap = max(1, min(limit, 20))
    hits = s.search(query, topic_id=tid, limit=cap)
    broadened = False
    if not hits and tid is not None:
        hits = s.search(query, limit=cap)
        broadened = bool(hits)
    out = format_hits(s, hits)
    if broadened:
        return "(No matches in the current topic; showing matches from other topics.)\n" + out
    return out


@mcp.tool()
def list_topics(limit: int = 20) -> str:
    """All topics (pieces of work) ONE MEMORY knows about, newest first."""
    return _topic_list(store(), limit, sep="\n")


@mcp.tool()
def link_topic(topic_id: int, cwd: str = "") -> str:
    """Tell ONE MEMORY the current folder is the same work as an existing topic.

    Everything from this folder is merged into topic_id.
    """
    s = store()
    target = s.resolve_topic(topic_id)
    if target is None:
        return f"No topic #{topic_id}."
    tid = _topic(cwd, 0)
    if tid is None:
        return "Pass cwd (project folder)."
    keep = s.merge_topics(target, tid)
    return f"Linked. This folder now uses topic #{keep} \"{s.topic(keep)['name']}\".\n\n" + build_brief(s, keep)


@mcp.tool()
def answer_question(question_id: int, same: bool) -> str:
    """Record the user's answer to a QUESTION from get_context ("is this the same work?")."""
    s = store()
    try:
        kept = s.answer_suggestion(question_id, same)
    except ValueError:
        return f"No question #{question_id}."
    if kept is None:
        return "Noted: they are different work. I won't ask again."
    return f"Merged into topic #{kept} \"{s.topic(kept)['name']}\".\n\n" + build_brief(s, kept)


@mcp.tool()
def get_raw(session_id: str, last: int = 20) -> str:
    """Raw chat messages of one session (expensive; only when the brief and search are not enough)."""
    s = store()
    row = s.session(session_id)
    if row is None:
        return f"No session {session_id}."
    msgs = s.last_messages(session_id, max(1, min(last, 100)))
    head = f"Session {session_id} ({row['tool']}, {row['message_count']} messages, showing last {len(msgs)}):"
    return "\n".join([head] + [f"[{m['role']}] {clip(m['text'], 1500)}" for m in msgs])


@mcp.tool()
def rename_topic(topic_id: int, name: str) -> str:
    """Give a topic a clearer name."""
    s = store()
    if s.topic(topic_id) is None:
        return f"No topic #{topic_id}."
    s.rename_topic(topic_id, name)
    return f"Topic #{s.resolve_topic(topic_id)} is now \"{name}\"."


def _topic_list(s: Store, limit: int, sep: str = "; ") -> str:
    rows = s.list_topics()[:limit]
    if not rows:
        return "(none)"
    return sep.join(
        f"#{t['id']} {t['name']} ({t['session_count']} chats, {t['fact_count']} memories, {t['updated_at'][:10]})"
        for t in rows
    )


def run() -> None:
    os.environ.setdefault("TQDM_DISABLE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    mcp.run("stdio")
