"""why-log: keep the decisions from your Claude Code sessions, locally, after you approve them."""
import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from . import pipeline
from .hooks import SCRIPT, set_hooks
from .store import Store

CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
LAUNCHER = "import sys\nfrom why_log.__main__ import main\nsys.exit(main())\n"


def _path(variable, *default):
    return Path(os.environ.get(variable) or Path.home().joinpath(*default))


def install(store, settings):
    app = store.root / "app"
    set_hooks(settings, app, False)  # fails early on broken settings, before copying anything
    shutil.copytree(Path(__file__).parent, app / "why_log", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    (app / SCRIPT).write_text(LAUNCHER, encoding="utf-8")
    set_hooks(settings, app, True)
    store.mark_installed(time.time())  # older sessions are never read
    print(f"Installed. New sessions are processed after they end. Data: {store.root}")


def review(store):
    records = store.inbox()
    if not records:
        print("Nothing to review.")
    for number, record in enumerate(records, 1):
        rid = record["id"]
        while True:
            try:
                path = store.edit_path(rid)
            except KeyError:
                break  # removed meanwhile
            current = store.get(rid)
            old = current and store.get(current.get("supersedes"))
            print(f"\n[{number}/{len(records)}] {record['kind']} · {record['project']}")
            print(CONTROL.sub("", path.read_text(encoding="utf-8").partition("\n")[2] if current else path.read_text(encoding="utf-8")))
            if not current:
                print(f"This file cannot be read (its first line changed). Edit or discard it: {path}")
            if old:
                print(CONTROL.sub("", f"May replace: {old['title']}"))
            choices = "(a)pprove (r)eplace the old one " if old else "(a)pprove "
            answer = input(choices + "(d)iscard (e)dit (s)kip (q)uit: ").strip().lower()
            if answer == "e":
                subprocess.call([*shlex.split(os.environ.get("EDITOR") or "vi"), str(path)])
                continue
            if answer == "q":
                return
            if answer in ("a", "r"):
                if not current or (answer == "r" and not old):
                    continue
                store.approve(rid, replace=answer == "r")
            elif answer == "d":
                store.discard(rid)
            elif answer != "s":
                continue
            break


def status(store):
    state = store.state()
    print(f"inbox: {len(store.inbox())} waiting for review, {len(store.approved())} approved")
    print(f"model calls today: {state.get('calls', {}).get(datetime.now().strftime('%Y-%m-%d'), 0)}/{pipeline.DAILY_CALLS}")
    if (store.root / "paused").exists():
        print("paused")
    for path in store.broken():
        print(f"cannot be read: {path}")
    for path, why in state.get("pending", {}).items():
        print(f"not finished: {Path(path).stem[:8]} ({why})")


def hook():
    if os.environ.get("WHY_LOG"):
        return
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        event = {}
    app = Path(__file__).resolve().parent.parent
    command = [sys.executable, str(app / SCRIPT), "run"]
    if event.get("hook_event_name") == "SessionEnd" and event.get("transcript_path"):
        command += ["--ended", event["transcript_path"]]
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="why-log", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("install", "uninstall", "review", "status", "pause", "resume", "hook"):
        commands.add_parser(name)
    commands.add_parser("preview", help="show exactly what would be sent").add_argument("file", nargs="?")
    commands.add_parser("run").add_argument("--ended")
    args = parser.parse_args(argv)
    os.umask(0o077)
    if args.command == "hook":
        hook()
        return 0
    store = Store(_path("WHY_LOG_HOME", ".why-log"))
    settings = _path("WHY_LOG_SETTINGS", ".claude", "settings.json")
    projects = _path("WHY_LOG_PROJECTS", ".claude", "projects")
    try:
        if args.command == "install":
            install(store, settings)
        elif args.command == "uninstall":
            set_hooks(settings, store.root / "app", False)
            print(f"Hooks removed. Your records are still in {store.root}")
        elif args.command == "preview":
            files = [Path(args.file)] if args.file else sorted(projects.glob("*/*.jsonl"), key=lambda p: p.stat().st_mtime)[-1:]
            print(CONTROL.sub("", pipeline.preview(files[0], store)) if files else "No sessions found.")
        elif args.command == "run":
            pipeline.run(store, projects, args.ended)
        elif args.command == "review":
            review(store)
        elif args.command == "status":
            status(store)
        elif args.command == "pause":
            (store.root / "paused").touch()
        else:
            (store.root / "paused").unlink(missing_ok=True)
    except (OSError, ValueError) as e:
        print(f"why-log: {e}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
