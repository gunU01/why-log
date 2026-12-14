import io, json, os, tempfile, unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock
from why_log import __main__ as cli
from why_log.hooks import set_hooks
from why_log.store import Store

OTHER = {"hooks": [{"type": "command", "command": "echo other"}]}

def commands(settings, event):
    return [h["command"] for g in json.loads(settings.read_text()).get("hooks", {}).get(event, []) for h in g["hooks"]]

class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.settings = self.tmp / "settings.json"
        env = {"WHY_LOG_HOME": str(self.tmp / "home"), "WHY_LOG_SETTINGS": str(self.settings),
               "WHY_LOG_PROJECTS": str(self.tmp / "projects")}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        os.environ.pop("WHY_LOG", None)

    def main(self, *argv, answers=()):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("builtins.input", side_effect=list(answers)):
            code = cli.main(list(argv))
        return code, out.getvalue()

class HookTest(Base):
    def test_install_twice_then_uninstall_keeps_others(self):
        self.settings.write_text(json.dumps({"model": "x", "hooks": {"SessionEnd": [OTHER]}}))
        self.assertEqual((self.main("install")[0], self.main("install")[0]), (0, 0))
        for event in ("SessionStart", "SessionEnd"):
            self.assertEqual(len([c for c in commands(self.settings, event) if "why_log_hook.py" in c]), 1)
        self.assertTrue((self.tmp / "home" / "app" / "why_log" / "pipeline.py").exists())
        self.assertIn("installed", Store(self.tmp / "home").state())
        self.main("uninstall")
        self.assertEqual(json.loads(self.settings.read_text()), {"model": "x", "hooks": {"SessionEnd": [OTHER]}})

    def test_broken_settings_left_alone(self):
        self.settings.write_text("{broken")
        self.assertEqual(self.main("install")[0], 1)
        self.assertEqual(self.settings.read_text(), "{broken")

    def test_missing_settings(self):
        set_hooks(self.settings, self.tmp / "app", True)
        self.assertEqual(len(commands(self.settings, "SessionEnd")), 1)

    def test_hook_ignores_our_own_model_call(self):
        with mock.patch.dict(os.environ, {"WHY_LOG": "1"}), mock.patch("subprocess.Popen") as popen:
            self.assertEqual(self.main("hook")[0], 0)
        popen.assert_not_called()

    def test_hook_starts_background_run(self):
        event = json.dumps({"hook_event_name": "SessionEnd", "transcript_path": "/t.jsonl"})
        with mock.patch("sys.stdin", io.StringIO(event)), mock.patch("subprocess.Popen") as popen:
            self.main("hook")
        self.assertEqual(popen.call_args[0][0][-3:], ["run", "--ended", "/t.jsonl"])

class ReviewTest(Base):
    def add(self, title):
        return Store(self.tmp / "home").add({"kind": "decision", "title": title, "reason": None, "rejected": [],
                                             "evidence": "evidence " + title, "supersedes": None}, "app", "s", "2026-12-14")

    def test_approve_discard_skip_quit(self):
        for t in ("aaa", "bbb", "ccc", "ddd"):
            self.add(t)
        store = Store(self.tmp / "home")
        order = [r["id"] for r in store.inbox()]
        self.main("review", answers=["x", "a", "d", "s", "q"])
        self.assertEqual([r["id"] for r in store.approved()], [order[0]])
        self.assertEqual([r["id"] for r in store.inbox()], order[2:])

    def test_control_characters_are_not_printed(self):
        self.add("bad\x1b[2Jtitle")
        self.assertNotIn("\x1b", self.main("review", answers=["q"])[1])

    def test_edit_then_ask_again(self):
        rid = self.add("aaa")
        with mock.patch("subprocess.call") as call:
            self.main("review", answers=["e", "a"])
        call.assert_called_once()
        self.assertEqual(Store(self.tmp / "home").approved()[0]["id"], rid)

    def test_status_pause_resume(self):
        self.add("aaa")
        self.main("pause")
        out = self.main("status")[1]
        self.assertIn("paused", out)
        self.assertIn("1 waiting", out)
        self.main("resume")
        self.assertNotIn("paused", self.main("status")[1])
