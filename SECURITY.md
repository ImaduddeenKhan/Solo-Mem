# Security & Privacy

ONE MEMORY is local-first: everything stays on your machine in
`~/.onememory/memory.db` and is never sent to any external server. The optional
local embedding model (`BAAI/bge-small-en-v1.5`) downloads once from Hugging
Face and runs offline afterwards.

## Built-in protections

- **Secret redaction (on by default):** Before storing chat messages, common
  high-confidence secrets (private keys, Anthropic/OpenAI/GitHub/AWS/Google/
  Slack/Hugging Face/Groq keys, and `Authorization: Bearer` tokens) are
  replaced with `[REDACTED:...]`. Disable with `ONEMEMORY_REDACT=0` only if
  you specifically need verbatim storage.
- **Folder ignore list:** Create `~/.onememory/ignore` with one folder path
  per line (lines starting with `#` are comments) to exclude sensitive repos
  or client directories from indexing.
- **Safe config edits:** Config files are written atomically (temp file +
  replace) and backed up once to `<file>.onememory.bak`.

## Reporting a vulnerability

If you discover a security issue (for example, a secret bypass, unsafe config
write, or path traversal), please open a private security advisory on GitHub
instead of posting sensitive details in a public issue.
