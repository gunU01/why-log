"""Run the pipeline on made-up sessions with the real model. This uses your Claude quota.

Usage: python3 eval/run.py [model] [case]
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from why_log import pipeline  # noqa: E402
from why_log.store import Store  # noqa: E402

FILLER = "그럼 화면 여백하고 버튼 색을 조금 더 손봐 줘. 모바일에서 글자가 겹치지 않는지도 봐 주고."

# each case: parts fed one after another (a resumed session), expected decisions, words that must not become the title
CASES = {
    "buried": {"parts": [[FILLER] * 250 + ["데이터베이스는 SQLite로 가자. 서버를 따로 띄우고 관리하기 싫어."] + [FILLER] * 250],
               "expect": ["SQLite"]},
    "reversed": {"parts": [["상태 관리는 Redux로 하자."] + [FILLER] * 5 +
                           ["아니다, Redux 말고 Zustand로 바꾸자. 보일러플레이트가 너무 많아."]],
                 "expect": ["Zustand"]},
    "resumed": {"parts": [["배포는 Vercel로 하자. 무료이고 설정이 간단하니까." + FILLER * 6],
                          ["Vercel 무료 플랜은 상업용이 안 되네. Cloudflare Pages로 옮기자." + FILLER * 6]],
                "expect": ["Vercel", "Cloudflare"]},
}


def main(model, only=None):
    with tempfile.TemporaryDirectory() as tmp:
        for name, case in CASES.items():
            if only and name != only:
                continue
            store = Store(Path(tmp, name))
            (store.root / "config.json").write_text(json.dumps({"model": model}))
            path = Path(tmp, f"{name}.jsonl")
            for part in case["parts"]:
                with open(path, "a", encoding="utf-8") as f:
                    for text in part:
                        f.write(json.dumps({"type": "user", "cwd": f"/eval/{name}", "message": {"content": text}},
                                           ensure_ascii=False) + "\n")
                pipeline.process(path, store)
            records = store.inbox()
            found = [w for w in case["expect"] if any(w in r["title"] for r in records)]
            print(f"{name}: {len(found)}/{len(case['expect'])} expected found, {len(records)} records")
            for r in records:
                print(f"    {r['kind']}: {r['title']}" + (" (replaces an earlier one)" if r.get("supersedes") else ""))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "haiku", *sys.argv[2:3])
