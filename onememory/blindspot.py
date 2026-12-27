"""Blind Spot Finder: BYOK LLM analysis attached directly to Solo-Mem.

Analyzes recent conversations and saved facts across all AI agents to surface:
- recurring behavioral & coding patterns
- blind spots (things you may be missing or repeating)
- contradictions (stated goals/scope vs actual work)
- concrete next-day action plan & reflection prompt

Uses only Python stdlib (urllib) so no extra provider SDKs are required.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from onememory.brief import clip
from onememory.paths import data_dir
from onememory.redact import redact
from onememory.store import Store

log = logging.getLogger("onememory.blindspot")

PROVIDERS: dict[str, dict[str, Any]] = {
    "gemini": {
        "label": "Google Gemini (Free tier available)",
        "default_model": "gemini-2.0-flash",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "requires_key": True,
        "key_url": "https://aistudio.google.com/app/apikey",
        "kind": "gemini",
    },
    "groq": {
        "label": "Groq (Fast & free tier available)",
        "default_model": "llama-3.3-70b-versatile",
        "base_url": "https://api.groq.com/openai/v1",
        "requires_key": True,
        "key_url": "https://console.groq.com/keys",
        "kind": "openai",
    },
    "openrouter": {
        "label": "OpenRouter (Free & paid models)",
        "default_model": "meta-llama/llama-3.3-70b-instruct:free",
        "base_url": "https://openrouter.ai/api/v1",
        "requires_key": True,
        "key_url": "https://openrouter.ai/keys",
        "kind": "openai",
    },
    "openai": {
        "label": "OpenAI",
        "default_model": "gpt-4o-mini",
        "base_url": "https://api.openai.com/v1",
        "requires_key": True,
        "key_url": "https://platform.openai.com/api-keys",
        "kind": "openai",
    },
    "anthropic": {
        "label": "Anthropic Claude",
        "default_model": "claude-3-5-haiku-latest",
        "base_url": "https://api.anthropic.com/v1",
        "requires_key": True,
        "key_url": "https://console.anthropic.com/settings/keys",
        "kind": "anthropic",
    },
    "ollama": {
        "label": "Ollama (100% local, free, no API key)",
        "default_model": "llama3.2",
        "base_url": "http://localhost:11434/v1",
        "requires_key": False,
        "key_url": "https://ollama.com/download",
        "kind": "openai",
    },
    "custom": {
        "label": "Custom OpenAI-Compatible Endpoint",
        "default_model": "gpt-4o-mini",
        "base_url": "",
        "requires_key": False,
        "key_url": "",
        "kind": "openai",
    },
}

DEFAULT_CONFIG: dict[str, Any] = {
    "provider": "gemini",
    "model": "gemini-2.0-flash",
    "base_url": "",
    "api_key": "",
    "auto_daily": False,
    "default_days": 1,
}


def config_path() -> Path:
    return data_dir() / "blindspot.json"


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    p = config_path()
    if p.exists():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update({k: v for k, v in loaded.items() if k in DEFAULT_CONFIG})
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("Could not read %s: %s", p, exc)
    env_key = os.environ.get("ONEMEMORY_LLM_API_KEY")
    if env_key and not cfg.get("api_key"):
        cfg["api_key"] = env_key
    return cfg


def save_config(updates: dict[str, Any]) -> dict[str, Any]:
    cfg = load_config()
    for key in ("provider", "model", "base_url", "auto_daily", "default_days"):
        if key in updates and updates[key] is not None:
            cfg[key] = updates[key]
    if updates.get("clear_api_key"):
        cfg["api_key"] = ""
    elif "api_key" in updates and isinstance(updates["api_key"], str) and updates["api_key"].strip():
        cfg["api_key"] = updates["api_key"].strip()

    provider = str(cfg.get("provider", "gemini")).lower()
    if provider not in PROVIDERS:
        provider = "custom"
    cfg["provider"] = provider
    if not str(cfg.get("model") or "").strip():
        cfg["model"] = PROVIDERS[provider]["default_model"]
    cfg["default_days"] = max(1, min(30, int(cfg.get("default_days", 1))))
    cfg["auto_daily"] = bool(cfg.get("auto_daily", False))

    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return cfg


def mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}...{key[-4:]}"


def public_config() -> dict[str, Any]:
    """Config safe to return over the local HTTP API (never exposes raw API key)."""
    cfg = load_config()
    key = str(cfg.get("api_key") or "")
    provider = cfg["provider"]
    return {
        "provider": provider,
        "model": cfg["model"],
        "base_url": cfg.get("base_url") or "",
        "effective_base_url": cfg.get("base_url") or PROVIDERS.get(provider, {}).get("base_url", ""),
        "auto_daily": bool(cfg.get("auto_daily", False)),
        "default_days": int(cfg.get("default_days", 1)),
        "has_key": bool(key),
        "key_preview": mask_key(key),
        "requires_key": PROVIDERS.get(provider, {}).get("requires_key", False),
        "providers": PROVIDERS,
    }


def _http_json(
    url: str,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: int = 90,
) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"LLM API error ({exc.code}): {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach LLM endpoint ({url}): {exc.reason}") from exc


def call_llm(prompt: str, cfg: dict[str, Any] | None = None, max_tokens: int = 1800) -> str:
    cfg = cfg or load_config()
    provider = str(cfg.get("provider", "gemini")).lower()
    spec = PROVIDERS.get(provider, PROVIDERS["custom"])
    kind = spec["kind"]
    model = str(cfg.get("model") or spec["default_model"]).strip()
    base_url = str(cfg.get("base_url") or spec["base_url"]).strip().rstrip("/")
    api_key = str(cfg.get("api_key") or "").strip()

    if spec.get("requires_key") and not api_key:
        raise ValueError(f"API key required for {spec['label']}. Set it in Blind Spot Finder settings.")
    if not base_url:
        raise ValueError("Base URL is required for the custom endpoint.")

    if kind == "gemini":
        url = f"{base_url}/models/{model}:generateContent?key={api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": max_tokens},
        }
        res = _http_json(url, payload, headers={})
        candidates = res.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"Gemini returned no response: {str(res)[:300]}")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()

    if kind == "anthropic":
        url = f"{base_url}/messages"
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": 0.3,
            "messages": [{"role": "user", "content": prompt}],
        }
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        res = _http_json(url, payload, headers=headers)
        content = res.get("content") or []
        return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text").strip()

    # OpenAI-compatible (OpenAI, Groq, OpenRouter, Ollama, custom)
    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.3,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": "You are a sharp, empathetic cognitive & engineering analyst. Return only valid JSON when requested."},
            {"role": "user", "content": prompt},
        ],
    }
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if provider == "openrouter":
        headers["HTTP-Referer"] = "https://github.com/ImaduddeenKhan/Solo-Mem"
        headers["X-Title"] = "Solo-Mem Blind Spot Finder"
    res = _http_json(url, payload, headers=headers)
    choices = res.get("choices") or []
    if not choices:
        raise RuntimeError(f"LLM returned no choices: {str(res)[:300]}")
    return str((choices[0].get("message") or {}).get("content") or "").strip()


def _parse_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {
        "executive_summary": clip(raw, 500),
        "overall_focus_trend": "unknown",
        "blind_spots": [],
        "contradictions": [],
        "patterns": [],
        "best_finds": [],
        "strategy": {"focus_areas": [], "action_plan": [], "avoid": [], "reflection_prompt": ""},
    }


def build_digest(sessions: list[dict], facts: list[Any], max_chars: int = 18000) -> str:
    parts: list[str] = []
    if facts:
        parts.append("=== SAVED GOALS, DECISIONS & NOTES ===")
        for f in facts[:40]:
            parts.append(f"- [{f['topic_name'] or 'general'} | {f['kind']}] {redact(clip(f['text'], 220))}")
    if sessions:
        parts.append("\n=== RECENT CONVERSATIONS ACROSS AI AGENTS ===")
        for s in sessions:
            header = f"\n--- {s['tool']} | topic: {s['topic']} | {str(s['updated_at'])[:16]} | {clip(s['title'], 80)} ---"
            parts.append(header)
            for m in s["messages"]:
                parts.append(f"[{m['role']}] {redact(clip(m['text'], 380))}")
    digest = "\n".join(parts)
    return digest[:max_chars]


def build_prompt(digest: str, days: int, previous_blind_spots: list[dict] | None = None) -> str:
    period = "the last 24 hours" if days == 1 else f"the last {days} days"
    prev_block = ""
    if previous_blind_spots:
        prev_block = (
            "\nPREVIOUS BLIND SPOTS (note any progress or recurring loops):\n"
            + json.dumps(previous_blind_spots[:6], indent=2)
            + "\n"
        )
    return f"""You are Blind Spot Finder inside Solo-Mem (a local shared memory across AI coding agents).
Analyze this person's conversations and saved memories from {period}.
They may write in English, Hindi, Hinglish, or other languages — understand them all.

DATA:
{digest}
{prev_block}
Find the most valuable insights and blind spots — be concrete, empathetic, and brutally honest.
Look for:
1. Blind spots (hidden assumptions, repeated mistakes, avoidance loops, scope creep, missing tests/security).
2. Contradictions (stated goal/scope vs what they actually spent time on).
3. Patterns (recurring habits, workflows, tools, blockers).
4. Best finds (the highest-leverage insight or win hidden in these conversations).
5. Clear strategy for tomorrow / next cycle.

Return ONLY valid JSON with exactly these keys:
{{
  "executive_summary": "2-3 concise sentences summarizing what stood out most.",
  "overall_focus_trend": "short phrase like 'deep building' or 'context switching'",
  "blind_spots": [
    {{"title": "", "description": "", "evidence": "", "severity": "low|medium|high"}}
  ],
  "contradictions": [
    {{"said": "", "did": "", "insight": ""}}
  ],
  "patterns": [
    {{"title": "", "description": "", "frequency": "", "severity": "low|medium|high"}}
  ],
  "best_finds": [
    {{"title": "", "insight": "", "why_it_matters": ""}}
  ],
  "strategy": {{
    "focus_areas": [""],
    "action_plan": [""],
    "avoid": [""],
    "reflection_prompt": ""
  }}
}}"""


def test_connection(cfg_override: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = load_config()
    if cfg_override:
        for k, v in cfg_override.items():
            if k == "api_key" and not str(v or "").strip():
                continue
            if v is not None:
                cfg[k] = v
    reply = call_llm("Reply with exact text: OK", cfg=cfg, max_tokens=20)
    return {
        "ok": True,
        "provider": cfg["provider"],
        "model": cfg["model"],
        "reply": clip(reply, 60),
    }


def run_analysis(store: Store, days: int | None = None) -> dict[str, Any]:
    cfg = load_config()
    window_days = max(1, min(30, int(days if days is not None else cfg.get("default_days", 1))))
    now_dt = datetime.now(timezone.utc)
    since_dt = now_dt - timedelta(days=window_days)
    since_iso = since_dt.isoformat(timespec="seconds")

    sessions, facts = store.recent_activity(since_iso)
    msg_count = sum(len(s["messages"]) for s in sessions)
    if not sessions and not facts:
        raise ValueError(
            f"No conversations or saved memories found in the last {window_days} day(s). "
            "Try a wider window (e.g. 7 or 30 days) or run `onememory ingest`."
        )

    prev_reports = store.list_blindspot_reports(limit=1)
    prev_blind_spots: list[dict] = []
    if prev_reports:
        try:
            prev_blind_spots = json.loads(prev_reports[0]["summary_json"]).get("blind_spots", [])
        except json.JSONDecodeError:
            prev_blind_spots = []

    digest = build_digest(sessions, facts)
    prompt = build_prompt(digest, window_days, prev_blind_spots)
    raw = call_llm(prompt, cfg=cfg, max_tokens=2000)
    parsed = _parse_json_object(raw)

    window_start = since_dt.strftime("%Y-%m-%d")
    window_end = now_dt.strftime("%Y-%m-%d")
    report_id = store.save_blindspot_report(
        window_start=window_start,
        window_end=window_end,
        provider=cfg["provider"],
        model=cfg["model"],
        session_count=len(sessions),
        message_count=msg_count,
        summary_json=json.dumps(parsed),
    )
    return format_report_row(store.get_blindspot_report(report_id))


def format_report_row(row) -> dict[str, Any]:
    if row is None:
        return {}
    try:
        summary = json.loads(row["summary_json"])
    except json.JSONDecodeError:
        summary = {"executive_summary": row["summary_json"]}
    return {
        "id": row["id"],
        "window_start": row["window_start"],
        "window_end": row["window_end"],
        "provider": row["provider"],
        "model": row["model"],
        "session_count": row["session_count"],
        "message_count": row["message_count"],
        "created_at": row["created_at"],
        "summary": summary,
    }


def has_report_today(store: Store) -> bool:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows = store.list_blindspot_reports(limit=1)
    return bool(rows and str(rows[0]["created_at"]).startswith(today))
