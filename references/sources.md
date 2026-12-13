# Data sources: what's collected and how to authenticate

Every collector writes `data/<source>.json`. Secrets come from environment variables or `<workdir>/.env`,
or from a command named in the source's `token_command`. They are never read from the config file.
Write `token_command` as a list (`["az", "account", "get-access-token", "--query", "accessToken", "-o", "tsv"]`).
It runs without a shell, so pipes and `&&` don't work there; a plain string is split on spaces.

| Source | Config key | Auth | What it gives the wrap |
|---|---|---|---|
| Local git repos | `local_git` | none | Every commit on every branch and tag (pushed or not), lines added and deleted, languages by file type, local-only branches, stashes, commit-message flags |
| GitHub | `github` | `gh auth token` or `GITHUB_TOKEN` | Commit timestamps and SHAs, contribution calendar, PRs, reviews, issues, repo languages, Copilot coding-agent PRs |
| Azure DevOps | `azure_devops` | `az login` or `AZURE_DEVOPS_PAT` | Commits, PRs you created, work items assigned to you |
| Jira | `jira` | `JIRA_API_TOKEN` (+ `email` for Cloud) | Issues assigned to or reported by you: created, resolved, type |
| Linear | `linear` | `LINEAR_API_KEY` | Issues assigned to you: created, completed, labels |
| Claude Code | `agents` | none (local logs) | Sessions, prompts, tokens, active hours, projects, tools used, models |
| Codex CLI | `agents` | none (local logs) | Sessions, prompts, tokens, projects, tools |
| Copilot Chat (VS Code) | `agents` | none (local logs) | Sessions, prompts, tokens, models, tools and MCP servers used, projects |
| Copilot | `copilot.org` + GitHub token | org admin only | Org metrics, if available |
| Anything else | `extras` | MCP server, CLI, API token, export file, or typed numbers | Whatever the source has: hours, builds, deploys, migrations, tickets. See `mcp-sources.md` |

Commits found in more than one place (local and GitHub, say) are merged by SHA, so nothing is counted twice.

Run `wrapped.py discover` first: it lists code folders (WSL homes included on Windows), git identities,
whether `gh` is signed in, and which AI tools left logs on this machine, with how far back they go.

## Local git

- With no `roots` set, the collector scans the usual code folders (`~/code`, `~/repos`, `~/src`...) in
  every home `discover` finds, WSL included. Set `roots` to scan exactly the folders you list.
- WSL repos are read from Windows through `\\wsl.localhost\<distro>\...`. Nothing in the user's git
  config changes.
- History comes from branches, tags, remote branches and HEAD. Other refs are skipped on purpose: some
  agent tools snapshot every turn as a commit under `refs/agents/*` or `refs/sessions/*`, authored as
  the user, and counting them would inflate the year many times over. `collect` says how many it skipped.

## GitHub

- Easiest: the GitHub CLI. If `gh auth status` succeeds, nothing else is needed.
- Otherwise a classic token with `repo` and `read:user`, or a fine-grained token with read access to
  Contents and Metadata on all repositories. Put it in `.env` as `GITHUB_TOKEN`.
- Private contributions only show in the calendar if the token can see those repos.
- GitHub Enterprise Server: set `"api_url": "https://HOST/api/v3"`; GraphQL is found at `/api/graphql` automatically.

## Fallback API collectors: Azure DevOps, Jira, Linear

The usual path for these trackers is their MCP server (see `mcp-sources.md`), with no token to make.
The collectors below are a fallback for when there's no MCP server and the user asks for one: don't
offer them in the interview.

### Azure DevOps

- With the Azure CLI signed in (`az login`), the collector gets a token itself.
- Or create a PAT at `https://dev.azure.com/<org>/_usersSettings/tokens` with scopes
  Code (Read), Work Items (Read), Project and Team (Read). Save as `AZURE_DEVOPS_PAT`.
- `organization` can be the org name or a full URL (`https://dev.azure.com/org` or an old
  `https://org.visualstudio.com`). Leave `projects` empty to scan all projects.
- Commit matching uses `author_emails`, so list your work address.

### Jira

- Cloud: create an API token at https://id.atlassian.com/manage-profile/security/api-tokens,
  save it as `JIRA_API_TOKEN`, and set `email` in the config.
- Server or Data Center: create a personal access token in your profile; set `"cloud": false`.
- Override the default JQL with `"jql"` if you want, for example, only one project.

### Linear

- Settings → Security & access → Personal API keys. Save it as `LINEAR_API_KEY`.

## Claude Code

- Reads `~/.claude/projects/**/*.jsonl` (or `$CLAUDE_CONFIG_DIR/projects`). Prompts and replies are
  never stored; only counts, timestamps, token usage, tool names and the project folder name.
- Claude Code removes transcripts older than `cleanupPeriodDays` (30 by default). To keep a full year
  for next time, set it higher in `~/.claude/settings.json`, e.g. `{"cleanupPeriodDays": 400}`.
- Logs in WSL homes are read too. Extra folders (another machine's synced logs, say) can be added with
  `claude_code_dirs`.

## Codex CLI

- Reads `~/.codex/sessions/**/*.jsonl` (or `$CODEX_HOME/sessions`).

## Copilot Chat in VS Code

- Reads the chat sessions VS Code keeps per workspace (`<User>/workspaceStorage/*/chatSessions/`, plus
  `globalStorage/emptyWindowChatSessions/`) for VS Code, Insiders and VSCodium. Set
  `copilot_chat_dirs` to other `User` folders, or `"copilot_chat": false` to leave it out.
- Counts requests, prompt and output tokens, the model that answered, tool calls and MCP servers. Never
  the prompt or reply text.
- Prompt tokens include the whole context sent with each request, so they run much higher than Claude
  Code's input tokens, which leave out cache reads. Compare prompts and sessions across tools, not tokens.

## GitHub Copilot on GitHub.com

Honest version: there's no usage API for individual Copilot users.
- The GitHub collector counts pull requests opened by the Copilot coding agent that involve you.
- Commits with a `Co-authored-by: Copilot` trailer are counted from local repos.
- Org owners can set `"copilot": {"org": "name"}` to try the org metrics endpoint
  (needs a token with `manage_billing:copilot` or `read:org`, and Copilot Business or Enterprise).
- If none of that applies, leave Copilot out rather than guessing.

## Adding a source

You don't need to touch the core code:

- **Through the agent** (MCP, CLI, export file, typed numbers): `mcp-sources.md` has the discovery
  steps, the checks for any server and hints per service, and `source-format.md` has the file format and the `wrapped.py validate` step.
- **As a drop-in collector**, so it runs on every `collect`: a `.py` file in `scripts/dw/contrib/` or
  `<workdir>/collectors/` that defines `NAME` and `collect(cfg, src_cfg)`, enabled with an entry in
  `sources.extras`. A file in `<workdir>/collectors/` also has to be listed by file name in the
  top-level `custom_collectors`, since loading it runs its code. A collector that calls an API
  names its hosts in `HOSTS`; any other host is refused. See `scripts/dw/contrib/wakatime.py`.

The aggregator merges `commits`, `prs` and `issues` from every source, and gives each source with
`highlights`, `rankings` or `events` its own slides.
