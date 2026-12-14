"""The only place that sends anything off the machine: a headless claude call with everything off."""
import json
import os
import re
import shutil
import subprocess
import tempfile


SIGN_IN = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_USE_", "CLAUDE_CODE_OAUTH_TOKEN")


class ModelError(Exception):
    """Carries no conversation text, so it is safe to log."""


def ask(prompt, model, runner=subprocess.run):
    # drop the parent session's variables, keep the ones claude needs to sign in
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") or k.startswith(SIGN_IN)}
    env["WHY_LOG"] = "1"  # keeps our own hook from firing on this call
    cmd = [shutil.which("claude") or "claude", "-p", "--model", model, "--safe-mode", "--tools", "",
           "--strict-mcp-config", "--no-session-persistence"]
    try:
        r = runner(cmd, input=prompt, capture_output=True, text=True, env=env, cwd=tempfile.gettempdir(), timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        raise ModelError(type(e).__name__) from None
    if r.returncode:
        raise ModelError(f"claude exited with {r.returncode}")
    found = re.search(r"\{.*\}", r.stdout, re.S)
    try:
        return json.loads(found[0])
    except (TypeError, ValueError):
        raise ModelError("reply was not JSON") from None
