"""Merge every collected source into data/wrapped.json: the stats the slides are built from."""
import glob
import json
import os
import re
from collections import Counter, defaultdict
from datetime import date, timedelta

from .common import NON_CODE, NOT_SOURCES, data_dir, log, parse_ts
from .projects import Namer, merge_ranked, ordered_sources

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None
    ZoneInfoNotFoundError = Exception


def _timezone(name):
    """The configured zone, or None (system local time) when it can't be loaded.

    Windows Python ships without the IANA database, so ZoneInfo needs the `tzdata` package there.
    """
    if not name or not ZoneInfo:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        log(f"warning: time zone {name!r} not found; using this machine's local time instead. "
            "On Windows, `python -m pip install tzdata` adds the time zone database.")
        return None


def _load_sources(cfg):
    out = {}
    for p in glob.glob(os.path.join(data_dir(cfg), "*.json")):
        name = os.path.splitext(os.path.basename(p))[0]
        if name in NOT_SOURCES:
            continue
        with open(p, encoding="utf-8") as f:
            out[name] = json.load(f)
    return out


EXTRA_KEYS = ("events", "highlights", "rankings", "fun_facts")
_ordered = ordered_sources


def _streak(days_sorted):
    best = (0, None, None)
    run, start, prev = 0, None, None
    for d in days_sorted:
        if prev and d == prev + timedelta(days=1):
            run += 1
        else:
            run, start = 1, d
        if run > best[0]:
            best = (run, start, d)
        prev = d
    return best


def build(cfg):
    src = _load_sources(cfg)
    if not src:
        raise SystemExit("No data collected yet. Run `wrapped.py collect` first.")
    tz = _timezone(cfg.get("timezone"))

    def local(ts):
        dt = parse_ts(ts)
        return dt.astimezone(tz) if (dt and tz) else (dt.astimezone() if dt else None)

    gh = src.get("github", {})
    namer = Namer(cfg, src)

    # ---------------------------------------------------- commits, merged by SHA
    commits = {}
    order = _ordered(src, cfg)
    for sname in order:
        for c in src[sname].get("commits") or []:
            cur = commits.get(c["sha"])
            if cur is None:
                commits[c["sha"]] = dict(c, sources=[sname])
            else:
                cur["sources"].append(sname)
                cur["pushed"] = cur.get("pushed") or c.get("pushed")
                for k, v in c.items():
                    cur.setdefault(k, v)
    excluded = [s.lower() for s in cfg.get("exclude_commits", [])]
    commits = [c for c in commits.values() if not any(c["sha"].lower().startswith(s) for s in excluded)]
    for c in commits:
        c["_dt"] = local(c["ts"])
    commits = [c for c in commits if c["_dt"] and c["_dt"].year == int(cfg["year"])]

    total = len(commits)
    pushed = sum(1 for c in commits if c.get("pushed"))
    unpushed = total - pushed
    # Code imports (a vendored SDK, a repo snapshot, a fresh re-init) add hundreds of files and delete
    # nothing. They still count as commits, but not toward lines, languages or the biggest commit.
    min_files = int(cfg.get("import_min_files", 300))

    def is_import(c):
        return bool(min_files) and not c.get("deletions") and (c.get("files") or 0) >= min_files

    imports = [c for c in commits if is_import(c)]
    for c in imports:
        c["_import"] = True
    adds = sum(c.get("additions") or 0 for c in commits if not c.get("_import"))
    dels = sum(c.get("deletions") or 0 for c in commits if not c.get("_import"))

    # ---------------------------------------------------- repos
    for c in commits:  # one name per project: clones, folders and owner/name forms all agree
        c["repo"] = namer.canonical(c["repo"])
    by_repo = Counter(c["repo"] for c in commits)
    namer.prime([r for r, _ in by_repo.most_common()])
    repo_lines = Counter()
    for c in commits:
        if not c.get("_import"):
            repo_lines[c["repo"]] += (c.get("additions") or 0) + (c.get("deletions") or 0)
    shown_commits, shown_lines, shown_proj = Counter(), Counter(), {}
    groups = defaultdict(lambda: {"commits": 0, "repos": set()})
    for r, n in by_repo.items():
        if not namer.hidden(r):  # several repos can share one label ("Secret client app")
            shown_commits[namer.show(r)] += n
            shown_lines[namer.show(r)] += repo_lines[r]
            k = namer.project(r)
            shown_proj.setdefault(namer.show(r), k)
            if k:
                groups[k]["commits"] += n
                groups[k]["repos"].add(namer.show(r))
    top_repos = [{"name": k, "commits": n, "lines": shown_lines[k], "project": shown_proj.get(k)}
                 for k, n in shown_commits.most_common(5)]

    # ---------------------------------------------------- languages (commit-weighted)
    lang_score = Counter()
    gh_repos = {k.lower(): v for k, v in (gh.get("repos") or {}).items()}
    for repo, n in by_repo.items():
        local_l = Counter()
        for c in commits:
            if c["repo"] == repo and not c.get("_import"):
                local_l.update(c.get("langs") or {})
        shares = local_l or Counter(gh_repos.get(repo.lower(), {}).get("languages", {}))
        tot = sum(shares.values())
        if tot:
            for lang, v in shares.items():
                lang_score[lang] += n * v / tot
    code_langs = Counter({k: v for k, v in lang_score.items() if k not in NON_CODE}) or lang_score
    lt = sum(code_langs.values()) or 1
    top_langs = [{"name": k, "share": round(v / lt * 100, 1)} for k, v in code_langs.most_common(6)]

    # ---------------------------------------------------- time patterns
    days = Counter(c["_dt"].date() for c in commits)
    activity = Counter(days)
    for d, n in (gh.get("calendar") or {}).items():
        dd = date.fromisoformat(d)
        if dd.year == int(cfg["year"]):
            activity[dd] = max(activity[dd], n)
    for s in src.get("agents", {}).get("sessions", []):
        dt = local(s["start"])
        if dt and dt.year == int(cfg["year"]):
            activity[dt.date()] += 0 if activity[dt.date()] else 1
    # extra sources' dated events (time entries, deploys, builds...) count as active days too,
    # without inflating commit counts on the busiest day
    for sname in order:
        d = src[sname]
        if not d.get("counts_as_activity", True):
            continue
        for e in d.get("events") or []:
            dt = local(e.get("ts"))
            if dt and dt.year == int(cfg["year"]):
                activity[dt.date()] += 0 if activity[dt.date()] else 1
    active_days = sorted(d for d, n in activity.items() if n > 0)
    s_len, s_start, s_end = _streak(active_days)
    hours = Counter(c["_dt"].hour for c in commits)
    weekdays = Counter(c["_dt"].strftime("%A") for c in commits)
    months = Counter(c["_dt"].strftime("%B") for c in commits)
    night = sum(n for h, n in hours.items() if h >= 22 or h < 5)
    early = sum(n for h, n in hours.items() if 5 <= h < 8)
    weekend = sum(1 for c in commits if c["_dt"].weekday() >= 5)
    busiest_day = max(days.items(), key=lambda kv: kv[1]) if days else None
    calendar = {d.isoformat(): n for d, n in activity.items()}

    # ---------------------------------------------------- biggest swings
    def code_lines(c):
        langs = c.get("langs") or {}
        return sum(v for k, v in langs.items() if k not in NON_CODE) if langs else 0
    sized = [c for c in commits if c.get("langs") and not c.get("_import") and not namer.hidden(c["repo"])]
    biggest = max(sized, key=code_lines, default=None)
    purge = max(sized, key=lambda c: (c.get("deletions") or 0) - (c.get("additions") or 0), default=None)

    flags = Counter(f for c in commits for f in c.get("flags", []))
    coauthors = Counter()
    for c in commits:
        for ca in c.get("coauthors", []):
            low = ca.lower()
            for tool in ("claude", "copilot", "cursor", "codex", "devin", "gemini", "aider"):
                if tool in low:
                    coauthors[tool.capitalize()] += 1

    lg = src.get("local_git", {})
    branches = lg.get("local_branches", [])
    never_remote = [r for r, m in (lg.get("repos") or {}).items() if not m.get("has_remote") and m.get("commits")]
    oldest_branch = min(branches, key=lambda b: b["last_commit"], default=None)

    # ---------------------------------------------------- PRs, tickets
    prs = [p for s in order for p in src[s].get("prs") or []]
    issues, seen_ids = [], set()
    for s in order:
        for i in src[s].get("issues") or []:
            key = (i.get("system") or s, i.get("id"))
            if i.get("id"):  # the same ticket from an API collector and an MCP export counts once
                if key in seen_ids:
                    continue
                seen_ids.add(key)
            issues.append(dict(i, source=s))
    y = int(cfg["year"])
    # canceled tickets (won't do, duplicate) were touched but are neither closed nor still open
    canceled = sum(1 for i in issues if i.get("canceled"))
    closed = [i for i in issues if i.get("closed") and not i.get("canceled")
              and (local(i["closed"]) or parse_ts("1970-01-01")).year == y]
    bugs = sum(1 for i in closed if (i.get("kind") or "").lower() in ("bug", "defect") or
               "bug" in [l.lower() for l in i.get("labels", [])])
    ticket_sources = sorted({i["source"] for i in issues})
    # tickets split by Intake project (Acme tickets vs Orbit tickets)
    tickets_by_project, closed_ids = defaultdict(Counter), {id(i) for i in closed}
    for i in issues:
        k = namer.project(i["project"]) if i.get("project") and not namer.hidden(i["project"]) else None
        if k:
            tickets_by_project[k]["touched"] += 1
            tickets_by_project[k]["closed"] += id(i) in closed_ids
            tickets_by_project[k][f"closed_in_{i['source']}"] += id(i) in closed_ids

    # ---------------------------------------------------- agents
    sessions = src.get("agents", {}).get("sessions", [])
    agent = None
    if sessions:
        per_tool = defaultdict(lambda: Counter())
        proj_minutes, tools, models, ahours = Counter(), Counter(), Counter(), Counter()
        proj_group = {}
        for s in sessions:
            t = per_tool[s["tool"]]
            t["sessions"] += 1
            t["prompts"] += s["prompts"]
            t["tokens"] += s["tokens_in"] + s["tokens_out"]
            t["cache_read"] += s["tokens_cache_read"]
            t["minutes"] += s["active_minutes"]
            if s.get("project") and not namer.hidden(s["project"]):
                proj_minutes[namer.show(s["project"])] += s["active_minutes"]
                proj_group.setdefault(namer.show(s["project"]), namer.project(s["project"]))
            tools.update(s.get("tools", {}))
            models.update(s.get("models", {}))
            ahours.update({int(k): v for k, v in s.get("hours", {}).items()})
        since_by_tool = {}
        for s in sessions:  # each tool's logs reach back a different distance
            since_by_tool[s["tool"]] = min(since_by_tool.get(s["tool"], s["start"]), s["start"])
        longest = max(sessions, key=lambda s: s["active_minutes"])
        agent = {
            "sessions": len(sessions),
            "prompts": sum(t["prompts"] for t in per_tool.values()),
            "tokens": sum(t["tokens"] for t in per_tool.values()),
            "cache_read_tokens": sum(t["cache_read"] for t in per_tool.values()),
            "hours": round(sum(t["minutes"] for t in per_tool.values()) / 60, 1),
            "by_tool": {k: {kk: round(vv, 1) for kk, vv in v.items()} for k, v in per_tool.items()},
            "top_projects": [{"name": k, "hours": round(v / 60, 1), "project": proj_group.get(k)}
                             for k, v in proj_minutes.most_common(5)],
            "top_tools": [{"name": k, "uses": v} for k, v in tools.most_common(5)],
            "models": [{"name": k, "turns": v} for k, v in models.most_common(4)],
            "peak_hour": ahours.most_common(1)[0][0] if ahours else None,
            "first_session": min(s["start"] for s in sessions)[:10],
            "since_by_tool": {k: v[:10] for k, v in since_by_tool.items()},
            "longest_session": {"hours": round(longest["active_minutes"] / 60, 1),
                                "project": namer.show(longest["project"]) if longest.get("project") else None,
                                "date": longest["start"][:10]},
        }
    copilot = None
    if gh.get("copilot_agent_prs") or coauthors.get("Copilot") or gh.get("copilot_metrics"):
        copilot = {"agent_prs": len(gh.get("copilot_agent_prs", [])),
                   "agent_prs_merged": sum(1 for p in gh.get("copilot_agent_prs", []) if p["merged"]),
                   "coauthored_commits": coauthors.get("Copilot", 0),
                   "org_metrics_days": len(gh.get("copilot_metrics") or [])}

    stats = {
        "year": y,
        "name": cfg.get("display_name") or gh.get("name") or gh.get("login") or "You",
        "sources": sorted(src.keys()),
        "commits": {"total": total, "pushed": pushed, "unpushed": unpushed,
                    "additions": adds, "deletions": dels, "repos": len(by_repo),
                    "lines_measured": bool(adds or dels),
                    "imports_skipped": {"commits": len(imports),
                                        "lines": sum(c.get("additions") or 0 for c in imports)}},
        "top_repos": top_repos,
        "top_languages": top_langs,
        "language_count": len([k for k in code_langs if code_langs[k] / lt >= 0.01]),
        "calendar": calendar,
        "active_days": len(active_days),
        "streak": {"days": s_len, "start": s_start.isoformat() if s_start else None,
                   "end": s_end.isoformat() if s_end else None},
        "busiest_day": {"date": busiest_day[0].isoformat(), "commits": busiest_day[1]} if busiest_day else None,
        "busiest_month": months.most_common(1)[0][0] if months else None,
        "hours": {str(h): hours.get(h, 0) for h in range(24)},
        "peak_hour": hours.most_common(1)[0][0] if hours else None,
        "weekdays": dict(weekdays),
        "busiest_weekday": weekdays.most_common(1)[0][0] if weekdays else None,
        "night_commits": night, "early_commits": early, "weekend_commits": weekend,
        "biggest_commit": {"repo": namer.show(biggest["repo"]), "lines": code_lines(biggest),
                           "additions": biggest.get("additions"), "deletions": biggest.get("deletions"),
                           "files": biggest.get("files"), "date": biggest["_dt"].date().isoformat()}
        if biggest else None,
        "biggest_purge": {"repo": namer.show(purge["repo"]), "net_deleted":
                          (purge.get("deletions") or 0) - (purge.get("additions") or 0),
                          "date": purge["_dt"].date().isoformat()}
        if purge and (purge.get("deletions") or 0) > (purge.get("additions") or 0) else None,
        "message_flags": dict(flags),
        "graveyard": {"local_only_branches": len(branches), "stashes": len(lg.get("stashes", [])),
                      "repos_never_pushed": len(never_remote),
                      "oldest_branch_date": oldest_branch["last_commit"][:10] if oldest_branch else None},
        "prs": {"opened": len(prs), "merged": sum(1 for p in prs if p.get("merged")),
                "reviews": (gh.get("totals") or {}).get("totalPullRequestReviewContributions", 0)},
        "tickets": {"touched": len(issues), "closed": len(closed), "canceled": canceled, "bugs_closed": bugs,
                    "sources": ticket_sources,
                    "by_project": {k: {n: v for n, v in c.items() if v} for k, c in tickets_by_project.items()}},
        "agent": agent,
        "copilot": copilot,
        "agent_coauthored_commits": dict(coauthors),
        # humblebrag counts from GitHub, for lines and jokes on the existing slides (not slides of their own)
        "github": {k: v for k, v in (gh.get("brag") or {}).items() if k != "private"} or None,
    }
    # commits per Intake project ("440 commits for Acme"): copy material
    stats["projects"] = {k: {"commits": v["commits"], "repos": sorted(v["repos"])}
                         for k, v in sorted(groups.items(), key=lambda kv: -kv[1]["commits"])}
    stats["extras"] = _extras(src, order, cfg, local, namer)
    stats["ai"] = _ai(src, cfg, local, namer)
    stats["persona"] = pick_persona(stats)
    path = os.path.join(data_dir(cfg), "wrapped.json")
    with open(path, "w") as f:
        json.dump(stats, f, indent=1, default=str)
    log(f"wrote {path}")
    return stats


# ---------------------------------------------------------------- AI-native development

def _mcp_server_name(tool):
    """mcp__claude_ai_Google_Drive__search -> Google_Drive; mcp__plugin_x_y__z -> x_y."""
    server = tool.split("__")[1] if tool.count("__") >= 2 else tool
    for prefix in ("claude_ai_", "plugin_"):
        if server.startswith(prefix):
            server = server[len(prefix):]
    return server


ENV_SUFFIX = re.compile(r"-(production|prod|staging|stage|development|dev|local|test)$")


def _mcp_key(name):
    """One key per service, whatever each tool calls it: 'supabase-production', 'Supabase' and
    'supabase_staging' -> 'supabase'; 'mcpToggl' and 'mcp-toggl' -> 'toggl'."""
    k = re.sub(r"[\s_]+", "-", name.strip().lower())
    k = re.sub(r"^mcp-?", "", k)
    k = re.sub(r"(-mcp)?(-server)?$", "", k)
    return ENV_SUFFIX.sub("", k) or name.lower()


def _merge_mcp(by_name):
    """Group call counts by service. A prefixed name ('work-linear', 'acme-atlassian') joins the plain
    one ('linear', 'atlassian') when both appear. Returns [(display name, calls)], busiest first."""
    groups = {}
    for name, n in by_name.items():
        groups.setdefault(_mcp_key(name), Counter())[name] += n
    for key in sorted(groups, key=len, reverse=True):
        last = key.rsplit("-", 1)[-1]
        if "-" in key and last in groups and last != key:
            groups[last].update(groups.pop(key))
    merged = [(names.most_common(1)[0][0], sum(names.values())) for names in groups.values()]
    return sorted(merged, key=lambda kv: -kv[1])


def _ai(src, cfg, local, namer):
    """Skills written, MCP servers built, skills invoked, MCP servers used."""
    y = int(cfg["year"])
    ai_cfg = cfg.get("ai") or {}
    not_mine = {n.lower() for n in ai_cfg.get("not_my_skills", [])}
    lg, ag = src.get("local_git", {}), src.get("agents", {})

    written = set()
    for repo, meta in (lg.get("repos") or {}).items():
        if not namer.hidden(repo):
            written.update(meta.get("skills_changed") or [])
    installed = ag.get("installed_skills") or []
    for sk in installed:
        if sk.get("origin") == "personal" and (sk.get("modified") or "")[:4] == str(y):
            written.add(sk["name"])
    written = sorted(w for w in written if w.lower() not in not_mine)

    mcp_built = sorted({namer.show(r) for r, m in (lg.get("repos") or {}).items()
                       if m.get("mcp_server") and m.get("commits") and not namer.hidden(r)})

    skill_names = {sk["name"].lower() for sk in installed}
    invoked, servers, mcp_calls = Counter(), Counter(), 0
    for sess in ag.get("sessions") or []:
        dt = local(sess.get("start"))
        if not dt or dt.year != y:
            continue
        invoked.update(sess.get("skills") or {})
        for cmd, n in (sess.get("commands") or {}).items():
            if cmd.split(":")[-1].lower() in skill_names:  # skip built-ins like /clear
                invoked[cmd] += n
        for tool, n in (sess.get("tools") or {}).items():
            if tool.startswith("mcp__"):
                servers[_mcp_server_name(tool)] += n
                mcp_calls += n
    if not (written or mcp_built or invoked or servers):
        return None
    servers = _merge_mcp(servers)
    return {
        "skills_written": len(written), "skill_names": written,
        "mcp_servers_built": len(mcp_built), "mcp_built_names": mcp_built,
        "skill_invocations": sum(invoked.values()),
        "top_skills": [{"name": k, "uses": v} for k, v in invoked.most_common(5)],
        "mcp_servers_used": len(servers), "mcp_calls": mcp_calls,
        "top_mcp_servers": [{"name": k, "calls": v} for k, v in servers[:5]],
        "since": min((x["start"] for x in ag.get("sessions") or [] if x.get("start")), default=None),
    }


# ---------------------------------------------------------------- extra sources

def _extras(src, order, cfg, local, namer):
    """Per extra source: what the slides and the copy step need. Ranking names go through privacy rules."""
    y = int(cfg["year"])
    out = {}
    for name in order:
        d = src[name]
        if not any(d.get(k) for k in EXTRA_KEYS):
            continue
        evs = []
        for e in d.get("events") or []:
            dt = local(e.get("ts"))
            if dt and dt.year == y:
                evs.append((dt, e))
        hours = Counter()
        for dt, e in evs:
            hours[dt.hour] += e.get("minutes") or e.get("count") or 1
        rankings = []
        for r in d.get("rankings") or []:
            items = r.get("items") or []
            if r.get("kind") == "projects":
                items = merge_ranked([dict(it, name=namer.show(it["name"], unmatched="secret"),
                                           project=namer.project(it["name"])) for it in items
                                      if not namer.hidden(it["name"])])
            rankings.append(dict(r, items=items))
        months = Counter(dt.strftime("%B") for dt, _ in evs)
        # events that name a project, split by Intake project
        by_project = defaultdict(Counter)
        for dt, e in evs:
            k = namer.project(e["project"]) if e.get("project") and not namer.hidden(e["project"]) else None
            if k:
                by_project[k]["events"] += e.get("count") or 1
                by_project[k]["weekend_events"] += (e.get("count") or 1) if dt.weekday() >= 5 else 0
                by_project[k]["minutes"] += e.get("minutes") or 0
        out[name] = {
            "label": d.get("label") or name,
            "category": d.get("category", "other"),
            "via": d.get("via"),
            "coverage": d.get("coverage") or ({"from": min(dt for dt, _ in evs).date().isoformat(),
                                                "to": max(dt for dt, _ in evs).date().isoformat()} if evs else None),
            "highlights": d.get("highlights") or [],
            "rankings": rankings,
            "fun_facts": d.get("fun_facts") or [],
            "event_count": sum(e.get("count") or 1 for _, e in evs),
            "event_minutes": sum(e.get("minutes") or 0 for _, e in evs),
            "active_days": len({dt.date() for dt, _ in evs}),
            "peak_hour": hours.most_common(1)[0][0] if hours else None,
            "busiest_month": months.most_common(1)[0][0] if months else None,
            "weekend_events": sum(1 for dt, _ in evs if dt.weekday() >= 5),
            "friday_events": sum(1 for dt, _ in evs if dt.weekday() == 4),
            "by_project": {k: dict(v) for k, v in by_project.items()},
        }
    return out


# ---------------------------------------------------------------- personas

PERSONAS = [
    ("midnight", "The Midnight Shipper", "Does their best work while the rest of the world is asleep."),
    ("weekend", "The Weekend Warrior", "Saturdays are just Fridays with better focus."),
    ("local", "The Local Legend", "Some of the best work of the year has an audience of one laptop."),
    ("agent", "The Agent Whisperer", "Writes prompts like other people write code. Then writes the code too."),
    ("polyglot", "The Polyglot", "Thinks in several languages and dreams in stack traces."),
    ("streak", "The Streak Machine", "Showed up. Then showed up again. And again."),
    ("starter", "The Serial Starter", "Never met a new repo it didn't like."),
    ("early", "The Dawn Deployer", "Ships before the coffee finishes brewing."),
    ("release", "The Release Machine", "Builds, deploys, migrations. If it can ship, it shipped."),
    ("steady", "The Steady Shipper", "Consistent, reliable, and quietly prolific."),
]


def pick_persona(s):
    total = s["commits"]["total"] or 1
    ex = (s.get("extras") or {}).values()
    releases = sum(e["event_count"] for e in ex if e["category"] in ("deploys", "builds", "database"))
    tracked_hours = sum(e["event_minutes"] for e in ex if e["category"] == "time_tracking") / 60
    score = {
        "midnight": s["night_commits"] / total * 2.5,
        "weekend": s["weekend_commits"] / total * 2.2,
        "local": s["commits"]["unpushed"] / total * 2.5 + min(s["graveyard"]["local_only_branches"], 20) / 40,
        "agent": min((s["agent"] or {}).get("hours", 0) / 200, 1.2),
        "polyglot": max(0, s["language_count"] - 3) / 5,
        "streak": min(s["streak"]["days"] / 45, 1.2),
        "starter": max(0, s["commits"]["repos"] - 8) / 20,
        "early": s["early_commits"] / total * 3,
        "release": min(releases / 150, 1.2),
        "steady": 0.35 + min(tracked_hours / 4000, 0.4),
    }
    ranked = sorted(score.items(), key=lambda kv: -kv[1])
    key = ranked[0][0]
    p = next(x for x in PERSONAS if x[0] == key)
    return {"key": key, "title": p[1], "tagline": p[2],
            "runner_up": next(x[1] for x in PERSONAS if x[0] == ranked[1][0]),
            # the top three, for the agent to offer as choices in Review
            "options": [{"key": k, "title": x[1], "tagline": x[2], "score": round(v, 2)}
                        for k, v in ranked[:3] for x in PERSONAS if x[0] == k],
            "scores": {k: round(v, 2) for k, v in ranked}}
