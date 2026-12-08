import re

SECRETS = (
    (re.compile(r"\b(sk-[A-Za-z0-9_\-]{16,})"), "[redacted:api-key]"),
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{16,})"), "[redacted:github-token]"),
    (re.compile(r"\b(xox[baprs]-[A-Za-z0-9\-]{10,})"), "[redacted:slack-token]"),
    (re.compile(r"\b(AKIA[0-9A-Z]{16})"), "[redacted:aws-key]"),
    (
        re.compile(r"\b(eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,})"),
        "[redacted:jwt]",
    ),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]{16,}"), r"\1 [redacted]"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|token|secret|passwd|password)\b\s*[:=]\s*[\"']?([A-Za-z0-9_\-.+/]{12,})"
        ),
        r"\1=[redacted]",
    ),
)


def redact(s: str, stats: dict[str, int]) -> str:
    if not s:
        return s
    for pattern, repl in SECRETS:
        s, n = pattern.subn(repl, s)
        stats["hits"] += n
    return s
