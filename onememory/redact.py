"""Best-effort redaction of high-confidence secrets before storing chat text.

Enabled by default; set ONEMEMORY_REDACT=0 to disable.
"""

from __future__ import annotations

import os
import re

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Private key blocks
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
            re.S,
        ),
        "[REDACTED:PRIVATE_KEY]",
    ),
    # Anthropic / OpenAI / Stripe / Groq / HuggingFace / Google / GitHub / Slack / AWS keys
    (re.compile(r"\bsk-ant-[A-Za-z0-9\-_]{16,}"), "[REDACTED:ANTHROPIC_KEY]"),
    (re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9\-_]{20,}"), "[REDACTED:API_KEY]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"), "[REDACTED:GITHUB_TOKEN]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}"), "[REDACTED:GITHUB_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED:AWS_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"), "[REDACTED:GOOGLE_API_KEY]"),
    (re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}"), "[REDACTED:SLACK_TOKEN]"),
    (re.compile(r"\bhf_[A-Za-z0-9]{24,}"), "[REDACTED:HF_TOKEN]"),
    (re.compile(r"\bgsk_[A-Za-z0-9]{24,}"), "[REDACTED:GROQ_KEY]"),
    # Bearer tokens
    (
        re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[A-Za-z0-9\-._~+/]+=*"),
        r"\1[REDACTED:TOKEN]",
    ),
]


def enabled() -> bool:
    return os.environ.get("ONEMEMORY_REDACT", "1").lower() not in ("0", "false", "no", "off")


def redact(text: str) -> str:
    if not text or not enabled():
        return text
    out = text
    for pattern, repl in _PATTERNS:
        out = pattern.sub(repl, out)
    return out
