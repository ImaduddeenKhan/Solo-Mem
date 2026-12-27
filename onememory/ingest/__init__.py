"""Read chat history from every supported tool into the memory store."""

from __future__ import annotations

import logging
import time
from pathlib import Path

from onememory.ingest.base import Ingestor
from onememory.ingest.claude import ClaudeCodeIngestor
from onememory.ingest.codex import CodexIngestor
from onememory.ingest.cursor import CursorIngestor
from onememory.ingest.gemini import GeminiCliIngestor
from onememory.store import Store
from onememory.topics import refresh_suggestions

log = logging.getLogger("onememory")


def all_ingestors() -> list[Ingestor]:
    return [ClaudeCodeIngestor(), CodexIngestor(), CursorIngestor(), GeminiCliIngestor()]


def ingest_all(
    store: Store,
    tools: list[str] | None = None,
    embed_limit: int | None = 0,
    suggest: bool = True,
    progress=None,
) -> dict:
    """Read new chat history. embed_limit: 0 = no vectors now, None = all pending."""
    started = time.time()
    touched: set[int] = set()
    per_tool = {}
    for ing in all_ingestors():
        if tools and ing.tool not in tools:
            continue
        got = ing.ingest_all(store)
        per_tool[ing.tool] = len(got)
        touched |= got
    embedded = 0
    if embed_limit != 0:
        embedded = store.embed_pending(embed_limit, progress)
    questions = 0
    if suggest and (touched or embedded):
        questions = refresh_suggestions(store, None if embedded else sorted(touched))
    return {
        "topics_updated": len(touched),
        "per_tool": per_tool,
        "embedded": embedded,
        "new_questions": questions,
        "seconds": round(time.time() - started, 1),
    }


def ingest_path(store: Store, path: Path, ingestors: list[Ingestor] | None = None) -> int | None:
    for ing in ingestors or all_ingestors():
        if any(_under(path, r) for r in ing.roots()) and ing.owns(path):
            return ing.ingest_file(store, path)
    return None


def _under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False
