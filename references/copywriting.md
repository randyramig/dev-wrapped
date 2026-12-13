# Writing the copy

The wrap has two audiences at once: the user's network, who should laugh, and anyone hiring, who
should come away thinking "this person ships". Every slide serves both.

## The formula

**Impressive fact, then a wink.** The number does the bragging so the words don't have to.

- Good: "1,284 commits. 97 of them say 'wip'. The process is the art."
- Good: "Peak hour: 11 PM. Your bed has filed a complaint."
- Good: "41 branches that never met a remote. The director's cut."
- Too braggy: "An incredibly productive year of world-class engineering."
- Too self-deprecating: "Mostly just broke things lol." (Undercuts the brag; hiring managers read this too.)

## Joke level and focus (`copy_style` in the config)

The user picks these in the interview, so the first draft should already sound right.

- **mild:** a light wink, safe for any audience. "819 commits. Steady wins."
- **medium:** humblebrag with a wink, the formula above. "140 of them say 'fix'. Honesty is a feature."
- **spicy:** roast the user's own habits harder, still kind and never about anyone else. "140 commits
  say 'fix'. The other 679 are what needed fixing."

`focus` says what to lead with. Put those slides early (`order` in `copy.json`), give them the best
lines, and cut weaker slides elsewhere before cutting from the focus. `persona` is "pick" (choose the
best fit, renaming it if a better name fits the data), "suggest" (offer three in the slide review), or
a name the user gave.

## Rules

- Only use numbers that are in `wrapped.json`, or sums of them. Never round up, never estimate,
  never invent a stat.
- Pick the number that tells the story. A slide's big number can be changed in `copy.json`
  (`number`): DIY deploys rather than all deploys, AI sessions or prompts rather than tokens. Make
  sure the title, the line and the big number describe the same thing.
- Use the user's own words for their projects (`project_kinds`). If they call something DIY hacking,
  it isn't a "side project"; a day-job repo never goes in a hobby joke.
- Speak to the user, as the titles do ("Your top genres"): "you" and "your" in every line and joke,
  never "I", "my" or "me". "The database has your number", not "my number". The slides are a
  Wrapped addressed to them, even though they post it.
- Every slide needs a number worth bragging about. A small count (3 Copilot PRs, 2 skills) is a row
  on another slide or a line, not a slide of its own: skip it or fold it in.
- One joke per slide, under about 14 words. Titles stay short enough to fit in two lines at 76px
  (about 30 characters); the `line` is one or two plain sentences.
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
| `project_kinds` (commits and projects per kind the user named: day job, client, DIY...) | "95 commits nobody asked for", the day job vs the 2 AM ideas |
| `tickets.by_kind` (tickets touched and closed per kind, per source) | "66 client tickets closed in Linear, 59 for public radio in Jira" |
| `extras.<name>.by_kind` (events per kind, weekend events) | "56 DIY deploys, 12 on weekends. Inspiration doesn't check the calendar." |
| `extras.<name>.fun_facts` | Whatever the source turned up: the longest timer, a build-failure streak |
| `extras.<name>.friday_events`, `.weekend_events` | Friday deploys, weekend builds: "Read-only Fridays are a suggestion" |
| Tracked hours next to `commits.total` | "1,400 hours tracked, 1,072 commits. Some of those hours were meetings." |
| Builds, migrations or deploys next to `streak` | The shipping cadence, in numbers |

Extra sources often come from client or employer systems. Check names with the user before they go
on a slide, and never quote store reviews, ticket titles or time-entry descriptions.

## Persona

The persona slide is the one people screenshot. The aggregator picks one from the data
(`persona.scores` shows how close the race was). You can rename it to something sharper that fits
the same evidence, for example "The Principal Who Never Retired" for a long-career engineer still
shipping nightly. Keep it flattering at heart.
