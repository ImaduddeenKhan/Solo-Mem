import json
from pathlib import Path

from conftest import codex_rows, write_jsonl
from typer.testing import CliRunner

from onememory.cli import app
from onememory.ingest import ingest_all
from onememory.ingest.base import clean_user_text
from onememory.installers import get_installer
from onememory.installers.base import json_mcp_install, json_mcp_uninstall, remove_block, replace_block
from onememory.redact import redact
from onememory.topics import refresh_suggestions, topic_for_folder


def test_chunks_vec_cleaned_on_replace_goal_archive_and_clear(store, tmp_path):
    tid = topic_for_folder(store, str(tmp_path / "proj"))
    g1 = store.add_fact(tid, "old unique goal alpha", "goal")
    n1 = store.add_fact(tid, "old next beta", "next")
    store.add_fact(tid, "new goal gamma", "goal")
    store.add_fact(tid, "done delta", "done", replaces=n1)
    f1 = store.add_fact(tid, "wrong fact epsilon", "fact")
    assert store.archive_fact(f1) is True
    assert store.archive_fact(f1) is False

    # Superseded goal, replaced next, and archived fact must be gone from chunks & search.
    assert store.one("SELECT COUNT(*) FROM chunks WHERE kind='fact'")[0] == 2
    if store._vec_table_exists():
        vec_ids = {r[0] for r in store.q("SELECT rowid FROM chunks_vec")}
        chunk_ids = {r[0] for r in store.q("SELECT id FROM chunks")}
        assert vec_ids == chunk_ids

    assert all("alpha" not in h.text for h in store.search("alpha", topic_id=tid))
    assert all("epsilon" not in h.text for h in store.search("epsilon", topic_id=tid))

    # clear_session must also clean chunks_vec.
    store.upsert_session(id="s:1", tool="gemini-cli", topic_id=tid)
    store.add_messages("s:1", [("user", "hello gemini world", "2026-09-01T00:00:00+00:00")])
    store.add_chunks([(tid, "user", None, "s:1", "hello gemini world", "2026-09-01T00:00:00+00:00")], embed_now=True)
    store.clear_session("s:1")
    if store._vec_table_exists():
        vec_ids = {r[0] for r in store.q("SELECT rowid FROM chunks_vec")}
        chunk_ids = {r[0] for r in store.q("SELECT id FROM chunks")}
        assert vec_ids == chunk_ids


def test_rejection_survives_topic_merge(store):
    a = store.create_topic("alpha")
    b = store.create_topic("beta")
    c = store.create_topic("gamma")
    store.add_fact(a, "cricket batting stats runs average", "fact")
    store.add_fact(b, "cricket batting stats runs average", "fact")
    refresh_suggestions(store, force=True)
    q = store.pending_suggestions()[0]
    store.answer_suggestion(q["id"], same=False)
    assert store.is_rejected(a, b)

    # Merge a into c -> (c, b) must stay rejected.
    kept = store.merge_topics(c, a)
    assert store.is_rejected(kept, b)
    refresh_suggestions(store, force=True)
    assert store.pending_suggestions() == []


def test_refresh_suggestions_skips_when_no_embedder(store):
    a = store.create_topic("one")
    b = store.create_topic("two")
    assert a != b
    # No embedder initialized yet -> must not trigger embedder warmup or create suggestions.
    assert refresh_suggestions(store, force=True) == 0
    assert store.get_meta("embedder") is None


def test_codex_meta_only_then_append_preserves_session_and_folder(env, store, tmp_path):
    cwd = str(tmp_path / "codex-app")
    f = env / ".codex" / "sessions" / "rollout-meta.jsonl"
    write_jsonl(f, [{"type": "session_meta", "timestamp": "2026-09-02T10:00:00Z", "payload": {"id": "m1", "cwd": cwd}}])
    ingest_all(store)
    assert store.one("SELECT COUNT(*) FROM sessions")[0] == 0

    write_jsonl(f, codex_rows(cwd, "m1", [("user", "first real prompt")], meta=False), mode="a")
    ingest_all(store)
    row = store.session("codex:m1")
    assert row is not None
    assert row["message_count"] == 1
    assert row["folder_path"] == cwd


def test_clean_user_text_keeps_hyphenated_html_tags():
    raw = "Fix layout in <my-component>hello</my-component>\n<system-reminder>ignore me</system-reminder>"
    cleaned = clean_user_text(raw)
    assert "<my-component>hello</my-component>" in cleaned
    assert "ignore me" not in cleaned


def test_redact_masks_secrets(monkeypatch):
    fake_gh = "ghp_" + "a" * 24
    fake_oa = "sk-proj-" + "b" * 24
    fake_ant = "sk-ant-" + "c" * 24
    fake_aws = "AKIA" + "0" * 16
    sample = f"keys: {fake_gh} {fake_oa} {fake_ant} {fake_aws} Authorization: Bearer supersecret.jwt.token"
    out = redact(sample)
    assert fake_gh not in out
    assert fake_oa not in out
    assert fake_ant not in out
    assert fake_aws not in out
    assert "supersecret.jwt.token" not in out
    assert "[REDACTED:GITHUB_TOKEN]" in out

    monkeypatch.setenv("ONEMEMORY_REDACT", "0")
    assert redact(sample) == sample


def test_ignore_file_skips_excluded_folders(env, store, tmp_path):
    secret_proj = tmp_path / "client-secret"
    normal_proj = tmp_path / "open-proj"
    secret_proj.mkdir()
    normal_proj.mkdir()
    ignore = Path(env).parent / "data" / "ignore"
    ignore.parent.mkdir(parents=True, exist_ok=True)
    ignore.write_text(f"# sensitive repo\n{secret_proj}\n", encoding="utf-8")

    write_jsonl(env / ".codex" / "sessions" / "a.jsonl", codex_rows(str(secret_proj), "sec1", [("user", "secret stuff")]))
    write_jsonl(env / ".codex" / "sessions" / "b.jsonl", codex_rows(str(normal_proj), "pub1", [("user", "public stuff")]))
    ingest_all(store)
    assert store.session("codex:sec1") is None
    assert store.session("codex:pub1") is not None


def test_shared_gemini_rules_kept_until_both_removed(env):
    runner = CliRunner()
    (env / ".gemini" / "antigravity").mkdir(parents=True)
    (env / ".gemini" / "settings.json").write_text("{}", encoding="utf-8")
    get_installer("gemini-cli").install()
    get_installer("antigravity").install()

    rules_file = env / ".gemini" / "GEMINI.md"
    assert rules_file.exists()

    res = runner.invoke(app, ["uninstall", "--tools", "gemini-cli"])
    assert res.exit_code == 0
    assert rules_file.exists(), "shared GEMINI.md must stay while Antigravity is connected"

    res = runner.invoke(app, ["uninstall", "--tools", "antigravity"])
    assert res.exit_code == 0
    assert not rules_file.exists()


def test_json_mcp_handles_non_dict_and_null(tmp_path):
    bad = tmp_path / "list.json"
    bad.write_text("[1, 2, 3]", encoding="utf-8")
    assert json_mcp_install(bad, {"command": "py"}, dry_run=False).action.startswith("skipped")
    assert json_mcp_uninstall(bad, dry_run=False).action == "unchanged"

    nul = tmp_path / "null.json"
    nul.write_text('{"mcpServers": null}', encoding="utf-8")
    assert json_mcp_install(nul, {"command": "py"}, dry_run=False).action == "added"
    assert json.loads(nul.read_text(encoding="utf-8"))["mcpServers"]["onememory"] == {"command": "py"}


def test_block_markers_ignore_reversed_order():
    text = "END before START\n"
    assert replace_block(text, "START\nnew\nEND", "START", "END").endswith("START\nnew\nEND\n")
    assert remove_block(text, "START", "END") == text


def test_cli_doctor_and_error_messages(env):
    runner = CliRunner()
    res = runner.invoke(app, ["setup", "--tools", "does-not-exist"])
    assert res.exit_code == 1
    assert "Unknown tool(s)" in res.output

    res = runner.invoke(app, ["topics", "rename", "999", "nope"])
    assert res.exit_code == 1

    res = runner.invoke(app, ["topics", "link", "999", "998"])
    assert res.exit_code == 1

    res = runner.invoke(app, ["forget", "999"])
    assert res.exit_code == 1

    (env / ".claude").mkdir(parents=True)
    get_installer("claude-code").install()
    res = runner.invoke(app, ["doctor"])
    assert res.exit_code == 0
    assert "All checks passed." in res.output

    res = runner.invoke(app, ["scan"])
    assert res.exit_code == 0
    assert "Claude Code" in res.output
