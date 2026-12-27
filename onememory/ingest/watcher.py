"""Background watcher: re-reads chat logs a few seconds after any tool writes them."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from onememory.ingest import all_ingestors, ingest_all
from onememory.store import Store
from onememory.topics import refresh_suggestions

log = logging.getLogger("onememory")

DEBOUNCE_SECONDS = 3.0


class _Handler(FileSystemEventHandler):
    def __init__(self, pending: dict[str, float], lock: threading.Lock) -> None:
        self.pending = pending
        self.lock = lock

    def on_any_event(self, event) -> None:
        if event.is_directory:
            return
        path = getattr(event, "dest_path", "") or event.src_path
        if str(path).endswith((".jsonl", ".json")):
            with self.lock:
                self.pending[str(path)] = time.time()


def watch(store: Store, on_update=None) -> None:
    """Block forever, ingesting changed files. Ctrl+C to stop."""
    ingest_all(store, embed_limit=None)
    ingestors = all_ingestors()
    pending: dict[str, float] = {}
    lock = threading.Lock()
    observer = Observer()
    handler = _Handler(pending, lock)
    watched: set[str] = set()

    def attach_roots() -> None:
        for ing in ingestors:
            for root in ing.roots():
                rstr = str(root)
                if rstr not in watched and root.exists():
                    observer.schedule(handler, rstr, recursive=True)
                    watched.add(rstr)
                    log.info("watching %s", rstr)

    attach_roots()
    observer.start()
    last_root_scan = time.time()
    try:
        while True:
            time.sleep(1)
            now = time.time()
            if now - last_root_scan >= 30:
                attach_roots()
                last_root_scan = now
            with lock:
                ready = [p for p, t in pending.items() if now - t >= DEBOUNCE_SECONDS]
                for p in ready:
                    del pending[p]
            touched = set()
            for p in ready:
                path = Path(p)
                for ing in ingestors:
                    if any(_under(path, r) for r in ing.roots()) and ing.owns_path(path):
                        try:
                            tid = ing.ingest_file(store, path)
                        except Exception as exc:
                            log.warning("failed to read %s: %s", path, exc)
                            tid = None
                        if tid is not None:
                            touched.add(tid)
                        break
            if touched:
                store.embed_pending()
                refresh_suggestions(store, sorted(touched))
                if on_update:
                    on_update(touched)
    finally:
        observer.stop()
        observer.join()


def _under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False
