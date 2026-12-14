import subprocess, types, unittest
from unittest import mock
from why_log import extract, model

SOURCE = "User: SQLite로 가자. 서버를 따로 띄우기 싫어."

def item(**kw):
    return {"kind": "decision", "title": "SQLite를 쓴다", "reason": "서버가 필요 없다", "rejected": ["PostgreSQL"],
            "evidence": "서버를 따로 띄우기 싫어", "supersedes": None, **kw}

def runner(stdout="", code=0, seen=None, error=None):
    def run(cmd, **kw):
        if seen is not None:
            seen.update(cmd=cmd, **kw)
        if error:
            raise error
        return types.SimpleNamespace(stdout=stdout, returncode=code)
    return run

class ModelTest(unittest.TestCase):
    def test_locked_down_call(self):
        seen = {}
        with mock.patch.dict("os.environ", {"CLAUDE_X": "1", "ANTHROPIC_API_KEY": "k"}):
            self.assertEqual(model.ask("p", "haiku", runner('ok {"items": []}', seen=seen)), {"items": []})
        self.assertEqual(seen["cmd"][1:], ["-p", "--model", "haiku", "--safe-mode", "--tools", "", "--strict-mcp-config", "--no-session-persistence"])
        self.assertEqual((seen["input"], seen["timeout"], seen["env"]["WHY_LOG"]), ("p", 300, "1"))
        self.assertFalse([k for k in seen["env"] if k.startswith(("CLAUDE", "ANTHROPIC"))])

    def test_failures(self):
        for r in (runner("no json"), runner("{bad}"), runner('{"items": []}', code=1),
                  runner(error=subprocess.TimeoutExpired("claude", 300)), runner(error=FileNotFoundError())):
            with self.assertRaises(model.ModelError):
                model.ask("p", "haiku", r)

class ExtractTest(unittest.TestCase):
    def test_invented_evidence_is_dropped(self):
        ok = item(evidence="서버를 따로   띄우기 싫어")
        out = extract.verify([ok, item(evidence="비용이 더 싸기 때문에")], SOURCE)
        self.assertEqual([i["evidence"] for i in out], ["서버를 따로 띄우기 싫어"])

    def test_shape(self):
        self.assertEqual(extract.verify([item(kind="chat"), item(evidence="SQ"), item(title=""), "x"], SOURCE), [])
        out = extract.verify([item(title="t" * 200, reason="", rejected="no", supersedes=3)], SOURCE)[0]
        self.assertEqual((len(out["title"]), out["reason"], out["rejected"], out["supersedes"]), (80, None, [], None))
        out = extract.verify([item(title="<b>[x](http://e.vil)</b>", reason="r" * 900)], SOURCE)[0]
        self.assertNotIn("http", out["title"])
        self.assertNotIn("<", out["title"])
        self.assertEqual(len(out["reason"]), 500)

    def test_prompts(self):
        prompts = []
        def ask(prompt):
            prompts.append(prompt)
            return {"items": [item()]}
        self.assertEqual(extract.candidates(SOURCE, ask), [item()])
        self.assertIn(SOURCE, prompts[0])
        self.assertEqual(extract.merge([item()], [], ask), [item()])
        self.assertEqual(len(prompts), 1)
        extract.merge([item(), item(title="b")], [], ask)
        extract.merge([item()], [{"id": "abc", "title": "old"}], ask)
        self.assertEqual(len(prompts), 3)
        self.assertIn("abc", prompts[2])
        with self.assertRaises(model.ModelError):
            extract.candidates(SOURCE, lambda p: {"items": "nope"})
