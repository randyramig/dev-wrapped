"""The command line on a console that can't show every character, and feedback's facts about the run."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "skills", "dev-wrapped", "scripts"))
sys.path.insert(0, HERE)

from dw import feedback  # noqa: E402
from test_wrapmd import stats  # noqa: E402

WRAPPED = os.path.join(HERE, "..", "skills", "dev-wrapped", "scripts", "wrapped.py")


def workdir(tmp, cfg_extra=None, data=None):
    cfg = {"year": 2026, "display_name": "Zoë", "sources": {}, "privacy": {}}
    cfg.update(cfg_extra or {})
    os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
    with open(os.path.join(tmp, "dev-wrapped.config.json"), "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False)
    for name, payload in (data or {}).items():
        with open(os.path.join(tmp, "data", f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(payload, f)
    return tmp


class ConsoleTest(unittest.TestCase):
    def test_deck_with_a_word_joiner_prints_on_cp1252(self):
        with tempfile.TemporaryDirectory() as tmp:
            workdir(tmp, data={"wrapped": stats()})
            for flag in ([], ["--table"]):
                r = subprocess.run([sys.executable, WRAPPED, "slides", "--dir", tmp, *flag], capture_output=True,
                                   env=dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0"))
                self.assertEqual(r.returncode, 0, r.stderr.decode("cp1252", "replace"))
                out = r.stdout.decode("cp1252")
                self.assertIn("That's a wrap on 2026.", out)
                self.assertIn("dev-", out)


class WrapTest(unittest.TestCase):
    def test_wrap_ignores_an_old_copy_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            workdir(tmp, data={"wrapped": stats(), "copy": {"intro": {"title": "OLD STALE TITLE"}}})
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, WRAPPED, "wrap", "--dir", tmp], capture_output=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
            self.assertIn("Ignored data/copy.json", r.stdout.decode("utf-8"))
            with open(os.path.join(tmp, "wrap.md"), encoding="utf-8") as f:
                self.assertNotIn("OLD STALE TITLE", f.read())
            r = subprocess.run([sys.executable, WRAPPED, "wrap", "--dir", tmp, "--fresh", "--from-copy"],
                               capture_output=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
            with open(os.path.join(tmp, "wrap.md"), encoding="utf-8") as f:
                self.assertIn("OLD STALE TITLE", f.read())


class RateLimitTest(unittest.TestCase):
    def test_a_search_rate_limit_403_is_waited_out(self):
        import io
        import urllib.error
        from unittest import mock
        from dw import common
        calls, sleeps = [], []

        class Resp(io.BytesIO):
            headers = {}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake(req, timeout=None):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise urllib.error.HTTPError(req.full_url, 403, "Forbidden",
                                             {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(common.time.time()) + 20)},
                                             io.BytesIO(b'{"message": "API rate limit exceeded"}'))
            return Resp(b'{"total_count": 3}')

        common.allow_hosts("api.github.com")
        with mock.patch.object(common.urllib.request, "urlopen", fake), \
                mock.patch.object(common.time, "sleep", sleeps.append):
            res, _ = common.http("GET", "https://api.github.com/search/issues?q=x")
        self.assertEqual(res, {"total_count": 3})
        self.assertEqual(len(calls), 2)
        self.assertTrue(15 <= sleeps[0] <= 22, sleeps)

    def test_the_hourly_limit_isnt_waited_for(self):
        self.assertIsNone(__import__("dw.common", fromlist=["x"])._rate_limited(403, "no access", {}))
        from dw.common import _rate_limited, time as t
        self.assertGreater(_rate_limited(403, "API rate limit exceeded", {"X-RateLimit-Reset": str(int(t.time()) + 1800)}), 65)


class FeedbackFactsTest(unittest.TestCase):
    def test_run_facts_count_extras_and_never_name_them(self):
        extras = [{"name": "acme-jira", "via": "mcp:acme-jira", "enabled": True},
                  {"name": "zap-toggl", "via": "mcp", "enabled": True},
                  {"name": "bigco-builds", "via": "cli", "enabled": True},
                  {"name": "off", "via": "mcp", "enabled": False}]
        with tempfile.TemporaryDirectory() as tmp:
            workdir(tmp, {"sources": {"extras": extras}},
                    {"acme-jira": {"category": "issues"}, "zap-toggl": {"category": "time_tracking"}})
            from dw.common import load_config
            cfg = load_config(tmp)
            self.assertEqual(cfg["display_name"], "Zoë")  # the config is read as UTF-8 on any OS
            facts = "\n".join(feedback.run_facts(cfg, "Some Agent 1.0"))
            for name in ("acme", "zap", "bigco", "jira", "toggl"):
                self.assertNotIn(name, facts.lower())
            self.assertIn("- extra sources: 2 MCP, 1 CLI (1 issues, 1 time_tracking)", facts)
            self.assertIn("- returning user: no", facts)
            with open(os.path.join(tmp, "data", "preflight.json"), "w", encoding="utf-8") as f:
                json.dump({"earlier_run": True}, f)
            self.assertIn("- returning user: yes (rerun of this year)", "\n".join(feedback.run_facts(cfg, "x")))
            # a source named after a client is personal; a plain service name isn't
            terms = {t.lower() for t in feedback.personal_terms(cfg)}
            self.assertIn("acme-jira", terms)
            self.assertNotIn("jira", terms)

    def test_link_prints_even_with_personal_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            workdir(tmp)
            notes = os.path.join(tmp, "notes.md")
            with open(notes, "w", encoding="utf-8") as f:
                f.write("# Feedback\n\n- Zoë here, the intake was long\n")
            r = subprocess.run([sys.executable, WRAPPED, "feedback", "--dir", tmp, "--file", notes, "--submit",
                                "--link"], capture_output=True, text=True, encoding="utf-8",
                               env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Warning:", r.stdout)
            self.assertIn("https://github.com/randyramig/dev-wrapped/issues/new?", r.stdout)
            r = subprocess.run([sys.executable, WRAPPED, "feedback", "--dir", tmp, "--file", notes, "--submit"],
                               capture_output=True, text=True, encoding="utf-8",
                               env=dict(os.environ, PATH="", PYTHONIOENCODING="utf-8"))  # no gh: it must refuse before reaching it
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Not filed", r.stderr)


if __name__ == "__main__":
    unittest.main()
