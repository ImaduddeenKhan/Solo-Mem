"""Unified local web dashboard for Solo-Mem + Blind Spot Finder.

Runs on http://127.0.0.1:<port> using Starlette + Uvicorn (already installed
as dependencies of `mcp`, so no extra packages are required).
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from onememory.blindspot import (
    format_report_row,
    has_report_today,
    load_config,
    public_config,
    run_analysis,
    save_config,
    test_connection,
)
from onememory.brief import build_brief, clip
from onememory.ingest import ingest_all
from onememory.installers import INSTALLERS, get_installer
from onememory.instructions import RULES
from onememory.store import FACT_KINDS, Store

log = logging.getLogger("onememory.dashboard")

UI_HTML = Path(__file__).parent / "ui" / "index.html"

AGENT_SETUP_PROMPT = (
    "Set up Solo-Mem (onememory) on my machine from https://github.com/ImaduddeenKhan/Solo-Mem.\n"
    "1. Install with `uv tool install git+https://github.com/ImaduddeenKhan/Solo-Mem.git` "
    "(or `pipx install git+https://github.com/ImaduddeenKhan/Solo-Mem.git`).\n"
    "2. Run `onememory setup` to connect my installed AI agents and index chat history.\n"
    "3. Run `onememory doctor` and verify all checks pass.\n"
    "4. Tell me which tools were connected and remind me to restart them."
)


def _store() -> Store:
    return Store()


def _tools_status() -> list[dict]:
    from onememory.scanner import chat_counts, scan as do_scan

    counts = chat_counts()
    out = []
    for f in do_scan():
        if not f.found:
            continue
        inst = get_installer(f.spec.id) if f.spec.installer else None
        st = inst.status() if inst else {"mcp": False, "rules": None}
        out.append(
            {
                "id": f.spec.id,
                "name": f.spec.name,
                "supported": inst is not None,
                "mcp": bool(st["mcp"]),
                "rules": st["rules"],
                "chats": counts.get(f.spec.id) if f.spec.has_chat_reader else None,
            }
        )
    return out


def _daily_scheduler(stop_event: threading.Event) -> None:
    """When auto_daily is enabled, generate one Blind Spot summary per day."""
    while not stop_event.wait(300):
        try:
            cfg = load_config()
            if not cfg.get("auto_daily"):
                continue
            if cfg.get("provider") != "ollama" and not cfg.get("api_key") and cfg.get("provider") != "custom":
                continue
            s = _store()
            try:
                if not has_report_today(s):
                    log.info("Running scheduled daily Blind Spot Finder analysis")
                    run_analysis(s, days=int(cfg.get("default_days", 1)))
            finally:
                s.close()
        except Exception as exc:
            log.warning("Scheduled daily blind spot analysis failed: %s", exc)


def create_app() -> Starlette:
    stop_event = threading.Event()

    async def index(request: Request):
        return HTMLResponse(UI_HTML.read_text(encoding="utf-8"))

    async def api_overview(request: Request):
        def load():
            s = _store()
            try:
                suggestions = []
                for q in s.pending_suggestions():
                    a, b = s.topic(q["topic_id"]), s.topic(q["other_topic_id"])
                    if a and b and a["id"] != b["id"]:
                        suggestions.append(
                            {
                                "id": q["id"],
                                "topic_a": {"id": a["id"], "name": a["name"]},
                                "topic_b": {"id": b["id"], "name": b["name"]},
                                "score": round(float(q["score"]), 2),
                            }
                        )
                recent_sessions = [
                    {
                        "id": r["id"],
                        "tool": r["tool"],
                        "topic_id": r["topic_id"],
                        "title": clip(r["title"] or "", 90),
                        "updated_at": r["updated_at"],
                        "message_count": r["message_count"],
                    }
                    for r in s.q("SELECT * FROM sessions ORDER BY updated_at DESC LIMIT 8")
                ]
                latest = s.list_blindspot_reports(limit=1)
                return {
                    "stats": s.stats(),
                    "pending_vectors": s.pending_embeddings(),
                    "tools": _tools_status(),
                    "suggestions": suggestions,
                    "recent_sessions": recent_sessions,
                    "latest_report": format_report_row(latest[0]) if latest else None,
                    "blindspot_configured": bool(public_config()["has_key"] or public_config()["provider"] == "ollama"),
                }
            finally:
                s.close()

        return JSONResponse(await asyncio.to_thread(load))

    async def api_topics(request: Request):
        def load():
            s = _store()
            try:
                out = []
                for t in s.list_topics():
                    rows = s.q(
                        "SELECT DISTINCT tool, folder_path FROM sessions WHERE topic_id=? ORDER BY updated_at DESC",
                        (t["id"],),
                    )
                    out.append(
                        {
                            "id": t["id"],
                            "name": t["name"],
                            "session_count": t["session_count"],
                            "fact_count": t["fact_count"],
                            "updated_at": t["updated_at"],
                            "tools": sorted({r["tool"] for r in rows}),
                            "folder": next((r["folder_path"] for r in rows if r["folder_path"]), ""),
                        }
                    )
                return {"topics": out}
            finally:
                s.close()

        return JSONResponse(await asyncio.to_thread(load))

    async def api_topic_detail(request: Request):
        tid = int(request.path_params["topic_id"])

        def load():
            s = _store()
            try:
                t = s.topic(tid)
                if t is None:
                    return None
                return {
                    "topic": dict(t),
                    "brief": build_brief(s, t["id"], 300),
                    "facts": [dict(f) for f in s.facts(t["id"])],
                    "sessions": [dict(r) for r in s.sessions_for_topic(t["id"], limit=15)],
                }
            finally:
                s.close()

        data = await asyncio.to_thread(load)
        if data is None:
            return JSONResponse({"error": "Topic not found"}, status_code=404)
        return JSONResponse(data)

    async def api_add_fact(request: Request):
        tid = int(request.path_params["topic_id"])
        body = await request.json()
        text = str(body.get("text") or "").strip()
        kind = str(body.get("kind") or "fact").lower().strip()
        if not text:
            return JSONResponse({"error": "Memory text is required"}, status_code=400)
        if kind not in FACT_KINDS:
            kind = "fact"

        def save():
            s = _store()
            try:
                resolved = s.resolve_topic(tid)
                if resolved is None:
                    return None
                fid = s.add_fact(resolved, text, kind, source="dashboard")
                return {"id": fid, "topic_id": resolved, "kind": kind, "text": text}
            finally:
                s.close()

        res = await asyncio.to_thread(save)
        if res is None:
            return JSONResponse({"error": "Topic not found"}, status_code=404)
        return JSONResponse(res, status_code=201)

    async def api_delete_fact(request: Request):
        fid = int(request.path_params["fact_id"])

        def do():
            s = _store()
            try:
                return s.archive_fact(fid)
            finally:
                s.close()

        ok = await asyncio.to_thread(do)
        return JSONResponse({"ok": ok}, status_code=200 if ok else 404)

    async def api_search(request: Request):
        query = request.query_params.get("q", "").strip()
        topic_param = request.query_params.get("topic_id", "")
        if not query:
            return JSONResponse({"hits": []})
        tid = int(topic_param) if topic_param.isdigit() else None

        def run():
            s = _store()
            try:
                hits = s.search(query, topic_id=tid, limit=12)
                out = []
                for h in hits:
                    t = s.topic(h.topic_id) if h.topic_id else None
                    out.append(
                        {
                            "chunk_id": h.chunk_id,
                            "topic_id": h.topic_id,
                            "topic_name": t["name"] if t else "untitled",
                            "kind": h.kind,
                            "ref_id": h.ref_id,
                            "session_id": h.session_id,
                            "text": clip(h.text, 360),
                            "score": round(h.score, 4),
                        }
                    )
                return {"hits": out}
            finally:
                s.close()

        return JSONResponse(await asyncio.to_thread(run))

    async def api_answer_suggestion(request: Request):
        qid = int(request.path_params["qid"])
        body = await request.json()
        same = bool(body.get("same", False))

        def do():
            s = _store()
            try:
                return s.answer_suggestion(qid, same)
            finally:
                s.close()

        try:
            kept = await asyncio.to_thread(do)
            return JSONResponse({"ok": True, "kept_topic_id": kept})
        except ValueError:
            return JSONResponse({"error": "Suggestion not found"}, status_code=404)

    async def api_sync(request: Request):
        def do():
            s = _store()
            try:
                return ingest_all(s, embed_limit=0, suggest=False)
            finally:
                s.close()

        return JSONResponse(await asyncio.to_thread(do))

    async def api_rules(request: Request):
        return JSONResponse({"rules": RULES, "agent_setup_prompt": AGENT_SETUP_PROMPT})

    async def api_bs_config_get(request: Request):
        return JSONResponse(public_config())

    async def api_bs_config_post(request: Request):
        body = await request.json()
        try:
            save_config(body if isinstance(body, dict) else {})
        except Exception as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse(public_config())

    async def api_bs_test(request: Request):
        body = await request.json() if (await request.body()) else {}
        try:
            res = await asyncio.to_thread(test_connection, body if isinstance(body, dict) else None)
            return JSONResponse(res)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    async def api_bs_run(request: Request):
        body = await request.json() if (await request.body()) else {}
        days = int(body.get("days", 1)) if isinstance(body, dict) else 1

        def do():
            s = _store()
            try:
                return run_analysis(s, days=days)
            finally:
                s.close()

        try:
            report = await asyncio.to_thread(do)
            return JSONResponse({"ok": True, "report": report}, status_code=201)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    async def api_bs_reports(request: Request):
        def load():
            s = _store()
            try:
                return {"reports": [format_report_row(r) for r in s.list_blindspot_reports(30)]}
            finally:
                s.close()

        return JSONResponse(await asyncio.to_thread(load))

    async def api_bs_delete_report(request: Request):
        rid = int(request.path_params["report_id"])

        def do():
            s = _store()
            try:
                return s.delete_blindspot_report(rid)
            finally:
                s.close()

        ok = await asyncio.to_thread(do)
        return JSONResponse({"ok": ok}, status_code=200 if ok else 404)

    @asynccontextmanager
    async def lifespan(app):
        t = threading.Thread(target=_daily_scheduler, args=(stop_event,), daemon=True)
        t.start()
        try:
            yield
        finally:
            stop_event.set()

    routes = [
        Route("/", index),
        Route("/api/overview", api_overview),
        Route("/api/topics", api_topics),
        Route("/api/topics/{topic_id:int}", api_topic_detail),
        Route("/api/topics/{topic_id:int}/facts", api_add_fact, methods=["POST"]),
        Route("/api/facts/{fact_id:int}", api_delete_fact, methods=["DELETE"]),
        Route("/api/search", api_search),
        Route("/api/suggestions/{qid:int}", api_answer_suggestion, methods=["POST"]),
        Route("/api/sync", api_sync, methods=["POST"]),
        Route("/api/rules", api_rules),
        Route("/api/blindspot/config", api_bs_config_get, methods=["GET"]),
        Route("/api/blindspot/config", api_bs_config_post, methods=["POST"]),
        Route("/api/blindspot/test", api_bs_test, methods=["POST"]),
        Route("/api/blindspot/run", api_bs_run, methods=["POST"]),
        Route("/api/blindspot/reports", api_bs_reports, methods=["GET"]),
        Route("/api/blindspot/reports/{report_id:int}", api_bs_delete_report, methods=["DELETE"]),
    ]
    return Starlette(routes=routes, lifespan=lifespan)


def serve(port: int = 4747, open_browser: bool = True) -> None:
    import uvicorn

    url = f"http://127.0.0.1:{port}"
    if open_browser:
        threading.Thread(
            target=lambda: (time.sleep(0.8), webbrowser.open(url)), daemon=True
        ).start()
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")
