"""transcript -> mask -> chunk -> extract -> verify -> mask again -> inbox."""
import fcntl
import time
from datetime import datetime
from pathlib import Path

from . import extract
from .mask import env_values, mask
from .model import ask as claude_ask
from .transcript import read_session, split

MIN_CHARS = 200
MAX_CHUNKS = 12
DAILY_CALLS = 100
MAX_FAILURES = 3
RETRY_AFTER = 24 * 3600
IDLE_SECONDS = 30 * 60
SIMILAR = 0.6


def log(store, message):
    """Never pass conversation text here."""
    path = store.root / "why-log.log"
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
    path.chmod(0o600)


def _load(path, store, after_line):
    """Session plus its masked chunks. Chunks are empty when there is nothing to send."""
    session = read_session(path, after_line)
    config = store.config()
    text = "\n\n".join(session.turns)
    excluded = any(part and part in session.cwd for part in config.get("exclude", []))
    if session.automated or excluded or len(text) < MIN_CHARS or not any(t.startswith("User: ") for t in session.turns):
        return session, "", []
    secrets = env_values(session.cwd)
    masked = mask(text, secrets)[0]  # the whole text first, so no secret is cut in two
    return session, masked, split([masked])


def preview(path, store):
    seen = store.state().get("files", {}).get(str(path), {})
    chunks = _load(path, store, seen.get("lines", 0))[2]
    if not chunks:
        return "Nothing from this session would be sent."
    return "\n".join(f"----- chunk {i}/{len(chunks)} -----\n{c}" for i, c in enumerate(chunks, 1))


def _grams(text):
    s = "".join(c for c in text.lower() if c.isalnum())
    return {s[i:i + 3] for i in range(len(s) - 2)}


def _similar(a, b):
    x, y = _grams(a), _grams(b)
    return bool(x and y) and len(x & y) / len(x | y) >= SIMILAR


def _remask(item, secrets):
    hide = lambda s: mask(s, secrets)[0]
    return {**item, "title": hide(item["title"]), "reason": item["reason"] and hide(item["reason"]),
            "rejected": [hide(r) for r in item["rejected"]], "evidence": hide(item["evidence"])}


def _save(store, items, session, secrets):
    project = Path(session.cwd).name
    approved = store.approved(project=project)
    known = {r["id"] for r in (*approved, *store.inbox())}
    today = datetime.now().strftime("%Y-%m-%d")
    added = 0
    for item in (_remask(i, secrets) for i in items):
        if item["supersedes"] not in known:
            item["supersedes"] = None
        reason = f"- 이유: {item['reason'] or '없음'}\n"
        if any(r["title"] == item["title"] and reason in r["text"] for r in approved):
            continue
        if not item["supersedes"]:
            item["supersedes"] = next((r["id"] for r in approved
                                       if r["status"] == "approved" and _similar(r["title"], item["title"])), None)
        if not store.exists(store.item_id(item)):
            store.add(item, project, session.session_id, today)
            added += 1
    return added


def process(path, store, ask=None):
    """Handle what is new in one transcript. Returns how many records reached the inbox."""
    ask = ask or (lambda prompt: claude_ask(prompt, store.config().get("model", "haiku")))
    key, state = str(path), store.state()
    entry = state.setdefault("files", {}).get(key, {})
    size = Path(path).stat().st_size
    session, masked, chunks = _load(path, store, entry.get("lines", 0))
    pending = state.setdefault("pending", {})
    today = datetime.now().strftime("%Y-%m-%d")

    def finish(lines, chunk, done):
        def change(current):
            current.setdefault("files", {})[key] = {"lines": lines, "chunk": chunk, **({"size": size} if done else {})}
            waiting = current.setdefault("pending", {})
            if done:
                waiting.pop(key, None)
            else:
                waiting[key] = f"{len(chunks) - chunk} of {len(chunks)} chunks left"
        store.update(change)

    if not chunks:
        return "Nothing from this session would be sent."
    return "\n".join(f"----- chunk {i}/{len(chunks)} -----\n{c}" for i, c in enumerate(chunks, 1))


def _grams(text):
    s = "".join(c for c in text.lower() if c.isalnum())
    return {s[i:i + 3] for i in range(len(s) - 2)}


def _similar(a, b):
    x, y = _grams(a), _grams(b)
    return bool(x and y) and len(x & y) / len(x | y) >= SIMILAR


def _remask(item, secrets):
    hide = lambda s: mask(s, secrets)[0]
    return {**item, "title": hide(item["title"]), "reason": item["reason"] and hide(item["reason"]),
            "rejected": [hide(r) for r in item["rejected"]], "evidence": hide(item["evidence"])}


def _save(store, items, session, secrets):
    project = Path(session.cwd).name
    approved = store.approved(project=project)
    known = {r["id"] for r in (*approved, *store.inbox())}
    today = datetime.now().strftime("%Y-%m-%d")
    added = 0
    for item in (_remask(i, secrets) for i in items):
        if item["supersedes"] not in known:
            item["supersedes"] = None
        reason = f"- 이유: {item['reason'] or '없음'}\n"
        if any(r["title"] == item["title"] and reason in r["text"] for r in approved):
            continue
        if not item["supersedes"]:
            item["supersedes"] = next((r["id"] for r in approved
                                       if r["status"] == "approved" and _similar(r["title"], item["title"])), None)
        if not store.exists(store.item_id(item)):
            store.add(item, project, session.session_id, today)
            added += 1
    return added


def process(path, store, ask=None):
    """Handle what is new in one transcript. Returns how many records reached the inbox."""
    ask = ask or (lambda prompt: claude_ask(prompt, store.config().get("model", "haiku")))
    key, state = str(path), store.state()
    entry = state.setdefault("files", {}).get(key, {})
    size = Path(path).stat().st_size
    session, masked, chunks = _load(path, store, entry.get("lines", 0))
    pending = state.setdefault("pending", {})
    today = datetime.now().strftime("%Y-%m-%d")

    def finish(lines, chunk, done):
        current = store.state()
        current.setdefault("files", {})[key] = {"lines": lines, "chunk": chunk, **({"size": size} if done else {})}
        waiting = current.setdefault("pending", {})
        if done:
            waiting.pop(key, None)
        else:
            waiting[key] = f"{len(chunks) - chunk} of {len(chunks)} chunks left"
        store.save_state(current)

    if not chunks:
        # too short so far: keep the position, so a brief follow-up is read together with what comes next
        text = "\n\n".join(session.turns)
        short = not session.automated and 0 < len(text) < MIN_CHARS
        finish(entry.get("lines", 0) if short else session.total_lines, 0, True)
        return 0

    secrets = env_values(session.cwd)

    secrets = env_values(session.cwd)

    def counted(prompt):
        prompt = mask(prompt, secrets)[0]  # model replies fed back into a merge are masked too
        store.update(lambda s: s.update(calls={today: s.get("calls", {}).get(today, 0) + 1}))
        return ask(prompt)

    start = entry.get("chunk", 0)
    left = DAILY_CALLS - state.get("calls", {}).get(today, 0)
    batch = chunks[start:start + max(0, min(MAX_CHUNKS, left - 1))]  # one call is kept for the merge
    if not batch:
        finish(entry.get("lines", 0), start, False)
        return 0
    found = [c for chunk in batch for c in extract.candidates(chunk, counted)]
    earlier = [{"id": r["id"], "title": r["title"]}
               for r in (*store.approved(session_id=session.session_id), *store.inbox()) if r["session"] == session.session_id]
    if found and (len(batch) > 1 or earlier):
        merged = extract.merge(found, earlier, counted)
        found = merged if merged or earlier else found  # an empty reply must not lose every candidate
    added = _save(store, extract.verify(found, masked), session, secrets)
    end = start + len(batch)
    if end < len(chunks):
        finish(entry.get("lines", 0), end, False)
    else:
        finish(session.total_lines, 0, True)
    return added


def _waiting(store, projects, ended):
    """Changed since install and either just ended or quiet. Failed ones come back when they grow or a day later."""
    state = store.state()
    installed = store.installed()
    since = time.time() if installed is None else installed
    out = []
    for path in Path(projects).glob("*/*.jsonl"):
        st = path.stat()
        entry = state.get("files", {}).get(str(path), {})
        if st.st_mtime < since or st.st_size == entry.get("size"):
            continue
        if (entry.get("failed", 0) >= MAX_FAILURES and st.st_size == entry.get("failed_size")
                and time.time() - entry.get("failed_at", 0) < RETRY_AFTER):
            continue
        if str(path) == ended or time.time() - st.st_mtime >= IDLE_SECONDS:
            out.append(path)
    return sorted(out, key=lambda p: (str(p) != ended, p.stat().st_mtime))


def _failed(store, path):
    def change(state):
        entry = state.setdefault("files", {}).setdefault(str(path), {})
        entry["failed"] = entry.get("failed", 0) % MAX_FAILURES + 1
        entry.update(failed_size=path.stat().st_size, failed_at=time.time())
        state.setdefault("pending", {})[str(path)] = f"failed {entry['failed']} of {MAX_FAILURES}"
    store.update(change)


def run(store, projects, ended=None, ask=None):
    if (store.root / "paused").exists():
        return 0
    added = 0
    with open(store.root / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if ended else fcntl.LOCK_NB))
        except OSError:
            return 0
        for path in _waiting(store, projects, ended):
            try:
                added += process(path, store, ask)
            except Exception as e:  # one bad session must not block the others
                _failed(store, path)
                log(store, f"{path.stem[:8]} failed: {type(e).__name__}")
    return added
