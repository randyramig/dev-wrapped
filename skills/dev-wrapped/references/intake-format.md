# Intake: the proposal and the answers

`wrapped.py intake` prints a JSON proposal built from `data/preflight.json`, your MCP list and the
config. You turn it into four rounds of question dialogs (SKILL.md, "Intake"). After each round,
write the answers to a JSON file and run `intake --answers <file>`: it merges them into the config
and prints the next proposal. The config is the only record; there's no intake file to edit.

## The MCP list (`--mcp`)

A JSON list, one entry per service, environments grouped. It's stored in `data/mcp.json`, so later
runs can leave out `--mcp`.

```json
[{"name": "railway", "servers": ["railway"], "adds": "deploys", "useful": true},
 {"name": "supabase", "servers": ["supabase-production", "supabase-staging"], "adds": "migrations", "useful": true},
 {"name": "acme-atlassian", "servers": ["acme-atlassian"], "adds": "Jira issues", "useful": true, "projects": ["Acme"]},
 {"name": "Google Calendar", "servers": ["claude_ai_Google_Calendar"], "adds": "", "useful": false}]
```

`useful: false` entries are left out of the proposal: they aren't asked about. `projects` is your
guess at which Intake projects a source's data belongs to; the user corrects it in round 4.

## The proposal

```json
{
 "rounds_done": ["about"],
 "about": {"name": "Ada", "name_options": ["Ada", "Ada Lovelace", "ada"], "year": 2026,
           "emails": ["ada@example.com"], "git_names": ["Ada Lovelace"],
           "github": "ada", "timezone": "America/Los_Angeles", "share_link": "github.com/ada",
           "other_accounts": []},
 "projects": [
  {"name": "Acme", "notes": "3 repos, 512 commits this year; private",
   "repos": [{"repo": "Acme/acme-mobile", "commits": 358, "ai_sessions": 41, "private": true,
              "where": "local", "show_as": "acme-mobile", "hidden": false}]}
 ],
 "unknown": [{"repo": "someone/budget-mcp", "commits": 0, "ai_sessions": 2, "private": false,
              "where": "local", "show_as": "budget-mcp", "hidden": true}],
 "sources": [{"key": "github", "label": "GitHub (ada)", "adds": "PRs, reviews, ...", "use": true,
              "projects": []},
             {"key": "extra.railway", "label": "railway", "via": "mcp", "adds": "deploys", "use": true,
              "projects": ["Acme"]}],
 "summary": "14 repos shown, 3 hidden, in 3 projects (Acme, Orbit, Personal)\nsources on: ...",
 "notes": []
}
```

- `about.name` is the config's `display_name` when the user set one (an earlier round or run),
  else Preflight's guess. `name_options` are the names to offer in round 1, the current one first.
- `commits` are the user's this year, clones and worktrees counted once; `where` is `local`,
  `github` (not cloned here), `ai` (only an AI session opened the folder) or `config`.
- `private` marks someone else's private repo. Its real name goes on the slides unless the user
  renames it, so say so in its option's description.
- `unknown` repos have no project yet: AI-only folders, other people's clones, and repos hidden in
  an earlier round. They stay hidden unless the user picks them.
- `sources[].projects` empty means all projects.
- `notes` lists names an answer used that matched nothing ("no repo named enigne"), and reminders
  (new emails mean running `preflight` again).

## The answers, one round per file

Send only that round's keys. Repos can be named `owner/name` or by the short name when it's unique.

**Round 1, About you**
```json
{"about": {"name": "Ada", "accounts": ["ada@work.example", "work GitHub: ada-acme"],
           "not_mine": ["old-laptop@example.com"]}}
```
`name` is the option picked or the name typed in Other. `accounts` are what the user typed in Other:
emails go into `author_emails` (run `preflight` again after), anything else into `other_accounts`.
`not_mine` lists found emails or git names the user said aren't theirs: they're dropped. `emails`, `names` (git names), `timezone` and
`share_link` can be given too; what's left out keeps Preflight's value.

**Round 2, Projects**
```json
{"projects": [{"was": "Globex", "name": "Orbit", "notes": "client app"}], "removed": ["someone"]}
```
List only the projects that changed. A removed project's repos are hidden (they move to `unknown`).

**Round 3, Repos**
```json
{"repos": {"hide": ["acme_web_old"], "show": ["budget-mcp"],
           "rename": {"Globex/dispatch": "Orbit"}, "move": {"scratch": "Acme"}}}
```
`hide` comes from the project tabs, `show` from the unknown tab (a shown repo joins `Personal`, or
the first project, unless it's also in `move`). `rename` sets the name on the slides; `move` puts a
repo in another project, a new one if the name is new.

**Round 4, Data sources**
```json
{"sources": {"use": ["github", "agents.claude_code", "extra.railway"], "skip": ["extra.supabase"],
             "projects": {"extra.railway": ["Orbit"]}}}
```
Keys are the proposal's `sources[].key`. `projects` only for the sources whose projects changed.

## What goes into the config

| Answer | Config |
|---|---|
| about | `display_name`, `author_emails`, `author_names`, `timezone`, `share_url`, `other_accounts` |
| projects, removed, move | `projects`: `{name: {repos, sources, notes}}` |
| rename | `privacy.rename_repos` (only names that differ from the repo's) |
| hide, removed | `privacy.hide_repos` |
| every round 2 or 3 | `privacy.owners: "show"` for every owner: the user has seen every name |
| sources | `sources.local_git`, `sources.github`, `sources.agents`, and `sources.extras` (with `enabled`, `server` and `projects`); `local_git.roots` narrows to the folders holding a shown repo |

`intake_rounds` records the rounds answered. Cards, `confirmed` keys and aliases already in the
config are kept.
