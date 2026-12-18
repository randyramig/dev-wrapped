"""Feedback on the skill itself, filed as a GitHub issue on the skill's repo.

The agent writes the user's feedback (and, with their OK, its own notes on where the skill confused it)
to a Markdown file. `wrapped.py feedback` adds facts about the run that say nothing about the person
(OS, skill version, which kinds of sources were used), checks the text for anything personal, and
shows the full issue. It files it only with `--submit`, which the agent passes after the user says yes:
through `gh` when it's signed in, otherwise as a link the user opens to file it themselves.
"""
import json
import os
import platform
import re
import subprocess
import sys
import urllib.parse
from collections import Counter

from . import discover
from .common import data_dir

FEEDBACK_REPO = "randyramig/dev-wrapped"
DEFAULT_TITLE = "Feedback from a dev-wrapped run"
URL_BODY_MAX = 6000  # browsers and GitHub refuse very long URLs; the rest is cut with a note
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# services anyone might name in feedback: not personal. A source the user named after a server
# ("acme-jira") is still flagged
SERVICES = {"github", "gitlab", "bitbucket", "jira", "linear", "toggl", "wakatime", "railway", "supabase", "expo",
            "vercel", "netlify", "sentry", "firebase", "trello", "asana", "notion", "clockify", "harvest",
            "azure", "azure_devops", "heroku", "render", "fly", "circleci", "codemagic", "atlassian", "figma"}


def _git(*args):
    try:
        r = subprocess.run(["git", "-C", SKILL_ROOT, *args], capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _release():
    """`metadata.version` from SKILL.md's frontmatter. Every install copies SKILL.md, unlike the repo's
    .claude-plugin/plugin.json, which sits outside the skill folder."""
    try:
        with open(os.path.join(SKILL_ROOT, "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return ""
    front = re.match(r"---\s*\n(.*?)\n---", text, re.S)
    meta = re.search(r"^metadata:\s*\n((?:[ \t]+.*\n?)+)", front.group(1) + "\n", re.M) if front else None
    ver = re.search(r"^[ \t]+version:\s*[\"']?([^\"'\s]+)", meta.group(1), re.M) if meta else None
    return ver.group(1) if ver else ""


def _is_own_clone(top):
    """True when the git repo is the skill's own: the skill folder itself, or the repo root that holds
    it at skills/dev-wrapped (a clone of the repo). A folder inside some other repo (a dotfiles repo
    holding ~/.claude, say) must not report that repo's commit."""
    top = os.path.normcase(os.path.realpath(top))
    root = os.path.normcase(os.path.realpath(SKILL_ROOT))
    if top == root:
        return True
    repo = os.path.dirname(os.path.dirname(root))
    if top != repo:
        return False
    try:
        with open(os.path.join(repo, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            return json.load(f).get("name") == "dev-wrapped"
    except (OSError, ValueError, AttributeError):
        return False


def _skill_version():
    """The release from SKILL.md, plus the commit when the skill runs from a git clone of its repo.
    Copied, plugin, `npx skills` and `gh skill` installs have no .git of their own."""
    release = _release()
    top = _git("rev-parse", "--show-toplevel")
    sha = ""
    if top and _is_own_clone(top):
        sha = _git("rev-parse", "--short", "HEAD")
        if sha and _git("status", "--porcelain", "--untracked-files=no"):
            sha += ", modified"
    if release and sha:
        return f"{release} ({sha})"
    return release or sha or "unknown"


def _load(cfg, name):
    try:
        with open(os.path.join(data_dir(cfg), f"{name}.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def run_facts(cfg, agent=None):
    """What kind of run it was, with nothing about the person: no names, folders or numbers."""
    src = cfg.get("sources") or {}
    on = [k for k, v in src.items() if k not in ("extras", "copilot") and isinstance(v, dict) and v.get("enabled")]
    agents = src.get("agents") or {}
    tools = [k for k in ("claude_code", "codex", "copilot_chat") if agents.get(k)]
    # extra sources by how they were read and what they hold, never by name: a source is often named
    # after an MCP server, and that can be an employer's, client's or org's name or initials
    by_via, cats, uncollectable = Counter(), Counter(), 0
    for e in src.get("extras") or []:
        if isinstance(e, dict) and e.get("name") and e.get("enabled", True):
            by_via[str(e.get("via") or "manual").split(":")[0]] += 1
            uncollectable += bool(e.get("uncollectable"))
            cat = _load(cfg, e["name"]).get("category")
            if cat:
                cats[str(cat)] += 1
    extras = [f"{n} {via.upper() if via in ('mcp', 'cli', 'api') else via}" for via, n in by_via.most_common()]
    if extras and cats:
        extras[-1] += f" ({', '.join(f'{n} {c}' for c, n in cats.most_common())})"
    if uncollectable:
        extras.append(f"{uncollectable} uncollectable")
    style = cfg.get("copy_style") or {}
    agent = " ".join(str(agent or "").split())[:80] or "not given"
    return [
        f"- skill version: {_skill_version()}",
        f"- agent: {agent}",
        f"- OS: {platform.system()} {platform.release()}; Python {platform.python_version()}",
        f"- sources: {', '.join(on) or 'none'}",
        f"- AI tool logs read: {', '.join(tools) or 'none'}",
        f"- extra sources: {', '.join(extras) or 'none'}",
        f"- copy: jokes {style.get('jokes', 'not set')}, focus {', '.join(style.get('focus') or []) or 'not set'}",
        f"- returning user: {_returning(cfg)}",
    ]


def _returning(cfg):
    if cfg.get("carried_from"):
        return "yes (earlier year)"
    try:
        with open(os.path.join(data_dir(cfg), "preflight.json"), encoding="utf-8") as f:
            if json.load(f).get("earlier_run"):
                return "yes (rerun of this year)"
    except (OSError, ValueError):
        pass
    return "no"


def personal_terms(cfg):
    """Words that would identify the user or their projects: names, emails, owners, repos, labels."""
    terms = set()
    terms |= {cfg.get("display_name") or ""}
    terms |= set(cfg.get("author_emails") or []) | set(cfg.get("author_names") or [])
    p = cfg.get("privacy") or {}
    terms |= set(p.get("owners") or {}) | {v for v in (p.get("owners") or {}).values()
                                            if v not in ("show", "secret", "hide")}
    terms |= set(p.get("aliases") or {}) | set((p.get("aliases") or {}).values())
    terms |= set((p.get("rename_repos") or {}).values()) | set(p.get("hide_repos") or [])
    terms |= set(cfg.get("projects") or {}) | set(cfg.get("other_accounts") or [])
    for e in (cfg.get("sources") or {}).get("extras") or []:
        if isinstance(e, dict):
            terms |= {e.get("name") or "", e.get("server") or "", (e.get("card") or {}).get("account") or ""}
    for name in ("local_git", "github"):
        for repo in (_load(cfg, name).get("repos") or {}):
            terms |= {repo, repo.split("/")[-1], repo.split("/")[0]}
    login = _load(cfg, "github").get("login")
    terms |= {login or "", os.path.basename(os.path.expanduser("~"))}
    # not personal: the skill's own name, Intake's starting project name, and well-known services
    generic = {"dev-wrapped", "dev_wrapped", "personal"} | SERVICES
    out = {}
    for t in terms:
        t = str(t).strip().strip("/")
        if len(t) >= 3 and not t.startswith("*") and t.lower() not in generic:
            out.setdefault(t.lower(), t)  # one entry per spelling (ZAPAPP, ZapApp)
    return set(out.values())


def problems(cfg, text):
    """Personal things found in the issue text. Any of them blocks `--submit`."""
    found = []
    for m in EMAIL_RE.finditer(text):
        found.append(f"an email address ({m.group(0)})")
    low = text.lower()
    for t in sorted(personal_terms(cfg), key=str.lower):
        if re.search(r"(?<!\w)" + re.escape(t.lower()) + r"(?!\w)", low):  # also inside "acme-jira"
            found.append(f"'{t}' (a name, owner, repo or account from this wrap)")
    return found


def build_issue(cfg, notes, agent=None):
    lines = notes.strip().splitlines()
    title = DEFAULT_TITLE
    if lines and lines[0].startswith("# "):
        title, lines = lines[0][2:].strip() or DEFAULT_TITLE, lines[1:]
    body = "\n".join(lines).strip() + "\n\n### About the run\n\n" + "\n".join(run_facts(cfg, agent)) + "\n"
    return title, body


def new_issue_url(title, body):
    if len(body) > URL_BODY_MAX:
        body = body[:URL_BODY_MAX] + "\n\n(cut short to fit in a link)"
    q = urllib.parse.urlencode({"title": title, "body": body})
    return f"https://github.com/{FEEDBACK_REPO}/issues/new?{q}"


def run(cfg, notes_path, submit=False, allow_personal=False, link_only=False, agent=None):
    """link_only: print the link for the user to file it themselves, even when gh is signed in."""
    with open(notes_path, encoding="utf-8-sig") as f:  # -sig: Windows editors add a byte-order mark
        notes = f.read()
    if not notes.strip():
        sys.exit(f"{notes_path} is empty: write the user's feedback there first.")
    title, body = build_issue(cfg, notes, agent)
    review = os.path.join(cfg["_workdir"], "review")
    os.makedirs(review, exist_ok=True)
    preview = os.path.join(review, "feedback.md")
    with open(preview, "w", encoding="utf-8") as f:
        f.write(f"# {title}\n\n{body}")

    print(f"Issue for {FEEDBACK_REPO} (also in {preview}):\n")
    print(f"# {title}\n\n{body}")
    found = problems(cfg, title + "\n" + body)
    if found:
        print("Personal details found; take them out (unless the user typed them and wants them in):")
        print("\n".join(f"- {x}" for x in found))
    if not submit:
        print("\nNot filed. Show the user the whole issue above; file it only after they say yes "
              "(`feedback --submit`).")
        return
    if found and not allow_personal and not link_only:
        sys.exit("Not filed: personal details are still in the text (listed above). Edit the notes and run "
                 "it again, or pass --allow-personal if the user put them there and wants them in "
                 "(--link prints a link to file it yourself, with a warning).")
    if found and link_only and not allow_personal:
        print("\nWarning: the text still has the personal details listed above. The link files nothing by "
              "itself; take them out on the GitHub page before submitting, unless the user wants them in.")
    gh = {} if link_only else discover.gh_status()
    if gh.get("signed_in"):
        r = subprocess.run(["gh", "issue", "create", "--repo", FEEDBACK_REPO, "--title", title,
                            "--body-file", preview_body(preview, body)], capture_output=True, text=True)
        if r.returncode == 0:
            print(f"\nFiled: {r.stdout.strip()}")
            return
        print(f"\ngh couldn't file it ({r.stderr.strip()[:200]}).")
    print("\nOpen this link to file it yourself (GitHub asks you to sign in if needed):\n"
          + new_issue_url(title, body))


def preview_body(preview, body):
    """gh reads the body from a file; write just the body next to the preview."""
    path = os.path.splitext(preview)[0] + "-body.md"
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    return path
