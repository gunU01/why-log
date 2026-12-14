"""Local markdown files: an inbox waiting for review and the approved records."""
import hashlib
import json
import os
import re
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
        tmp = path.with_name(path.name + ".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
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

    def _read(self, path):
        head, _, body = path.read_text(encoding="utf-8").partition("\n")
        found = HEADER.fullmatch(head)
        if not found:
            return None
        title = re.search(r"^# +(.+)$", body, re.M)
        return {**json.loads(found[1]), "title": title[1].strip() if title else "", "text": body}

    def _records(self, pattern):
        return [r for r in (self._read(p) for p in sorted(self.root.glob(pattern))) if r]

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
        return self._find(rid) is not None or rid in self.state().get("discarded", [])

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

    def _set_status(self, path, status, target):
        head, _, body = path.read_text(encoding="utf-8").partition("\n")
        meta = {**json.loads(HEADER.fullmatch(head)[1]), "status": status}
        self.write(target, f"<!-- why-log {json.dumps(meta)} -->\n{body}")

    def approve(self, rid):
        source = self.edit_path(rid)
        meta = self._read(source)
        folder = self.root / "records" / safe_name(meta["project"])
        self._folder(folder)
        target = folder / source.name
        self._set_status(source, "approved", target)
        if source != target:
            source.unlink()
        old = self._find(meta.get("supersedes"))
        if old and old != target and old.parent != self.root / "inbox":
            self._set_status(old, "superseded", old)
        return target

    def discard(self, rid):
        self.edit_path(rid).unlink()
        state = self.state()
        state["discarded"] = [*state.get("discarded", []), rid]
        self.save_state(state)
