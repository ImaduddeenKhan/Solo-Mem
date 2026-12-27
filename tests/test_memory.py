import hashlib
import json

from conftest import claude_rows, codex_rows, cursor_rows, write_jsonl

from onememory.brief import build_brief, tokens
from onememory.ingest import ingest_all
from onememory.ingest.base import clean_user_text
from onememory.paths import folder_key
from onememory.topics import refresh_suggestions, topic_for_folder


def test_folder_keys_match_across_tools():
    real = r"c:\Users\me\PROJECTS_BIG\my app"
    assert folder_key(real) == folder_key("c--Users-me-PROJECTS-BIG-my-app")  # Claude Code
    assert folder_key(real) == folder_key("c-Users-me-PROJECTS-BIG-my-app")  # Cursor
    assert folder_key(real) == folder_key(r"C:\users\me\projects_big\my app\\")


def test_clean_user_text_strips_injected_blocks():
    assert clean_user_text("<user_query>\nhello\n</user_query>") == "hello"
    assert clean_user_text("<environment_context><cwd>x</cwd></environment_context>") == ""
    assert clean_user_text("# AGENTS.md instructions for x\n...") == ""
    assert clean_user_text("fix the bug") == "fix the bug"


def test_limit_hit_handoff_same_folder_same_topic(env, store, tmp_path):
    project = tmp_path / "cricket-app"
    project.mkdir()
    cwd = str(project)

    claude = env / ".claude" / "projects" / folder_key(cwd) / "s1.jsonl"
    write_jsonl(claude, claude_rows(cwd, "s1", [
        ("user", "build a batting average calculator for my cricket club"),
        ("assistant", "Added batting_average() in stats.py"),
    ]))
    codex = env / ".codex" / "sessions" / "2026" / "09" / "02" / "rollout-x.jsonl"
    write_jsonl(codex, codex_rows(cwd, "c1", [("user", "now add strike rate"), ("assistant", "Strike rate added")]))
    cursor_slug = "-".join(part for part in folder_key(cwd).split("-"))
    cursor = env / ".cursor" / "projects" / cursor_slug / "agent-transcripts" / "u1" / "u1.jsonl"
    write_jsonl(cursor, cursor_rows([("user", "write tests for the stats"), ("assistant", "Tests written")]))

    result = ingest_all(store, embed_limit=None)
    assert result["per_tool"]["claude-code"] == 1
    tids = {r["topic_id"] for r in store.q("SELECT topic_id FROM sessions")}
    assert len(tids) == 1, "all three tools should share one topic"

    tid = topic_for_folder(store, cwd)
    assert tid in tids
    brief = build_brief(store, tid)
    assert "write tests for the stats" in brief  # last activity
    assert tokens(brief) <= 300


def test_incremental_reads_only_new_lines(env, store, tmp_path):
    cwd = str(tmp_path / "proj")
    f = env / ".claude" / "projects" / folder_key(cwd) / "s1.jsonl"
    write_jsonl(f, claude_rows(cwd, "s1", [("user", "first question"), ("assistant", "first answer")]))
    ingest_all(store)
    assert store.one("SELECT COUNT(*) FROM messages")[0] == 2
    assert ingest_all(store)["topics_updated"] == 0
    write_jsonl(f, claude_rows(cwd, "s1", [("user", "second question")]), mode="a")
    ingest_all(store)
    assert store.one("SELECT COUNT(*) FROM messages")[0] == 3
    assert store.one("SELECT COUNT(*) FROM sessions")[0] == 1


def test_codex_session_without_meta_on_append(env, store, tmp_path):
    cwd = str(tmp_path / "voice")
    f = env / ".codex" / "sessions" / "r.jsonl"
    write_jsonl(f, codex_rows(cwd, "abc", [("user", "hello codex")]))
    ingest_all(store)
    write_jsonl(f, codex_rows(cwd, "abc", [("assistant", "hi")], meta=False), mode="a")
    ingest_all(store)
    row = store.session("codex:abc")
    assert row["message_count"] == 2
    assert row["folder_key"] == folder_key(cwd)


def test_codex_subagent_sessions_are_skipped_even_after_append(env, store, tmp_path):
    f = env / ".codex" / "sessions" / "guardian.jsonl"
    rows = codex_rows(str(tmp_path), "g1", [("user", "assess this action")])
    rows[0]["payload"]["source"] = {"subagent": {"other": "guardian"}}
    write_jsonl(f, rows)
    ingest_all(store)
    write_jsonl(f, codex_rows(str(tmp_path), "g1", [("assistant", "approved")], meta=False), mode="a")
    ingest_all(store)
    assert store.one("SELECT COUNT(*) FROM sessions")[0] == 0


def test_brief_without_facts_lists_recent_requests(env, store, tmp_path):
    cwd = str(tmp_path / "app")
    f = env / ".claude" / "projects" / folder_key(cwd) / "s1.jsonl"
    write_jsonl(f, claude_rows(cwd, "s1", [
        ("user", "set up the login page with email"),
        ("assistant", "done"),
        ("user", "now add password reset flow"),
    ]))
    ingest_all(store)
    brief = build_brief(store, topic_for_folder(store, cwd))
    assert "set up the login page with email" in brief and "now add password reset flow" in brief


def test_gemini_chats_join_folder_topic_by_hash(env, store, tmp_path):
    cwd = str(tmp_path / "gem")
    h = hashlib.sha256(cwd.encode()).hexdigest()
    chat = env / ".gemini" / "tmp" / h / "chats" / "session-1.json"
    chat.parent.mkdir(parents=True)
    chat.write_text(json.dumps({
        "sessionId": "g1", "projectHash": h,
        "messages": [{"type": "user", "content": "plan the gemini work"}, {"type": "gemini", "content": "ok"}],
    }))
    ingest_all(store)
    tid = topic_for_folder(store, cwd)
    assert store.session("gemini-cli:g1")["topic_id"] == tid


def test_cursor_empty_window_chats_are_separate(env, store):
    base = env / ".cursor" / "projects" / "empty-window" / "agent-transcripts"
    write_jsonl(base / "a" / "a.jsonl", cursor_rows([("user", "install arango with docker")]))
    write_jsonl(base / "b" / "b.jsonl", cursor_rows([("user", "write a poem about rain")]))
    ingest_all(store)
    assert len({r["topic_id"] for r in store.q("SELECT topic_id FROM sessions")}) == 2


def test_facts_brief_and_replaces(store, tmp_path):
    tid = topic_for_folder(store, str(tmp_path / "p"))
    store.add_fact(tid, "Cricket stats app", "goal")
    store.add_fact(tid, "Only batting, no bowling", "scope")
    nxt = store.add_fact(tid, "Add strike rate", "next")
    store.add_fact(tid, "Strike rate added", "done", replaces=nxt)
    store.add_fact(tid, "Better goal", "goal")
    brief = build_brief(store, tid)
    assert "Better goal" in brief and "Cricket stats app" not in brief
    assert "Add strike rate" not in brief and "Strike rate added" in brief
    for i in range(60):
        store.add_fact(tid, f"fact number {i} " + "x" * 120, "fact")
    assert tokens(build_brief(store, tid)) <= 300


def test_same_topic_question_and_merge(store):
    a = store.create_topic("cricket chat")
    b = store.create_topic("batsman chat")
    store.add_fact(a, "cricket batsman batting average strike rate runs wickets", "fact")
    store.add_fact(b, "cricket batsman batting average strike rate runs innings", "fact")
    store.add_fact(store.create_topic("cooking"), "pasta tomato garlic olive oil recipe", "fact")
    refresh_suggestions(store, force=True)
    qs = store.pending_suggestions()
    assert len(qs) == 1 and {qs[0]["topic_id"], qs[0]["other_topic_id"]} == {a, b}
    assert "QUESTION" in build_brief(store, a)
    kept = store.answer_suggestion(qs[0]["id"], same=True)
    assert store.resolve_topic(a) == store.resolve_topic(b) == kept
    assert len(store.facts(kept)) == 2


def test_rejected_question_is_not_asked_again(store):
    a = store.create_topic("x")
    b = store.create_topic("y")
    store.add_fact(a, "cricket batsman batting average strike rate", "fact")
    store.add_fact(b, "cricket batsman batting average strike rate", "fact")
    refresh_suggestions(store, force=True)
    store.answer_suggestion(store.pending_suggestions()[0]["id"], same=False)
    refresh_suggestions(store, force=True)
    assert store.pending_suggestions() == []


def test_search_finds_keyword_and_scopes_to_topic(store, tmp_path):
    t1 = topic_for_folder(store, str(tmp_path / "one"))
    t2 = topic_for_folder(store, str(tmp_path / "two"))
    store.add_fact(t1, "We use PostgreSQL for the ledger", "decision")
    store.add_fact(t2, "We use Redis for caching", "decision")
    hits = store.search("postgresql ledger")
    assert hits and "PostgreSQL" in hits[0].text
    assert all(h.topic_id == t2 for h in store.search("database", topic_id=t2))
