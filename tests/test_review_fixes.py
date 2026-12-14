import json, os, tempfile, time, unittest
from pathlib import Path
from unittest import mock
from why_log import extract, model, pipeline
from why_log.mask import env_values, mask
from why_log.model import ModelError
from tests.test_pipeline import Base, item
from tests.test_cli import Base as CliBase
from why_log.store import Store

class MaskForms(unittest.TestCase):
    def test_common_forms(self):
        cases = [('{"password": "hunter2xyz"}', "hunter2xyz"), ('"apiKey": "q8f7Zk2LmN"', "q8f7Zk2LmN"),
                 ('SECRET_KEY = "django-insecure-k3j4h5"', "k3j4h5"), ("password=Abc~def!ghi", "def!ghi"),
                 ('password: "correct horse battery staple"', "battery"), ("the db pass is hunter2hunter2", "hunter2"),
                 ("mysql -u root -pHunter22pw db", "Hunter22pw"), ("Authorization: Basic dXNlcjpwYXNz", "dXNlcjpw"),
                 ("run --token ghp_abcdefghij now", "abcdefghij")]
        for text, secret in cases:
            self.assertNotIn(secret, mask(text)[0], text)

    def test_env_inline_comment(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".env").write_text("DB_PASS=Zq9wLmx7 # prod\n")
            self.assertNotIn("Zq9wLmx7", mask("값 Zq9wLmx7", env_values(tmp))[0])

class Robustness(Base):
    def one(self):
        self.talk(self.body())
        pipeline.process(self.path, self.store, self.ask)
        return self.store.inbox()[0]["id"]

    def test_broken_record_does_not_stop_other_sessions(self):
        rid = self.one()
        path = self.store.edit_path(rid)
        path.write_text(path.read_text().replace('"kind"', "kind"))
        other = self.projects / "p" / "s2.jsonl"
        self.talk(self.body(), path=other)
        self.reply = [item(title="다른 결정")]
        self.assertEqual(pipeline.process(other, self.store, self.ask), 1)
        self.assertEqual(self.store.broken(), [path])
        with self.assertRaises(ValueError):
            self.store.approve(rid)

    def test_given_up_session_is_retried(self):
        self.talk(self.body())
        self.store.save_state({"installed": 0})
        def bad(prompt):
            raise ModelError("x")
        run = lambda ask: pipeline.run(self.store, self.projects, str(self.path), ask)
        for _ in range(3):
            run(bad)
        self.assertEqual(run(self.ask), 0)
        self.talk("결정: Redis는 그대로 둔다")
        self.assertEqual(run(self.ask), 1)

    def test_given_up_session_is_retried_a_day_later(self):
        self.talk(self.body())
        self.store.save_state({"installed": 0})
        def bad(prompt):
            raise ModelError("x")
        for _ in range(3):
            pipeline.run(self.store, self.projects, str(self.path), bad)
        later = time.time() + 25 * 3600
        with mock.patch("why_log.pipeline.time.time", return_value=later):
            self.assertEqual(pipeline.run(self.store, self.projects, str(self.path), self.ask), 1)

    def test_corrupt_state_keeps_working(self):
        self.store.mark_installed(0)
        (self.store.root / "state.json").write_text("{corrupt")
        self.talk(self.body())
        self.assertEqual(pipeline.run(self.store, self.projects, str(self.path), self.ask), 1)

    def test_similar_title_is_not_replaced_unless_asked(self):
        old = self.one()
        self.store.approve(old)
        other = self.projects / "p" / "s2.jsonl"
        self.talk(self.body(), path=other)
        self.reply = [item(title="SQLite를 저장소로 안 쓴다")]
        pipeline.process(other, self.store, self.ask)
        new = self.store.inbox()[0]["id"]
        self.store.approve(new)
        self.assertEqual({r["status"] for r in self.store.approved()}, {"approved"})

    def test_replacing_a_record_still_in_the_inbox(self):
        old = self.one()
        new = self.store.add(item(title="바꾼 결정", supersedes=old), "myapp", "s1", "2026-12-14")
        self.store.approve(new, replace=True)
        self.assertEqual(self.store.inbox(), [])
        self.assertEqual({r["id"]: r["status"] for r in self.store.approved()}, {old: "superseded", new: "approved"})

    def test_empty_merge_reply_does_not_drop_everything(self):
        self.talk(self.body() + "나" * 30000)
        replies = []
        def ask(prompt):
            replies.append(prompt)
            return {"items": [] if prompt.startswith("Merge") else [item()]}
        self.assertEqual(pipeline.process(self.path, self.store, ask), 1)

class Text(unittest.TestCase):
    def test_hidden_characters_are_removed(self):
        out = extract.verify([item(title="a\x1b[2Jb\u202ec", evidence="0123456789")], "0123456789")[0]
        self.assertNotIn("\x1b", out["title"])
        self.assertNotIn("\u202e", out["title"])

    def test_sign_in_settings_reach_claude(self):
        seen = {}
        def runner(cmd, **kw):
            seen.update(kw)
            raise OSError
        env = {"ANTHROPIC_API_KEY": "k", "CLAUDE_CONFIG_DIR": "/c", "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDECODE": "1"}
        with mock.patch.dict(os.environ, env), self.assertRaises(ModelError):
            model.ask("p", "haiku", runner)
        for name in ("ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_USE_BEDROCK"):
            self.assertIn(name, seen["env"])
        self.assertNotIn("CLAUDECODE", seen["env"])

class ReviewFixes(CliBase):
    def add(self, title, **kw):
        return Store(self.tmp / "home").add({"kind": "decision", "title": title, "reason": None, "rejected": [],
                                             "evidence": "evidence " + title, "supersedes": None, **kw}, "app", "s", "d")

    def test_deleting_the_header_does_not_crash(self):
        rid = self.add("aaa")
        path = Store(self.tmp / "home").edit_path(rid)
        def edit(cmd):
            path.write_text("# only a title\n")
        with mock.patch("subprocess.call", side_effect=edit):
            code, out = self.main("review", answers=["e", "a", "s"])
        self.assertEqual(code, 0)
        self.assertIn("cannot be read", out)
        self.assertIn(str(path), self.main("status")[1])

    def test_replace_shows_old_title_and_needs_r(self):
        store = Store(self.tmp / "home")
        old = self.add("old title")
        store.approve(old)
        self.add("new title", supersedes=old)
        out = self.main("review", answers=["r"])[1]
        self.assertIn("old title", out)
        self.assertEqual({r["status"] for r in store.approved()}, {"approved", "superseded"})
