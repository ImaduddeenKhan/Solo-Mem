"""`onememory` command line."""

from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn, TimeRemainingColumn
from rich.table import Table

app = typer.Typer(help="ONE MEMORY: one shared memory for all your AI agents.", no_args_is_help=True)
topics_app = typer.Typer(help="See, merge and rename topics.", invoke_without_command=True)
blindspot_app = typer.Typer(help="Daily Blind Spot Finder analysis using your own LLM API key.", invoke_without_command=True)
app.add_typer(topics_app, name="topics")
app.add_typer(blindspot_app, name="blindspot")
console = Console()


@app.callback()
def main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    """ONE MEMORY: one shared memory for all your AI agents."""
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def _store():
    from onememory.store import Store

    return Store()


def _split(tools: Optional[str]) -> list[str] | None:
    return [t.strip() for t in tools.split(",") if t.strip()] if tools else None


def _embed_with_progress(store) -> int:
    pending = store.pending_embeddings()
    if not pending:
        return 0
    console.print("[dim]Loading the local meaning model (first time downloads ~70 MB)...[/dim]")
    store.embed(["warmup"])
    with Progress(
        TextColumn("Indexing meaning"), BarColumn(), MofNCompleteColumn(), TimeRemainingColumn(),
        console=console,
    ) as bar:
        task = bar.add_task("embed", total=pending)
        return store.embed_pending(progress=lambda n: bar.advance(task, n))


def _short_path(path: str) -> str:
    from onememory.paths import home

    h = str(home())
    if path.lower().startswith(h.lower()):
        return "~" + path[len(h) :]
    return path


# ---------------------------------------------------------------------- setup
@app.command()
def scan() -> None:
    """Find AI tools on this computer and show what ONE MEMORY can connect."""
    from onememory.installers import get_installer
    from onememory.scanner import chat_counts, scan as do_scan

    found = do_scan()
    counts = chat_counts()
    table = Table("Tool", "Connected", "Chats", "Where")
    for f in found:
        if not f.found:
            continue
        inst = get_installer(f.spec.id) if f.spec.installer else None
        if inst is None:
            connected = "[dim]not yet[/dim]"
        else:
            connected = "[green]yes[/green]" if inst.status()["mcp"] else "[yellow]no[/yellow]"
        chats = str(counts.get(f.spec.id, 0)) if f.spec.has_chat_reader else "-"
        table.add_row(f.spec.name, connected, chats, _short_path(f.evidence[0]))
    console.print(table)
    missing = [f.spec.name for f in found if not f.found and f.spec.installer]
    if missing:
        console.print(f"[dim]Also supported if you install them: {', '.join(missing)}[/dim]")


@app.command()
def setup(
    tools: Optional[str] = typer.Option(None, help="Comma list, e.g. claude-code,codex. Default: every tool found."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what would change, change nothing."),
    no_ingest: bool = typer.Option(False, "--no-ingest", help="Skip reading existing chat history."),
) -> None:
    """Connect every AI tool found to ONE MEMORY and read existing chat history."""
    from onememory.installers import INSTALLERS, get_installer
    from onememory.scanner import scan as do_scan

    wanted = _split(tools)
    if wanted:
        unknown = [t for t in wanted if t not in INSTALLERS]
        if unknown:
            console.print(
                f"[red]Unknown tool(s): {', '.join(unknown)}.[/red] "
                f"Valid IDs: {', '.join(INSTALLERS)}"
            )
            raise typer.Exit(1)
    targets = [
        f.spec.id
        for f in do_scan()
        if f.spec.installer and (f.spec.id in wanted if wanted else f.found)
    ]
    if not targets:
        console.print("No supported AI tools found. Use --tools to force, e.g. --tools cursor")
        raise typer.Exit(1)

    notes = []
    for tool in targets:
        inst = get_installer(tool)
        console.print(f"[bold]{inst.name}[/bold]")
        for change in inst.install(dry_run=dry_run):
            console.print(f"  {change}")
        if inst.notes():
            notes.append(inst.notes())
    if dry_run:
        console.print("\n[yellow]Dry run: nothing was changed.[/yellow]")
        return

    if not no_ingest:
        _ingest(embed=True)

    console.print("\n[bold green]ONE MEMORY is connected.[/bold green] Backups of edited files end in .onememory.bak")
    for n in notes:
        console.print(f"- {n}")
    console.print("- Keep memory fresh while you work: [bold]onememory watch[/bold] (optional; agents also catch up on their own).")


@app.command()
def uninstall(
    tools: Optional[str] = typer.Option(None, help="Comma list. Default: all."),
    dry_run: bool = typer.Option(False, "--dry-run"),
    delete_data: bool = typer.Option(False, "--delete-data", help="Also delete ~/.onememory (your memory!)."),
) -> None:
    """Disconnect tools (removes only what ONE MEMORY added)."""
    from onememory.installers import INSTALLERS, get_installer
    from onememory.paths import data_dir

    selected = _split(tools) or list(INSTALLERS)
    remaining_rules_paths = {
        get_installer(t).rules_path()
        for t in INSTALLERS
        if t not in selected and get_installer(t).rules_path() and get_installer(t).status()["mcp"]
    }
    for tool in selected:
        inst = get_installer(tool)
        if inst is None:
            console.print(f"Unknown tool {tool}")
            continue
        keep_rules = inst.rules_path() in remaining_rules_paths
        for change in inst.uninstall(dry_run=dry_run, keep_rules=keep_rules):
            if change.action != "unchanged":
                console.print(f"{inst.name}: {change}")
        if keep_rules:
            console.print(f"[dim]{inst.name}: kept shared rules file {inst.rules_path()} (still used by another connected tool)[/dim]")
    if delete_data and not dry_run:
        target = data_dir()
        if typer.confirm(f"Delete {target} permanently?"):
            try:
                shutil.rmtree(target)
                console.print("Memory deleted.")
            except OSError as exc:
                console.print(f"[red]Could not fully delete {target}: {exc}[/red]")
                console.print("Close any running AI agents that may still hold memory.db open and retry.")
                raise typer.Exit(1)


@app.command()
def rules() -> None:
    """Print the instruction text agents get (paste into Cursor > Settings > Rules)."""
    from onememory.instructions import RULES

    console.print(RULES, markup=False)


@app.command("init-project")
def init_project(path: Path = typer.Argument(Path("."), help="Project folder")) -> None:
    """Add a Cursor project rule telling the agent to use ONE MEMORY."""
    from onememory.installers.cursor import install_project_rule

    console.print(str(install_project_rule(path.resolve())))


@app.command()
def status() -> None:
    """How big the memory is and which tools are connected."""
    from onememory.installers import INSTALLERS, get_installer

    s = _store()
    for k, v in s.stats().items():
        console.print(f"{k:>18}: {v}")
    console.print(f"{'pending vectors':>18}: {s.pending_embeddings()}")
    connected = []
    for t in INSTALLERS:
        inst = get_installer(t)
        st = inst.status()
        if st["mcp"]:
            label = inst.name
            if st["rules"] is False:
                label += " (rules missing)"
            connected.append(label)
    console.print(f"{'connected':>18}: {', '.join(connected) or 'none (run onememory setup)'}")


@app.command()
def doctor() -> None:
    """Check installation health, database integrity, model cache, and connected tools."""
    import json
    import tomllib

    from onememory.installers import INSTALLERS, get_installer
    from onememory.installers.base import SERVER_NAME
    from onememory.paths import data_dir, db_path
    from onememory.redact import enabled as redact_enabled

    issues = 0
    table = Table("Check", "Status", "Details")

    def row(name: str, ok: str, detail: str) -> None:
        nonlocal issues
        if ok == "FAIL":
            issues += 1
        color = {"OK": "green", "WARN": "yellow", "FAIL": "red"}[ok]
        table.add_row(name, f"[{color}]{ok}[/{color}]", detail)

    # 1. Python
    py_ok = sys.version_info >= (3, 11)
    row("Python", "OK" if py_ok else "FAIL", f"{sys.version.split()[0]} ({sys.executable})")

    # 2. Data directory + DB integrity
    try:
        d = data_dir()
        probe = d / ".doctor-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        row("Data dir", "OK", _short_path(str(d)))
    except OSError as exc:
        row("Data dir", "FAIL", f"Not writable: {exc}")

    if db_path().exists():
        s = _store()
        try:
            check = s.one("PRAGMA integrity_check")[0]
            row("SQLite DB", "OK" if check == "ok" else "FAIL", f"{check} ({s.stats()['size_mb']} MB)")
        except Exception as exc:
            row("SQLite DB", "FAIL", str(exc))
        row(
            "Vector index",
            "OK" if s.has_vec else "WARN",
            "sqlite-vec" if s.has_vec else "numpy fallback (install sqlite-vec for speed)",
        )
        pending = s.pending_embeddings()
        row(
            "Embeddings",
            "OK" if pending == 0 else "WARN",
            f"{s.get_meta('embedder') or 'not initialized yet'}; {pending} pending",
        )
    else:
        row("SQLite DB", "WARN", "Not created yet (run onememory setup)")

    # 3. Privacy ignore file
    ignore = data_dir() / "ignore"
    row(
        "Secret redaction",
        "OK",
        "enabled" if redact_enabled() else "disabled (ONEMEMORY_REDACT=0)",
    )
    if ignore.exists():
        count = sum(1 for ln in ignore.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#"))
        row("Ignore list", "OK", f"{count} rule(s) in {_short_path(str(ignore))}")

    # 4. Connected tools & configured Python binary
    for tool_id in INSTALLERS:
        inst = get_installer(tool_id)
        mp = inst.mcp_path()
        if not mp.exists():
            continue
        cmd = None
        valid_cfg = True
        try:
            if mp.suffix == ".toml":
                cfg = tomllib.loads(mp.read_text(encoding="utf-8"))
                entry = cfg.get("mcp_servers", {}).get(SERVER_NAME)
            else:
                cfg = json.loads(mp.read_text(encoding="utf-8") or "{}")
                entry = cfg.get("mcpServers", {}).get(SERVER_NAME) if isinstance(cfg, dict) else None
            if entry:
                cmd = entry.get("command")
        except Exception as exc:
            valid_cfg = False
            row(inst.name, "FAIL", f"Invalid config {mp.name}: {exc}")
            continue
        if not valid_cfg or not entry:
            continue
        if cmd and not Path(cmd).exists():
            row(inst.name, "FAIL", f"Configured Python missing ({cmd}); re-run onememory setup")
        elif inst.status()["rules"] is False:
            row(inst.name, "WARN", "MCP connected, rules block missing (re-run onememory setup)")
        else:
            row(inst.name, "OK", f"MCP connected ({_short_path(str(mp))})")

    console.print(table)
    if issues:
        console.print(f"[red]{issues} issue(s) found.[/red]")
        raise typer.Exit(1)
    console.print("[green]All checks passed.[/green]")


# ---------------------------------------------------------------------- data in
def _ingest(embed: bool) -> None:
    from onememory.ingest import ingest_all
    from onememory.topics import refresh_suggestions

    s = _store()
    with console.status("Reading chat history..."):
        result = ingest_all(s, embed_limit=0, suggest=False)
    per = ", ".join(f"{k} {v}" for k, v in result["per_tool"].items())
    console.print(f"Read chat history in {result['seconds']}s (topics updated: {per or 'none'}).")
    if embed:
        _embed_with_progress(s)
        added = refresh_suggestions(s)
        if added:
            console.print(f"{added} possible 'same topic?' question(s). Answer them with [bold]onememory topics ask[/bold].")


@app.command()
def ingest(no_embed: bool = typer.Option(False, "--no-embed", help="Only keyword index, skip vectors.")) -> None:
    """Read new chat history from all tools now."""
    _ingest(embed=not no_embed)


@app.command()
def embed() -> None:
    """Finish building the meaning index for anything not indexed yet."""
    n = _embed_with_progress(_store())
    console.print(f"Indexed {n} pieces.")


@app.command()
def watch() -> None:
    """Keep reading chat logs as you work (Ctrl+C to stop)."""
    from onememory.ingest.watcher import watch as do_watch

    s = _store()
    _ingest(embed=True)
    console.print("Watching chat logs. Ctrl+C to stop.")
    try:
        do_watch(s, on_update=lambda ids: console.print(f"[dim]updated topics {sorted(ids)}[/dim]"))
    except KeyboardInterrupt:
        pass


@app.command()
def remember(
    text: str,
    kind: str = typer.Option("fact", help="goal | scope | next | done | decision | fact | note"),
    path: Path = typer.Option(Path("."), help="Project folder"),
    topic: int = typer.Option(0, help="Topic id instead of folder"),
) -> None:
    """Save a memory yourself."""
    from onememory.topics import topic_for_folder

    s = _store()
    tid = s.resolve_topic(topic) if topic else topic_for_folder(s, str(path.resolve()))
    fid = s.add_fact(tid, text, kind, source="cli")
    console.print(f"Saved {kind} #{fid} to topic #{tid} \"{s.topic(tid)['name']}\".")


@app.command()
def forget(fact_id: int) -> None:
    """Archive one memory by id."""
    if _store().archive_fact(fact_id):
        console.print(f"Archived #{fact_id}.")
    else:
        console.print(f"[yellow]Memory #{fact_id} not found or already archived.[/yellow]")
        raise typer.Exit(1)


# ---------------------------------------------------------------------- data out
@app.command()
def context(
    path: Path = typer.Argument(Path("."), help="Project folder"),
    topic: int = typer.Option(0, help="Topic id instead of folder"),
    budget: int = typer.Option(300, help="Token budget"),
) -> None:
    """Print the brief an agent would get for this folder."""
    from onememory.brief import build_brief
    from onememory.topics import topic_for_folder

    s = _store()
    tid = s.resolve_topic(topic) if topic else topic_for_folder(s, str(path.resolve()))
    console.print(build_brief(s, tid, budget), markup=False)


@app.command()
def search(
    query: str,
    path: Optional[Path] = typer.Option(None, help="Limit to this project folder's topic"),
    limit: int = 8,
) -> None:
    """Search all memory (keyword + meaning)."""
    from onememory.brief import format_hits
    from onememory.topics import topic_for_folder

    s = _store()
    tid = topic_for_folder(s, str(path.resolve()), create=False) if path else None
    console.print(format_hits(s, s.search(query, topic_id=tid, limit=limit)), markup=False)


# ---------------------------------------------------------------------- topics
@topics_app.callback()
def topics_list(ctx: typer.Context, limit: int = 30) -> None:
    """List topics (newest first)."""
    if ctx.invoked_subcommand:
        return
    from onememory.brief import clip

    s = _store()
    table = Table("#", "Topic", "Chats", "Memories", "Updated", "Tools", "Folder")
    for t in s.list_topics()[:limit]:
        rows = s.q(
            "SELECT DISTINCT tool, folder_path FROM sessions WHERE topic_id=? ORDER BY updated_at DESC",
            (t["id"],),
        )
        tools_used = sorted({r["tool"] for r in rows})
        folder = next((r["folder_path"] for r in rows if r["folder_path"]), "")
        table.add_row(
            str(t["id"]), clip(t["name"], 40), str(t["session_count"]), str(t["fact_count"]),
            t["updated_at"][:10], ", ".join(tools_used), folder,
        )
    console.print(table)
    q = len(s.pending_suggestions())
    if q:
        console.print(f"{q} 'same topic?' question(s) waiting: [bold]onememory topics ask[/bold]")


@topics_app.command("ask")
def topics_ask() -> None:
    """Answer 'is this the same work?' questions one by one."""
    s = _store()
    questions = s.pending_suggestions()
    if not questions:
        console.print("No questions.")
        return
    for q in questions:
        if s.one("SELECT status FROM suggestions WHERE id=?", (q["id"],))["status"] != "pending":
            continue
        a, b = s.topic(q["topic_id"]), s.topic(q["other_topic_id"])
        if a is None or b is None or a["id"] == b["id"]:
            continue
        console.print(
            f"\nIs [bold]#{a['id']} {a['name']}[/bold] the same work as "
            f"[bold]#{b['id']} {b['name']}[/bold]? (similarity {q['score']:.2f})"
        )
        answer = typer.prompt("same? [y]es / [n]o / [s]kip / [q]uit", default="s").lower()[:1]
        if answer == "q":
            break
        if answer == "y":
            kept = s.answer_suggestion(q["id"], True)
            console.print(f"Merged into #{kept}.")
        elif answer == "n":
            s.answer_suggestion(q["id"], False)


@topics_app.command("link")
def topics_link(keep: int, other: int) -> None:
    """Merge topic OTHER into topic KEEP (same work)."""
    s = _store()
    try:
        kept = s.merge_topics(keep, other)
    except ValueError:
        console.print(f"[red]Could not merge #{other} into #{keep}: unknown topic id.[/red]")
        raise typer.Exit(1)
    console.print(f"Merged #{other} into #{kept} \"{s.topic(kept)['name']}\".")


@topics_app.command("rename")
def topics_rename(topic_id: int, name: str) -> None:
    """Rename a topic."""
    s = _store()
    resolved = s.resolve_topic(topic_id)
    if resolved is None:
        console.print(f"[red]No topic #{topic_id}.[/red]")
        raise typer.Exit(1)
    s.rename_topic(resolved, name)
    console.print(f"Topic #{resolved} is now \"{name}\".")


@topics_app.command("suggest")
def topics_suggest() -> None:
    """Re-check all topics for possible duplicates."""
    from onememory.topics import refresh_suggestions

    s = _store()
    n = refresh_suggestions(s, force=True)
    console.print(f"{n} new question(s). Answer with: onememory topics ask")


@app.command()
def ui(
    port: int = typer.Option(4747, help="Local port for the unified dashboard."),
    no_browser: bool = typer.Option(False, "--no-browser", help="Do not auto-open the browser."),
) -> None:
    """Launch the unified Solo-Mem + Blind Spot Finder local web dashboard."""
    from onememory.dashboard import serve as serve_ui

    console.print(f"[bold green]Solo-Mem dashboard:[/bold green] http://127.0.0.1:{port} (Ctrl+C to stop)")
    serve_ui(port=port, open_browser=not no_browser)


# ---------------------------------------------------------------------- blind spot finder
@blindspot_app.callback()
def blindspot_default(ctx: typer.Context) -> None:
    """Show Blind Spot Finder configuration and recent report count."""
    if ctx.invoked_subcommand:
        return
    from onememory.blindspot import public_config

    cfg = public_config()
    console.print(f"  provider: {cfg['provider']}")
    console.print(f"     model: {cfg['model']}")
    console.print(f"   api key: {cfg['key_preview'] or '(not set)'}")
    console.print(f"auto daily: {cfg['auto_daily']}")
    console.print(f"   reports: {len(_store().list_blindspot_reports(100))}")
    console.print("[dim]Run `onememory ui` for the full dashboard or `onememory blindspot run --days 1`.[/dim]")


@blindspot_app.command("config")
def blindspot_config(
    provider: Optional[str] = typer.Option(None, help="gemini | groq | openrouter | openai | anthropic | ollama | custom"),
    model: Optional[str] = typer.Option(None, help="Model name"),
    api_key: Optional[str] = typer.Option(None, "--api-key", help="API key (stored locally in ~/.onememory/blindspot.json)"),
    base_url: Optional[str] = typer.Option(None, "--base-url", help="Custom OpenAI-compatible base URL"),
    auto_daily: Optional[bool] = typer.Option(None, "--auto-daily/--no-auto-daily", help="Auto-generate a daily summary while the dashboard runs."),
    clear_key: bool = typer.Option(False, "--clear-key", help="Remove saved API key."),
) -> None:
    """Configure your BYOK LLM provider for Blind Spot Finder."""
    from onememory.blindspot import public_config, save_config

    updates = {}
    if provider is not None:
        updates["provider"] = provider
    if model is not None:
        updates["model"] = model
    if api_key is not None:
        updates["api_key"] = api_key
    if base_url is not None:
        updates["base_url"] = base_url
    if auto_daily is not None:
        updates["auto_daily"] = auto_daily
    if clear_key:
        updates["clear_api_key"] = True
    if updates:
        save_config(updates)
    cfg = public_config()
    console.print(f"Saved: {cfg['provider']} / {cfg['model']} (key: {cfg['key_preview'] or 'none'}, auto_daily: {cfg['auto_daily']})")


@blindspot_app.command("run")
def blindspot_run(days: int = typer.Option(1, help="Days of conversations to analyze (1 = daily summary).")) -> None:
    """Run Blind Spot Finder over your recent Solo-Mem conversations."""
    from onememory.blindspot import run_analysis

    s = _store()
    try:
        with console.status(f"Analyzing last {days} day(s) of conversations..."):
            report = run_analysis(s, days=days)
    except Exception as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)
    summary = report["summary"]
    console.print(f"\n[bold]Blind Spot Report #{report['id']}[/bold] ({report['window_start']} -> {report['window_end']})")
    console.print(summary.get("executive_summary", ""))
    if summary.get("best_finds"):
        console.print("\n[bold green]Best Finds:[/bold green]")
        for b in summary["best_finds"]:
            console.print(f"- {b.get('title')}: {b.get('insight')}")
    if summary.get("blind_spots"):
        console.print("\n[bold yellow]Blind Spots:[/bold yellow]")
        for b in summary["blind_spots"]:
            console.print(f"- [{b.get('severity', 'low')}] {b.get('title')}: {b.get('description')}")


@blindspot_app.command("history")
def blindspot_history(limit: int = 10) -> None:
    """List past Blind Spot Finder summaries."""
    from onememory.blindspot import format_report_row

    rows = [format_report_row(r) for r in _store().list_blindspot_reports(limit)]
    if not rows:
        console.print("No reports yet. Run `onememory blindspot run`.")
        return
    table = Table("#", "Window", "Provider", "Chats", "Summary")
    for r in rows:
        table.add_row(
            str(r["id"]),
            f"{r['window_start']} -> {r['window_end']}",
            f"{r['provider']}/{r['model']}",
            str(r["session_count"]),
            str(r["summary"].get("executive_summary", ""))[:70],
        )
    console.print(table)


@app.command()
def serve() -> None:
    """Run the MCP server on stdio (agents start this automatically)."""
    from onememory.server import run

    run()
