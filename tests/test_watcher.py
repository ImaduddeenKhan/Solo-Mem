import threading
import time

from conftest import claude_rows, write_jsonl

from onememory.paths import folder_key
from onememory.store import Store


def test_watcher_picks_up_new_chat(env, tmp_path):
    from onememory.ingest.watcher import watch

    (env / ".claude" / "projects").mkdir(parents=True)
    store = Store()
    threading.Thread(target=watch, args=(store,), daemon=True).start()
    time.sleep(1.5)

    cwd = str(tmp_path / "live")
    f = env / ".claude" / "projects" / folder_key(cwd) / "s9.jsonl"
    write_jsonl(f, claude_rows(cwd, "s9", [("user", "watch me"), ("assistant", "watching")]))

    deadline = time.time() + 15
    while time.time() < deadline:
        if store.session("claude-code:s9"):
            break
        time.sleep(0.5)
    row = store.session("claude-code:s9")
    assert row is not None and row["message_count"] == 2
