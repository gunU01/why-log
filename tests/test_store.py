import os, stat, tempfile, unittest
from pathlib import Path
from why_log.store import Store

def item(**kw):
    return {"kind": "decision", "title": "SQLite를 쓴다", "reason": None, "rejected": ["PostgreSQL"],
            "evidence": "서버를 따로 띄우기 싫어", "supersedes": None, **kw}

class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name, "home")
        self.store = Store(self.root)

    def add(self, project="app", **kw):
        return self.store.add(item(**kw), project, "sess", "2026-12-14")

    def test_round_trip_and_permissions(self):
        rid = self.add()
        self.assertEqual(self.add(), rid)
        [r] = self.store.inbox()
        self.assertEqual((r["id"], r["title"], r["status"], r["project"], r["session"]), (rid, "SQLite를 쓴다", "pending", "app", "sess"))
        self.assertIn("이유: 없음", r["text"])
        self.assertIn("서버를 따로 띄우기 싫어", r["text"])
        self.assertEqual(stat.S_IMODE(os.stat(self.store.edit_path(rid)).st_mode), 0o600)
        for folder in (self.root, self.root / "inbox"):
            self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)

    def test_approve_keeps_human_edits_and_supersedes(self):
        old = self.add()
        path = self.store.approve(old)
        self.assertEqual(path.parent, self.root / "records" / "app")
        new = self.add(title="PostgreSQL을 쓴다", supersedes=old)
        edit = self.store.edit_path(new)
        edit.write_text(edit.read_text().replace("# PostgreSQL을 쓴다", "# 고친 제목"))
        self.store.approve(new, replace=True)
        got = {r["id"]: r for r in self.store.approved()}
        self.assertEqual((got[old]["status"], got[new]["status"], got[new]["title"]), ("superseded", "approved", "고친 제목"))
        self.assertEqual(self.store.inbox(), [])
        self.assertEqual(len(self.store.approved(session_id="sess", project="app")), 2)

    def test_discard_is_remembered(self):
        rid = self.add()
        self.store.discard(rid)
        self.add()
        self.assertEqual(self.store.inbox(), [])

    def test_project_cannot_escape(self):
        path = self.store.approve(self.add(project="../../x"))
        self.assertTrue(path.resolve().is_relative_to((self.root / "records").resolve()) if hasattr(path, "is_relative_to")
                        else str(path.resolve()).startswith(str((self.root / "records").resolve())))

    def test_state(self):
        self.assertEqual(self.store.state(), {})
        self.store.save_state({"a": 1})
        self.assertEqual(self.store.state(), {"a": 1})
        with self.assertRaises(KeyError):
            self.store.approve("../../etc/passwd")
