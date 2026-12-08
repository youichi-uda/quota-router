"""Offline tests for quota-router. Run: python -m unittest discover tests"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1] / "quota-router" / "scripts"
sys.path.insert(0, str(ROOT))
import qr  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        os.environ["QUOTA_ROUTER_HOME"] = str(self.home / "state")
        os.environ["CODEX_HOME"] = str(self.home / "codex")
        self.cfg = qr.load_config()

    def tearDown(self):
        self.tmp.cleanup()

    def quota(self, claude=None, codex=None, agy=None):
        def rec(p, ws):
            return {"provider": p, "windows": ws or [], "confidence": "high" if ws else "unknown",
                    "source": "test", "observed_at": time.time(), "note": ""}
        return {"claude": rec("claude", claude), "codex": rec("codex", codex), "agy": rec("agy", agy)}


class StatusLine(Base):
    def test_keeps_only_rate_limits(self):
        payload = {"session_id": "secret-session", "cwd": "C:/x", "model": {"id": "m"},
                   "rate_limits": {"five_hour": {"used_percentage": 23.5, "resets_at": 2000000000},
                                   "seven_day": {"used_percentage": 41, "resets_at": 2000500000}}}
        out = subprocess.run([sys.executable, str(ROOT / "statusline.py")], input=json.dumps(payload),
                             capture_output=True, text=True, env=dict(os.environ))
        self.assertIn("5h 76% left", out.stdout)
        saved = json.loads((self.home / "state" / "claude.json").read_text())
        self.assertEqual(set(saved), {"observed_at", "five_hour", "seven_day"})
        self.assertNotIn("secret-session", json.dumps(saved))
        rec = qr.read_claude(self.cfg)
        self.assertEqual([w["name"] for w in rec["windows"]], ["5h", "weekly"])
        self.assertAlmostEqual(rec["windows"][0]["remaining_pct"], 76.5)
        self.assertEqual(rec["confidence"], "high")

    def test_no_rate_limits_keeps_old_file(self):
        out = subprocess.run([sys.executable, str(ROOT / "statusline.py")], input="{}",
                             capture_output=True, text=True, env=dict(os.environ))
        self.assertIn("waiting", out.stdout)
        self.assertFalse((self.home / "state" / "claude.json").exists())
        self.assertEqual(qr.read_claude(self.cfg)["confidence"], "unknown")


class Codex(Base):
    def test_reads_last_rate_limits_line(self):
        d = self.home / "codex" / "sessions" / "2026" / "12" / "08"
        d.mkdir(parents=True)
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        lines = [
            {"timestamp": "2026-12-08T10:00:00Z", "type": "event_msg", "payload": {"type": "user_message"}},
            {"timestamp": "2026-12-08T10:01:00Z", "type": "event_msg", "payload": {"type": "token_count",
             "rate_limits": {"primary": {"used_percent": 30.0, "window_minutes": 10080, "resets_at": 1797065435},
                             "secondary": None}}},
            {"timestamp": now_iso, "type": "event_msg", "payload": {"type": "token_count",
             "rate_limits": {"primary": {"used_percent": 48.0, "window_minutes": 10080, "resets_at": 1797065435},
                             "secondary": {"used_percent": 10, "window_minutes": 300, "resets_in_seconds": 600}}}},
        ]
        (d / "rollout-a.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
        (self.home / "codex" / "auth.json").write_text("DO NOT READ")
        with mock.patch("builtins.open", wraps=open) as op:
            rec = qr.read_codex(self.cfg)
        self.assertFalse(any("auth.json" in str(c.args[0]) for c in op.call_args_list))
        names = {w["name"]: w for w in rec["windows"]}
        self.assertAlmostEqual(names["weekly"]["remaining_pct"], 52.0)
        self.assertAlmostEqual(names["5h"]["remaining_pct"], 90.0)

    def test_missing_is_unknown(self):
        self.assertEqual(qr.read_codex(self.cfg)["confidence"], "unknown")


class Agy(Base):
    def test_parses_usage(self):
        sample = {"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
            {"name": "Gemini Models", "buckets": [
                {"window": "weekly", "remaining_fraction": 0.9, "reset_time": "2099-12-15T12:00:00Z"},
                {"window": "5h", "remaining_fraction": 0.5, "reset_time": "2099-12-08T17:00:00Z"}]},
            {"name": "Claude and GPT models", "buckets": [
                {"window": "weekly", "remaining_fraction": 1, "reset_time": "1970-01-01T00:00:00Z"}]}]}}}
        fake = subprocess.CompletedProcess([], 0, stdout=json.dumps(sample), stderr="")
        with mock.patch.object(qr, "_agy_cmd", return_value="agy"), \
                mock.patch.object(qr.subprocess, "run", return_value=fake) as run:
            rec = qr.read_agy(self.cfg, refresh=True)
            argv = run.call_args.args[0]
        self.assertEqual(argv[1:], ["-p", "/usage", "--output-format", "json"])
        self.assertEqual(rec["group"], "Gemini Models")
        self.assertEqual(sorted(w["remaining_pct"] for w in rec["windows"]), [50.0, 90.0])


class Routing(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(qr.shutil, "which", side_effect=lambda n: f"/bin/{n}")
        p.start()
        self.addCleanup(p.stop)

    def test_expiring_leftover_wins(self):
        t = time.time()
        q = self.quota(
            claude=[{"name": "weekly", "remaining_pct": 60, "resets_at": t + 5 * 86400}],
            codex=[{"name": "weekly", "remaining_pct": 55, "resets_at": t + 10 * 3600}],
            agy=[{"name": "weekly", "remaining_pct": 40, "resets_at": t + 6 * 86400}])
        d = qr.decide(q, "medium", self.cfg)
        self.assertEqual(d["provider"], "codex")
        self.assertIn("resets unused", d["reason"])

    def test_hard_prefers_claude_without_pressure(self):
        t = time.time()
        q = self.quota(
            claude=[{"name": "weekly", "remaining_pct": 70, "resets_at": t + 5 * 86400}],
            codex=[{"name": "weekly", "remaining_pct": 70, "resets_at": t + 5 * 86400}],
            agy=[{"name": "weekly", "remaining_pct": 70, "resets_at": t + 5 * 86400}])
        self.assertEqual(qr.decide(q, "hard", self.cfg)["provider"], "claude")

    def test_reserve_excludes_and_gemini_effort(self):
        t = time.time()
        q = self.quota(
            claude=[{"name": "5h", "remaining_pct": 5, "resets_at": t + 3600}],
            codex=[{"name": "weekly", "remaining_pct": 8, "resets_at": t + 86400 * 4}],
            agy=[{"name": "weekly", "remaining_pct": 95, "resets_at": t + 86400 * 6},
                 {"name": "5h", "remaining_pct": 90, "resets_at": t + 3600}])
        d = qr.decide(q, "hard", self.cfg)
        self.assertEqual(d["provider"], "agy")
        self.assertEqual(d["effort"], "xhigh")
        q["agy"]["windows"][0]["remaining_pct"] = 25
        q["agy"]["windows"][1]["remaining_pct"] = 25
        self.assertEqual(qr.agy_effort(q["agy"], "hard", self.cfg, t), "medium")

    def test_expiring_only_none(self):
        t = time.time()
        q = self.quota(claude=[{"name": "weekly", "remaining_pct": 90, "resets_at": t + 6 * 86400}])
        d = qr.decide(q, "easy", self.cfg, expiring_only=True)
        self.assertIsNone(d["provider"])

    def test_passed_reset_is_refilled(self):
        ws = qr.finish_windows([{"name": "5h", "remaining_pct": 3, "resets_at": time.time() - 5}], time.time())
        self.assertEqual(ws[0]["remaining_pct"], 100.0)


class Running(Base):
    def test_codex_command_has_no_model(self):
        argv, stdin = qr.build_command("codex", "x" * 50, "D:/p", self.cfg)
        self.assertNotIn("-m", argv)
        self.assertNotIn("--model", argv)
        self.assertFalse(any(a.startswith("model") for a in argv))
        self.assertEqual(argv[1], "exec")
        self.assertEqual(stdin, "x" * 50)

    def test_agy_command_effort(self):
        argv, _ = qr.build_command("agy", "do the whole task " * 3, "D:/p", self.cfg, effort="high")
        self.assertIn("-p", argv)
        self.assertEqual(argv[argv.index("--effort") + 1], "high")

    def test_guards(self):
        self.assertIn("short", qr.guard("codex", self.cfg, "fix it"))
        log = self.home / "state" / "usage.jsonl"
        qr.append_jsonl(log, {"provider": "codex", "started": time.time()})
        self.assertIn("under", qr.guard("codex", self.cfg, "y" * 60))
        self.assertIsNone(qr.guard("agy", self.cfg, "y" * 60))

    def test_agy_blocked_run_is_failure(self):
        out = json.dumps({"status": "SUCCESS", "response": "", "usage": {},
                          "denied_actions": [{"action": "command", "display_name": "Bash"}]})
        fake = subprocess.CompletedProcess([], 0, stdout=out, stderr="auto-denied")
        with mock.patch.object(qr.subprocess, "run", return_value=fake):
            res = qr.run_task("agy", "y" * 60, str(self.home), self.cfg, "high")
        self.assertFalse(res["ok"])
        self.assertIn("permission", res["error"])

    def test_claude_cannot_be_run_by_script(self):
        with self.assertRaises(SystemExit):
            qr.build_command("claude", "y" * 60, ".", self.cfg)


class Queue(Base):
    def test_add_list_drain_plan(self):
        brief = self.home / "b.md"
        brief.write_text("Write docs for module X: list every public function with one example." * 2)
        self.assertEqual(qr.main(["queue", "add", "--title", "docs", "--difficulty", "easy",
                                  "--prompt-file", str(brief)]), 0)
        self.assertEqual(len(qr.load_queue()), 1)
        t = time.time()
        q = self.quota(codex=[{"name": "weekly", "remaining_pct": 50, "resets_at": t + 3600}])
        with mock.patch.object(qr, "read_all", return_value=q), \
                mock.patch.object(qr.shutil, "which", side_effect=lambda n: f"/bin/{n}"), \
                mock.patch.object(qr, "run_task") as rt:
            self.assertEqual(qr.main(["queue", "drain", "--json"]), 0)
            rt.assert_not_called()  # plan only without --execute


if __name__ == "__main__":
    unittest.main()
