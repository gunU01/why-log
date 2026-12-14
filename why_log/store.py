"""Local markdown files: an inbox waiting for review and the approved records."""
import fcntl
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

HEADER = re.compile(r"<!-- why-log (\{.*\}) -->")


def safe_name(name):
    return re.sub(r"[^\w.-]+", "-", name or "").strip(".-")[:60] or "unknown"


class Store:
    def __init__(self, root):
        self.root = Path(root)
        for folder in (self.root, self.root / "inbox", self.root / "records"):
            self._folder(folder)

    def _folder(self, path):
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(path, 0o700)

    def write(self, path, text):
        handle, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")  # unique per writer, mode 0600
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)

    def _json(self, name):
        try:
            return json.loads((self.root / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def config(self):
        return self._json("config.json")

    def state(self):
        return self._json("state.json")

    def save_state(self, data):
        self.write(self.root / "state.json", json.dumps(data, ensure_ascii=False, indent=1))

    def update(self, change):
        """Read, change and write the state while nobody else can."""
        with open(self.root / "state.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = self.state()
            change(data)
            self.save_state(data)

    def mark_installed(self, when):
        """Kept apart from state.json, so a damaged state file cannot stop processing."""
        if not (self.root / "installed").exists():
            self.write(self.root / "installed", str(when))

    def installed(self):
        try:
            return float((self.root / "installed").read_text())
        except (OSError, ValueError):
            return self.state().get("installed")

    def _read(self, path):
        """None when the file is gone or its header was damaged by an edit."""
        try:
            head, _, body = path.read_text(encoding="utf-8").partition("\n")
            meta = json.loads(HEADER.fullmatch(head)[1])
            if not all(k in meta for k in ("id", "kind", "status", "project", "session")):
                return None
        except (OSError, TypeError, ValueError):
            return None
        title = re.search(r"^# +(.+)$", body, re.M)
        return {**meta, "title": title[1].strip() if title else "", "text": body}

    def _records(self, pattern):
        return [r for r in (self._read(p) for p in sorted(self.root.glob(pattern))) if r]

    def broken(self):
        return [p for p in sorted((*self.root.glob("inbox/*.md"), *self.root.glob("records/*/*.md"))) if not self._read(p)]

    def inbox(self):
        return self._records("inbox/*.md")

    def approved(self, project=None, session_id=None):
        return [r for r in self._records("records/*/*.md")
                if (project is None or r["project"] == safe_name(project)) and (session_id is None or r["session"] == session_id)]

    def _find(self, rid):
        if re.fullmatch(r"[0-9a-f]{12}", rid or ""):
            for path in (*self.root.glob(f"inbox/{rid}.md"), *self.root.glob(f"records/*/{rid}.md")):
                return path
        return None

    def exists(self, rid):
        try:
            discarded = (self.root / "discarded").read_text().split()
        except OSError:
            discarded = []
        return self._find(rid) is not None or rid in discarded

    @staticmethod
    def item_id(item):
        key = "\n".join((item["kind"], item["title"], item["evidence"]))
        return hashlib.sha256(" ".join(key.split()).encode()).hexdigest()[:12]

    def add(self, item, project, session_id, date):
        rid = self.item_id(item)
        if self.exists(rid):
            return rid
        meta = {"id": rid, "kind": item["kind"], "status": "pending", "project": safe_name(project),
                "session": safe_name(session_id), "date": date,
                "supersedes": item["supersedes"] if re.fullmatch(r"[0-9a-f]{12}", item["supersedes"] or "") else None}
        lines = [f"<!-- why-log {json.dumps(meta)} -->", f"# {item['title']}", "",
                 f"- 이유: {item['reason'] or '없음'}", f"- 버린 대안: {', '.join(item['rejected']) or '없음'}",
                 f"- 근거: \"{item['evidence']}\"", f"- 날짜: {date}"]
        self.write(self.root / "inbox" / f"{rid}.md", "\n".join(lines) + "\n")
        return rid

    def edit_path(self, rid):
        path = self._find(rid)
        if not path:
            raise KeyError(rid)
        return path

    def get(self, rid):
        path = self._find(rid)
        return self._read(path) if path else None

    def _move(self, path, status):
        record = self._read(path)
        if not record:
            raise ValueError(f"cannot be read, fix or delete it: {path}")
        meta = {k: v for k, v in record.items() if k not in ("title", "text")}
        meta["status"] = status
        folder = self.root / "records" / safe_name(meta["project"])
        self._folder(folder)
        target = folder / path.name
        self.write(target, f"<!-- why-log {json.dumps(meta)} -->\n{record['text']}")
        if path != target:
            path.unlink()
        return target

    def approve(self, rid, replace=False):
        """replace=True also retires the record this one supersedes."""
        source = self.edit_path(rid)
        target = self._move(source, "approved")
        old = self._find((self._read(target) or {}).get("supersedes")) if replace else None
        if old and old != target and self._read(old):
            self._move(old, "superseded")
        return target

    def discard(self, rid):
        self.edit_path(rid).unlink()
        with open(os.open(self.root / "discarded", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "w") as f:
            f.write(rid + "\n")
