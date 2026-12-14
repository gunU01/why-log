"""Add or remove our two Claude Code hooks without touching anyone else's."""
import json
import os
import shutil
import sys
from pathlib import Path

SCRIPT = "why_log_hook.py"
EVENTS = ("SessionStart", "SessionEnd")


def set_hooks(settings, app, on):
    """Raises ValueError, leaving the file as it is, when settings.json cannot be understood."""
    settings = Path(settings)
    data = {}
    if settings.exists():
        try:
            data = json.loads(settings.read_text(encoding="utf-8"))
            hooks = data.get("hooks", {})
            cleaned = {}
            for event, groups in hooks.items():
                kept = []
                for group in groups:
                    inner = [h for h in group.get("hooks", []) if SCRIPT not in h.get("command", "")]
                    if inner or not group.get("hooks"):
                        kept.append({**group, "hooks": inner})
                if kept or not groups:
                    cleaned[event] = kept
        except (AttributeError, TypeError, ValueError):
            raise ValueError(f"{settings} is not valid Claude Code settings; nothing was changed") from None
        shutil.copy2(settings, settings.with_name(settings.name + ".why-log.bak"))
    else:
        cleaned = {}
    if on:
        command = f'"{sys.executable}" "{Path(app) / SCRIPT}" hook'
        for event in EVENTS:
            cleaned.setdefault(event, []).append({"hooks": [{"type": "command", "command": command}]})
    if cleaned:
        data["hooks"] = cleaned
    else:
        data.pop("hooks", None)
    settings.parent.mkdir(parents=True, exist_ok=True)
    target = Path(os.path.realpath(settings))  # keep a symlinked settings.json a symlink
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if target.exists():
        shutil.copymode(target, tmp)
    os.replace(tmp, target)
