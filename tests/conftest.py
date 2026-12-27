import json
from pathlib import Path

import pytest


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Fake home + data dir + fast embedder. Real configs and memory are never touched."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ONEMEMORY_HOME", str(home))
    monkeypatch.setenv("ONEMEMORY_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ONEMEMORY_EMBEDDER", "hash")
    from onememory.embed import get_embedder

    get_embedder.cache_clear()
    yield home
    get_embedder.cache_clear()


@pytest.fixture()
def store(env):
    from onememory.store import Store

    s = Store()
    yield s
    s.close()


def write_jsonl(path: Path, rows: list[dict], mode: str = "w") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, mode, encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


def claude_rows(cwd: str, sid: str, pairs: list[tuple[str, str]]) -> list[dict]:
    rows = []
    for i, (role, text) in enumerate(pairs):
        content = text if role == "user" else [{"type": "text", "text": text}]
        rows.append(
            {
                "type": role, "cwd": cwd, "sessionId": sid, "isSidechain": False,
                "timestamp": f"2026-09-01T10:00:{i:02d}Z",
                "message": {"role": role, "content": content},
            }
        )
    return rows


def codex_rows(cwd: str, sid: str, pairs: list[tuple[str, str]], meta: bool = True) -> list[dict]:
    rows = []
    if meta:
        rows.append({"type": "session_meta", "timestamp": "2026-09-02T10:00:00Z", "payload": {"id": sid, "cwd": cwd}})
        rows.append(
            {
                "type": "response_item", "timestamp": "2026-09-02T10:00:00Z",
                "payload": {"type": "message", "role": "user", "content": [
                    {"type": "input_text", "text": f"<environment_context>\n<cwd>{cwd}</cwd>\n</environment_context>"}
                ]},
            }
        )
    for i, (role, text) in enumerate(pairs):
        kind = "input_text" if role == "user" else "output_text"
        rows.append(
            {
                "type": "response_item", "timestamp": f"2026-09-02T10:01:{i:02d}Z",
                "payload": {"type": "message", "role": role, "content": [{"type": kind, "text": text}]},
            }
        )
    return rows


def cursor_rows(pairs: list[tuple[str, str]]) -> list[dict]:
    out = []
    for role, text in pairs:
        if role == "user":
            text = f"<timestamp>now</timestamp>\n<user_query>\n{text}\n</user_query>"
        out.append({"role": role, "message": {"content": [{"type": "text", "text": text}]}})
    return out
