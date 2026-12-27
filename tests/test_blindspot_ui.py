import json

from starlette.testclient import TestClient
from typer.testing import CliRunner

from onememory import blindspot
from onememory.cli import app
from onememory.dashboard import create_app
from onememory.topics import topic_for_folder


SAMPLE_LLM_JSON = """```json
{
  "executive_summary": "Focused mostly on shipping Solo-Mem with strong test coverage.",
  "overall_focus_trend": "deep building",
  "blind_spots": [
    {"title": "Skipping error-path tests", "description": "Edge cases tested late", "evidence": "added after push", "severity": "medium"}
  ],
  "contradictions": [
    {"said": "Keep scope minimal", "did": "Added dashboard + BYOK engine", "insight": "Scope expanded to deliver cohesive UX."}
  ],
  "patterns": [
    {"title": "Batching edits", "description": "Groups related changes cleanly", "frequency": "daily", "severity": "low"}
  ],
  "best_finds": [
    {"title": "Zero extra deps", "insight": "Reused Starlette/Uvicorn + stdlib urllib", "why_it_matters": "Easy open-source install"}
  ],
  "strategy": {
    "focus_areas": ["Ship demo video", "Publish to PyPI"],
    "action_plan": ["Record synthetic demo with Cap"],
    "avoid": ["Recording real chat history"],
    "reflection_prompt": "What is the single smallest step that makes first-time setup effortless?"
  }
}
```"""


def test_blindspot_config_masks_api_key(env):
    saved = blindspot.save_config(
        {"provider": "groq", "model": "llama-3.3-70b-versatile", "api_key": "gsk_supersecretkey123456"}
    )
    assert saved["provider"] == "groq"
    pub = blindspot.public_config()
    assert pub["has_key"] is True
    assert "supersecretkey" not in json.dumps(pub)
    assert pub["key_preview"].startswith("gsk_")

    blindspot.save_config({"clear_api_key": True})
    assert blindspot.public_config()["has_key"] is False


def test_blindspot_run_analysis_redacts_and_saves(env, store, tmp_path, monkeypatch):
    tid = topic_for_folder(store, str(tmp_path / "solo"))
    fake_secret = "sk-proj-" + "z" * 24
    store.add_fact(tid, f"Goal: ship open source safely without leaking {fake_secret}", "goal")

    captured = {}

    def fake_call_llm(prompt, cfg=None, max_tokens=1800):
        captured["prompt"] = prompt
        return SAMPLE_LLM_JSON

    monkeypatch.setattr(blindspot, "call_llm", fake_call_llm)
    blindspot.save_config({"provider": "gemini", "api_key": "AIza-fake-key-for-test"})

    report = blindspot.run_analysis(store, days=7)
    assert fake_secret not in captured["prompt"]
    assert "[REDACTED:API_KEY]" in captured["prompt"]
    assert report["id"] >= 1
    assert report["summary"]["blind_spots"][0]["title"] == "Skipping error-path tests"
    assert blindspot.has_report_today(store) is True
    assert store.delete_blindspot_report(report["id"]) is True


def test_dashboard_api_endpoints(env, store, tmp_path, monkeypatch):
    tid = topic_for_folder(store, str(tmp_path / "demo"))
    store.add_fact(tid, "Ship unified Solo-Mem dashboard", "goal")
    monkeypatch.setattr(blindspot, "call_llm", lambda prompt, cfg=None, max_tokens=1800: SAMPLE_LLM_JSON)

    client = TestClient(create_app())
    r = client.get("/")
    assert r.status_code == 200
    assert "Blind Spot Finder" in r.text

    ov = client.get("/api/overview")
    assert ov.status_code == 200
    assert ov.json()["stats"]["topics"] == 1

    topics = client.get("/api/topics").json()["topics"]
    assert len(topics) == 1 and topics[0]["name"] == "demo"

    detail = client.get(f"/api/topics/{tid}")
    assert detail.status_code == 200
    assert "Ship unified Solo-Mem dashboard" in detail.json()["brief"]

    added = client.post(f"/api/topics/{tid}/facts", json={"kind": "next", "text": "Record demo video"})
    assert added.status_code == 201
    fid = added.json()["id"]

    hits = client.get("/api/search?q=demo").json()["hits"]
    assert any("Record demo video" in h["text"] for h in hits)

    assert client.delete(f"/api/facts/{fid}").status_code == 200

    rules = client.get("/api/rules").json()
    assert "Solo-Mem" in rules["agent_setup_prompt"]

    cfg_res = client.post(
        "/api/blindspot/config",
        json={"provider": "ollama", "model": "llama3.2", "api_key": ""},
    )
    assert cfg_res.status_code == 200
    assert cfg_res.json()["provider"] == "ollama"

    run_res = client.post("/api/blindspot/run", json={"days": 7})
    assert run_res.status_code == 201
    rid = run_res.json()["report"]["id"]
    assert run_res.json()["report"]["summary"]["best_finds"][0]["title"] == "Zero extra deps"

    reports = client.get("/api/blindspot/reports").json()["reports"]
    assert len(reports) == 1
    assert client.delete(f"/api/blindspot/reports/{rid}").status_code == 200


def test_blindspot_cli_commands(env):
    runner = CliRunner()
    res = runner.invoke(app, ["blindspot", "config", "--provider", "ollama", "--model", "llama3.2"])
    assert res.exit_code == 0
    assert "ollama / llama3.2" in res.output

    res = runner.invoke(app, ["blindspot"])
    assert res.exit_code == 0
    assert "ollama" in res.output

    res = runner.invoke(app, ["blindspot", "history"])
    assert res.exit_code == 0
    assert "No reports yet" in res.output
