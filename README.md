# dev-wrapped

Spotify Wrapped for your year in code, built from your real data.

An agent skill that finds where your work lives, pulls the numbers, writes the jokes and hands you a
swipeable slide site plus a LinkedIn-ready carousel. It runs in any coding agent that
supports skills (`SKILL.md`): Claude Code, Codex, GitHub Copilot, Cursor, OpenCode, Pi, Kilo Code and others.

<p>
  <img src="docs/sample-commits.png" width="260" alt="Sample slide: 544 commits this year">
  <img src="docs/sample-hours.png" width="260" alt="Sample slide: 11 PM is when you ship most">
  <img src="docs/sample-persona.png" width="260" alt="Sample slide: The Midnight Shipper persona card">
</p>

<sub>Slides from sample data.</sub>

## Install

Tell your coding agent:

> Install https://github.com/randyramig/dev-wrapped

That works in Claude Code, Codex, GitHub Copilot (VS Code and CLI), Cursor, OpenCode, Pi, Kilo Code
and other agents that read `SKILL.md` skills. You need Python 3.9 or newer. When it's done, start a
new chat and say *"Make my dev wrapped."*

### Steps for the agent doing the install

If you're an AI agent asked to install this skill, follow these steps, and show the user each command
before you run it. `~` is the user's home folder (`%USERPROFILE%` on Windows).

1. **Pick the skills folder for the agent you are.**

   | You are | Install to | To load it after installing |
   |---|---|---|
   | Claude Code | `~/.claude/skills/dev-wrapped` | Picked up live; `/reload-skills` if it doesn't show |
   | GitHub Copilot (VS Code or CLI) | `~/.copilot/skills/dev-wrapped` | VS Code: a new chat. CLI: `/skills reload` |
   | Codex | `~/.agents/skills/dev-wrapped` | Picked up automatically; else restart Codex |
   | Cursor | `~/.agents/skills/dev-wrapped` | Restart Cursor |
   | OpenCode | `~/.agents/skills/dev-wrapped` | A new session |
   | Pi | `~/.agents/skills/dev-wrapped` | `/reload` |
   | Kilo Code | `~/.agents/skills/dev-wrapped` | `/reload` |
   | Any other agent | `~/.agents/skills/dev-wrapped`, or the personal skills folder your docs name | As your docs say |

2. **Look for a copy that's already installed.** Check for `dev-wrapped/SKILL.md` in `~/.claude/skills`,
   `~/.copilot/skills`, `~/.agents/skills`, `~/.codex/skills`, `~/.cursor/skills`,
   `~/.config/opencode/skills`, `~/.pi/agent/skills` and `~/.kilo/skills`.
   - In the folder from step 1: step 3 replaces it with this release.
   - Anywhere else: stop and tell the user where it is. Many agents read each other's skills folders,
     so a second copy shows the skill twice. Let them choose: keep that copy, or remove it first.

3. **Copy the release's `skills/dev-wrapped` folder into place, whole.** It must be named exactly
   `dev-wrapped` and keep its `scripts/`, `assets/` and `references/`: `SKILL.md` alone won't run.
   Set `dest` to the folder from step 1, without `/dev-wrapped`.

   bash or zsh (macOS, Linux, Git Bash on Windows):

   ```bash
   dest="$HOME/.agents/skills"
   tmp="$(mktemp -d)"
   git -c advice.detachedHead=false clone --quiet --depth 1 --branch v0.4.0 https://github.com/randyramig/dev-wrapped "$tmp/repo"
   mkdir -p "$dest" && rm -rf "$dest/dev-wrapped" && cp -R "$tmp/repo/skills/dev-wrapped" "$dest/"
   rm -rf "$tmp"
   ```

   PowerShell (Windows):

   ```powershell
   $dest = "$env:USERPROFILE\.agents\skills"
   $tmp = Join-Path $env:TEMP "dev-wrapped-install"
   if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
   git -c advice.detachedHead=false clone --quiet --depth 1 --branch v0.4.0 https://github.com/randyramig/dev-wrapped $tmp
   New-Item -ItemType Directory -Force $dest | Out-Null
   if (Test-Path "$dest\dev-wrapped") { Remove-Item -Recurse -Force "$dest\dev-wrapped" }
   Copy-Item -Recurse "$tmp\skills\dev-wrapped" $dest
   Remove-Item -Recurse -Force $tmp
   ```

   No git? Download https://github.com/randyramig/dev-wrapped/archive/refs/tags/v0.4.0.zip, unzip it,
   and copy the `skills/dev-wrapped` folder inside it (not the outer `dev-wrapped-0.4.0` folder).

4. **Check the install.** `<dest>/dev-wrapped/SKILL.md` exists, and
   `python3 "<dest>/dev-wrapped/scripts/wrapped.py" --help` prints its usage (`python` on Windows).

5. **Check the prerequisites.**
   - Python 3.9 or newer. If it's missing or older, tell the user; don't install Python yourself.
   - Windows only: Python has no time zone database. If
     `python -c "import zoneinfo; zoneinfo.ZoneInfo('UTC')"` fails, ask the user before running
     `python -m pip install tzdata`.
   - Optional, only for the PNG and PDF carousel (about 150 MB):
     `python -m pip install playwright==1.66.0 && python -m playwright install chromium`. Mention it,
     but don't run it: the skill asks when it gets there.

6. **Tell the user** where it's installed and how to load it (the last column of the table), then to
   start a new chat and say *"Make my dev wrapped."*

### Prefer an installer?

Use one route only: installing more than one way, or into more than one folder, shows the skill twice.

- **npx skills** (needs Node.js): `npx skills add randyramig/dev-wrapped -g -a <agent>`, where
  `<agent>` is `claude-code`, `codex`, `github-copilot`, `cursor`, `opencode`, `pi` or `kilo`.
- **GitHub CLI** (2.90 or newer): `gh skill install randyramig/dev-wrapped dev-wrapped@v0.4.0 --agent <agent> --scope user`,
  with the same agent names.
- **Pi:** `pi install git:github.com/randyramig/dev-wrapped@v0.4.0`
- **Claude Code plugin:** `/plugin marketplace add randyramig/dev-wrapped`, then
  `/plugin install dev-wrapped@dev-wrapped`. The skill shows up as `/dev-wrapped:dev-wrapped`.

## How a run goes

Three steps. Your agent says hello, lists what it will look at, and asks you to connect any MCP
servers you want counted before it starts:

1. **Preflight.** Your agent looks around for about a minute, read-only: GitHub (through `gh`, if
   you're signed in), the git repos in your usual code folders (WSL too), your git identities, the MCP
   servers attached to the agent (names only), AI coding tool logs (counts and timestamps, never
   prompt text), and last year's wrap.
2. **Intake.** Four quick rounds of questions about what it found: who you are (and any other
   accounts to count), your projects (keep, rename or remove), which repos show and under what name,
   and which data sources to use.
3. **Generate, review, edit.** It collects the data and writes the deck, jokes included, then shows it
   to you as a table in chat with three dev personalities to pick from. Ask for changes ("spicier",
   "drop the streak slide"), or go back to Intake, until you approve. Then you get the site and the
   carousel.

## What it counts

| Source | What you get |
|---|---|
| Local git repos | Every commit on every branch, including the ones that never got pushed. Lines changed, languages, abandoned branches, stashes, and how many commits say "wip" |
| GitHub | Commits, contribution calendar, PRs, reviews, issues, Copilot coding-agent PRs |
| Claude Code | Sessions, prompts, tokens, hours, favourite projects and tools |
| Codex CLI | Sessions, prompts, tokens, projects |
| Copilot Chat (VS Code) | Sessions, prompts, models, MCP tools used |

Commits that show up in several places are merged by SHA, so nothing is counted twice.

## Bring any data source

Your year isn't only in git. Your agent looks at the MCP servers you already have connected, asks
about the ones with something to say about your year, and collects the ones you keep:

- **Toggl**: hours tracked, top projects, the timer you forgot to stop
- **Expo / EAS**: builds, failed builds, store releases, app ratings
- **Supabase**: migrations shipped, edge functions
- **Railway, Vercel, Netlify**: deploys (and how many went out on a Friday)
- **Linear, Jira, Azure DevOps, Trello** over MCP, with no API token to create
- **Sentry, Crashlytics**: crashes fixed

No MCP for it? Your agent can use a CLI you're already signed in to, an export file, or numbers you type
in ("gave 6 talks"). Jira, Linear and Azure DevOps also have API collectors as a fallback, if you'd
rather create a token. Each source gets its own slides. It only ever calls read-only
tools, and only counts and dates are kept.

Sources you want collected the same way every year can be drop-in Python collectors. See
[source-format.md](skills/dev-wrapped/references/source-format.md), and
[wakatime.py](skills/dev-wrapped/scripts/dw/contrib/wakatime.py) for an example. PRs with new ones
are welcome.

## Slides

Intro, total commits, the never-pushed "director's cut", top projects, top languages, longest streak
on a heatmap of your year, peak shipping hour, biggest commit, PRs and tickets, coding agents, a slide
or two for each extra source, and a dev personality card to finish. Slides without data are left out.

## Run it without an agent

From a clone of this repo; the scripts are plain Python (3.9+, standard library only):

```bash
python3 skills/dev-wrapped/scripts/wrapped.py init --dir ~/dev-wrapped/2026   # writes ~/dev-wrapped/2026/dev-wrapped.config.json
# edit the config: enable sources, add your emails and code folders
python3 skills/dev-wrapped/scripts/wrapped.py all --dir ~/dev-wrapped/2026    # collect, aggregate, render, export
```

You get `~/dev-wrapped/2026/site/index.html` and `~/dev-wrapped/2026/carousel/` (PNGs plus a PDF for a LinkedIn
document post). Without an agent you get the stock jokes. To write your own, run `wrapped.py wrap` to get
`~/dev-wrapped/2026/wrap.md`, edit it (see `skills/dev-wrapped/references/wrap-format.md` and `copywriting.md` next to it),
then `wrapped.py export` again.

## Privacy

- Everything runs on your machine. Nothing is uploaded anywhere, except feedback you choose to send:
  at the end the skill offers to file it as an issue on this repo, shows you the full text first, and
  sends it only after you say yes.
- Network: the scripts only call the APIs of sources you enable (GitHub, Azure DevOps, your Jira site,
  Linear, and bundled collectors such as WakaTime), over https, and refuse any other host. MCP
  servers are called by your agent, with your agent's own permissions, read-only.
- Tokens come from your existing CLI logins or a local `.env`, never the config file. Sign-in
  commands run directly, never through a shell.
- Your own collectors in `<workdir>/collectors/` only run if you list them by name in
  `custom_collectors` in the config.
- From Claude Code, Codex and Copilot Chat logs, only counts, timestamps and token usage are kept, never prompts or replies.
- Commit messages aren't stored unless you turn that on; only flags like "this one says wip" are kept.
- You see every repo in Intake before anything is collected, and set the name each one shows
  under, or hide it. Someone else's private repos are marked, and the agent points out any that still
  show by their real name. A project keeps one name on every slide, whichever source it came from.
- Extra sources go through a validator that refuses emails, tokens and raw text, so only counts,
  dates and names you approve make it onto a slide.
- Each wrap lives in its own folder in your home, `~/dev-wrapped/<year>`, outside any repo, with a
  `.gitignore` that keeps raw data out if you ever put it in one. Next year's wrap starts from this
  year's answers.

Auth setup for each source is in [sources.md](skills/dev-wrapped/references/sources.md).

## Good to know

- If you use Claude Code: it keeps session logs for 30 days by default. Set
  `"cleanupPeriodDays": 400` in `~/.claude/settings.json` today and next year's wrap gets the whole
  year.
- Copilot has no usage API for individuals, so the wrap only shows what can be measured
  (coding-agent PRs and co-authored commits, or org metrics if you're an org admin).

## License

MIT
