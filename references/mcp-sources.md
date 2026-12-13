# Extra sources: MCP discovery, checks, hints, and sources without an MCP

The Python collectors can't reach MCP servers, but you can. This file covers three things: how to
find MCP servers worth asking about, how to collect each one safely, and what to do when a source
has no MCP. Everything you collect ends up as `data/<name>.json` in the format in
`source-format.md`, written by `wrapped.py validate`.

## Safety rules (always)

1. **Read-only tools only.** Never call a tool that creates, updates, deletes, starts, stops,
   deploys, submits, sends, replies, runs, executes, applies, cancels or uploads. That holds even
   when it's the easiest way to get a number. Servers worth asking about often have dangerous
   neighbours: `toggl_start_timer`, `deploy_edge_function`, `apply_migration`, `execute_sql`,
   `build_run`, `build_submit`, `sandbox_exec`, `*_reply_review`. When unsure, read the tool's
   description; if it doesn't plainly say it only reads, skip it.
2. **No free-form SQL or code** (`execute_sql`, `run_notebook`, `sandbox_*`). The only exception is
   a read-only `SELECT` against system catalogs, after the user approves the exact query.
3. **Aggregates only.** Pull what you need to count, then write counts. Keep raw tool output out of
   chat. If you need to crunch it, save compact rows under `<workdir>/data/raw/<name>/` (date, type,
   project, minutes: what the draft needs, not whole tool results with titles and messages) and
   crunch them with a short Python script rather than by eye. Write those rows from the tool results
   yourself, a batch at a time; never copy them out of your own session logs.
4. **Respect limits.** Page through the whole year, but batch requests and stop if a server says it's
   rate-limited. Tell the user what's missing instead of hammering it.
5. **Ask before showing names.** Client, project and app names can be confidential. Use
   `"kind": "projects"` on rankings so the privacy block applies, and check with the user.

## Discovery: probe, check, record

The user can have any MCP servers attached, and you can't know each one's quirks in advance. So don't
rely on knowing them: probe each server, check for the kinds of failure any server can have, and
record what you learn. The hints per service further down only save you a probe call.

Do this during the interview, after the built-in questions.

1. **List the servers.** In Claude Code, MCP tools are named `mcp__<server>__<tool>`. Look at your
   tool list, including deferred or searchable tools (in Claude Code, a ToolSearch for a keyword
   loads them). Other agents (Codex, Cursor, Copilot, Gemini CLI) show MCP tools with a server prefix
   or in a tools panel; use whatever list you have. Group the tools by server, and group servers that
   are one service in several environments (`supabase-development`, `-staging`, `-production`):
   offer the service once, defaulting to production or whichever holds real activity, so the same
   migrations aren't counted three times.
2. **Skip the obvious misses:** servers that only write; email, chat, file storage and docs servers;
   fantasy sports and anything else unrelated to building software, unless the user asks. Calendars
   and music are opt-in angles. Trackers (Jira, Linear, Azure DevOps) come in this way, not through
   their API collectors: if one of those is enabled in a returning user's config, disable it once
   the MCP server covers the same tracker.
3. **Probe each remaining server** with one or two cheap read calls: a "who am I" or account tool
   if there is one, and one call to the tool that would list dated activity, for the smallest window
   and page size it takes (a day or a week, a few rows) and the fewest fields. A probe only needs to
   show the shape of a row; a wide one pulls private text into the conversation (time entry
   descriptions, commit messages, ticket titles). Read-only means read-only here too: where your client shows MCP tool annotations, trust
   `readOnlyHint` and `destructiveHint`; otherwise judge by the tool's name and description.
4. **Fill in a source card** for each server from what the probe showed:

   | Field | What it says |
   |---|---|
   | `account` | The signed-in account name, as the server reports it |
   | `lists` | What dated items it lists ("deploys", "time entries") and with which tool |
   | `reaches_back` | The oldest date it returned or accepts ("2026-09-12: refuses older dates") |
   | `cap` | The most items one call returns, if it stopped at a round number with no next page |
   | `read_tools` | The tools you'll use; every one read-only |
   | `notes` | Anything else that changes the numbers (needs an app ID, needs a fuller view) |

5. **Report sign-ins in three groups** before offering anything: connected; needs sign-in (say how in
   your own agent: `/mcp` or the claude.ai connector settings in Claude Code, `codex mcp` in Codex,
   the MCP settings in Cursor or VS Code; if you don't know, say which server needs it); signed in under an account name that
   may not be the user's (show the name and ask whether it's theirs; don't recommend leaving it out).
6. **Propose.** List every candidate with what it would add and what limits it has, from its card:
   "Railway: deploys and failed builds since May (up to 50 per service)". If your question tool caps
   the options (often at four), ask in as many rounds as it takes, or group related services into one
   option, so no candidate ends up only as a mention in the question text. Recommend the ones with
   the most activity. Options are concrete choices only; anything the user must type goes in plain
   chat.
7. **Record.** Add each pick to `sources.extras` with its card:
   `{"name": "railway", "via": "mcp", "server": "railway", "card": {"account": "...", "lists": "deploys
   (list-deployments)", "reaches_back": "2026-05-23", "cap": 50}}`. Next year's run starts from the
   card. A pick that can't be collected stays, with `"uncollectable": "<reason>"`.
8. **Collect** (step 2 of SKILL.md), then add what you learned to the card (a cap you hit, a history
   limit), so next year's run knows it.

### Checks for any server

Each row is a kind of failure any server can have, and what to do about it.

| Kind | How it shows | What to do |
|---|---|---|
| No listing tool | No read tool returns dated items (it can only open one thing you name) | Don't offer the server |
| Reading needs a write | The only way in changes the server's settings (pick an active project) | Ask before changing it, or skip the server |
| History cut short | The service refuses dates before some day, or returns nothing that far back | Where it starts is `coverage.from`; the slide says "since". Suggest an export file for the rest |
| Hidden cap | A call returns a round number (25, 50, 100) and there's no next page | Split the request by month, project or service until it doesn't. If it still caps, set `coverage.capped` and `"at_least": true` on the counts: the slide says "65+" |
| Too much data | A result runs to tens of thousands of characters | Ask for the fewest fields the tool allows; split by time window; keep only date, type, project and minutes per row, and append them to a file under `data/raw/` as you go |
| Outliers | One item over 8 hours, or one day far above the rest | `validate` lists these as questions: ask the user before counting |
| Whose account | The account name doesn't look like the user's | Show the name and ask |
| Missing parameter | The list tool needs an ID you don't have | Look in the user's repos (config files) and the server's other list tools before asking |
| Missing field | The date a count depends on comes back empty | Ask for a fuller view or name the field, then count |
| Archived or closed left out | A list tool skips archived, auto-archived or deleted items unless asked (Linear's `includeArchived`) | Check the tool's parameters for an archived or "include all" flag and set it; old closed work is often the bulk of the year |

`validate` enforces the parts it can: it refuses a draft without `coverage`, warns when
`coverage.capped` has no `at_least` count, and lists outliers as questions for the user.

## Hints per service

Optional notes from earlier runs: they save a probe call and point at known limits. The checks above
apply whether or not a service has a hint, and a server with no hint is just as good a candidate.
Never mention hints to the user. Tool names vary a little between server versions; read the schemas
you have, and adapt.

### Toggl (time tracking)

- Name `toggl`, category `time_tracking`.
- Tools: `toggl_list_workspaces`, `toggl_get_time_entries` (date range, a month per call),
  `toggl_project_summary` and `toggl_workspace_summary` for totals. **Never** `toggl_start_timer` or
  `toggl_stop_timer`.
- Events: one per time entry, with `ts` = start, `minutes`, and `project`. Pre-aggregate to one row
  per day if there are thousands.
- Highlights: hours tracked (hero), billable hours if available, days tracked, longest single entry,
  busiest week.
- Rankings: top projects by hours (`"kind": "projects"`), top clients only if the user approves.
- Fun facts: longest timer, the latest-ending entry, the share of hours on weekends, hours tracked
  compared with commits.
- Watch for: client names. The API refuses dates more than about 3 months back, so coverage starts
  there; a Toggl CSV export in `imports/` covers the whole year. Overnight timers run 13 hours and
  more: `validate` flags anything over 8 hours for the user.

### Supabase (database and backend)

- Name `supabase`, category `database`.
- Tools: `list_migrations` (versions are timestamps, so `2026…` means this year), `list_edge_functions`
  (versions, created and updated dates), `list_branches`, `get_advisors` for issues fixed if the user
  wants. Several projects or environments: see step 2 of Discovery.
- **Never** `apply_migration`, `deploy_edge_function`, `execute_sql`, `create_*`, `run_notebook`, or
  secret and key tools.
- Events: one per migration this year (`type: "migration"`), and one per edge function created this
  year (`type: "function"`).
- Highlights: migrations shipped (hero), edge functions, tables (count only), branches created.
- Fun facts: the busiest migration day, the most-redeployed function (by version count), the
  oldest table still in use.

### Expo / EAS (mobile builds and releases)

- Name `expo`, category `builds`.
- `build_list` needs the app's project ID: it's `extra.eas.projectId` in the app's `app.json` or
  `app.config.*` in the user's repos.
- Tools: `build_list` (platform, status, created date), `workflow_list`, `observe_versions` (app
  versions or OTA updates), `appstore_reviews` and `playstore_reviews` (ratings), plus
  `testflight_crashes` and `playstore_crashes` for counts only. **Never** `build_run`,
  `build_submit`, `build_cancel`, `workflow_run`, `sandbox_*`, `simulator_*`, `automation_*`, or the
  review reply tools.
- Events: one per build (`type: "build"`), including failed ones; the failure count is good joke
  material.
- Highlights: builds (hero), successful versus failed, iOS versus Android split, versions shipped,
  average store rating (if there are reviews).
- Rankings: builds by app (`"kind": "projects"`).
- Fun facts: the build failure streak, the busiest build day, Friday-evening builds.
- Store reviews are other people's words. Count stars; never quote a review. Reviews get
  `"counts_as_activity": false` if you emit them as events.

### Linear or Jira over MCP

- Names `linear` or `jira`, category `issues`. Emit `issues` in the shared shape with `id` and
  `system` set. This replaces the API-key collector, so leave `sources.linear.enabled` (or
  `sources.jira.enabled`) false.
- Linear: `list_issues` with assignee `me`, filtered by updated date this year, paging with the cursor,
  and `includeArchived: true`. Linear auto-archives closed issues after a while, and without the flag
  they drop out: in one test run, 15 of 81 issues.
- Atlassian: `searchJiraIssuesUsingJql` with `assignee = currentUser() AND updated >= "<year>-01-01"`.
  The default view leaves out `resolutiondate`: ask for it by name (`fields` or `responseFields`)
  with only the other fields you need, which also keeps results small.
- Keep `project`, `kind` (issue type), `created`, `closed` and `labels`. Drop titles and descriptions.

### Deploys: Railway, Vercel, Netlify, Fly, Render

- Name after the service, category `deploys`.
- Tools: list projects and services, then list deployments (Railway: `list-projects`,
  `list-services`, `list-deployments`). **Never** redeploy, restart, deploy, accept-deploy, or change
  variables.
- Railway's `list-deployments` returns at most 50 per call with no paging: ask per service and per
  environment, and treat a count of exactly 50 as capped.
- Events: one per deployment. Highlights: deploys (hero), successful share, services.
  Fun facts: Friday deploys, the busiest deploy day, the longest green streak.

### Errors: Sentry, Firebase Crashlytics, Expo observe

- Category `errors`. Count issues resolved this year and crash-free trends if the tools offer them.
- Firebase Crashlytics reads only an active project, and setting one is a settings change
  (`firebase_update_environment`): ask first. Its reports cover about 90 days.
  **Never** update or resolve issues, or create notes. A strong humblebrag ("847 crashes fixed"), but
  check the framing with the user.

### Boards: Trello, Asana, Notion, GitHub Projects

- Category `issues`. Cards or tasks completed by the user this year, emitted as `issues` with
  `system` set. Count only; no titles.

### Calendar: Google Calendar, Outlook (opt-in)

- Name `calendar`, category `calendar`, `"counts_as_activity": false`.
- Count only: meeting hours versus open time on workdays, the meeting-free day count, the busiest
  meeting week. No titles, attendees or locations. Good for the "shipped all this between meetings"
  angle.

### Design: Figma

- The Figma connector opens a file you link to but has no tool that lists files or activity, so it
  can't be a source. Don't offer it.

### Music: Spotify (opt-in)

- Category `music`, `"counts_as_activity": false`. Only if the user wants a coding-soundtrack slide
  and the tools can return listening history. Without history, skip it.

### Any other MCP server

1. Read its read tools' descriptions and pick the one or two that return dated records about the
   user's work.
2. Fetch the year with paging. Count by date, then pick a natural hero number and at most one ranking.
3. Propose the headline number to the user before writing it. If it isn't impressive or funny, it
   doesn't need a slide.

## Sources without an MCP

Ask: "Anything else you'd like counted that we haven't covered?" For each answer, use the first path
that works:

1. **A CLI that's already signed in.** Check with a harmless command first (`eas whoami`,
   `supabase projects list`, `vercel whoami`, `fly auth whoami`). Then use its JSON output, for
   example `eas build:list --json --non-interactive --limit 100`. Read-only subcommands only.
2. **An export file.** Many tools export CSV or JSON (Toggl, Clockify, WakaTime, RescueTime, Harvest,
   App Store Connect, Play Console). Ask the user to drop it in `<workdir>/imports/`, read it, and
   aggregate it. `imports/` is personal data: never commit it.
3. **Numbers the user types.** "I gave 6 conference talks", "mentored 4 juniors". Use
   `"via": "manual"` and only `highlights`; don't invent dates. Honest and often the best slide.
4. **A REST API with a token**, only if the user offers to make one. They put the key in
   `<workdir>/.env` (same secrets rules as the built-ins: never in the config, never echoed). Call it
   with a short script, not by pasting the key into a command line.

Write the result through `wrapped.py validate` like any other extra.

### Make it automatic next year

When a non-MCP source took real work to collect, offer to save it as a drop-in collector in
`<workdir>/collectors/<name>.py` and add `<name>` to `custom_collectors` in the config (see
`source-format.md` and `scripts/dw/contrib/wakatime.py`). If it
would help other people, suggest contributing it to `scripts/dw/contrib/` upstream.
