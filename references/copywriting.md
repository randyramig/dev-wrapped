# Writing the copy

You write the copy straight into `wrap.md` (format: `wrap-format.md`): titles, lines, jokes, the
persona, and which slides to drop. Then run `render --check` and fix what it lists.

The wrap has two audiences at once: the user's network, who should laugh, and anyone hiring, who
should come away thinking "this person ships". Every slide serves both.

## The formula

**Impressive fact, then a wink.** The number does the bragging so the words don't have to.

- Good: "1,284 commits. 97 of them say 'wip'. The process is the art."
- Good: "Peak hour: 11 PM. Your bed has filed a complaint."
- Good: "41 branches that never met a remote. The director's cut."
- Too braggy: "An incredibly productive year of world-class engineering."
- Too self-deprecating: "Mostly just broke things lol." (Undercuts the brag; hiring managers read this too.)

## Tone: no questions, tuned in Review

Nobody is asked about style up front. The first draft is **medium**, the formula above, about as
spicy as the examples in this file, with the first of your three personas. The user picks the
persona and tunes the rest in Review:

- **"Calmer"** is a light wink, safe for any audience. "819 commits. Steady wins."
- **"Spicier"** roasts the user's own habits harder, still kind and never about anyone else. "140
  commits say 'fix'. The other 679 are what needed fixing."
- **"Lead with X"** (the AI story, shipping, the DIY projects): move those sections up in `wrap.md`,
  give them the best lines, and cut weaker slides elsewhere first.
- **"Call me X"** renames the persona.

Record what they asked for in `copy_style` in the config (`{"jokes": "spicy", "focus": ["ai"],
"persona": "The Night Shift"}`), so next year's first draft starts there.

## Rules

- Only use numbers that are in `wrapped.json`, or sums of them. Never round up, never estimate,
  never invent a stat.
- Pick the number that tells the story. A slide's big number can be changed in `wrap.md`
  (`number:`): DIY deploys rather than all deploys, AI hours or prompts rather than tokens. Make
  sure the title, the line and the big number describe the same thing.
- Use the user's own words for their projects: the project names from Intake (`projects`) and
  their notes. Credit work to projects by name: "115 hours for Acme", "440 commits for Orbit".
  Don't guess what a project is to the user (day job, client, hobby) from its name; their notes
  or a Review answer say it.
- New data feeds lines and jokes on the slides that exist; the deck doesn't grow. A small count
  (3 releases, 2 orgs) is a line, not a slide.
- Speak to the user, as the titles do ("Your top genres"): "you" and "your" in every line and joke,
  never "I", "my" or "me". "The database has your number", not "my number". The slides are a
  Wrapped addressed to them, even though they post it.
- Every slide needs a number worth bragging about. A small count (3 Copilot PRs, 2 skills) is a row
  on another slide or a line, not a slide of its own: skip it or fold it in.
- One joke per slide, under about 14 words. Titles stay short enough to fit in two lines at 76px
  (about 30 characters); the `line` is one or two plain sentences.
- Text wraps at about 30 characters a row, so a 35-character joke ends on one or two lonely words.
  Fill the last row or cut a word, or join the last two words with `&nbsp;`.
- Replace every default line and joke: defaults are placeholders, and users notice them.
- Joke about the user's habits, never about employers, clients, colleagues, or other people's code.
- No quoting commit messages unless the user turned on `store_commit_subjects` and approved the quote.
- Hidden or anonymized repos stay hidden in the jokes too.
- Music metaphors are on brand (top artists, genres, on repeat, deep cuts, director's cut, B-sides)
  but don't force one onto every slide.
- Match the user's voice: if they're a veteran, the "30 years and still learning Rust" angle lands;
  if they're new, the "first year and already 400 PRs" angle does.
- Avoid cringe: no "crushing it", "10x", "rockstar", "ninja", hustle-culture lines, or emoji.

## Good joke material in wrapped.json

| Field | Angle |
|---|---|
| `message_flags.wip`, `.typo`, `.fix`, `.oops`, `.revert` | Honest commit-history comedy |
| `graveyard` (local branches, stashes, repos never pushed) | Unreleased B-sides, the vault |
| `peak_hour`, `night_commits`, `early_commits`, `weekend_commits` | Sleep schedule |
| `busiest_day` | "What happened on March 14?" |
| `biggest_commit`, `biggest_purge` | Reviewer sympathy, Marie Kondo deletes |
| `agent.top_tools`, `agent.tokens`, `agent.longest_session` | Delegation, management skills |
| `ai.skills_written`, `ai.mcp_servers_built`, `ai.mcp_servers_used` | Building the tools, not just using them |
| `streak` | Consistency, showing up |
| `language_count`, `top_languages` | Polyglot, comfort listens |
| `projects` (commits and repos per Intake project) | "440 commits for Acme, 95 for the 2 AM ideas" |
| `github` (repos created, stars, forks, releases, orgs contributed to) | "9 new repos this year. Commitment issues, but make it git." |
| `tickets.by_project` (tickets touched and closed per project, per source) | "66 Orbit tickets closed in Linear, 59 for Acme in Jira" |
| `extras.<name>.by_project` (events per project, weekend events) | "56 side-project deploys, 12 on weekends. Inspiration doesn't check the calendar." |
| `extras.<name>.fun_facts` | Whatever the source turned up: the longest timer, a build-failure streak |
| `extras.<name>.friday_events`, `.weekend_events` | Friday deploys, weekend builds: "Read-only Fridays are a suggestion" |
| Tracked hours next to `commits.total` | "1,400 hours tracked, 1,072 commits. Some of those hours were meetings." |
| Builds, migrations or deploys next to `streak` | The shipping cadence, in numbers |

Extra sources often come from client or employer systems. Check names with the user before they go
on a slide, and never quote store reviews, ticket titles or time-entry descriptions.

## Persona

The persona slide is the one people screenshot. `persona.options` holds the top three scores
from the data (`persona.scores` shows how close the race was). Write a persona for each: a name and
a one-line tagline, sharper than the stock ones and true to the same evidence, for example "The
Principal Who Never Retired" for a long-career engineer still shipping nightly. Keep them flattering
at heart. The first goes in the deck; the user picks in the first Review round, or types their own.
