#!/usr/bin/env python3
"""Status line script for quota-router.

Claude Code pipes a JSON object to the status line command on stdin. This
script keeps only the four rate_limits values (used percentage and reset time
of the 5-hour and 7-day windows) and writes them to ~/.quota-router/claude.json.
Nothing else from stdin is stored, and no credential is ever read.

Usage in ~/.claude/settings.json:
  "statusLine": {"type": "command", "command": "python /path/to/statusline.py"}
Keep an existing status line by chaining it:
  "command": "python /path/to/statusline.py --then \"bash ~/.claude/my-line.sh\""
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def state_dir() -> Path:
    d = Path(os.environ.get("QUOTA_ROUTER_HOME") or Path.home() / ".quota-router")
    d.mkdir(parents=True, exist_ok=True)
    return d


def keep(window):
    if not isinstance(window, dict):
        return None
    out = {}
    for k in ("used_percentage", "resets_at"):
        if isinstance(window.get(k), (int, float)):
            out[k] = window[k]
    return out or None


def main() -> int:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {}
    rl = data.get("rate_limits") if isinstance(data, dict) else None
    line = ""
    if isinstance(rl, dict):
        rec = {"observed_at": time.time()}
        for key in ("five_hour", "seven_day"):
            w = keep(rl.get(key))
            if w:
                rec[key] = w
        if len(rec) > 1:
            p = state_dir() / "claude.json"
            tmp = p.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(rec), encoding="utf-8")
            os.replace(tmp, p)
            parts = []
            for key, name in (("five_hour", "5h"), ("seven_day", "7d")):
                if key in rec and "used_percentage" in rec[key]:
                    parts.append(f"{name} {100 - rec[key]['used_percentage']:.0f}% left")
            line = " | ".join(parts)

    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "--then":
        # Hand the same stdin to the user's own status line and show its output.
        try:
            out = subprocess.run(args[1], input=raw, capture_output=True, text=True,
                                 shell=True, timeout=5, encoding="utf-8", errors="replace")
            mine = out.stdout.rstrip("\n")
            if mine:
                line = f"{mine}  {line}".rstrip() if line else mine
        except (OSError, subprocess.TimeoutExpired):
            pass
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(line or "quota: waiting for first reply")
    return 0


if __name__ == "__main__":
    sys.exit(main())
