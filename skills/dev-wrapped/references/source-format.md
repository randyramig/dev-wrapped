# The source format

Every source writes one file, `data/<name>.json`. Built-in collectors write their own. Anything else
goes through the validator: data the agent gathers from an MCP server, a CLI, an API, an export file,
or numbers the user types.

```bash
python3 "$SKILL_DIR/scripts/wrapped.py" validate --dir <workdir> --file <draft.json> --name <name>
```

The validator checks the draft, drops fields it doesn't know, and refuses anything that looks like an
email address, a token or raw free text. It also drops events outside the wrap's year. If the draft
passes, it writes `data/<name>.json`. If not, it lists every problem; fix them and run it again.
`<name>` is lowercase letters, digits, `-` or `_`. It can't be a built-in name (`github`,
`local_git`, `azure_devops`, `agents`). `jira` and `linear` are allowed, because an MCP export
replaces the API collector for those.

Draft files can live anywhere. `<workdir>/data/raw/` is a good place for raw tool output and drafts,
because `data/` is git-ignored and the aggregator only reads `data/*.json` at the top level.

## Fields

```json
{
  "label": "Toggl",
  "category": "time_tracking",
  "via": "mcp:mcpToggl",
  "coverage": {"from": "2026-01-01", "to": "2026-12-11"},
  "counts_as_activity": true,

  "events": [{"ts": "2026-03-04T17:00:00Z", "type": "time_entry", "minutes": 95, "project": "ZapApp"}],
  "highlights": [
    {"id": "hours", "label": "hours tracked", "value": 1432, "unit": "hours", "hero": true},
    {"id": "billable", "label": "billable", "value": 1100, "unit": "hours"}
  ],
  "rankings": [
    {"id": "projects", "kind": "projects", "label": "Top Toggl projects",
     "items": [{"name": "ZapApp", "value": 410, "unit": "hours"}]}
  ],
  "fun_facts": ["Longest single timer: 9h 12m on March 3"],

  "issues": [], "prs": [], "commits": []
}
```

| Field | Required | What it does |
|---|---|---|
| `label` | no | Display name. Defaults to the name |
| `category` | no | One of `time_tracking deploys builds database issues errors calendar music reviews other`. Personas use it: deploys, builds and database events count toward "The Release Machine", and tracked time counts toward "The Steady Shipper" |
| `via` | yes | How it was gathered: `mcp:<server>`, `cli:<tool>`, `api`, `file:<name>`, `manual`, `contrib:<name>`. Lets the slides be honest about where numbers came from |
| `coverage` | yes, except `manual` | `{"from", "to"}`: the dates the service could see, not the dates of the first and last items. `from` is Jan 1 when the service reaches back that far (even if the first item is in July: the project started then), else the earliest date it returns (a 90-day plan, a log that keeps 30 days). `to` is the day you collected, or the day the service stopped if earlier. The slide says "Since <date>" when `from` is after March. Add `"capped": "<why>"` when a list stopped at a round number with no next page |
| `counts_as_activity` | no | Default `true`: `events` days join the streak calendar. Set `false` for things that aren't the user's own work, such as app-store reviews |
| `events` | no | Dated activity, one row per item as the service lists it (one per time entry, build or deploy; don't split an entry that crosses midnight). `ts` is required, with its offset or `Z` (the item's start); `type`, `minutes`, `count` and `project` are optional. Set `project` to the Intake project the event belongs to: events are then split by project (`by_project`: Acme deploys vs Orbit deploys). Up to 200,000 rows; pre-aggregate to one row per day if there are more |
| `highlights` | no | Headline numbers. Leave out counts `aggregate` works out from `events` in the user's timezone (active days, events per weekday); a day count you work out yourself may be in UTC and disagree. The `hero` one (or the first) gets its own big-number slide (`x-<name>`). When there are more than two others, up to four of them go on a grid slide (`x-<name>-stats`). `"at_least": true` on a count the cap cut short shows it as "65+" (also on ranking items) |
| `rankings` | no | Top-N lists, up to 10 items. The first one with two or more items gets a list slide (`x-<name>-<id>`). Set `"kind": "projects"` when the names are projects or repos, so the privacy rules apply to them. A project name that matches no repo or owner is shown as secret until the user ties it to one in `privacy.aliases` or says it can show |
| `fun_facts` | no | Short true sentences, up to 160 characters, with exact numbers and dates ("30 issues closed on October 7", not "in one sitting"). They become the default joke line and are raw material for the copy step. They skip the project naming rules, so no identifiers: no migration, table, function or repo names. `validate` warns about anything that looks like one |
| `confirmed` | no | Keys of `validate` questions the user already answered (`["long", "spike:2026-09-20"]`). The same list on the source's entry in `sources.extras` (beside `card`, or inside it) works too, and lasts across runs |
| `issues`, `prs`, `commits` | no | The same shapes the built-in collectors write. They merge into the shared tickets, PRs and commits stats |

You need at least one of `highlights`, `rankings`, `events`, `issues`, `prs` or `commits`.

`validate` also lists questions for the user rather than refusing: any event over 8 hours (a timer
left running?), one day far above the rest in events or closed issues (a bulk close or an import?),
and coverage that starts long before the first item (does the service really reach back that far?).
Settle them with the user, change the draft if needed, and record the answer: each question names its
key, which goes in `confirmed` on the source's entry in `sources.extras`, so it isn't asked again. It refuses
coverage that doesn't include the data's own dates.

### Shared shapes

- `issues`: `{"id": "LIN-123", "system": "linear", "project": "ZapApp", "kind": "bug", "created": ts, "closed": ts|null, "canceled": false, "labels": []}`.
  `created` is required. With `id` and `system` set, the same ticket from two places counts once.
  Set `kind` from the service's issue type (bug, task, story), so `tickets.bugs_closed` counts bugs
  the same way every run. A ticket canceled, marked duplicate or won't-do gets `"canceled": true`
  and no `closed`, or pass the service's state as `"state": "Canceled"`: it counts as touched, not
  closed and not still open (`tickets.canceled`).
  Include tickets created or closed in the year: `tickets.touched` counts every ticket in the file,
  and `tickets.closed` only those closed in the year, wherever they were created. Set `project` so
  tickets are split by Intake project (`tickets.by_project`).
- `prs`: `{"repo": "name", "ts": ts, "merged": true}`.
- `commits`: `{"sha", "repo", "ts", "pushed", "additions", "deletions", "files", "langs"}`.
  They're merged by SHA with every other source.

## Rules

- **Aggregates only.** Counts, durations, dates, and project or app names. Never ticket titles, time
  entry descriptions, SQL, log lines, customer data, emails or people's names (the user's own
  included).
- **Names are public.** Anything in `label`, `rankings` or `fun_facts` can end up on LinkedIn.
  Client names in Toggl, internal app names in Expo, and project names in Supabase all need the
  user's OK, or `"kind": "projects"` so the privacy block handles them.
- **Honest numbers.** Only what the source returned. If a total needs an estimate, leave it out.

## Drop-in collectors

When a source should be collected the same way every year, write it in Python instead of gathering
it by hand. Any `.py` file in `scripts/dw/contrib/` (shared, PRs welcome) or `<workdir>/collectors/`
(personal) that defines `NAME` and `collect(cfg, src_cfg)` gets picked up. Finish with
`return ingest_payload(cfg, NAME, payload)` from `dw.extras`, so the same validator runs. If it calls
an API, list the hosts in `HOSTS = ("api.example.com",)`: `http()` only reaches https hosts on the
allowlist, and a collector's hosts join it only while that collector runs. Turn it on in the config:

```json
"extras": [{"name": "wakatime", "via": "contrib", "enabled": true}]
```

A personal collector in `<workdir>/collectors/` loads only when the top-level `custom_collectors`
lists its file name (`"custom_collectors": ["my_source"]` for `collectors/my_source.py`), because
loading a file runs its code. Without that, `collect` prints a note and skips it.

`src_cfg` is that entry, so a collector can take options from it (`token_env`, an org name, and so
on). Secrets come from `.env` through `dw.common.secret`, never the config. `scripts/dw/contrib/wakatime.py`
is a full example.
