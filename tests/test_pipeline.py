import fcntl, json, os, tempfile, time, unittest
from pathlib import Path
from unittest import mock
from why_log import pipeline
from why_log.model import ModelError
from why_log.store import Store

KEY = "ghp_" + "a1B2" * 9
EVIDENCE = "서버를 따로 띄우기 싫어서 SQLite로 가자"

def item(**kw):
    return {"kind": "decision", "title": "SQLite를 저장소로 쓴다", "reason": "서버가 필요 없다", "rejected": [],
            "evidence": EVIDENCE, "supersedes": None, **kw}

class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = Store(self.tmp / "home")
        self.projects = self.tmp / "projects"
        self.cwd = self.tmp / "myapp"
        (self.projects / "p").mkdir(parents=True)
        self.cwd.mkdir()
        self.path = self.projects / "p" / "s1.jsonl"
        self.prompts = []
        self.reply = [item()]

    def ask(self, prompt):
        self.prompts.append(prompt)
        return {"items": self.reply}

    def talk(self, *texts, path=None, **extra):
        with open(path or self.path, "a", encoding="utf-8") as f:
            for t in texts:
                f.write(json.dumps({"type": "user", "cwd": str(self.cwd), "message": {"content": t}, **extra}, ensure_ascii=False) + "\n")

    def body(self, n=1):
        return (EVIDENCE + " " + "설명 " * 100) * n

class ProcessTest(Base):
    def test_adds_to_inbox_once(self):
        self.talk(self.body())
        self.assertEqual(pipeline.process(self.path, self.store, self.ask), 1)
        self.assertEqual(pipeline.process(self.path, self.store, self.ask), 0)
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(self.store.inbox()[0]["project"], "myapp")

    def test_no_secret_reaches_the_model_even_across_chunks(self):
        (self.cwd / ".env").write_text("PW=hunter2hunter2\n")
        filler = "가" * (24000 - 20)
        self.talk(filler + " " + KEY + " hunter2hunter2 " + self.body())
        self.reply = [item(title=f"키는 {KEY}", reason="비번 hunter2hunter2")]
        pipeline.process(self.path, self.store, self.ask)
        sent = "".join(self.prompts)
        self.assertNotIn("a1B2a1B2", sent)
        self.assertNotIn("hunter2", sent)
        saved = self.store.inbox()[0]["text"]
        self.assertNotIn("a1B2a1B2", saved)
        self.assertNotIn("hunter2", saved)

    def test_mask_failure_sends_nothing(self):
        self.talk(self.body())
        with mock.patch.object(pipeline, "mask", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                pipeline.process(self.path, self.store, self.ask)
        self.assertEqual(self.prompts, [])

    def test_resumed_session_sees_earlier_records(self):
        self.talk(self.body())
        pipeline.process(self.path, self.store, self.ask)
        old = self.store.inbox()[0]["id"]
        self.talk("아니 PostgreSQL로 바꾸자 동시 쓰기가 필요해 " + "말 " * 120)
        self.reply = [item(title="PostgreSQL로 바꾼다", evidence="동시 쓰기가 필요해", supersedes=old)]
        self.prompts.clear()
        self.assertEqual(pipeline.process(self.path, self.store, self.ask), 1)
        self.assertNotIn("설명 설명", self.prompts[0])
        self.assertIn(old, self.prompts[-1])
        self.assertEqual(len(self.prompts), 2)

    def test_short_followup_is_kept_until_there_is_enough(self):
        self.talk("짧지만 중요한 결정: PostgreSQL로 바꾸자")
        pipeline.process(self.path, self.store, self.ask)
        self.assertEqual(self.prompts, [])
        self.talk(self.body())
        pipeline.process(self.path, self.store, self.ask)
        self.assertIn("중요한 결정", self.prompts[0])

    def test_similar_approved_record_is_marked_not_dropped(self):
        self.talk(self.body())
        pipeline.process(self.path, self.store, self.ask)
        old = self.store.inbox()[0]["id"]
        self.store.approve(old)
        other = self.projects / "p" / "s2.jsonl"
        self.talk(self.body(), path=other)
        self.assertEqual(pipeline.process(other, self.store, self.ask), 0)  # identical
        third = self.projects / "p" / "s3.jsonl"
        self.talk(self.body(), path=third)
        self.reply = [item(title="SQLite를 저장소로 안 쓴다")]
        self.assertEqual(pipeline.process(third, self.store, self.ask), 1)
        self.assertIn(old, self.store.inbox()[0]["text"].split("\n")[0] + json.dumps(self.store.inbox()[0]["supersedes"]))

    def test_limits_keep_the_rest_for_later(self):
        self.talk(self.body(1) + "나" * 24000 * 14)
        pipeline.process(self.path, self.store, self.ask)
        state = self.store.state()
        self.assertEqual(state["files"][str(self.path)]["chunk"], 12)
        self.assertIn(str(self.path), state["pending"])
        pipeline.process(self.path, self.store, self.ask)
        self.assertEqual(self.store.state()["pending"], {})

    def test_daily_cap(self):
        self.talk(self.body())
        self.store.save_state({"calls": {time.strftime("%Y-%m-%d"): 100}})
        pipeline.process(self.path, self.store, self.ask)
        self.assertEqual(self.prompts, [])
        self.assertIn(str(self.path), self.store.state()["pending"])

class RunTest(Base):
    def run_(self, ask=None, ended=None):
        state = self.store.state()
        state.setdefault("installed", 0)
        self.store.save_state(state)
        return pipeline.run(self.store, self.projects, ended or str(self.path), ask or self.ask)

    def test_model_error_retries_three_times(self):
        self.talk(self.body())
        def bad(prompt):
            self.prompts.append(prompt)
            raise ModelError("reply was not JSON")
        for n in range(1, 5):
            self.run_(bad)
        entry = self.store.state()["files"][str(self.path)]
        self.assertEqual((entry["failed"], entry.get("lines", 0), len(self.prompts)), (3, 0, 3))
        self.assertNotIn("SQLite", (self.store.root / "why-log.log").read_text())

    def test_skips(self):
        self.talk(self.body())
        (self.store.root / "paused").touch()
        self.run_()
        (self.store.root / "paused").unlink()
        (self.store.root / "config.json").write_text(json.dumps({"exclude": ["myapp"]}))
        self.run_()
        (self.store.root / "config.json").unlink()
        auto = self.projects / "p" / "auto.jsonl"
        self.talk(self.body(), path=auto, entrypoint="sdk-py")
        self.path.unlink()
        self.run_(ended=str(auto))
        self.assertEqual(self.prompts, [])

    def test_only_new_and_quiet_files(self):
        self.talk(self.body())
        self.store.save_state({"installed": time.time() + 100})
        pipeline.run(self.store, self.projects, str(self.path), self.ask)
        self.store.save_state({"installed": 0})
        pipeline.run(self.store, self.projects, None, self.ask)  # just written, not ended
        self.assertEqual(self.prompts, [])

    def test_lock(self):
        self.talk(self.body())
        os.utime(self.path, (time.time() - 3600,) * 2)
        self.store.save_state({"installed": 0})
        with open(self.store.root / "lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            pipeline.run(self.store, self.projects, None, self.ask)
        self.assertEqual(self.prompts, [])

    def test_preview_calls_nothing(self):
        self.talk("key " + KEY + " " + self.body())
        out = pipeline.preview(self.path, self.store)
        self.assertIn("[REDACTED:github-token]", out)
        self.assertNotIn("a1B2a1B2", out)
