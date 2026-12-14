"""Read a Claude Code transcript: human and assistant prose only, never tool output."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

SIZE, OVERLAP = 24000, 2000
TAGGED = re.compile(r"<(system-reminder|pasted_content)\b.*?</\1[^>]*>", re.S)
FENCE = re.compile(r"```.*?(?:```|\Z)", re.S)


@dataclass
class Session:
    turns: list
    total_lines: int
    cwd: str
    session_id: str
    automated: bool


def read_session(path, after_line=0):
    path = Path(path)
    turns, cwd, total, automated = [], "", 0, False
    with open(path, encoding="utf-8", errors="replace") as f:
        for number, raw in enumerate(f, 1):
            if not raw.endswith("\n"):  # still being written
                break
            total = number
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            automated = automated or str(data.get("entrypoint", "")).startswith("sdk")
            cwd = data.get("cwd") or cwd
            if number <= after_line or data.get("type") not in ("user", "assistant") or any(
                    data.get(k) for k in ("isMeta", "isSidechain", "isCompactSummary")):
                continue
            content = (data.get("message") or {}).get("content")
            blocks = [content] if isinstance(content, str) else [
                b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text"]
            for text in blocks:
                text = FENCE.sub("", TAGGED.sub("", text)).strip()
                if text and not text.startswith("<"):
                    turns.append(("User: " if data["type"] == "user" else "AI: ") + text)
    return Session(turns, total, cwd, path.stem, automated)


def split(turns, size=SIZE, overlap=OVERLAP):
    """Overlapping windows over the whole conversation; nothing in the middle is dropped."""
    text = "\n\n".join(turns)
    if not text:
        return []
    return [text[i:i + size] for i in range(0, max(len(text) - overlap, 1), size - overlap)]
