"""The one memory file: a single SQLite database holding everything.

Tables
  topics        one row per piece of work (a project, or "cricket batting stats")
  topic_keys    ways to recognise a topic (a folder key, a Gemini project hash, ...)
  facts         small curated memories agents save: goal, scope, done, next, ...
  sessions      one row per chat in any tool
  messages      raw chat text (only read on demand)
  chunks        searchable text (facts + message pieces) with embeddings
  chunks_fts    keyword index over chunks (FTS5)
  chunks_vec    vector index over chunks (sqlite-vec, when installed)
  suggestions   "is topic A the same as topic B?" questions for the user
  ingest_state  how far each chat log file has been read
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import numpy as np

from onememory.embed import from_blob, get_embedder, to_blob
from onememory.paths import db_path

log = logging.getLogger("onememory")

FACT_KINDS = ("goal", "scope", "done", "next", "decision", "fact", "note")
EMBED_CHARS = 600
EMBED_BATCH = 16

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    merged_into INTEGER REFERENCES topics(id)
);

CREATE TABLE IF NOT EXISTS topic_keys (
    key TEXT PRIMARY KEY,
    topic_id INTEGER NOT NULL REFERENCES topics(id)
);

CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY,
    topic_id INTEGER NOT NULL REFERENCES topics(id),
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    source TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS facts_topic ON facts(topic_id, status);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    tool TEXT NOT NULL,
    topic_id INTEGER REFERENCES topics(id),
    folder_key TEXT,
    folder_path TEXT,
    title TEXT,
    started_at TEXT,
    updated_at TEXT,
    message_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS sessions_topic ON sessions(topic_id, updated_at);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    ts TEXT
);
CREATE INDEX IF NOT EXISTS messages_session ON messages(session_id, id);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    topic_id INTEGER REFERENCES topics(id),
    kind TEXT NOT NULL,
    ref_id TEXT,
    session_id TEXT,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    embedding BLOB
);
CREATE INDEX IF NOT EXISTS chunks_topic ON chunks(topic_id);
CREATE INDEX IF NOT EXISTS chunks_session ON chunks(session_id);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text, content='chunks', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;

CREATE TABLE IF NOT EXISTS suggestions (
    id INTEGER PRIMARY KEY,
    topic_id INTEGER NOT NULL,
    other_topic_id INTEGER NOT NULL,
    score REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    UNIQUE(topic_id, other_topic_id)
);

CREATE TABLE IF NOT EXISTS ingest_state (
    path TEXT PRIMARY KEY,
    offset INTEGER NOT NULL DEFAULT 0,
    size INTEGER NOT NULL DEFAULT 0,
    mtime REAL NOT NULL DEFAULT 0,
    session_id TEXT
);

CREATE TABLE IF NOT EXISTS blind_spots (
    id INTEGER PRIMARY KEY,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    session_count INTEGER NOT NULL DEFAULT 0,
    message_count INTEGER NOT NULL DEFAULT 0,
    summary_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS blind_spots_created ON blind_spots(created_at);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class Hit:
    chunk_id: int
    topic_id: int | None
    kind: str
    ref_id: str | None
    session_id: str | None
    text: str
    score: float


class Store:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else db_path()
        self.conn = sqlite3.connect(
            self.path, timeout=30, check_same_thread=False, isolation_level=None
        )
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA busy_timeout=30000")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self.has_vec = self._load_vec()
        self._embedder_checked = False

    # ---------------------------------------------------------------- basics
    def close(self) -> None:
        self.conn.close()

    def q(self, sql: str, params: Iterable = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, tuple(params)).fetchall()

    def one(self, sql: str, params: Iterable = ()) -> sqlite3.Row | None:
        rows = self.q(sql, params)
        return rows[0] if rows else None

    def x(self, sql: str, params: Iterable = ()) -> sqlite3.Cursor:
        with self.lock:
            return self.conn.execute(sql, tuple(params))

    def tx(self):
        return _Tx(self)

    def get_meta(self, key: str) -> str | None:
        row = self.one("SELECT value FROM meta WHERE key=?", (key,))
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.x("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))

    # ---------------------------------------------------------------- vectors
    def _load_vec(self) -> bool:
        try:
            import sqlite_vec

            self.conn.enable_load_extension(True)
            sqlite_vec.load(self.conn)
            self.conn.enable_load_extension(False)
        except Exception as exc:
            log.info("sqlite-vec not available (%s); using numpy search", exc)
            return False
        return True

    def _ensure_embedder(self):
        """Make sure every stored vector came from the embedder in use; re-embed if not."""
        emb = get_embedder()
        if self._embedder_checked:
            return emb
        with self.lock:
            stored = self.get_meta("embedder")
            if stored != emb.name:
                if stored is not None:
                    log.warning("embedder changed %s -> %s; re-embedding", stored, emb.name)
                with self.tx():
                    self._rebuild_vectors(emb)
                    self.set_meta("embedder", emb.name)
            elif self.has_vec:
                self._create_vec_table(emb.dim)
            self._embedder_checked = True
        return emb

    def _create_vec_table(self, dim: int) -> None:
        if self.has_vec:
            self.conn.execute(
                f"CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0(embedding float[{dim}])"
            )

    def _rebuild_vectors(self, emb) -> None:
        """Forget old vectors; embed_pending() refills them in the background."""
        if self.has_vec:
            self.conn.execute("DROP TABLE IF EXISTS chunks_vec")
            self._create_vec_table(emb.dim)
        self.conn.execute("UPDATE chunks SET embedding=NULL")

    def _vec_table_exists(self) -> bool:
        if not self.has_vec:
            return False
        return (
            self.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunks_vec'")
            is not None
        )

    def _delete_chunks(self, where_sql: str, params: Iterable = ()) -> int:
        """Delete chunks AND their corresponding rows from chunks_vec."""
        params_t = tuple(params)
        ids = [r[0] for r in self.conn.execute(f"SELECT id FROM chunks WHERE {where_sql}", params_t).fetchall()]
        if not ids:
            return 0
        if self._vec_table_exists():
            for i in range(0, len(ids), 500):
                batch = ids[i : i + 500]
                marks = ",".join("?" * len(batch))
                self.conn.execute(f"DELETE FROM chunks_vec WHERE rowid IN ({marks})", batch)
        for i in range(0, len(ids), 500):
            batch = ids[i : i + 500]
            marks = ",".join("?" * len(batch))
            self.conn.execute(f"DELETE FROM chunks WHERE id IN ({marks})", batch)
        return len(ids)

    def _write_vector(self, chunk_id: int, vec: np.ndarray) -> None:
        blob = to_blob(vec)
        self.conn.execute("UPDATE chunks SET embedding=? WHERE id=?", (blob, chunk_id))
        if self.has_vec:
            self.conn.execute("DELETE FROM chunks_vec WHERE rowid=?", (chunk_id,))
            self.conn.execute(
                "INSERT INTO chunks_vec(rowid, embedding) VALUES (?, ?)", (chunk_id, blob)
            )

    def embed(self, texts: list[str]) -> np.ndarray:
        return self._ensure_embedder().embed([t[:EMBED_CHARS] for t in texts])

    def pending_embeddings(self) -> int:
        return self.one("SELECT COUNT(*) FROM chunks WHERE embedding IS NULL")[0]

    def embed_pending(self, limit: int | None = None, progress=None) -> int:
        """Fill in missing vectors, newest first. Safe to run from a background thread."""
        self._ensure_embedder()
        done = 0
        while limit is None or done < limit:
            take = EMBED_BATCH if limit is None else min(EMBED_BATCH, limit - done)
            rows = self.q(
                "SELECT id, text FROM chunks WHERE embedding IS NULL ORDER BY id DESC LIMIT ?",
                (take,),
            )
            if not rows:
                break
            vecs = self.embed([r["text"] for r in rows])
            with self.tx():
                for r, v in zip(rows, vecs):
                    self._write_vector(r["id"], v)
            done += len(rows)
            if progress:
                progress(len(rows))
        return done

    # ---------------------------------------------------------------- topics
    def resolve_topic(self, topic_id: int | None) -> int | None:
        seen = set()
        while topic_id is not None and topic_id not in seen:
            seen.add(topic_id)
            row = self.one("SELECT merged_into FROM topics WHERE id=?", (topic_id,))
            if row is None:
                return None
            if row["merged_into"] is None:
                return topic_id
            topic_id = row["merged_into"]
        return topic_id

    def topic(self, topic_id: int) -> sqlite3.Row | None:
        tid = self.resolve_topic(topic_id)
        return self.one("SELECT * FROM topics WHERE id=?", (tid,)) if tid else None

    def create_topic(self, name: str, ts: str | None = None) -> int:
        ts = ts or now()
        cur = self.x(
            "INSERT INTO topics(name, created_at, updated_at) VALUES (?, ?, ?)",
            (name, ts, ts),
        )
        return int(cur.lastrowid)

    def topic_for_key(self, key: str) -> int | None:
        row = self.one("SELECT topic_id FROM topic_keys WHERE key=?", (key,))
        return self.resolve_topic(row["topic_id"]) if row else None

    def add_topic_key(self, key: str, topic_id: int) -> None:
        self.x("INSERT OR REPLACE INTO topic_keys(key, topic_id) VALUES (?, ?)", (key, topic_id))

    def topic_keys(self, topic_id: int) -> list[str]:
        return [r["key"] for r in self.q("SELECT key FROM topic_keys WHERE topic_id=?", (topic_id,))]

    def touch_topic(self, topic_id: int, ts: str | None = None) -> None:
        self.x(
            "UPDATE topics SET updated_at=MAX(updated_at, ?) WHERE id=?",
            (ts or now(), topic_id),
        )

    def rename_topic(self, topic_id: int, name: str) -> None:
        self.x("UPDATE topics SET name=? WHERE id=?", (name, self.resolve_topic(topic_id)))

    def list_topics(self) -> list[sqlite3.Row]:
        return self.q(
            """
            SELECT t.*,
              (SELECT COUNT(*) FROM sessions s WHERE s.topic_id=t.id) AS session_count,
              (SELECT COUNT(*) FROM facts f WHERE f.topic_id=t.id AND f.status='active') AS fact_count
            FROM topics t WHERE t.merged_into IS NULL ORDER BY t.updated_at DESC
            """
        )

    def merge_topics(self, keep_id: int, drop_id: int) -> int:
        keep = self.resolve_topic(keep_id)
        drop = self.resolve_topic(drop_id)
        if keep is None or drop is None:
            raise ValueError("unknown topic id")
        if keep == drop:
            return keep
        with self.tx():
            for table in ("facts", "sessions", "chunks", "topic_keys"):
                self.conn.execute(f"UPDATE {table} SET topic_id=? WHERE topic_id=?", (keep, drop))
            self.conn.execute("UPDATE topics SET merged_into=? WHERE id=?", (keep, drop))
            self._merge_suggestions(keep, drop)
            ts = self.conn.execute(
                "SELECT MAX(updated_at) FROM topics WHERE id IN (?, ?)", (keep, drop)
            ).fetchone()[0]
            self.conn.execute("UPDATE topics SET updated_at=? WHERE id=?", (ts, keep))
        return keep

    def _merge_suggestions(self, keep: int, drop: int) -> None:
        """Rewrite suggestions mentioning `drop` onto `keep`, keeping rejections."""
        rows = self.conn.execute(
            "SELECT id, topic_id, other_topic_id, score, status FROM suggestions "
            "WHERE topic_id=? OR other_topic_id=?",
            (drop, drop),
        ).fetchall()
        for r in rows:
            a = keep if r["topic_id"] == drop else r["topic_id"]
            b = keep if r["other_topic_id"] == drop else r["other_topic_id"]
            self.conn.execute("DELETE FROM suggestions WHERE id=?", (r["id"],))
            if a == b:
                continue
            lo, hi = sorted((a, b))
            existing = self.conn.execute(
                "SELECT id, score, status FROM suggestions WHERE topic_id=? AND other_topic_id=?",
                (lo, hi),
            ).fetchone()
            if existing is None:
                self.conn.execute(
                    "INSERT INTO suggestions(topic_id, other_topic_id, score, status, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (lo, hi, r["score"], r["status"], now()),
                )
            elif r["status"] == "rejected" and existing["status"] != "rejected":
                self.conn.execute(
                    "UPDATE suggestions SET status='rejected' WHERE id=?", (existing["id"],)
                )

    # ---------------------------------------------------------------- facts
    def add_fact(
        self,
        topic_id: int,
        text: str,
        kind: str = "fact",
        source: str | None = None,
        replaces: int | None = None,
    ) -> int:
        kind = kind if kind in FACT_KINDS else "fact"
        ts = now()
        with self.tx():
            if replaces is not None:
                self.conn.execute(
                    "UPDATE facts SET status='archived' WHERE id=? AND topic_id=?",
                    (replaces, topic_id),
                )
                self._delete_chunks("kind='fact' AND ref_id=?", (str(replaces),))
            if kind in ("goal", "scope"):
                old = self.conn.execute(
                    "SELECT id FROM facts WHERE topic_id=? AND kind=? AND status='active'",
                    (topic_id, kind),
                ).fetchall()
                for r in old:
                    self.conn.execute("UPDATE facts SET status='archived' WHERE id=?", (r["id"],))
                    self._delete_chunks("kind='fact' AND ref_id=?", (str(r["id"]),))
            cur = self.conn.execute(
                "INSERT INTO facts(topic_id, kind, text, source, created_at) VALUES (?, ?, ?, ?, ?)",
                (topic_id, kind, text, source, ts),
            )
            fact_id = int(cur.lastrowid)
        self.add_chunks([(topic_id, "fact", str(fact_id), None, f"[{kind}] {text}", ts)], embed_now=True)
        self.touch_topic(topic_id, ts)
        return fact_id

    def fact(self, fact_id: int) -> sqlite3.Row | None:
        return self.one("SELECT * FROM facts WHERE id=?", (fact_id,))

    def archive_fact(self, fact_id: int) -> bool:
        with self.tx():
            cur = self.conn.execute(
                "UPDATE facts SET status='archived' WHERE id=? AND status='active'", (fact_id,)
            )
            self._delete_chunks("kind='fact' AND ref_id=?", (str(fact_id),))
            return cur.rowcount > 0

    def facts(self, topic_id: int, kinds: Iterable[str] | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM facts WHERE topic_id=? AND status='active'"
        params: list = [topic_id]
        if kinds:
            kinds = list(kinds)
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            params += kinds
        return self.q(sql + " ORDER BY id DESC", params)

    # ---------------------------------------------------------------- sessions
    def session(self, session_id: str) -> sqlite3.Row | None:
        return self.one("SELECT * FROM sessions WHERE id=?", (session_id,))

    def upsert_session(self, **fields) -> None:
        cols = ",".join(fields)
        marks = ",".join("?" * len(fields))
        updates = ",".join(f"{k}=COALESCE(excluded.{k}, {k})" for k in fields if k != "id")
        self.x(
            f"INSERT INTO sessions({cols}) VALUES ({marks}) "
            f"ON CONFLICT(id) DO UPDATE SET {updates}",
            fields.values(),
        )

    def clear_session(self, session_id: str) -> None:
        with self.tx():
            self._delete_chunks("session_id=?", (session_id,))
            self.conn.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
            self.conn.execute("UPDATE sessions SET message_count=0 WHERE id=?", (session_id,))

    def add_messages(self, session_id: str, msgs: list[tuple[str, str, str | None]]) -> None:
        if not msgs:
            return
        with self.tx():
            self.conn.executemany(
                "INSERT INTO messages(session_id, role, text, ts) VALUES (?, ?, ?, ?)",
                [(session_id, role, text, ts) for role, text, ts in msgs],
            )
            self.conn.execute(
                "UPDATE sessions SET message_count=message_count+? WHERE id=?",
                (len(msgs), session_id),
            )

    def set_session_topic(self, session_id: str, topic_id: int) -> None:
        with self.tx():
            self.conn.execute("UPDATE sessions SET topic_id=? WHERE id=?", (topic_id, session_id))
            self.conn.execute("UPDATE chunks SET topic_id=? WHERE session_id=?", (topic_id, session_id))

    def sessions_for_topic(self, topic_id: int, limit: int = 5) -> list[sqlite3.Row]:
        return self.q(
            "SELECT * FROM sessions WHERE topic_id=? ORDER BY updated_at DESC LIMIT ?",
            (topic_id, limit),
        )

    def messages(self, session_id: str, limit: int = 40, offset: int = 0) -> list[sqlite3.Row]:
        return self.q(
            "SELECT * FROM messages WHERE session_id=? ORDER BY id LIMIT ? OFFSET ?",
            (session_id, limit, offset),
        )

    def last_messages(self, session_id: str, limit: int = 40) -> list[sqlite3.Row]:
        rows = self.q(
            "SELECT * FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        )
        return list(reversed(rows))

    # ---------------------------------------------------------------- chunks + search
    def add_chunks(
        self,
        items: list[tuple[int | None, str, str | None, str | None, str, str]],
        embed_now: bool = False,
    ) -> None:
        """items: (topic_id, kind, ref_id, session_id, text, created_at).

        Without embed_now the text is keyword-searchable at once and gets its
        vector later from embed_pending().
        """
        if not items:
            return
        vecs = self.embed([it[4] for it in items]) if embed_now else [None] * len(items)
        with self.tx():
            for it, vec in zip(items, vecs):
                cur = self.conn.execute(
                    "INSERT INTO chunks(topic_id, kind, ref_id, session_id, text, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    it,
                )
                if vec is not None:
                    self._write_vector(int(cur.lastrowid), vec)

    def search(self, query: str, topic_id: int | None = None, limit: int = 5) -> list[Hit]:
        """Hybrid search: keyword (FTS5) + meaning (vectors), merged by rank fusion."""
        pool = max(limit * 6, 30)
        scores: dict[int, float] = {}

        fts_query = _fts_query(query)
        if fts_query:
            sql = "SELECT c.id FROM chunks_fts f JOIN chunks c ON c.id=f.rowid WHERE chunks_fts MATCH ?"
            params: list = [fts_query]
            if topic_id is not None:
                sql += " AND c.topic_id=?"
                params.append(topic_id)
            sql += " ORDER BY bm25(chunks_fts) LIMIT ?"
            params.append(pool)
            for rank, r in enumerate(self.q(sql, params)):
                scores[r["id"]] = scores.get(r["id"], 0) + 1 / (60 + rank)

        qvec = self.embed([query])[0]
        for rank, cid in enumerate(self._vector_ids(qvec, topic_id, pool)):
            scores[cid] = scores.get(cid, 0) + 1 / (60 + rank)

        top = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        hits = []
        for cid, score in top:
            r = self.one("SELECT * FROM chunks WHERE id=?", (cid,))
            if r:
                hits.append(
                    Hit(r["id"], r["topic_id"], r["kind"], r["ref_id"], r["session_id"], r["text"], score)
                )
        return hits

    def _vector_ids(self, qvec: np.ndarray, topic_id: int | None, k: int) -> list[int]:
        if self._vec_table_exists():
            fetch = k if topic_id is None else max(k * 10, 100)
            rows = self.q(
                "SELECT rowid FROM chunks_vec WHERE embedding MATCH ? AND k = ? ORDER BY distance",
                (to_blob(qvec), fetch),
            )
            ids = [r["rowid"] for r in rows]
            if topic_id is None:
                return ids[:k]
            if ids:
                marks = ",".join("?" * len(ids))
                keep = {
                    r["id"]
                    for r in self.q(
                        f"SELECT id FROM chunks WHERE topic_id=? AND id IN ({marks})", [topic_id, *ids]
                    )
                }
                ids = [i for i in ids if i in keep]
                if len(ids) >= k:
                    return ids[:k]
        sql = "SELECT id, embedding FROM chunks WHERE embedding IS NOT NULL"
        params: list = []
        if topic_id is not None:
            sql += " AND topic_id=?"
            params.append(topic_id)
        rows = self.q(sql, params)
        if not rows:
            return []
        mat = np.stack([from_blob(r["embedding"]) for r in rows])
        sims = mat @ qvec
        order = np.argsort(-sims)[:k]
        return [rows[i]["id"] for i in order]

    def corpus_center(self) -> np.ndarray | None:
        """Average of what users write. Subtracting it removes the "every coding chat
        looks alike" direction, so topic comparisons focus on what is distinctive."""
        with self.lock:
            count = self.one(
                "SELECT COUNT(*) FROM chunks WHERE embedding IS NOT NULL AND kind IN ('fact','user')"
            )[0]
            cached = getattr(self, "_center", None)
            if cached is not None and cached[0] == count:
                return cached[1]
            if count < 20:
                center = None
            else:
                rows = self.q(
                    "SELECT embedding FROM chunks WHERE embedding IS NOT NULL AND kind IN ('fact','user')"
                )
                center = np.mean(np.stack([from_blob(r["embedding"]) for r in rows]), axis=0)
            self._center = (count, center)
            return center

    def center(self, vec: np.ndarray) -> np.ndarray:
        c = self.corpus_center()
        v = vec - c if c is not None else vec
        n = np.linalg.norm(v)
        return v / n if n else v

    def topic_vector(self, topic_id: int, sample: int = 60) -> np.ndarray | None:
        rows = self.q(
            "SELECT embedding FROM chunks WHERE topic_id=? AND embedding IS NOT NULL "
            "AND kind IN ('fact','user') ORDER BY id DESC LIMIT ?",
            (topic_id, sample),
        )
        if not rows:
            return None
        return self.center(np.mean(np.stack([from_blob(r["embedding"]) for r in rows]), axis=0))

    # ---------------------------------------------------------------- suggestions
    def add_suggestion(self, topic_id: int, other_id: int, score: float) -> None:
        a, b = sorted((topic_id, other_id))
        self.x(
            "INSERT OR IGNORE INTO suggestions(topic_id, other_topic_id, score, created_at) "
            "VALUES (?, ?, ?, ?)",
            (a, b, score, now()),
        )

    def pending_suggestions(self, topic_id: int | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM suggestions WHERE status='pending'"
        params: list = []
        if topic_id is not None:
            sql += " AND (topic_id=? OR other_topic_id=?)"
            params = [topic_id, topic_id]
        rows = self.q(sql + " ORDER BY score DESC", params)
        live = []
        for r in rows:
            a, b = self.resolve_topic(r["topic_id"]), self.resolve_topic(r["other_topic_id"])
            if a is None or b is None or a == b:
                self.x("UPDATE suggestions SET status='accepted' WHERE id=?", (r["id"],))
            else:
                live.append(r)
        return live

    def answer_suggestion(self, suggestion_id: int, same: bool) -> int | None:
        r = self.one("SELECT * FROM suggestions WHERE id=?", (suggestion_id,))
        if r is None:
            raise ValueError("unknown suggestion id")
        if not same:
            self.x("UPDATE suggestions SET status='rejected' WHERE id=?", (suggestion_id,))
            return None
        return self.merge_topics(r["topic_id"], r["other_topic_id"])

    def is_rejected(self, a: int, b: int) -> bool:
        ra, rb = self.resolve_topic(a), self.resolve_topic(b)
        if ra is None or rb is None:
            return False
        lo, hi = sorted((ra, rb))
        return self.one(
            "SELECT 1 FROM suggestions WHERE topic_id=? AND other_topic_id=? AND status='rejected'",
            (lo, hi),
        ) is not None

    # ---------------------------------------------------------------- ingest state
    def ingest_state(self, path: str) -> sqlite3.Row | None:
        return self.one("SELECT * FROM ingest_state WHERE path=?", (path,))

    def set_ingest_state(
        self, path: str, offset: int, size: int, mtime: float, session_id: str | None
    ) -> None:
        self.x(
            "INSERT OR REPLACE INTO ingest_state(path, offset, size, mtime, session_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (path, offset, size, mtime, session_id),
        )

    # ---------------------------------------------------------------- blind spots
    def recent_activity(
        self, since_iso: str, limit_sessions: int = 30, limit_msgs: int = 16
    ) -> tuple[list[dict], list[sqlite3.Row]]:
        """Return recent sessions (with sample messages) and saved facts since `since_iso`."""
        sessions = self.q(
            "SELECT s.*, t.name AS topic_name FROM sessions s "
            "LEFT JOIN topics t ON t.id=s.topic_id "
            "WHERE s.updated_at >= ? ORDER BY s.updated_at DESC LIMIT ?",
            (since_iso, limit_sessions),
        )
        out_sessions: list[dict] = []
        for s in sessions:
            msgs = self.q(
                "SELECT role, text, ts FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?",
                (s["id"], limit_msgs),
            )
            out_sessions.append(
                {
                    "id": s["id"],
                    "tool": s["tool"],
                    "topic": s["topic_name"] or "untitled",
                    "title": s["title"] or "",
                    "updated_at": s["updated_at"] or "",
                    "message_count": s["message_count"],
                    "messages": [
                        {"role": m["role"], "text": m["text"], "ts": m["ts"] or ""}
                        for m in reversed(msgs)
                    ],
                }
            )
        facts = self.q(
            "SELECT f.id, f.kind, f.text, f.created_at, t.name AS topic_name "
            "FROM facts f LEFT JOIN topics t ON t.id=f.topic_id "
            "WHERE f.status='active' AND f.created_at >= ? ORDER BY f.created_at DESC LIMIT 80",
            (since_iso,),
        )
        return out_sessions, facts

    def save_blindspot_report(
        self,
        window_start: str,
        window_end: str,
        provider: str,
        model: str,
        session_count: int,
        message_count: int,
        summary_json: str,
    ) -> int:
        ts = now()
        cur = self.x(
            "INSERT INTO blind_spots(window_start, window_end, provider, model, "
            "session_count, message_count, summary_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (window_start, window_end, provider, model, session_count, message_count, summary_json, ts),
        )
        return int(cur.lastrowid)

    def list_blindspot_reports(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.q(
            "SELECT * FROM blind_spots ORDER BY id DESC LIMIT ?", (limit,)
        )

    def get_blindspot_report(self, report_id: int) -> sqlite3.Row | None:
        return self.one("SELECT * FROM blind_spots WHERE id=?", (report_id,))

    def delete_blindspot_report(self, report_id: int) -> bool:
        cur = self.x("DELETE FROM blind_spots WHERE id=?", (report_id,))
        return cur.rowcount > 0

    def stats(self) -> dict:
        def count(sql: str) -> int:
            return self.one(sql)[0]

        return {
            "db": str(self.path),
            "size_mb": round(self.path.stat().st_size / 1e6, 2) if self.path.exists() else 0,
            "topics": count("SELECT COUNT(*) FROM topics WHERE merged_into IS NULL"),
            "facts": count("SELECT COUNT(*) FROM facts WHERE status='active'"),
            "sessions": count("SELECT COUNT(*) FROM sessions"),
            "messages": count("SELECT COUNT(*) FROM messages"),
            "chunks": count("SELECT COUNT(*) FROM chunks"),
            "pending_questions": count("SELECT COUNT(*) FROM suggestions WHERE status='pending'"),
            "blind_spot_reports": count("SELECT COUNT(*) FROM blind_spots"),
            "vector_index": "sqlite-vec" if self.has_vec else "numpy",
            "embedder": self.get_meta("embedder") or "(not used yet)",
        }


class _Tx:
    """Re-entrant transaction: only the outermost block issues BEGIN/COMMIT."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def __enter__(self):
        self.store.lock.acquire()
        self.outer = not self.store.conn.in_transaction
        if self.outer:
            self.store.conn.execute("BEGIN IMMEDIATE")
        return self.store.conn

    def __exit__(self, exc_type, exc, tb):
        try:
            if self.outer:
                self.store.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self.store.lock.release()
        return False


_TOKEN = re.compile(r"\w+", re.UNICODE)


def _fts_query(text: str) -> str:
    tokens = [t for t in _TOKEN.findall(text.lower()) if len(t) > 1]
    return " OR ".join(f'"{t}"' for t in tokens[:32])
