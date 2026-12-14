"""Remove secrets and personal data from text before it leaves the machine."""
import math
import re
from collections import Counter
from pathlib import Path

PATTERNS = [(kind, re.compile(rx, re.S)) for kind, rx in (
    ("private-key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"),
    ("aws-key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("github-token", r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    ("api-key", r"\bsk-[A-Za-z0-9_-]{16,}"),
    ("google-key", r"\bAIza[0-9A-Za-z_-]{30,}"),
    ("slack-token", r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
    ("jwt", r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ("discord-token", r"\b[MNO][A-Za-z0-9_-]{23,}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,}"),
    ("bearer", r"(?i:\bbearer)\s+[A-Za-z0-9._~+/=-]{16,}"),
    ("url-password", r"(?<=://)[^\s/:@]*:[^\s/@]+(?=@)"),
    ("auth-header", r"(?i:authorization)[\"']?\s*[:=]\s*[\"']?(?i:basic|bearer|token)\s+[!-~]{8,}"),
    ("mysql-password", r"(?i:mysql)[^\n]{0,80}?\s-p[!-~]{4,}"),
    ("secret-flag", r"--(?:token|password|secret|api-?key)[= ]+[!-~]{6,}"),
    ("secret", r"(?i:password|passwd|pwd|pass(?![a-z])|secret|token|api[_-]?key|비밀번호|암호|토큰)[\w-]*[\"']?\s*(?:[:=]|은|는|\bis\b)\s*"
               r"(?!\[REDACTED)(?:\"[^\"\n]{6,}\"|'[^'\n]{6,}'|[!-~]{6,})"),
    ("resident-number", r"(?<!\d)\d{6}-?[1-8]\d{6}(?!\d)"),
    ("account-number", r"(?i:계좌|account)\D{0,20}\d{2,6}-\d{2,6}-\d{2,8}"),
    ("phone", r"(?<!\d)01[016789]-?\d{3,4}-?\d{4}(?!\d)"),
    ("email", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
)]
LONG = re.compile(r"[A-Za-z0-9+/_=-]{24,}")


def env_values(cwd):
    """Values of 8+ characters from the project's .env files. Kept in memory only."""
    values = set()
    for path in Path(cwd).glob(".env*") if cwd else []:
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            name, sep, value = line.partition("=")
            value = value.strip()
            quoted = re.match(r"([\"'])(.*?)\1", value)
            value = quoted[2] if quoted else re.split(r"\s+#", value)[0]
            if sep and not name.lstrip().startswith("#") and len(value) >= 8:
                values.add(value)
    return values


def _random_looking(s):
    if not (re.search(r"[a-z]", s) and re.search(r"[A-Z]", s) and re.search(r"\d", s)):
        return False
    return -sum(n / len(s) * math.log2(n / len(s)) for n in Counter(s).values()) >= 4.0


def mask(text, extra=frozenset()):
    """Return (masked text, {kind: count})."""
    counts = Counter()

    def hide(kind):
        counts[kind] += 1
        return f"[REDACTED:{kind}]"

    for value in sorted(extra, key=len, reverse=True):
        while value in text:
            text = text.replace(value, hide("env-value"), 1)
    for kind, rx in PATTERNS:
        text = rx.sub(lambda m: hide(kind), text)
    text = LONG.sub(lambda m: hide("random-string") if _random_looking(m[0]) else m[0], text)
    return text, dict(counts)
