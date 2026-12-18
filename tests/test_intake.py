"""Intake: the proposal the agent builds dialogs from, and each round's answers merged into the config."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "dev-wrapped", "scripts"))

from dw import intake  # noqa: E402

PRE = {
    "year": 2026,
    "basics": {"name": "Ada Lovelace", "emails": ["ada@example.org"], "git_names": ["Ada Lovelace"],
               "timezone": "Europe/London", "share_link": "github.com/ada"},
    "gh": {"installed": True, "signed_in": True, "login": "ada"},
    "github": {"login": "ada", "repos": {"ada/engine": 40},
               "private": {"Acme/app": True, "ada/engine": False}},
    "local": {"roots": [{"path": "/home/ada/code", "repos": 4, "owners": []},
                        {"path": "/home/ada/sdk", "repos": 1, "owners": []}],
              "repos": [
                  {"repo": "Acme/app", "owner": "Acme", "commits": 300, "paths": ["/home/ada/code/app", "/home/ada/code/app2"]},
                  {"repo": "ada/engine", "owner": "ada", "commits": 120, "paths": ["/home/ada/code/engine"]},
                  {"repo": "scratch", "owner": None, "commits": 5, "paths": ["/home/ada/code/scratch"]},
                  {"repo": "someone/lib", "owner": "someone", "commits": 0, "paths": ["/home/ada/code/lib"]},
                  {"repo": "flutter/flutter", "owner": "flutter", "commits": 0, "paths": ["/home/ada/sdk/flutter"]},
              ]},
    "ai_logs": [{"tool": "Claude Code", "readable": True, "oldest": "2026-11-01"},
                {"tool": "Cursor", "readable": False, "oldest": "2026-01-01"}],
    "ai_folders": {"app2": 30, "lib": 2, "notes": 4},
}
MCP = [{"name": "railway", "servers": ["railway"], "adds": "deploys", "useful": True},
       {"name": "Google Calendar", "servers": ["gcal"], "useful": False}]


def base_cfg():
    """A first run's config: the example's placeholders, and its sample project."""
    return {"year": 2026, "display_name": "Your Name", "author_emails": ["you@example.com"],
            "author_names": ["Your Name"], "timezone": "America/Los_Angeles",
            "share_url": "github.com/your-handle/dev-wrapped",
            "projects": {"Example": {"repos": ["you/some-repo"], "sources": ["toggl"]}},
            "sources": {"local_git": {"enabled": True, "roots": []}, "github": {"enabled": False},
                        "agents": {"enabled": True, "claude_code": True}, "extras": []},
            "privacy": {"owners": {}, "aliases": {}, "hide_repos": [], "rename_repos": {}}}


def answer(cfg, answers):
    cfg, notes = intake.apply_answers(copy.deepcopy(cfg), answers, PRE, MCP)
    return cfg, notes, intake.proposal(cfg, PRE, MCP)


def project(prop, name):
    return next(p for p in prop["projects"] if p["name"] == name)


def repos_of(prop, name):
    return [r["repo"] for r in project(prop, name)["repos"] if not r["hidden"]]


class ProposalTest(unittest.TestCase):
    def setUp(self):
        self.prop = intake.proposal(base_cfg(), PRE, MCP)

    def test_about_comes_from_preflight_not_the_example(self):
        a = self.prop["about"]
        self.assertEqual(a["name"], "Ada Lovelace")
        self.assertEqual(a["emails"], ["ada@example.org"])
        self.assertEqual(a["github"], "ada")
        self.assertEqual(a["timezone"], "Europe/London")

    def test_projects_group_by_owner_busiest_first(self):
        self.assertEqual([p["name"] for p in self.prop["projects"]], ["Acme", "Personal"])
        self.assertEqual(repos_of(self.prop, "Acme"), ["Acme/app"])
        self.assertEqual(sorted(repos_of(self.prop, "Personal")), ["ada/engine", "scratch"])
        self.assertIn("private", project(self.prop, "Acme")["notes"])
        self.assertIn("your own", project(self.prop, "Personal")["notes"])
        self.assertNotIn("Example", [p["name"] for p in self.prop["projects"]])

    def test_ai_sessions_count_toward_their_repo(self):
        app = project(self.prop, "Acme")["repos"][0]
        self.assertEqual(app["ai_sessions"], 30)

    def test_clones_and_ai_only_folders_are_unknown_and_hidden(self):
        unknown = {r["repo"]: r for r in self.prop["unknown"]}
        self.assertEqual(set(unknown), {"someone/lib", "notes"})  # flutter: no commits, no sessions
        self.assertTrue(all(r["hidden"] for r in unknown.values()))

    def test_sources_leave_out_unreadable_and_not_useful(self):
        keys = [s["key"] for s in self.prop["sources"]]
        self.assertEqual(keys, ["local_git", "github", "agents.claude_code", "extra.railway"])
        self.assertIn("since 2026-11-01", self.prop["sources"][2]["adds"])


class AnswersTest(unittest.TestCase):
    def test_about_with_another_email_and_account(self):
        cfg, notes, prop = answer(base_cfg(), {"about": {"name": "Ada", "accounts": [
            "ada@work.example", "gitlab: ada-l"]}})
        self.assertEqual(cfg["display_name"], "Ada")
        self.assertEqual(cfg["author_emails"], ["ada@example.org", "ada@work.example"])
        self.assertEqual(cfg["author_names"], ["Ada Lovelace"])
        self.assertEqual(cfg["other_accounts"], ["gitlab: ada-l"])
        self.assertEqual(cfg["timezone"], "Europe/London")
        self.assertEqual(cfg["share_url"], "github.com/ada")
        self.assertTrue(any("preflight again" in n for n in notes))
        self.assertEqual(prop["about"]["name"], "Ada")
        self.assertEqual(prop["rounds_done"], ["about"])

    def test_rename_a_project(self):
        cfg, notes, prop = answer(base_cfg(), {"projects": [{"was": "Acme", "name": "Analytical",
                                                               "notes": "client work"}]})
        self.assertEqual(notes, [])
        self.assertEqual(list(cfg["projects"]), ["Analytical", "Personal"])
        self.assertEqual(cfg["projects"]["Analytical"]["repos"], ["Acme/app"])
        self.assertEqual(cfg["projects"]["Analytical"]["notes"], "client work")
        self.assertNotIn("Example", cfg["projects"])
        self.assertEqual(cfg["privacy"]["owners"]["Acme"], "show")
        self.assertEqual(project(prop, "Analytical")["notes"], "client work")

    def test_remove_a_project_hides_its_repos_and_lists_them_as_unknown(self):
        cfg, _, prop = answer(base_cfg(), {"removed": ["Acme"]})
        self.assertIn("Acme/app", cfg["privacy"]["hide_repos"])
        self.assertNotIn("Acme", cfg["projects"])
        self.assertNotIn("Acme", [p["name"] for p in prop["projects"]])
        self.assertIn("Acme/app", [r["repo"] for r in prop["unknown"]])
        # and picked back in the Repos round
        cfg, _, prop = answer(cfg, {"repos": {"show": ["Acme/app"]}})
        self.assertIn("Acme/app", cfg["projects"]["Personal"]["repos"])
        self.assertNotIn("Acme/app", cfg["privacy"]["hide_repos"])

    def test_repos_round_hide_rename_move_and_show_unknown(self):
        cfg, _, _ = answer(base_cfg(), {"projects": [{"was": "Acme", "name": "Analytical"}]})
        cfg, notes, prop = answer(cfg, {"repos": {"hide": ["scratch"], "rename": {"ada/engine": "Engine"},
                                                  "move": {"someone/lib": "Analytical"}, "show": ["notes"]}})
        self.assertEqual(notes, [])
        self.assertIn("scratch", cfg["privacy"]["hide_repos"])
        self.assertEqual(cfg["privacy"]["rename_repos"], {"ada/engine": "Engine"})
        self.assertEqual(cfg["projects"]["Analytical"]["repos"], ["Acme/app", "someone/lib"])
        self.assertEqual(sorted(cfg["projects"]["Personal"]["repos"]), ["ada/engine", "notes"])
        self.assertEqual([r["repo"] for r in prop["unknown"]], ["scratch"])
        self.assertEqual(prop["rounds_done"], ["projects", "repos"])

    def test_unknown_names_come_back_as_notes(self):
        _, notes, _ = answer(base_cfg(), {"repos": {"hide": ["nope"]}, "removed": ["Nobody"]})
        self.assertEqual(sorted(notes), ["no project named Nobody", "no repo named nope"])

    def test_sources_round(self):
        cfg, _, _ = answer(base_cfg(), {"projects": [{"was": "Acme", "name": "Analytical"}]})
        cfg, notes, prop = answer(cfg, {"sources": {"use": ["extra.railway", "github"],
                                                    "skip": ["agents.claude_code"],
                                                    "projects": {"extra.railway": ["Analytical"]}}})
        self.assertEqual(notes, [])
        src = cfg["sources"]
        self.assertTrue(src["github"]["enabled"])
        self.assertFalse(src["agents"]["claude_code"])
        self.assertFalse(src["agents"]["enabled"])
        self.assertEqual(src["extras"], [{"name": "railway", "via": "mcp", "server": "railway", "adds": "deploys",
                                          "enabled": True, "projects": ["Analytical"]}])
        self.assertEqual(cfg["projects"]["Analytical"]["sources"], ["railway"])
        self.assertEqual(cfg["projects"]["Personal"]["sources"], [])
        # code folders: only those holding a shown repo (not the one with a cloned SDK)
        self.assertEqual(src["local_git"]["roots"], ["/home/ada/code"])
        on = {s["key"]: s["use"] for s in prop["sources"]}
        self.assertEqual(on, {"local_git": True, "github": True, "agents.claude_code": False, "extra.railway": True})

    def test_answers_hold_when_a_round_is_answered_again(self):
        cfg, _, _ = answer(base_cfg(), {"projects": [{"was": "Acme", "name": "Analytical"}]})
        cfg, _, _ = answer(cfg, {"repos": {"hide": ["scratch"]}})
        cfg, _, prop = answer(cfg, {"projects": [{"was": "Personal", "name": "Mine"}]})
        self.assertEqual(list(cfg["projects"]), ["Analytical", "Mine"])
        self.assertEqual(cfg["projects"]["Mine"]["repos"], ["ada/engine"])
        self.assertIn("scratch", cfg["privacy"]["hide_repos"])


class NameTest(unittest.TestCase):
    def test_a_chosen_display_name_wins_over_the_git_name(self):
        cfg = dict(base_cfg(), display_name="Ada")
        a = intake.proposal(cfg, PRE, MCP)["about"]
        self.assertEqual(a["name"], "Ada")
        self.assertEqual(a["name_options"][:2], ["Ada", "Ada Lovelace"])
        self.assertEqual(a["emails"], ["ada@example.org"])  # the example's email is still a placeholder

    def test_name_options_offer_the_first_name(self):
        a = intake.proposal(base_cfg(), PRE, MCP)["about"]
        self.assertEqual(a["name_options"], ["Ada Lovelace", "Ada"])  # "ada" (the login) is the same name

    def test_not_mine_drops_an_email(self):
        cfg, _, prop = answer(base_cfg(), {"about": {"name": "Ada", "not_mine": ["ada@example.org"],
                                                     "accounts": ["ada@work.example"]}})
        self.assertEqual(cfg["display_name"], "Ada")
        self.assertEqual(cfg["author_emails"], ["ada@work.example"])


class EarlierRunTest(unittest.TestCase):
    def test_an_earlier_run_in_this_folder_is_trusted(self):
        cfg = dict(base_cfg(), author_emails=["ada@old.example"],
                   projects={"Engines": {"repos": ["ada/engine"]}})
        fresh = intake.proposal(cfg, PRE, MCP)
        self.assertEqual(fresh["about"]["emails"], ["ada@example.org"])
        self.assertNotIn("Engines", [p["name"] for p in fresh["projects"]])
        rerun = intake.proposal(cfg, dict(PRE, earlier_run=True), MCP)
        self.assertEqual(rerun["about"]["emails"], ["ada@old.example"])
        self.assertIn("Engines", [p["name"] for p in rerun["projects"]])


class DuplicateSourceTest(unittest.TestCase):
    MCP2 = [{"name": "globex-linear", "servers": ["globex-linear"], "adds": "issues", "useful": True},
            {"name": "acme-atlassian", "servers": ["acme-atlassian"], "adds": "Jira issues", "useful": True},
            {"name": "mcpToggl", "servers": ["mcpToggl"], "adds": "hours", "useful": True}]

    def cfg(self):
        c = base_cfg()
        c["sources"]["extras"] = [{"name": "linear", "via": "mcp", "server": "other-server", "enabled": True},
                                  {"name": "jira", "via": "mcp", "server": "acme-atlassian", "enabled": True},
                                  {"name": "toggl", "via": "mcp", "server": "mcpToggl", "enabled": False}]
        return c

    def test_matched_by_server_or_service_name(self):
        prop = intake.proposal(self.cfg(), PRE, self.MCP2)
        keys = [s["key"] for s in prop["sources"] if s["key"].startswith("extra.")]
        self.assertEqual(sorted(keys), ["extra.jira", "extra.linear", "extra.toggl"])
        self.assertFalse(next(s for s in prop["sources"] if s["key"] == "extra.toggl")["use"])

    def test_answers_named_after_the_server_reuse_the_extra(self):
        cfg, notes = intake.apply_answers(self.cfg(), {"sources": {"use": ["extra.globex-linear", "extra.mcptoggl"],
                                                                   "projects": {"extra.globex-linear": ["Acme"]}}},
                                          PRE, self.MCP2)
        names = [e["name"] for e in cfg["sources"]["extras"]]
        self.assertEqual(names, ["linear", "jira", "toggl"])
        self.assertTrue(cfg["sources"]["extras"][2]["enabled"])
        self.assertEqual(cfg["sources"]["extras"][0]["projects"], ["Acme"])


if __name__ == "__main__":
    unittest.main()
