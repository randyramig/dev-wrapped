"""wrap.md round trips: write and parse give back the deck; refresh keeps text and updates data."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "dev-wrapped", "scripts"))

from dw import render, wrapmd  # noqa: E402


def stats(total=819, fix=140, unpushed=173):
    cal = {f"2026-03-{d:02d}": 3 for d in range(1, 21)}
    return {
        "year": 2026, "name": "Ada Lovelace", "sources": ["local_git"],
        "commits": {"total": total, "pushed": total - unpushed, "unpushed": unpushed, "additions": 394312,
                    "deletions": 71344, "repos": 13, "lines_measured": True,
                    "imports_skipped": {"commits": 0, "lines": 0}},
        "top_repos": [{"name": "engine", "commits": 358, "lines": 1, "project": "Personal"},
                      {"name": "Secret engine", "commits": 258, "lines": 1, "project": "Acme"}],
        "top_languages": [{"name": "Dart", "share": 53.5}, {"name": "Go", "share": 20.1}],
        "language_count": 2, "calendar": cal, "active_days": 20,
        "streak": {"days": 20, "start": "2026-03-01", "end": "2026-03-20"},
        "busiest_day": {"date": "2026-03-14", "commits": 32}, "busiest_month": "March",
        "hours": {str(h): (10 if h == 12 else 1) for h in range(24)}, "peak_hour": 12,
        "weekdays": {"Tuesday": 9}, "busiest_weekday": "Tuesday",
        "night_commits": 36, "early_commits": 1, "weekend_commits": 2,
        "biggest_commit": {"repo": "engine", "lines": 7831, "files": 63, "date": "2026-09-24"},
        "biggest_purge": None, "message_flags": {"fix": fix},
        "graveyard": {"local_only_branches": 23, "stashes": 8, "repos_never_pushed": 4, "oldest_branch_date": None},
        "prs": {"opened": 128, "merged": 119, "reviews": 1},
        "tickets": {"touched": 0, "closed": 0, "canceled": 0, "bugs_closed": 0, "sources": [], "by_project": {}},
        "agent": None, "copilot": None, "agent_coauthored_commits": {}, "projects": {}, "extras": {},
        "ai": None, "github": None,
        "persona": {"key": "steady", "title": "The Steady Shipper", "tagline": "Consistent.", "runner_up": "x",
                    "scores": {}},
    }


def deck(s, custom):
    slides, warn = render.apply_copy(copy.deepcopy(render.default_slides(s)), copy.deepcopy(custom))
    return slides, warn


COPY = {  # like the min-bar's copy.json
    "skip": ["biggest"],
    "order": ["intro", "commits", "repos", "unpushed"],
    "intro": {"line": "Apps, client work and bots."},
    "commits": {"joke": "140 of them say 'fix'. Honesty is a feature."},
    "repos": {"joke": "358 commits on repeat."},
    "shipping": {"items": [{"label": "pull requests opened", "value": "128"},
                           {"label": "issues closed", "value": "59"}]},
    "unpushed": {"number": 170},
    "persona": {"title": "The Full-Stack Shipper"},
}


class WrapMdTest(unittest.TestCase):
    def test_write_then_parse_gives_the_same_deck(self):
        s = stats()
        defaults = render.default_slides(s)
        want, warn = deck(s, COPY)
        self.assertEqual(warn, [])
        text = wrapmd.write(want, wrapmd.deck_title(s), {sl["id"] for sl in defaults})
        self.assertIn("&nbsp;", text)
        self.assertIn("randyramig/&wbr;dev-&wj;wrapped", text)  # breaks after the slash, never at the hyphen
        self.assertNotIn("## biggest", text)
        self.assertNotIn("- Dart:", text)  # language bars come from the data, not the file
        custom, warn = wrapmd.parse(text, render.default_slides(s))
        self.assertEqual(warn, [])
        got, warn2 = deck(s, custom)
        self.assertEqual(warn2, [])
        self.assertEqual(got, want)

    def test_overrides_are_listed(self):
        s = stats()
        want, _ = deck(s, COPY)
        custom, _ = wrapmd.parse(wrapmd.write(want), render.default_slides(s))
        changed = wrapmd.overrides(render.default_slides(s), custom)
        self.assertTrue(any(c.startswith("unpushed: number 170 (the data says 173)") for c in changed))
        self.assertTrue(any(c.startswith("shipping: rows differ") for c in changed))

    def test_unknown_keys_and_ids_are_reported(self):
        s = stats()
        text = ("# x\n\n## commits\nnumber: 819\ntitle: commits\nsubtitle: nope\njust words\n\n"
                "## languages\nline: bars don't show a line\n- Dart: 99\n\n## comits\ntitle: typo\n\n"
                "## talks\nkind: number\nnumber: 6\ntitle: conference talks\n\n## commits\ntitle: twice\n")
        custom, warn = wrapmd.parse(text, render.default_slides(s))
        joined = "\n".join(warn)
        self.assertIn("unknown key `subtitle`", joined)
        self.assertIn("can't read `just words`", joined)
        self.assertIn("doesn't show a line", joined)
        self.assertIn("bars come from the data", joined)
        self.assertIn("did you mean commits?", joined)
        self.assertIn("appears twice", joined)
        self.assertEqual(custom["add"][0]["id"], "talks")
        self.assertEqual(custom["add"][0]["after"], "languages")
        self.assertIn("unpushed", custom["skip"])  # a slide left out of the file is dropped
        got, _ = render.apply_copy(render.default_slides(s), custom)
        self.assertEqual([sl["id"] for sl in got], ["commits", "languages", "talks"])
        self.assertEqual(got[0]["copy"]["joke"], "")  # the file is the deck: no joke written, no joke

    def test_refresh_keeps_text_and_updates_data(self):
        old_stats = stats()
        old_defaults = render.default_slides(old_stats)
        want, _ = deck(old_stats, COPY)
        text = wrapmd.write(want, wrapmd.deck_title(old_stats), {sl["id"] for sl in old_defaults})
        base = wrapmd.base(old_defaults, old_stats)

        new_stats = stats(total=830, fix=150, unpushed=160)  # more commits found after Back to Intake
        new_stats["agent"] = {"by_tool": {"Claude Code": {}}, "sessions": 40, "prompts": 300, "hours": 20.5,
                              "since_by_tool": {}, "first_session": "2026-01-02", "top_projects": []}
        new_text, report = wrapmd.refresh(text, base, render.default_slides(new_stats), new_stats)
        joined = "\n".join(report)
        self.assertIn("commits: number 819 -> 830", joined)
        self.assertIn("the joke quotes 140", joined)        # a line someone wrote, now out of date
        self.assertIn("kept your number 170 (the data now says 160)", joined)
        self.assertIn("added agents", joined)              # a new slide from the new data
        self.assertIn("140 of them say 'fix'.", new_text)   # text is never rewritten
        self.assertIn("number: 170", new_text)              # an override stays
        custom, warn = wrapmd.parse(new_text, render.default_slides(new_stats))
        self.assertEqual(warn, [])
        got, _ = render.apply_copy(render.default_slides(new_stats), custom)
        ids = [sl["id"] for sl in got]
        self.assertLess(ids.index("agents"), ids.index("persona"))
        commits = next(sl for sl in got if sl["id"] == "commits")
        self.assertEqual(commits["number"], 830)
        # a default line that nobody touched follows the data ("across 13 repos" stays; nothing quoted changed)
        self.assertEqual(commits["copy"]["line"], "394.3K lines added, 71.3K deleted, across 13 repos.")


    def test_table_shows_what_each_slide_shows(self):
        s = stats()
        slides, _ = deck(s, COPY)
        t = render.table(slides).splitlines()
        self.assertEqual(t[0], "| # | Slide | Big number / rows | Title | Line | Joke |")
        self.assertEqual(len(t), 2 + len(slides))
        commits = next(r for r in t if "| commits |" in r)
        self.assertIn("819", commits)
        self.assertIn("140 of them say 'fix'", commits)
        outro = t[-1]
        self.assertIn("github.com/randyramig/dev-wrapped", outro)  # no word joiner in the chat table
        self.assertNotIn("\u2060", "\n".join(t))
        self.assertNotIn("\u200b", "\n".join(t))
        persona = next(r for r in t if "| persona |" in r)
        self.assertIn("dev personality / The Full-Stack Shipper", persona)


if __name__ == "__main__":
    unittest.main()
