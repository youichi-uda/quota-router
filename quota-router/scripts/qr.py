#!/usr/bin/env python3
"""quota-router: see what is left on your own AI plans and hand whole tasks
to the plan whose quota would otherwise expire unused.

Standard library only. State lives in ~/.quota-router (or $QUOTA_ROUTER_HOME).

What this script reads, and nothing else:
  * <state>/claude.json   -- written by statusline.py from the rate_limits
                               block Claude Code passes to status line scripts.
  * ~/.codex/sessions/**/rollout-*.jsonl -- only lines that contain
                               "rate_limits"; the official Codex CLI writes them.
                               ~/.codex/auth.json is never opened.
  * `agy -p /usage --output-format json` -- the official Antigravity CLI's own
                               usage report (no model call, no tokens).
It never reads ~/.claude credentials or any OAuth token, and it never talks to
a model API itself: work is handed to the official CLIs as whole tasks.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

VERSION = "0.1.0"
PROVIDERS = ("claude", "codex", "agy")

DEFAULT_CONFIG = {
    # Hours before a reset in which leftover quota counts as "about to expire".
    "horizon_hours": 36,
    # Leftover (percent of the window) worth spending before a reset.
    "min_leftover_pct": 20,
    # Keep this much of each plan untouched (percent).
    "reserve_pct": {"claude": 20, "codex": 10, "agy": 10},
    # Data older than this many minutes is "medium", older than 180 "low".
    "fresh_minutes": 15,
    # Guard rails for handing tasks to other CLIs.
    "min_seconds_between_runs": 120,
    "max_runs_per_hour": 6,
    "max_drain": 3,
    # Codex: never pass a model; sandbox for `codex exec`.
    "codex_sandbox": "workspace-write",
    # agy: execution mode for print runs (null = the CLI's default mode, which
    # can run commands headless; "accept-edits" auto-denies them), optional model.
    "agy_mode": None,
    "agy_model": None,
    "agy_usage_cache_seconds": 300,
    "run_timeout_seconds": 3600,
}


# --------------------------------------------------------------------------
# paths / io
# --------------------------------------------------------------------------

def state_dir() -> Path:
    d = Path(os.environ.get("QUOTA_ROUTER_HOME") or Path.home() / ".quota-router")
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_json(path: Path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def append_jsonl(path: Path, rec: dict) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    user = load_json(state_dir() / "config.json", {})
    for k, v in user.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    return cfg


def now() -> float:
    return time.time()


def parse_ts(v) -> float | None:
    """epoch seconds (int/float/str) or ISO 8601 -> epoch seconds."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) / 1000.0 if v > 1e12 else float(v)
    s = str(v).strip()
    try:
        return parse_ts(float(s))
    except ValueError:
        pass
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=dt.timezone.utc)
        return t.timestamp()
    except ValueError:
        return None


def window_name(minutes) -> str:
    try:
        m = int(minutes)
    except (TypeError, ValueError):
        return "window"
    if m == 300:
        return "5h"
    if m == 10080:
        return "weekly"
    if m % 1440 == 0:
        return f"{m // 1440}d"
    if m % 60 == 0:
        return f"{m // 60}h"
    return f"{m}m"


def confidence_for_age(age_s: float, cfg: dict) -> str:
    if age_s <= cfg["fresh_minutes"] * 60:
        return "high"
    if age_s <= 180 * 60:
        return "medium"
    return "low"


def finish_windows(windows: list, t: float) -> list:
    """A window whose reset time has passed is assumed refilled (estimate)."""
    for w in windows:
        r = w.get("resets_at")
        if r is not None and r <= t:
            w["remaining_pct"] = 100.0
            w["reset_passed"] = True
    return windows


# --------------------------------------------------------------------------
# providers
# --------------------------------------------------------------------------

def read_claude(cfg: dict) -> dict:
    rec = {"provider": "claude", "windows": [], "confidence": "unknown",
           "source": "status line (rate_limits)", "observed_at": None, "note": ""}
    data = load_json(state_dir() / "claude.json", None)
    if not data:
        rec["note"] = "no data yet: set up the status line script (see README)"
        return rec
    obs = parse_ts(data.get("observed_at"))
    rec["observed_at"] = obs
    for key, name in (("five_hour", "5h"), ("seven_day", "weekly")):
        w = data.get(key)
        if not isinstance(w, dict) or w.get("used_percentage") is None:
            continue
        rec["windows"].append({
            "name": name,
            "remaining_pct": max(0.0, 100.0 - float(w["used_percentage"])),
            "resets_at": parse_ts(w.get("resets_at")),
        })
    if not rec["windows"]:
        rec["note"] = "status line ran but Claude Code sent no rate_limits (API key login?)"
        return rec
    t = now()
    rec["confidence"] = confidence_for_age(t - (obs or 0), cfg)
    finish_windows(rec["windows"], t)
    return rec


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _last_rate_limits(path: Path):
    """Return (timestamp, rate_limits) of the last rate_limits line in a file."""
    last = None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"rate_limits"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                rl = _find_key(obj, "rate_limits")
                if isinstance(rl, dict) and (rl.get("primary") or rl.get("secondary")):
                    last = (parse_ts(obj.get("timestamp")), rl)
    except OSError:
        return None
    return last


def _find_key(obj, key, depth=0):
    if depth > 6:
        return None
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            r = _find_key(v, key, depth + 1)
            if r is not None:
                return r
    return None


def read_codex(cfg: dict) -> dict:
    rec = {"provider": "codex", "windows": [], "confidence": "unknown",
           "source": "Codex CLI session log", "observed_at": None, "note": ""}
    sessions = codex_home() / "sessions"
    if not shutil.which("codex"):
        rec["note"] = "codex CLI not found"
    if not sessions.is_dir():
        rec["note"] = rec["note"] or "no Codex session log yet"
        return rec
    files = sorted(sessions.rglob("rollout-*.jsonl"),
                   key=lambda p: p.stat().st_mtime, reverse=True)[:8]
    found = None
    for p in files:
        r = _last_rate_limits(p)
        if r:
            ts = r[0] or p.stat().st_mtime
            if not found or ts > found[0]:
                found = (ts, r[1])
    if not found:
        rec["note"] = "no rate limit info in recent Codex sessions"
        return rec
    ts, rl = found
    rec["observed_at"] = ts
    for slot in ("primary", "secondary"):
        w = rl.get(slot)
        if not isinstance(w, dict) or w.get("used_percent") is None:
            continue
        resets = parse_ts(w.get("resets_at"))
        if resets is None and w.get("resets_in_seconds") is not None:
            resets = ts + float(w["resets_in_seconds"])
        rec["windows"].append({
            "name": window_name(w.get("window_minutes")),
            "remaining_pct": max(0.0, 100.0 - float(w["used_percent"])),
            "resets_at": resets,
        })
    t = now()
    rec["confidence"] = confidence_for_age(t - ts, cfg)
    rec["note"] = "as of the last Codex run; use since then is not counted"
    if rl.get("plan_type"):
        rec["plan"] = rl["plan_type"]
    finish_windows(rec["windows"], t)
    return rec


def _agy_cmd() -> str | None:
    return shutil.which("agy")


def read_agy(cfg: dict, refresh: bool = False) -> dict:
    rec = {"provider": "agy", "windows": [], "confidence": "unknown",
           "source": "agy -p /usage", "observed_at": None, "note": ""}
    cache_p = state_dir() / "agy-usage.json"
    cache = load_json(cache_p, None)
    t = now()
    data = None
    if cache and not refresh and t - cache.get("fetched_at", 0) < cfg["agy_usage_cache_seconds"]:
        data, fetched = cache.get("data"), cache["fetched_at"]
    else:
        exe = _agy_cmd()
        if not exe:
            rec["note"] = "agy CLI not found"
            return rec
        try:
            env = dict(os.environ, MSYS_NO_PATHCONV="1")
            out = subprocess.run([exe, "-p", "/usage", "--output-format", "json"],
                                 capture_output=True, text=True, timeout=90,
                                 encoding="utf-8", errors="replace", env=env)
            data = json.loads(out.stdout.strip().splitlines()[-1]) if out.stdout.strip() else None
        except (OSError, subprocess.TimeoutExpired, ValueError) as e:
            rec["note"] = f"agy /usage failed: {type(e).__name__}"
            data = None
        fetched = t
        if data:
            save_json(cache_p, {"fetched_at": t, "data": data})
        elif cache:
            data, fetched = cache.get("data"), cache.get("fetched_at", 0)
    groups = (((data or {}).get("command") or {}).get("data") or {}).get("groups") or []
    gem = next((g for g in groups if "gemini" in str(g.get("name", "")).lower()), None)
    if not gem:
        rec["note"] = rec["note"] or "agy /usage returned no Gemini group"
        return rec
    rec["group"] = gem.get("name")
    for b in gem.get("buckets") or []:
        frac = b.get("remaining_fraction")
        if frac is None:
            continue
        resets = parse_ts(b.get("reset_time"))
        if resets is not None and resets < 86400:  # 1970 = no window running
            resets = None
        rec["windows"].append({
            "name": {"5h": "5h", "weekly": "weekly"}.get(b.get("window"), b.get("window") or "window"),
            "remaining_pct": max(0.0, min(100.0, float(frac) * 100.0)),
            "resets_at": resets,
        })
    rec["observed_at"] = fetched
    rec["confidence"] = confidence_for_age(t - fetched, cfg)
    finish_windows(rec["windows"], t)
    return rec


def read_all(cfg: dict, refresh: bool = False) -> dict:
    return {"claude": read_claude(cfg), "codex": read_codex(cfg),
            "agy": read_agy(cfg, refresh=refresh)}


# --------------------------------------------------------------------------
# routing
# --------------------------------------------------------------------------

def headroom(rec: dict) -> float | None:
    ws = rec.get("windows") or []
    return min(w["remaining_pct"] for w in ws) if ws else None


def expiring_leftover(rec: dict, cfg: dict, t: float) -> float:
    """Percent of the longest window that resets within the horizon unused.

    Capped by the shorter windows: you cannot spend more than the 5h window
    lets you right now."""
    ws = rec.get("windows") or []
    if not ws:
        return 0.0
    horizon = cfg["horizon_hours"] * 3600
    longest = None
    for w in ws:
        if w["name"] == "weekly" or longest is None:
            longest = w
    r = longest.get("resets_at")
    if r is None or r - t > horizon:
        return 0.0
    return min(longest["remaining_pct"], headroom(rec) or 0.0)


def agy_effort(rec: dict, difficulty: str, cfg: dict, t: float) -> str:
    hr = headroom(rec)
    weekly = next((w["remaining_pct"] for w in rec.get("windows", []) if w["name"] == "weekly"), hr)
    rich = (weekly or 0) >= 60 or expiring_leftover(rec, cfg, t) >= cfg["min_leftover_pct"]
    if hr is None:
        return "medium"
    if rich and (hr or 0) >= 30:
        return {"hard": "xhigh", "medium": "high", "easy": "high"}[difficulty]
    if (weekly or 0) >= 30 and (hr or 0) >= 20:
        return {"hard": "high", "medium": "medium", "easy": "low"}[difficulty]
    return {"hard": "medium", "medium": "low", "easy": "low"}[difficulty]


# Rough fit of each route for a difficulty: higher is better.
FIT = {
    "hard": {"claude": 3, "codex": 2, "agy": 2},
    "medium": {"claude": 2, "codex": 2, "agy": 2},
    "easy": {"claude": 1, "codex": 2, "agy": 2},
}


def decide(quota: dict, difficulty: str, cfg: dict, only=None,
           expiring_only: bool = False) -> dict:
    t = now()
    rows = []
    for p in PROVIDERS:
        if only and p not in only:
            continue
        rec = quota[p]
        hr = headroom(rec)
        installed = p == "claude" or shutil.which(p) is not None
        reserve = cfg["reserve_pct"].get(p, 10)
        if not installed:
            usable, why = False, "CLI not installed"
        elif hr is None:
            # Claude: we are running inside it, so it is usable but unmeasured.
            usable = p == "claude"
            why = "remaining unknown" + (" (current session)" if usable else "")
        else:
            usable = hr > reserve
            why = f"{hr:.0f}% left (reserve {reserve}%)"
        exp = expiring_leftover(rec, cfg, t) if usable else 0.0
        score = FIT[difficulty][p] * 10
        if hr is not None:
            score += hr / 10
        if exp >= cfg["min_leftover_pct"]:
            score += 15 + exp / 5
        rows.append({"provider": p, "usable": usable, "headroom": hr,
                     "expiring_leftover": round(exp, 1), "score": round(score, 1),
                     "why": why, "confidence": rec["confidence"]})
    cands = [r for r in rows if r["usable"]]
    if expiring_only:
        cands = [r for r in cands if r["expiring_leftover"] >= cfg["min_leftover_pct"]]
    if difficulty == "hard":
        # Do not drop a hard task on a plan that is nearly out.
        strong = [r for r in cands if r["headroom"] is None or r["headroom"] >= 25]
        cands = strong or cands
    if not cands:
        return {"provider": None, "difficulty": difficulty, "candidates": rows,
                "reason": "no plan has room" + (" that expires soon" if expiring_only else "")}
    best = max(cands, key=lambda r: (r["score"], r["provider"] == "claude"))
    p = best["provider"]
    out = {"provider": p, "difficulty": difficulty, "candidates": rows}
    reasons = []
    if best["expiring_leftover"] >= cfg["min_leftover_pct"]:
        reasons.append(f"{best['expiring_leftover']:.0f}% resets unused within "
                       f"{cfg['horizon_hours']}h")
    reasons.append(best["why"])
    if p == "agy":
        out["effort"] = agy_effort(quota["agy"], difficulty, cfg, t)
        reasons.append(f"effort {out['effort']}")
    if p == "claude":
        out["action"] = "do it in this session"
    else:
        out["action"] = f"hand the whole task to {p} with: qr.py run --to {p}"
    out["reason"] = "; ".join(reasons)
    return out


# --------------------------------------------------------------------------
# running tasks on other CLIs
# --------------------------------------------------------------------------

def build_command(provider: str, prompt: str, cwd: str, cfg: dict, effort=None):
    """Return (argv, stdin_text). Codex never gets a model flag."""
    if provider == "codex":
        exe = shutil.which("codex") or "codex"
        argv = [exe, "exec", "--cd", cwd, "--sandbox", cfg["codex_sandbox"],
                "--skip-git-repo-check", "-"]
        return argv, prompt
    if provider == "agy":
        exe = shutil.which("agy") or "agy"
        argv = [exe, "-p", prompt, "--output-format", "json"]
        if effort:
            argv += ["--effort", effort]
        if cfg.get("agy_mode"):
            argv += ["--mode", cfg["agy_mode"]]
        if cfg.get("agy_model"):
            argv += ["--model", cfg["agy_model"]]
        return argv, None
    raise SystemExit(f"cannot run provider {provider!r} from a script; do it in the session")


def guard(provider: str, cfg: dict, prompt: str) -> str | None:
    if len(prompt.strip()) < 40:
        return ("task text is very short; hand over a whole task (goal, files, "
                "what done looks like), not single lines")
    log = state_dir() / "usage.jsonl"
    t = now()
    recent = []
    if log.exists():
        with open(log, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("provider") == provider and t - r.get("started", 0) < 3600:
                    recent.append(r)
    if recent and t - max(r["started"] for r in recent) < cfg["min_seconds_between_runs"]:
        return f"last {provider} run started under {cfg['min_seconds_between_runs']}s ago"
    if len(recent) >= cfg["max_runs_per_hour"]:
        return f"{cfg['max_runs_per_hour']} {provider} runs in the last hour already"
    return None


def run_task(provider: str, prompt: str, cwd: str, cfg: dict, effort=None,
             task_id=None, dry_run=False) -> dict:
    problem = guard(provider, cfg, prompt)
    if problem:
        return {"ok": False, "provider": provider, "error": problem}
    argv, stdin_text = build_command(provider, prompt, cwd, cfg, effort)
    shown = [a if a != prompt else "<task text>" for a in argv]
    if dry_run:
        return {"ok": True, "dry_run": True, "provider": provider, "command": shown}
    runs = state_dir() / "runs"
    runs.mkdir(exist_ok=True)
    rid = time.strftime("%Y%m%d-%H%M%S") + "-" + provider
    logp = runs / f"{rid}.log"
    started = now()
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    try:
        proc = subprocess.run(argv, input=stdin_text, capture_output=True, text=True,
                              cwd=cwd, timeout=cfg["run_timeout_seconds"],
                              encoding="utf-8", errors="replace", env=env)
        code, out, err = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as e:
        code, out, err = -1, e.stdout or "", f"timeout after {cfg['run_timeout_seconds']}s"
    except OSError as e:
        code, out, err = -2, "", str(e)
    with open(logp, "w", encoding="utf-8") as f:
        f.write(f"$ {' '.join(shown)}\n# cwd: {cwd}\n# exit: {code}\n\n--- stdout ---\n{out}\n--- stderr ---\n{err}\n")
    rec = {"provider": provider, "started": started, "seconds": round(now() - started, 1),
           "exit": code, "effort": effort, "task": task_id, "log": str(logp)}
    answer = out
    ok = code == 0
    problem = None
    if provider == "agy":
        try:
            j = json.loads(out.strip().splitlines()[-1])
            answer = j.get("response", out)
            rec["usage"] = j.get("usage")
            rec["status"] = j.get("status")
            if j.get("denied_actions"):
                rec["denied_actions"] = j["denied_actions"]
            if j.get("status") not in (None, "SUCCESS"):
                ok, problem = False, f"agy status {j.get('status')}"
            elif rec.get("denied_actions") and not str(answer).strip():
                # agy exits 0 with SUCCESS even when it was blocked and did nothing.
                ok = False
                problem = ("agy was blocked by its own permission settings: "
                           + ", ".join(d.get("action", "?") for d in rec["denied_actions"])
                           + ". Allow it in agy's settings.json (permissions.allow) or do the task here.")
        except (ValueError, IndexError):
            pass
    if ok and not str(answer).strip():
        ok, problem = False, "the CLI finished without any reply"
    rec["ok"] = ok
    if problem:
        rec["error"] = problem
    append_jsonl(state_dir() / "usage.jsonl", rec)
    if provider == "agy":
        # Spending changed the quota: drop the cached /usage report.
        try:
            (state_dir() / "agy-usage.json").unlink()
        except OSError:
            pass
    return {**rec, "answer_tail": (answer or "")[-4000:],
            "stderr_tail": (err or "")[-1500:]}


# --------------------------------------------------------------------------
# queue of tasks that can wait
# --------------------------------------------------------------------------

def queue_path() -> Path:
    return state_dir() / "queue.json"


def load_queue() -> list:
    return load_json(queue_path(), [])


def save_queue(q: list) -> None:
    save_json(queue_path(), q)


# --------------------------------------------------------------------------
# output
# --------------------------------------------------------------------------

L = {
    "en": {"svc": "Plan", "win": "Window", "left": "Left", "reset": "Resets in",
           "conf": "Confidence", "src": "Source", "none": "unknown",
           "high": "high", "medium": "medium", "low": "low", "unknown": "unknown",
           "passed": "reset passed (estimate)", "exp": "Expiring unused"},
    "ja": {"svc": "サービス", "win": "枠", "left": "残り", "reset": "リセットまで",
           "conf": "確度", "src": "取得元", "none": "不明",
           "high": "高", "medium": "中", "low": "低", "unknown": "不明",
           "passed": "リセット済み(推定)", "exp": "期限前の余り"},
}
NOTE_JA = {
    "no data yet: set up the status line script (see README)":
        "まだ値がない。ステータスラインのスクリプトを設定する（README 参照）",
    "status line ran but Claude Code sent no rate_limits (API key login?)":
        "ステータスラインは動いたが rate_limits が来ていない（API キーでログイン？）",
    "codex CLI not found": "codex CLI が見つからない",
    "no Codex session log yet": "Codex のセッション記録がまだない",
    "no rate limit info in recent Codex sessions": "最近の Codex の記録に残量がない",
    "as of the last Codex run; use since then is not counted":
        "最後に Codex を使った時点の値。そのあとの利用は数えていない",
    "agy CLI not found": "agy CLI が見つからない",
    "agy /usage returned no Gemini group": "agy /usage に Gemini の枠がない",
}
NAMES = {"claude": "Claude", "codex": "Codex", "agy": "Gemini (agy)"}


def fmt_dur(sec: float | None, lang: str) -> str:
    if sec is None:
        return L[lang]["none"]
    sec = max(0, int(sec))
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if lang == "ja":
        return (f"{d}日{h}時間" if d else f"{h}時間{m}分" if h else f"{m}分")
    return (f"{d}d {h}h" if d else f"{h}h {m}m" if h else f"{m}m")


def table(quota: dict, cfg: dict, lang: str) -> str:
    t = now()
    lab = L[lang]
    lines = [f"| {lab['svc']} | {lab['win']} | {lab['left']} | {lab['reset']} | {lab['conf']} | {lab['src']} |",
             "|---|---|---|---|---|---|"]
    notes = []
    for p in PROVIDERS:
        rec = quota[p]
        conf = lab[rec["confidence"]]
        if rec.get("observed_at") and rec["confidence"] != "unknown":
            age = fmt_dur(t - rec["observed_at"], lang)
            conf += f" ({age} ago)" if lang == "en" else f"（{age}前）"
        if not rec["windows"]:
            lines.append(f"| {NAMES[p]} | - | {lab['none']} | {lab['none']} | {lab['unknown']} | {rec['source']} |")
        for w in rec["windows"]:
            reset = lab["passed"] if w.get("reset_passed") else fmt_dur(
                (w["resets_at"] - t) if w.get("resets_at") else None, lang)
            lines.append(f"| {NAMES[p]} | {w['name']} | {w['remaining_pct']:.0f}% | {reset} | {conf} | {rec['source']} |")
        exp = expiring_leftover(rec, cfg, t)
        if exp >= cfg["min_leftover_pct"]:
            notes.append(f"- {NAMES[p]}: {lab['exp']} {exp:.0f}%")
        if rec.get("note"):
            note = NOTE_JA.get(rec["note"], rec["note"]) if lang == "ja" else rec["note"]
            notes.append(f"- {NAMES[p]}: {note}")
    return "\n".join(lines + ([""] + notes if notes else []))


def emit(obj, as_json: bool, text: str = None) -> None:
    if as_json or text is None:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    else:
        print(text)


# --------------------------------------------------------------------------
# cli
# --------------------------------------------------------------------------

def read_prompt(args) -> str:
    if getattr(args, "prompt_file", None):
        return Path(args.prompt_file).read_text(encoding="utf-8")
    if getattr(args, "prompt", None):
        return " ".join(args.prompt) if isinstance(args.prompt, list) else args.prompt
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise SystemExit("give the task with --prompt-file, as text, or on stdin")


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="quota-router", description=__doc__.splitlines()[0])
    ap.add_argument("--version", action="version", version=VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="remaining quota of every plan")
    s.add_argument("--json", action="store_true")
    s.add_argument("--refresh", action="store_true", help="ask agy again now")
    s.add_argument("--lang", choices=("en", "ja"), default="en")

    r = sub.add_parser("route", help="pick where a task should go")
    r.add_argument("--difficulty", choices=("easy", "medium", "hard"), required=True)
    r.add_argument("--only", nargs="+", choices=PROVIDERS)
    r.add_argument("--expiring-only", action="store_true")
    r.add_argument("--json", action="store_true")

    x = sub.add_parser("run", help="hand a whole task to codex or agy")
    x.add_argument("--to", choices=("codex", "agy"), required=True)
    x.add_argument("--cwd", default=os.getcwd())
    x.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"),
                   help="agy only; default comes from route")
    x.add_argument("--difficulty", choices=("easy", "medium", "hard"), default="medium")
    x.add_argument("--prompt-file")
    x.add_argument("--dry-run", action="store_true")
    x.add_argument("prompt", nargs="*")

    q = sub.add_parser("queue", help="tasks that can wait until quota would expire")
    qs = q.add_subparsers(dest="qcmd", required=True)
    qa = qs.add_parser("add")
    qa.add_argument("--title", required=True)
    qa.add_argument("--difficulty", choices=("easy", "medium", "hard"), default="medium")
    qa.add_argument("--cwd", default=os.getcwd())
    qa.add_argument("--prompt-file")
    qa.add_argument("prompt", nargs="*")
    ql = qs.add_parser("list")
    ql.add_argument("--all", action="store_true")
    ql.add_argument("--json", action="store_true")
    qd = qs.add_parser("drain", help="plan (or run) tasks on plans that reset soon")
    qd.add_argument("--execute", action="store_true", help="actually run codex/agy tasks")
    qd.add_argument("--max", type=int)
    qd.add_argument("--json", action="store_true")
    for name in ("done", "rm", "reopen"):
        qq = qs.add_parser(name)
        qq.add_argument("id")

    sub.add_parser("log", help="recent hand-offs").add_argument("-n", type=int, default=10)
    sub.add_parser("paths", help="where state is kept")

    args = ap.parse_args(argv)
    cfg = load_config()

    if args.cmd == "status":
        quota = read_all(cfg, refresh=args.refresh)
        emit(quota, args.json, table(quota, cfg, args.lang))
        return 0

    if args.cmd == "route":
        d = decide(read_all(cfg), args.difficulty, cfg, only=args.only,
                   expiring_only=args.expiring_only)
        text = (f"route: {d['provider'] or '-'}  ({d['reason']})\n"
                + (f"effort: {d['effort']}\n" if d.get("effort") else "")
                + (f"next: {d['action']}" if d.get("action") else ""))
        emit(d, args.json, text)
        return 0 if d["provider"] else 3

    if args.cmd == "run":
        prompt = read_prompt(args)
        effort = args.effort
        if args.to == "agy" and not effort:
            effort = agy_effort(read_agy(cfg), args.difficulty, cfg, now())
        res = run_task(args.to, prompt, os.path.abspath(args.cwd), cfg, effort,
                       dry_run=args.dry_run)
        emit(res, True)
        return 0 if res.get("ok") else 1

    if args.cmd == "queue":
        qlist = load_queue()
        if args.qcmd == "add":
            prompt = read_prompt(args)
            item = {"id": uuid.uuid4().hex[:6], "title": args.title,
                    "difficulty": args.difficulty, "cwd": os.path.abspath(args.cwd),
                    "prompt": prompt, "added_at": now(), "status": "pending"}
            qlist.append(item)
            save_queue(qlist)
            print(json.dumps({"added": item["id"], "pending": sum(
                1 for i in qlist if i["status"] == "pending")}, ensure_ascii=False))
            return 0
        if args.qcmd == "list":
            items = qlist if args.all else [i for i in qlist if i["status"] != "done"]
            if args.json:
                emit(items, True)
            else:
                print("| id | status | difficulty | title | cwd |\n|---|---|---|---|---|")
                for i in items:
                    print(f"| {i['id']} | {i['status']} | {i['difficulty']} | {i['title']} | {i['cwd']} |")
                if not items:
                    print("(empty)")
            return 0
        if args.qcmd in ("done", "rm", "reopen"):
            hit = [i for i in qlist if i["id"] == args.id]
            if not hit:
                print(f"no task {args.id}")
                return 1
            if args.qcmd == "rm":
                qlist.remove(hit[0])
            else:
                hit[0]["status"] = "done" if args.qcmd == "done" else "pending"
            save_queue(qlist)
            print(f"{args.qcmd}: {args.id}")
            return 0
        if args.qcmd == "drain":
            limit = args.max or cfg["max_drain"]
            quota = read_all(cfg, refresh=True)
            plan, used = [], set()
            for item in [i for i in qlist if i["status"] == "pending"]:
                if len(plan) >= limit:
                    break
                # One task per plan per drain: no flood of requests.
                only = [p for p in PROVIDERS if p not in used]
                if not only:
                    break
                d = decide(quota, item["difficulty"], cfg, only=only, expiring_only=True)
                if not d["provider"]:
                    continue
                used.add(d["provider"])
                plan.append({"id": item["id"], "title": item["title"],
                             "provider": d["provider"], "effort": d.get("effort"),
                             "reason": d["reason"]})
            results = []
            if args.execute:
                for step in plan:
                    item = next(i for i in qlist if i["id"] == step["id"])
                    if step["provider"] == "claude":
                        item["status"] = "assigned"
                        item["provider"] = "claude"
                        results.append({**step, "next": "do this one in the current session, then `queue done`"})
                        continue
                    res = run_task(step["provider"], item["prompt"], item["cwd"], cfg,
                                   step.get("effort"), task_id=item["id"])
                    item["status"] = "done" if res.get("ok") else "failed"
                    item["provider"] = step["provider"]
                    item["log"] = res.get("log")
                    results.append({**step, "ok": res.get("ok"), "log": res.get("log"),
                                    "error": res.get("error")})
                    save_queue(qlist)
                save_queue(qlist)
            out = {"plan": plan, "executed": bool(args.execute), "results": results}
            if args.json:
                emit(out, True)
            else:
                if not plan:
                    print("nothing to drain: no plan has quota that expires soon, or the queue is empty")
                for s_ in plan:
                    print(f"- {s_['id']} {s_['title']} -> {s_['provider']}"
                          + (f" (effort {s_['effort']})" if s_.get("effort") else "")
                          + f"  [{s_['reason']}]")
                for r_ in results:
                    print(f"  result {r_['id']}: " + json.dumps(
                        {k: r_.get(k) for k in ("ok", "log", "error", "next") if r_.get(k) is not None},
                        ensure_ascii=False))
                if plan and not args.execute:
                    print("(plan only; add --execute to run the codex/agy ones)")
            return 0

    if args.cmd == "log":
        p = state_dir() / "usage.jsonl"
        lines = p.read_text(encoding="utf-8").splitlines()[-args.n:] if p.exists() else []
        for line in lines:
            print(line)
        return 0

    if args.cmd == "paths":
        print(json.dumps({"state": str(state_dir()),
                          "claude_file": str(state_dir() / "claude.json"),
                          "codex_sessions": str(codex_home() / "sessions"),
                          "statusline": str(Path(__file__).with_name("statusline.py"))},
                         indent=2))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
