import json, tempfile, unittest
from pathlib import Path
from why_log.transcript import read_session, split

def line(type_, content, **extra):
    return json.dumps({"type": type_, "message": {"content": content}, "cwd": "/w/app", **extra}, ensure_ascii=False) + "\n"

def write(tmp, *lines):
    path = Path(tmp, "abc.jsonl")
    path.write_text("".join(lines), encoding="utf-8")
    return path

class TranscriptTest(unittest.TestCase):
    def test_keeps_only_human_and_assistant_prose(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp,
                line("user", "keep-user <system-reminder id=\"1\">drop-a</system-reminder> <pasted_content id=\"2\">drop-b</pasted_content id=\"2\">"),
                line("assistant", [{"type": "text", "text": "keep-ai\n```\ndrop-c\n```\nkeep-after\n```\ndrop-open"}, {"type": "tool_use", "input": "drop-d"}]),
                line("user", [{"type": "tool_result", "content": "drop-e"}]),
                line("user", "drop-f", isMeta=True), line("assistant", "drop-g", isSidechain=True),
                line("user", "drop-h", isCompactSummary=True), "not json\n")
            s = read_session(path)
            self.assertEqual(s.turns, ["User: keep-user", "AI: keep-ai\n\nkeep-after"])
            self.assertEqual((s.cwd, s.session_id, s.total_lines, s.automated), ("/w/app", "abc", 7, False))

    def test_partial_last_line_is_left_for_later(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, line("user", "one"), line("user", "two")[:-10])
            self.assertEqual(read_session(path).total_lines, 1)
            path = write(tmp, line("user", "one"), line("user", "two"))
            self.assertEqual(read_session(path, after_line=1).turns, ["User: two"])

    def test_automated_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(read_session(write(tmp, line("user", "x", entrypoint="sdk-py"))).automated)

    def test_split_keeps_the_middle(self):
        turns = [f"User: item-{i:04d} " + "x" * 500 for i in range(200)]
        chunks = split(turns, size=5000, overlap=600)
        self.assertTrue(all(len(c) <= 5000 for c in chunks))
        self.assertTrue(all(any(f"item-{i:04d}" in c for c in chunks) for i in range(200)))

    def test_split_long_turn_loses_nothing(self):
        text = "".join(f"{i:05d}," for i in range(3000))
        chunks = split([text], size=1000, overlap=100)
        self.assertEqual(chunks[0] + "".join(c[100:] for c in chunks[1:]), text)
        self.assertEqual(split([], 1000, 100), [])
