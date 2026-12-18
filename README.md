# dev-wrapped

Spotify Wrapped for your year in code, built from your real data.

An agent skill that finds where your work lives, pulls the numbers, writes the jokes and hands you a
swipeable slide site plus a LinkedIn-ready carousel. It runs in any coding agent that
supports skills (`SKILL.md`): Claude Code, Codex, Cursor, GitHub Copilot and others.

<p>
  <img src="docs/sample-commits.png" width="260" alt="Sample slide: 544 commits this year">
  <img src="docs/sample-hours.png" width="260" alt="Sample slide: 11 PM is when you ship most">
  <img src="docs/sample-persona.png" width="260" alt="Sample slide: The Midnight Shipper persona card">
</p>

<sub>Slides from sample data.</sub>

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
[references/source-format.md](references/source-format.md), and
[scripts/dw/contrib/wakatime.py](scripts/dw/contrib/wakatime.py) for an example. PRs with new ones
are welcome.

## Slides

Intro, total commits, the never-pushed "director's cut", top projects, top languages, longest streak
on a heatmap of your year, peak shipping hour, biggest commit, PRs and tickets, coding agents, a slide
or two for each extra source, and a dev personality card to finish. Slides without data are left out.

## Install

**Prerequisites**
- Python 3.9 or newer (`python3 --version`; on Windows, `python --version`).
- Windows only: Python has no time zone database, so run `python -m pip install tzdata`.
- Optional, only for the PNG and PDF carousel (about 150 MB):
  `python -m pip install playwright==1.66.0 && python -m playwright install chromium`.

Pick **one** of these. Installing more than one way, or into more than one folder, can show the skill
twice: several agents read each other's skills folders.

**1. `npx skills`** (any agent; needs Node.js). It knows where each agent looks for skills.

```bash
npx skills add randyramig/dev-wrapped -g
```

It asks which agents to install for. To skip the question, name them: `-a codex`, `-a cursor`,
`-a github-copilot`, `-a claude-code` (repeat `-a` for more than one).

**2. git clone** into your agent's personal skills folder. Cloning a release tag keeps updates
deliberate.

| Agent | Folder |
|---|---|
| Codex, Cursor, GitHub Copilot and other agents that read `~/.agents/skills` | `~/.agents/skills/dev-wrapped` |
| Claude Code (Cursor and Copilot read this folder too) | `~/.claude/skills/dev-wrapped` |

macOS and Linux (swap in the folder for your agent):

```bash
git clone --branch v0.3.2 https://github.com/randyramig/dev-wrapped ~/.agents/skills/dev-wrapped
```

Windows (PowerShell):

```powershell
git clone --branch v0.3.2 https://github.com/randyramig/dev-wrapped "$env:USERPROFILE\.agents\skills\dev-wrapped"
```

If Codex doesn't list the skill, clone it into `~/.codex/skills/dev-wrapped` instead. To update
later: `git -C <folder> fetch --tags`, then check out the newer tag.

**3. Claude Code plugin** (Claude Code only; updates when a new version is released)

```text
/plugin marketplace add randyramig/dev-wrapped
/plugin install dev-wrapped@dev-wrapped
```

**Check it works.** Start a new chat after installing: many agents only load skills when a chat or
session starts, so the one you installed from may not see it. If the new chat doesn't either,
restart the agent (in Claude Code, `/reload-skills` also works). Then ask: *"Make my dev wrapped for 2026."* The
skill should say what it's about to look at, run its Preflight (`wrapped.py preflight`) once you say go, and ask you
about what it found.

## Run it without an agent

The scripts are plain Python (3.9+, standard library only):

```bash
python3 scripts/wrapped.py init --dir ~/dev-wrapped/2026   # writes ~/dev-wrapped/2026/dev-wrapped.config.json
# edit the config: enable sources, add your emails and code folders
python3 scripts/wrapped.py all --dir ~/dev-wrapped/2026    # collect, aggregate, render, export
```

You get `~/dev-wrapped/2026/site/index.html` and `~/dev-wrapped/2026/carousel/` (PNGs plus a PDF for a LinkedIn
document post). Without an agent you get the stock jokes. To write your own, run `wrapped.py wrap` to get
`~/dev-wrapped/2026/wrap.md`, edit it (see `references/wrap-format.md` and `references/copywriting.md`),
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

Auth setup for each source is in [references/sources.md](references/sources.md).

## Good to know

- If you use Claude Code: it keeps session logs for 30 days by default. Set
  `"cleanupPeriodDays": 400` in `~/.claude/settings.json` today and next year's wrap gets the whole
  year.
- Copilot has no usage API for individuals, so the wrap only shows what can be measured
  (coding-agent PRs and co-authored commits, or org metrics if you're an org admin).

## License

MIT
