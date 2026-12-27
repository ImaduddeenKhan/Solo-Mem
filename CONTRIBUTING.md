# Contributing

Thanks for helping make shared local AI memory better for everyone!

## Local development

```bash
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\pip install -e ".[dev]"
.\.venv\Scripts\python -m pytest -v
.\.venv\Scripts\python tests/mcp_roundtrip.py

# macOS / Linux
source .venv/bin/activate
pip install -e ".[dev]"
pytest -v
python tests/mcp_roundtrip.py
```

All tests use isolated temporary directories via `ONEMEMORY_HOME` and
`ONEMEMORY_DIR`, so your real agent configs and `~/.onememory/memory.db` are
never modified.

## Adding support for a new AI tool

1. **Discovery:** Add a `ToolSpec` entry in `onememory/scanner.py` with
   Windows, macOS, and Linux paths plus executable names.
2. **Installer:** Add an `Installer` subclass in `onememory/installers/`
   (register it in `onememory/installers/__init__.py`). Make sure install is
   idempotent, creates backups, supports `--dry-run`, and cleanly reverses on
   uninstall.
3. **Chat reader (optional):** Add an `Ingestor` subclass in
   `onememory/ingest/` (register it in `onememory/ingest/__init__.py`), and
   implement `owns_path()` so the live watcher stays fast.
4. **Tests:** Add unit tests covering config preservation, reversibility, and
   chat parsing in `tests/`.

## Privacy rule

When adding demo recordings, screenshots, or test fixtures, always use
synthetic data and temporary `ONEMEMORY_HOME`/`ONEMEMORY_DIR` directories.
Never commit personal chat transcripts or API keys.
