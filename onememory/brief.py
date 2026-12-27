"""Layered context so agents spend as few tokens as possible.

Level 1  build_brief()      ~300 tokens: goal, scope, next, done, last activity
Level 2  Store.search()     top-k snippets for one question
Level 3  raw session text   only when explicitly requested
"""

from __future__ import annotations

from onememory.store import Store

DEFAULT_BUDGET = 300
ITEM_CHARS = 180


def tokens(text: str) -> int:
    return max(1, len(text) // 4)


def clip(text: str, n: int = ITEM_CHARS) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 3].rstrip() + "..."


def build_brief(store: Store, topic_id: int, budget: int = DEFAULT_BUDGET) -> str:
    topic_id = store.resolve_topic(topic_id)
    t = store.topic(topic_id)
    if t is None:
        return "ONE MEMORY: unknown topic."

    # (display_order, priority, text): lower priority number = kept first.
    lines: list[tuple[int, int, str]] = []
    order = 0

    def add(priority: int, text: str) -> None:
        nonlocal order
        order += 1
        lines.append((order, priority, text))

    add(0, f"ONE MEMORY | topic #{t['id']} \"{t['name']}\" | updated {t['updated_at'][:10]}")

    for s in store.pending_suggestions(topic_id):
        other = s["other_topic_id"] if store.resolve_topic(s["topic_id"]) == topic_id else s["topic_id"]
        o = store.topic(other)
        if o:
            add(
                1,
                f"QUESTION #{s['id']}: this may be the same work as topic #{o['id']} \"{o['name']}\". "
                f"Ask the user; then call answer_question({s['id']}, same=true/false).",
            )

    def section(title: str, kinds: tuple[str, ...], limit: int, priority: int) -> None:
        rows = store.facts(topic_id, kinds)[:limit]
        if not rows:
            return
        add(priority, f"{title}:")
        for i, r in enumerate(rows):
            add(priority + i * 0.1, f"- {clip(r['text'])} (#{r['id']})")

    section("Goal", ("goal",), 1, 2)
    section("Scope", ("scope",), 1, 2)
    section("Next", ("next",), 6, 3)

    sessions = store.sessions_for_topic(topic_id, limit=3)
    if sessions:
        last = sessions[0]
        last_user = store.one(
            "SELECT text FROM messages WHERE session_id=? AND role='user' ORDER BY id DESC LIMIT 1",
            (last["id"],),
        )
        last_ai = store.one(
            "SELECT text FROM messages WHERE session_id=? AND role='assistant' ORDER BY id DESC LIMIT 1",
            (last["id"],),
        )
        add(4, f"Last activity ({last['tool']}, {str(last['updated_at'])[:16]}, session {last['id']}):")
        if last_user:
            add(4, f"- user asked: {clip(last_user['text'], 220)}")
        if last_ai:
            add(5, f"- agent said: {clip(last_ai['text'], 220)}")

        # Without saved facts, the user's own recent requests are the best cheap summary.
        recent = store.q(
            "SELECT m.text FROM messages m JOIN sessions s ON s.id=m.session_id "
            "WHERE s.topic_id=? AND m.role='user' ORDER BY s.updated_at DESC, m.id DESC LIMIT 12",
            (topic_id,),
        )
        seen = {clip(last_user["text"], 220)} if last_user else set()
        asks = []
        for r in recent:
            text = clip(r["text"], 110)
            if text not in seen and len(text) > 12:
                seen.add(text)
                asks.append(text)
        if asks:
            base = 5.5 if store.facts(topic_id) else 4.5
            add(base, "Recent requests:")
            for i, text in enumerate(asks[:5]):
                add(base + i * 0.1, f"- {text}")

    section("Done", ("done",), 6, 5)
    section("Decisions", ("decision",), 4, 6)
    section("Facts", ("fact",), 5, 6)

    if len(sessions) > 1:
        add(7, "Earlier sessions:")
        for s in sessions[1:]:
            add(7, f"- {s['tool']} {str(s['updated_at'])[:10]}: {clip(s['title'] or '', 90)} ({s['id']})")

    section("Notes", ("note",), 3, 8)

    if not store.facts(topic_id):
        add(2, "(No saved facts yet. Save goal/scope/next/done with save_memory as you work.)")

    footer = "More: search_memory(query) for details, get_raw(session_id) for full chat."
    remaining = budget - tokens(footer)
    kept = []
    for item in sorted(lines, key=lambda x: (x[1], x[0])):
        cost = tokens(item[2])
        if cost <= remaining:
            kept.append(item)
            remaining -= cost
    kept.sort(key=lambda x: x[0])
    body = [text for _, _, text in kept]
    # drop section headers whose items were all cut
    cleaned = [
        line for i, line in enumerate(body)
        if not (line.endswith(":") and not line.startswith("-") and (i + 1 >= len(body) or not body[i + 1].startswith("-")))
    ]
    return "\n".join(cleaned + [footer])


def format_hits(store: Store, hits) -> str:
    if not hits:
        return "No matches."
    out = []
    for h in hits:
        t = store.topic(h.topic_id) if h.topic_id else None
        where = f"topic #{t['id']} \"{t['name']}\"" if t else "no topic"
        src = f"fact #{h.ref_id}" if h.kind == "fact" else f"{h.kind} in session {h.session_id}"
        out.append(f"[{where} | {src}] {clip(h.text, 400)}")
    return "\n".join(out)
