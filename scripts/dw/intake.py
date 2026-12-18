"""Intake: what Preflight found, checked by the user in four rounds of question dialogs.

`proposal()` turns data/preflight.json, the agent's list of attached MCP servers and the config into
what the agent asks about: who the user is, their projects and repos, and which data sources to use.
`apply_answers()` merges one round's answers into the config:

- about    -> `display_name`, `author_emails`, `author_names`, `timezone`, `share_url`
- projects -> `projects` {name: {repos, sources, notes}}; a removed project's repos are hidden
- repos    -> `privacy.hide_repos`, `privacy.rename_repos` (Show as), moves between projects;
              `privacy.owners` is "show" for every owner, since the user has seen every name
- sources  -> `sources.local_git`, `sources.github`, `sources.agents`, `sources.extras`

Rounds can be answered again (Back to Intake): the proposal always starts from the config.
"""
import fnmatch
import re
from collections import OrderedDict

OWN_PROJECT = "Personal"  # the user's own repos start as one project, to rename or split
AGENT_TOOLS = {"Claude Code": "claude_code", "Codex": "codex", "Copilot Chat": "copilot_chat"}
PLACEHOLDERS = ("Your Name", "you@example.com", "github.com/your-handle/dev-wrapped")
ROUNDS = ("about", "projects", "repos", "sources")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def slug(name):
    """A source's name as the config and data/<name>.json spell it: "Google Calendar" -> google-calendar."""
    return re.sub(r"[^a-z0-9_-]+", "-", str(name).strip().lower()).strip("-")[:40] or "source"


def _short(name):
    return name.split("/")[-1]


def _hidden(cfg, repo):
    p = cfg.get("privacy") or {}
    pats = [str(x).lower() for x in p.get("hide_repos") or []]
    owner = repo.split("/")[0] if "/" in repo else None
    low = repo.lower()
    if any(fnmatch.fnmatch(low, x) or fnmatch.fnmatch(_short(low), x) for x in pats):
        return True
    return bool(owner) and ("@" + owner.lower() in pats or (p.get("owners") or {}).get(owner) == "hide")


def _config_project(cfg, repo):
    for name, proj in (cfg.get("projects") or {}).items():
        if isinstance(proj, dict) and any(str(r).lower() == repo.lower() for r in proj.get("repos") or []):
            return name
    return None


def _show_as(cfg, repo):
    p = cfg.get("privacy") or {}
    for k, v in (p.get("rename_repos") or {}).items():
        if k.lower() in (repo.lower(), _short(repo).lower()):
            return v
    owner = repo.split("/")[0] if "/" in repo else None
    rule = (p.get("owners") or {}).get(owner) if owner else None
    if rule and rule not in ("show", "secret", "hide"):
        return rule  # an earlier year's label for everything this owner has ("Secret client app")
    return _short(repo)


def _done(cfg):
    return set(cfg.get("intake_rounds") or [])


def name_options(name, basics, gh):
    """Names to offer for the slides, 2 to 4: the current one, its first word, git names, GitHub's."""
    opts = [name, (name or "").split(" ")[0]] + list(basics.get("git_names") or []) + \
        [basics.get("name"), gh.get("name"), gh.get("login")]
    out = []
    for o in opts:
        o = " ".join(str(o or "").split())
        if o and o not in PLACEHOLDERS and o.lower() not in [x.lower() for x in out]:
            out.append(o)
    return out[:4] if len(out) >= 2 else out + ["Me"][:2 - len(out)]


def _match_extra(m, extras):
    """The existing sources.extras entry an MCP list entry stands for: by name, then by server, then
    by a service name its name contains (globex-linear is linear). Returns the extra's name, or None."""
    name = slug(m.get("name") or "")
    if name in extras:
        return name
    servers = {str(s).lower() for s in m.get("servers") or []}
    for n, e in extras.items():
        if str(e.get("server") or "").lower() in servers and e.get("server"):
            return n
    words = set(re.split(r"[-_ ]+", name)) | {w for s in servers for w in re.split(r"[-_ ]+", s)}
    hits = [n for n in extras if n in words]
    return hits[0] if len(hits) == 1 else None


# ---------------------------------------------------------------- the model

def model(cfg, pre, mcp=None):
    """About, projects, repos and sources: the config's answers where it has them, Preflight's
    guesses where it doesn't."""
    gh = pre.get("github") or {}
    login = (gh.get("login") or "").lower()
    private = {k.lower(): v for k, v in (gh.get("private") or {}).items()}
    basics = pre.get("basics") or {}
    done = _done(cfg)
    # the config's answers count once a round set them, or when they came from an earlier year's
    # wrap; before that it's the example, and Preflight's findings are the better guess
    # (or from an earlier run in this folder: Preflight's earlier_run)
    earlier = bool(cfg.get("carried_from")) or bool(pre.get("earlier_run"))
    trust_about = "about" in done or earlier
    trust_rest = bool(done & {"projects", "repos", "sources"}) or earlier
    trust_src = "sources" in done or earlier  # else the example's switches
    if not trust_rest:  # an example's projects aren't the user's
        cfg = dict(cfg, projects={})

    def pick(key, found, always=False):
        v = cfg.get(key)
        clean = [x for x in v if x not in PLACEHOLDERS] if isinstance(v, list) else (v if v not in PLACEHOLDERS else None)
        if (trust_about or always) and clean:
            return clean
        return found or clean or ([] if isinstance(v, list) else "")

    # the example's name is a placeholder, so any other display_name is one the user chose
    name = pick("display_name", basics.get("name"), always=True)
    about = OrderedDict([
        ("name", name),
        ("name_options", name_options(name, basics, gh)),
        ("year", cfg.get("year") or pre.get("year")),
        ("emails", pick("author_emails", basics.get("emails") or [])),
        ("git_names", pick("author_names", basics.get("git_names") or [])),
        ("github", gh.get("login") or (pre.get("gh") or {}).get("login")),
        ("timezone", pick("timezone", basics.get("timezone"))),
        ("share_link", pick("share_url", basics.get("share_link"))),
        ("other_accounts", cfg.get("other_accounts") or []),
    ])

    # ---- repos: every repo with activity this year, plus any the config names
    ai = {k.lower(): v for k, v in (pre.get("ai_folders") or {}).items()}
    ai_name = {k.lower(): k for k in pre.get("ai_folders") or {}}
    rows, by_name = [], {}

    def add(row):
        rows.append(row)
        by_name[row["repo"].lower()] = row

    for r in (pre.get("local") or {}).get("repos") or []:
        sessions = sum(ai.pop(p.replace("\\", "/").rstrip("/").split("/")[-1].lower(), 0) for p in r.get("paths") or [])
        if r["commits"] or sessions:
            add({"repo": r["repo"], "owner": r.get("owner"), "commits": r["commits"], "ai": sessions, "where": "local"})
    for name, n in sorted((gh.get("repos") or {}).items(), key=lambda kv: -kv[1]):
        if name.lower() not in by_name:
            add({"repo": name, "owner": name.split("/")[0], "commits": n, "ai": 0, "where": "github"})
    for folder, n in sorted(ai.items(), key=lambda kv: -kv[1]):
        if folder not in by_name:
            add({"repo": ai_name[folder], "owner": None, "commits": 0, "ai": n, "where": "ai"})
    for proj in (cfg.get("projects") or {}).values():
        for repo in (proj or {}).get("repos") or []:
            if str(repo).lower() not in by_name:
                add({"repo": repo, "owner": repo.split("/")[0] if "/" in repo else None, "commits": None,
                     "ai": 0, "where": "config"})

    for row in rows:
        repo, owner = row["repo"], row["owner"]
        mine = owner is None or owner.lower() == login
        row["private"] = bool(private.get(repo.lower())) and not mine  # someone else's private repo
        row["show_as"] = _show_as(cfg, repo)
        placed = _config_project(cfg, repo)
        # unknown: an AI-only folder, or someone else's repo the user didn't commit to this year (a
        # clone, or opened once by an AI session). Hidden unless the user picks it.
        # A repo hidden after a round (a removed project's) is listed with these too, so it can be
        # picked back.
        row["unknown"] = not placed and (row["where"] == "ai" or (not mine and not row["commits"])
                                         or (trust_rest and _hidden(cfg, repo)))
        if placed:
            row["project"], row["hide"] = placed, _hidden(cfg, repo)
        elif row["unknown"]:
            row["project"] = ""
            row["hide"] = _hidden(cfg, repo) or not (trust_rest and repo in _shown_unknown(cfg))
        else:
            same = [_config_project(cfg, o["repo"]) for o in rows
                    if o is not row and o["owner"] and owner and o["owner"].lower() == owner.lower()]
            same = [s for s in same if s]
            row["project"] = same[0] if same else (OWN_PROJECT if mine else owner)
            row["hide"] = _hidden(cfg, repo)

    # ---- projects, busiest first
    commits = OrderedDict()
    for row in sorted(rows, key=lambda r: -(r["commits"] or 0)):
        if row["project"]:
            commits.setdefault(row["project"], 0)
            commits[row["project"]] += 0 if row["hide"] else (row["commits"] or 0)
    for name in cfg.get("projects") or {}:
        commits.setdefault(name, 0)
    projects = []
    for name in commits:
        mine = [r for r in rows if r["project"] == name]
        given = ((cfg.get("projects") or {}).get(name) or {}).get("notes") or ""
        shown = [r for r in mine if not r["hide"]]
        bits = [f"{len(shown)} repo{'s' if len(shown) != 1 else ''}, {commits[name]} commits this year"]
        if any(r["private"] for r in shown):
            bits.append("private")
        if mine and all(r["owner"] is None or r["owner"].lower() == login for r in mine):
            bits.append("your own")
        projects.append({"name": name, "notes": given or "; ".join(bits), "notes_given": bool(given),
                         "repos": mine})

    # ---- data sources (the ones worth asking about: readable, signed in, likely useful)
    src = cfg.get("sources") or {}
    sources = [{"key": "local_git", "label": "Local git", "adds": "commits, lines, languages, branches never pushed",
                "use": bool((src.get("local_git") or {}).get("enabled", True)), "projects": []}]
    if gh.get("login"):
        sources.append({"key": "github", "label": f"GitHub ({gh['login']})",
                        "adds": "PRs, reviews, contribution calendar, stars, releases",
                        "use": bool((src.get("github") or {}).get("enabled", True)) if trust_src else True,
                        "projects": []})
    agents = src.get("agents") or {}
    since = {}
    for log in pre.get("ai_logs") or []:
        if log.get("readable") and log["tool"] in AGENT_TOOLS:
            since[log["tool"]] = min(since.get(log["tool"], log.get("oldest") or "?"), log.get("oldest") or "?")
    for tool, first in since.items():
        flag = AGENT_TOOLS[tool]
        sources.append({"key": f"agents.{flag}", "label": f"{tool} logs",
                        "adds": f"sessions, prompts, hours (logs since {first})",
                        "use": bool(agents.get(flag, True)), "projects": []})
    extras = {e.get("name"): e for e in src.get("extras") or [] if isinstance(e, dict) and e.get("name")}
    listed = set()
    for m in mcp or []:
        if not m.get("name"):
            continue
        name = _match_extra(m, extras) or slug(m["name"])
        listed.add(name)
        e = extras.get(name) or {}
        if not m.get("useful") and not e.get("enabled"):
            continue  # Preflight judged it probably not useful: not asked about
        sources.append({"key": f"extra.{name}", "label": m["name"], "via": "mcp", "adds": m.get("adds") or "",
                        "use": bool(e.get("enabled")) if e else True,
                        "projects": e.get("projects") if e else list(m.get("projects") or [])})
    for name, e in extras.items():
        if name not in listed:
            sources.append({"key": f"extra.{name}", "label": name, "via": str(e.get("via") or "manual").split(":")[0],
                            "adds": e.get("adds") or ((e.get("card") or {}).get("lists") or ""),
                            "use": bool(e.get("enabled", True)), "projects": e.get("projects") or []})
    return {"about": about, "projects": projects, "repos": rows, "sources": sources, "done": sorted(done)}


def _shown_unknown(cfg):
    return set(cfg.get("shown_unknown") or [])


def _repo_view(r):
    return {"repo": r["repo"], "commits": r["commits"], "ai_sessions": r["ai"], "private": r["private"],
            "where": r["where"], "show_as": r["show_as"], "hidden": r["hide"]}


def proposal(cfg, pre, mcp=None):
    """What the agent asks about, as plain data: one entry per round."""
    m = model(cfg, pre, mcp)
    return {
        "rounds_done": m["done"],
        "about": m["about"],
        "projects": [{"name": p["name"], "notes": p["notes"], "repos": [_repo_view(r) for r in p["repos"]]}
                     for p in m["projects"]],
        "unknown": [_repo_view(r) for r in m["repos"] if r["unknown"] and not r["project"]],
        "sources": m["sources"],
        "summary": summary(m),
    }


# ---------------------------------------------------------------- answers

def _find(rows, name):
    low = str(name).strip().lower()
    hit = [r for r in rows if r["repo"].lower() == low]
    return hit or [r for r in rows if _short(r["repo"]).lower() == low]


def apply_answers(cfg, answers, pre, mcp=None):
    """Merge one round's answers into the config. Returns (cfg, notes): notes are names it couldn't
    match and things worth a line in the summary."""
    notes = []
    m = model(cfg, pre, mcp)
    rows = m["repos"]
    meta = OrderedDict((p["name"], {"notes": p["notes"] if p["notes_given"] else ""}) for p in m["projects"])
    done = _done(cfg)

    a = answers.get("about")
    if isinstance(a, dict):
        if a.get("name"):
            cfg["display_name"] = a["name"]
        emails = [e for e in m["about"]["emails"] if e not in PLACEHOLDERS]
        found = list(a.get("emails") or []) + [e for acc in a.get("accounts") or [] for e in EMAIL_RE.findall(str(acc))]
        drop = {str(x).strip().lower() for x in a.get("not_mine") or []}
        cfg["author_emails"] = [e for e in dict.fromkeys(emails + found) if e.lower() not in drop]
        cfg["author_names"] = [n for n in dict.fromkeys(m["about"]["git_names"] + list(a.get("names") or []))
                               if n.lower() not in drop]
        for key, cfg_key in (("timezone", "timezone"), ("share_link", "share_url")):
            cfg[cfg_key] = a.get(key) or m["about"][key] or cfg.get(cfg_key)
        others = [str(x) for x in a.get("accounts") or [] if not EMAIL_RE.fullmatch(str(x).strip())]
        cfg["other_accounts"] = list(dict.fromkeys((cfg.get("other_accounts") or []) + others))
        if found:
            notes.append(f"added {', '.join(found)} to your commit emails: run preflight again to count their commits")
        done.add("about")

    if "projects" in answers or "removed" in answers:
        for name in answers.get("removed") or []:
            if name not in meta:
                notes.append(f"no project named {name}")
                continue
            for r in rows:
                if r["project"] == name:
                    r["hide"] = True
            meta.pop(name)
        for p in answers.get("projects") or []:
            was = p.get("was") or p.get("name")
            new = (p.get("name") or was or "").strip()
            if was not in meta:
                notes.append(f"no project named {was}")
                continue
            for r in rows:
                if r["project"] == was:
                    r["project"] = new
            info = {"notes": p.get("notes") or meta[was]["notes"]}
            meta = OrderedDict((new, info) if k == was else (k, v) for k, v in meta.items())  # keeps its place
        done.add("projects")

    rp = answers.get("repos")
    if isinstance(rp, dict):
        for key, hide in (("hide", True), ("show", False)):
            for name in rp.get(key) or []:
                hits = _find(rows, name)
                if not hits:
                    notes.append(f"no repo named {name}")
                for r in hits:
                    r["hide"] = hide
                    if not hide and not r["project"]:
                        r["project"] = OWN_PROJECT if OWN_PROJECT in meta or not meta else next(iter(meta))
        for name, show_as in (rp.get("rename") or {}).items():
            hits = _find(rows, name)
            if not hits:
                notes.append(f"no repo named {name}")
            for r in hits:
                r["show_as"] = str(show_as).strip() or _short(r["repo"])
        for name, proj in (rp.get("move") or {}).items():
            hits = _find(rows, name)
            if not hits:
                notes.append(f"no repo named {name}")
            for r in hits:
                r["project"], r["hide"] = proj, False
                meta.setdefault(proj, {"notes": ""})
        done.add("repos")

    if done & {"projects", "repos"}:
        _commit_projects(cfg, rows, meta)

    s = answers.get("sources")
    if isinstance(s, dict):
        _apply_sources(cfg, s, m, mcp, notes)
        done.add("sources")
    if done & {"projects", "repos", "sources"}:
        _local_roots(cfg, pre, rows)
    cfg["intake_rounds"] = [r for r in ROUNDS if r in done]
    return cfg, notes


def _commit_projects(cfg, rows, meta):
    old = cfg.get("projects") or {}
    projects = OrderedDict()
    for name, info in meta.items():
        repos = [r["repo"] for r in rows if r["project"] == name and not r["hide"]]
        if not repos and not info.get("notes") and name not in old:
            continue
        projects[name] = {"repos": repos, "sources": (old.get(name) or {}).get("sources") or []}
        if info.get("notes"):
            projects[name]["notes"] = info["notes"]
    cfg["projects"] = projects
    cfg.pop("project_kinds", None)  # kinds are gone; projects group the numbers now
    cfg["shown_unknown"] = [r["repo"] for r in rows if r["unknown"] and not r["hide"]]
    priv = cfg.setdefault("privacy", {})
    priv["rename_repos"] = {r["repo"]: r["show_as"] for r in rows
                            if not r["hide"] and r["show_as"] != _short(r["repo"])}
    priv["hide_repos"] = [r["repo"] for r in rows if r["hide"]]
    priv["owners"] = {o: "show" for o in sorted({r["repo"].split("/")[0] for r in rows if "/" in r["repo"]})}


def _extra_name(key, by_name, mcp):
    """An answer's source key as the config's extra name: `extra.globex-linear` is the existing `linear`."""
    name = slug(key.split(".", 1)[-1])
    if name in by_name:
        return name
    for mm in mcp or []:
        if slug(mm.get("name") or "") == name:
            return _match_extra(mm, by_name) or name
    return name


def _apply_sources(cfg, s, m, mcp, notes):
    src = cfg.setdefault("sources", {})
    extras = src.setdefault("extras", [])
    by_name = {e.get("name"): e for e in extras if isinstance(e, dict)}
    agents = src.setdefault("agents", {})
    known = {x["key"]: x for x in m["sources"]}
    choice = {k: True for k in s.get("use") or []}
    choice.update({k: False for k in s.get("skip") or []})
    for key, use in choice.items():
        if key not in known and not key.startswith("extra."):
            notes.append(f"no source {key}")
            continue
        if key == "local_git":
            src.setdefault("local_git", {})["enabled"] = use
        elif key == "github":
            src.setdefault("github", {})["enabled"] = use
        elif key.startswith("agents."):
            agents[key.split(".", 1)[1]] = use
        else:
            name = _extra_name(key, by_name, mcp)
            e = by_name.get(name)
            if e is None:
                info = known.get(key) or {}
                e = {"name": name, "via": info.get("via") or "mcp"}
                server = next((sv for mm in mcp or [] if slug(mm.get("name") or "") == name
                               for sv in mm.get("servers") or []), None)
                if server:
                    e["server"] = server
                if info.get("adds"):
                    e["adds"] = info["adds"]
                extras.append(e)
                by_name[name] = e
            e["enabled"] = use
    for key, plist in (s.get("projects") or {}).items():
        name = _extra_name(key, by_name, mcp)
        if name in by_name:
            by_name[name]["projects"] = list(plist or [])
    if any(k.startswith("agents.") for k in choice):
        agents["enabled"] = any(agents.get(f) for f in AGENT_TOOLS.values())
    # which sources each project's data comes from (an extra with no projects covers them all)
    for pname, proj in (cfg.get("projects") or {}).items():
        proj["sources"] = [e["name"] for e in extras if isinstance(e, dict) and e.get("enabled")
                           and (not e.get("projects") or pname in e["projects"])]


def _local_roots(cfg, pre, rows):
    """The code folders holding a repo the wrap shows (not one with only a cloned SDK in it)."""
    lg = cfg.setdefault("sources", {}).setdefault("local_git", {})
    if not lg.get("enabled", True) or lg.get("roots_set_by_user"):
        return
    shown = {r["repo"].lower() for r in rows if not r["hide"]}
    paths = [p.lower() for r in (pre.get("local") or {}).get("repos") or [] if r["repo"].lower() in shown
             for p in r.get("paths") or []]
    roots = []
    for r in (pre.get("local") or {}).get("roots") or []:
        base = r["path"].lower().rstrip("/\\")
        if any(p == base or p.startswith(base + "\\") or p.startswith(base + "/") for p in paths):
            roots.append(r["path"])
    if roots:
        lg["roots"] = roots


def summary(m):
    """Three lines for the chat."""
    shown = [r for r in m["repos"] if not r["hide"]]
    real = [r["repo"] for r in shown if r["private"] and r["show_as"] == _short(r["repo"])]
    on = [s["label"] for s in m["sources"] if s["use"]]
    lines = [f"{len(shown)} repos shown, {len(m['repos']) - len(shown)} hidden, in "
             f"{len(m['projects'])} projects ({', '.join(p['name'] for p in m['projects'])})",
             f"sources on: {', '.join(on) or 'none'}"]
    if real:
        lines.append(f"someone else's private repos shown by their real name: {', '.join(real)}")
    return "\n".join(lines)
