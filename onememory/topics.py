"""Deciding which topic a chat belongs to.

1. Same project folder  -> same topic, automatically (works across every tool).
2. Different folder/no folder -> compare meaning with existing topics; if it looks
   like the same work, store a question for the user ("is this the same as X?").
"""

from __future__ import annotations

import hashlib

import numpy as np

from onememory.embed import get_embedder
from onememory.paths import folder_key, folder_name
from onememory.store import Store

RECHECK_EVERY_CHUNKS = 20


def gemini_hashes(path: str) -> list[str]:
    """Gemini CLI names its per-project folders sha256(project root)."""
    variants = {path, path.rstrip("\\/")}
    for v in list(variants):
        if len(v) > 1 and v[1] == ":":
            variants |= {v[0].upper() + v[1:], v[0].lower() + v[1:]}
    return [hashlib.sha256(v.encode()).hexdigest() for v in variants]


def topic_for_folder(
    store: Store, path: str, create: bool = True, ts: str | None = None
) -> int | None:
    key = folder_key(path)
    if not key:
        return None
    tid = store.topic_for_key(f"folder:{key}")
    if tid is None and create:
        tid = store.create_topic(folder_name(path), ts)
        store.add_topic_key(f"folder:{key}", tid)
    if tid is not None:
        for h in gemini_hashes(path):
            existing = store.topic_for_key(f"gemini:{h}")
            if existing is None:
                store.add_topic_key(f"gemini:{h}", tid)
            elif existing != tid:
                tid = store.merge_topics(tid, existing)
        adopt_sessions(store, tid)
    return tid


def adopt_sessions(store: Store, topic_id: int) -> None:
    """Attach sessions whose folder key now maps to this topic (e.g. Gemini hashes)."""
    for key in store.topic_keys(topic_id):
        kind, _, value = key.partition(":")
        folder = value if kind == "folder" else key
        for s in store.q(
            "SELECT id FROM sessions WHERE folder_key=? AND (topic_id IS NULL OR topic_id<>?)",
            (folder, topic_id),
        ):
            old = store.session(s["id"])["topic_id"]
            store.set_session_topic(s["id"], topic_id)
            if old is not None and old != topic_id and _is_empty(store, old):
                store.merge_topics(topic_id, old)


def _is_empty(store: Store, topic_id: int) -> bool:
    return (
        store.one("SELECT 1 FROM sessions WHERE topic_id=? LIMIT 1", (topic_id,)) is None
        and store.one("SELECT 1 FROM facts WHERE topic_id=? LIMIT 1", (topic_id,)) is None
    )


def topic_for_session(
    store: Store, key: str | None, path: str | None, fallback_name: str, ts: str | None = None
) -> int:
    """key is a folder key or a tool-specific key such as `gemini:<hash>`."""
    if path:
        tid = topic_for_folder(store, path, ts=ts)
        if tid is not None:
            return tid
    if key:
        lookup = key if ":" in key else f"folder:{key}"
        tid = store.topic_for_key(lookup)
        if tid is not None:
            return tid
        tid = store.create_topic(fallback_name, ts)
        store.add_topic_key(lookup, tid)
        return tid
    return store.create_topic(fallback_name, ts)


def refresh_suggestions(store: Store, topic_ids: list[int] | None = None, force: bool = False) -> int:
    """Look for topics that are probably the same work. Returns new questions added."""
    topics = [t["id"] for t in store.list_topics()]
    if len(topics) < 2:
        return 0
    # Avoid loading/downloading the embedder if no vectors exist yet.
    if store.get_meta("embedder") is None:
        return 0

    check = topic_ids if topic_ids is not None else topics
    to_check: list[tuple[int, int]] = []
    for tid in check:
        tid = store.resolve_topic(tid)
        if tid is None:
            continue
        chunks = store.one(
            "SELECT COUNT(*) FROM chunks WHERE topic_id=? AND embedding IS NOT NULL", (tid,)
        )[0]
        if not chunks:
            continue
        last = int(store.get_meta(f"suggest_checked:{tid}") or -RECHECK_EVERY_CHUNKS)
        if force or chunks - last >= RECHECK_EVERY_CHUNKS:
            to_check.append((tid, chunks))
    if not to_check:
        return 0

    vectors: dict[int, np.ndarray] = {}
    for tid in topics:
        v = store.topic_vector(tid)
        if v is not None:
            vectors[tid] = v
    if len(vectors) < 2:
        return 0

    emb = get_embedder()
    added = 0
    for tid, chunks in to_check:
        if tid not in vectors:
            continue
        store.set_meta(f"suggest_checked:{tid}", str(chunks))
        best = None
        for other, ov in vectors.items():
            if other == tid or store.is_rejected(tid, other):
                continue
            score = float(vectors[tid] @ ov)
            if score >= emb.same_topic_threshold and (best is None or score > best[1]):
                best = (other, score)
        if best:
            before = len(store.pending_suggestions(tid))
            store.add_suggestion(tid, best[0], best[1])
            added += len(store.pending_suggestions(tid)) - before
    return added


def suggest_for_text(store: Store, text: str, limit: int = 3) -> list[tuple[int, str, float]]:
    """Topics whose content looks like `text` (used when there is no folder)."""
    emb = get_embedder()
    q = store.center(store.embed([text])[0])
    out = []
    for t in store.list_topics():
        v = store.topic_vector(t["id"])
        if v is None:
            continue
        score = float(v @ q)
        if score >= emb.same_topic_threshold * 0.9:
            out.append((t["id"], t["name"], score))
    out.sort(key=lambda x: x[2], reverse=True)
    return out[:limit]
