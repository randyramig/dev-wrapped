#!/usr/bin/env python3
"""dev-wrapped: a Spotify Wrapped for your year in code.

The three phases:
  wrapped.py preflight [--dir DIR]           make the working folder if needed, then look around (read-only):
                                             GitHub, local repos, git identities, AI tool logs -> data/preflight.json
  wrapped.py intake    [--dir DIR] [--mcp FILE] [--answers FILE]
                                             print what to ask in Intake (JSON) / merge one round's answers first
  wrapped.py collect   [--dir DIR] [--only github,jira,...]
  wrapped.py validate  [--dir DIR] --file FILE [--name NAME]   store an extra source the agent gathered
  wrapped.py aggregate [--dir DIR]           build data/wrapped.json
  wrapped.py wrap      [--dir DIR] [--refresh | --fresh]
                                             write wrap.md (the deck) / update its data, keeping the text
  wrapped.py render    [--dir DIR] [--check] [--table]
                                             print the deck, build site/index.html; --check measures the text,
                                             --table prints the deck as a markdown table for the chat
  wrapped.py export    [--dir DIR]           render, then build carousel PNGs + PDF
  wrapped.py feedback  [--dir DIR] --file NOTES [--submit]

Also: init, discover, sources, names, slides (print the deck only), all (collect, aggregate, export).
"""
import argparse
import glob
import json
import os
import re
import sys
import traceback
import uuid
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dw import (aggregate, agents, discover, export, extras, feedback, github, intake, local_git,  # noqa: E402
                projects, render, trackers, wrapmd)
from dw.common import CONFIG_NAME, allow_hosts, data_dir, load_config  # noqa: E402

COLLECTORS = {
    "local_git": local_git.collect,
    "github": github.collect,
    "azure_devops": trackers.collect_azure_devops,
    "jira": trackers.collect_jira,
    "linear": trackers.collect_linear,
    "agents": agents.collect,
}

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GITIGNORE = "# dev-wrapped: raw data and secrets stay on your machine\ndata/\nimports/\n.env\n.dev-wrapped.lock\n"
LOCK_NAME = ".dev-wrapped.lock"
LOCK_HOURS = 6  # a lock touched more recently than this means another run is using the folder


def default_year():
    now = datetime.now()
    return now.year if now.month == 12 else now.year - 1


# Each wrap gets its own folder in the user's home: not the skill's folder (shared by every run, maybe
# read-only once installed) and not the current folder (often a repo, where raw data could get committed).
WRAPS_ROOT = os.path.join(os.path.expanduser("~"), "dev-wrapped")
DEFAULT_DIR = os.path.join(WRAPS_ROOT, str(default_year()))


def _lock_path(d):
    return os.path.join(d, LOCK_NAME)


def read_lock(d):
    try:
        with open(_lock_path(d), encoding="utf-8") as f:
            lock = json.load(f)
        age = datetime.now(timezone.utc) - datetime.fromisoformat(lock["touched"])
        return dict(lock, hours_ago=round(age.total_seconds() / 3600, 1))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def touch_lock(d, new_run=False):
    lock = None if new_run else read_lock(d)
    now = datetime.now(timezone.utc).isoformat()
    lock = {"run": (lock or {}).get("run") or uuid.uuid4().hex[:8],
            "started": (lock or {}).get("started") or now, "touched": now}
    with open(_lock_path(d), "w", encoding="utf-8") as f:
        json.dump(lock, f)
    return lock


def _git_repo_above(d):
    d = os.path.abspath(d)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def _year_of(d):
    m = re.search(r"(?:19|20)\d\d", os.path.basename(os.path.abspath(d).rstrip("/\\")))
    return int(m.group(0)) if m else default_year()


def previous_configs(d):
    """Configs from earlier years' wraps (sibling folders and ~/dev-wrapped), newest
    first. Only earlier years: another run's answers for the same year are not this run's to reuse."""
    here, year = os.path.normcase(os.path.abspath(d)), _year_of(d)
    found = []
    for root in {os.path.dirname(os.path.abspath(d)), WRAPS_ROOT}:
        for p in glob.glob(os.path.join(root, "*", CONFIG_NAME)):
            if os.path.normcase(os.path.dirname(os.path.abspath(p))) == here:
                continue
            try:
                with open(p, encoding="utf-8") as f:
                    y = int(json.load(f).get("year") or 0)
            except (OSError, ValueError, TypeError):
                continue
            if y < year:
                found.append((y, os.path.getmtime(p), p))
    return [p for _, _, p in sorted(found, reverse=True)]


# What a returning user's answers carry into next year: who they are, where their code is, which
# sources, and how each project shows. Not what belonged to one year (commits to exclude).
CARRY = ("display_name", "timezone", "author_emails", "author_names", "share_url", "import_min_files",
         "ai", "projects", "sources", "privacy", "copy_style", "other_accounts", "shown_unknown")


def carry_over(old, year):
    out = {k: old[k] for k in CARRY if k in old}
    if str(old.get("year")) in str(out.get("share_url") or ""):
        out.pop("share_url")  # it named last year's site
    return out


def carried_summary(cfg):
    src = cfg.get("sources") or {}
    on = [k for k, v in src.items() if k != "extras" and isinstance(v, dict) and v.get("enabled")]
    extras = [e.get("name") for e in src.get("extras") or [] if isinstance(e, dict) and e.get("enabled", True)]
    p = cfg.get("privacy") or {}
    lines = [
        f"- name on the slides: {cfg.get('display_name') or '(not set)'}",
        f"- commit emails: {', '.join(cfg.get('author_emails') or []) or '(none)'}",
        f"- code folders: {', '.join((src.get('local_git') or {}).get('roots') or []) or '(found automatically)'}",
        f"- sources: {', '.join(on) or '(none)'}; extras: {', '.join(extras) or '(none)'}",
        f"- how owners show: {', '.join(f'{o} {r}' for o, r in (p.get('owners') or {}).items()) or '(defaults)'}",
        f"- projects: {', '.join(cfg.get('projects') or {}) or '(none)'}",
        f"- hidden: {', '.join(p.get('hide_repos') or []) or '(nothing)'}; aliases: {len(p.get('aliases') or {})}",
        f"- share link: {cfg.get('share_url') or '(ask again)'}",
    ]
    if cfg.get("copy_style"):
        lines.append(f"- copy: {json.dumps(cfg['copy_style'])}")
    return "\n".join(lines)


def cmd_discover(args):
    discover.print_report(wraps=list_wraps(), suggested_dir=free_dir(DEFAULT_DIR))


def free_dir(d):
    """The folder itself if no other run is using it, else the first free `<folder>-2`, `-3`, ..."""
    base, n = os.path.abspath(d), 1
    while True:
        cand = base if n == 1 else f"{base}-{n}"
        lock = read_lock(cand)
        if not (lock and lock["hours_ago"] < LOCK_HOURS):
            return cand
        n += 1


def list_wraps():
    """Earlier wrap folders, so a returning user starts from last time and a busy folder isn't reused."""
    out = []
    for p in sorted(glob.glob(os.path.join(WRAPS_ROOT, "*", CONFIG_NAME))):
        d = os.path.dirname(p)
        lock = read_lock(d)
        try:
            with open(p, encoding="utf-8") as f:
                year = json.load(f).get("year")
        except (OSError, ValueError):
            year = None
        out.append({"dir": d, "year": year,
                    "in_use": bool(lock and lock["hours_ago"] < LOCK_HOURS),
                    "last_active_hours_ago": lock["hours_ago"] if lock else None})
    return out


AGENT_FLAGS = {"Claude Code": "claude_code", "Codex": "codex", "Copilot Chat": "copilot_chat"}


def starting_point(cfg):
    """A first wrap starts from the example, minus what's only there to document the format: its
    sample extras (Toggl, WakaTime) and project, and agent tools whose logs aren't on this machine."""
    cfg.get("sources", {})["extras"] = []
    cfg["projects"] = {}  # Intake fills these in
    found = {log["tool"] for log in discover.ai_logs() if log["readable"]}
    agents_cfg = cfg.get("sources", {}).get("agents")
    if isinstance(agents_cfg, dict):
        for tool, flag in AGENT_FLAGS.items():
            agents_cfg[flag] = tool in found
        agents_cfg["enabled"] = bool(found)


def cmd_init(args):
    d = os.path.abspath(args.dir)
    os.makedirs(d, exist_ok=True)
    lock = read_lock(d)
    if lock and lock["hours_ago"] < LOCK_HOURS and not args.resume:
        sys.exit(f"{d} is in use by another dev-wrapped run (last active {lock['hours_ago']}h ago). "
                 f"Use a new folder, such as {free_dir(d)}, or pass --resume if that run is this one.")
    dest = os.path.join(d, CONFIG_NAME)
    if os.path.exists(dest) and args.fresh:
        with open(dest, encoding="utf-8") as f:
            carried = json.load(f).get("carried_from")
        if carried and not glob.glob(os.path.join(d, "data", "*.json")):
            os.remove(dest)  # the user chose to start fresh rather than keep last year's answers
    if os.path.exists(dest):
        print(f"{dest} already exists: it holds this folder's earlier answers. Review them, don't assume them.")
    else:
        with open(os.path.join(SKILL_ROOT, "config.example.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        prev = [] if args.fresh else previous_configs(d)
        year = _year_of(d)
        if prev:
            with open(prev[0], encoding="utf-8") as f:
                old = json.load(f)
            cfg.update(carry_over(old, year))
            cfg["carried_from"] = prev[0]
        else:
            starting_point(cfg)
        cfg["year"] = year
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        print(f"wrote {dest}")
        if prev:
            print(f"Started from the {old.get('year')} wrap's answers ({prev[0]}). Show the user this summary as "
                  "one question: keep all, review each, or start fresh (`init --fresh`, same folder, before collecting).")
            print(carried_summary(cfg))
    gi = os.path.join(d, ".gitignore")
    if not os.path.exists(gi):
        with open(gi, "w") as f:
            f.write(GITIGNORE)
    repo = _git_repo_above(d)
    if repo:
        print(f"warning: {d} is inside the git repo {repo}. Raw activity data could get committed; "
              f"its .gitignore keeps data/ out, but a folder outside any repo (such as {DEFAULT_DIR}) is safer.")
    touch_lock(d, new_run=not (lock and args.resume))


def save_config(cfg):
    path = os.path.join(cfg["_workdir"], CONFIG_NAME)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in cfg.items() if not k.startswith("_")}, f, indent=2, ensure_ascii=False)


def _read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _placeholder(v):
    return v in intake.PLACEHOLDERS


def cmd_preflight(args):
    """Look around before asking anything: read-only, about a minute."""
    import contextlib
    import io
    d = os.path.abspath(args.dir)
    if not os.path.exists(os.path.join(d, CONFIG_NAME)):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):  # init is a step of preflight here; its output is for v0.1's flow
            cmd_init(args)
        for line in buf.getvalue().splitlines():
            if line.startswith(("warning:", "Started from")):
                print(line.split(" Show the user")[0])
    cfg = load_config(d)
    year = int(cfg["year"])
    # a wrap made here before: the config holds that run's answers, not the example's
    earlier_run = os.path.exists(os.path.join(data_dir(cfg), "wrapped.json"))
    print(f"Working folder: {d} (year {year})" + ("; rerun: this folder has an earlier wrap" if earlier_run else ""))

    ids = [i for i in discover.identities() if i.get("email") or i.get("name")]
    emails = list(dict.fromkeys([i["email"] for i in ids if i.get("email")] +
                                [e for e in cfg.get("author_emails") or [] if not _placeholder(e)]))
    names = list(dict.fromkeys([i["name"] for i in ids if i.get("name")] +
                               [n for n in cfg.get("author_names") or [] if not _placeholder(n)]))
    roots = discover.code_roots()
    lg = (cfg.get("sources") or {}).get("local_git") or {}
    scan = lg.get("roots") or [r["path"] for r in roots]
    repos = discover.repo_rows(scan, emails, names, year, max_depth=int(lg.get("max_depth", 4)))

    gh_state = discover.gh_status()
    gh = {}
    if gh_state.get("signed_in"):
        try:
            login = (gh_state.get("login") or "").lower()
            gh = github.preflight(cfg, [r["repo"] for r in repos if r["owner"] and r["owner"].lower() != login])
        except Exception as e:  # GitHub is one source of several; Intake shows what's missing
            gh = {"error": str(e)[:300]}
    logs = discover.ai_logs()
    folders = discover.ai_folders(year)
    login = gh.get("login") or gh_state.get("login")
    basics = {"name": gh.get("name") or (names[0] if names else None), "emails": emails, "git_names": names,
              "timezone": discover.system_timezone(), "share_link": f"github.com/{login}" if login else None,
              "earlier_wrap": cfg.get("carried_from")}
    pre = {"year": year, "dir": d, "earlier_run": earlier_run, "basics": basics, "gh": gh_state, "github": gh,
           "local": {"roots": [{"path": r["path"], "repos": r["repos"], "owners": r["owners"]} for r in roots]
                     if not lg.get("roots") else [{"path": p, "repos": None, "owners": []} for p in scan],
                     "repos": repos, "wsl_distros": discover.wsl_distros()},
           "identities": ids, "ai_logs": logs, "ai_folders": folders}
    with open(os.path.join(data_dir(cfg), "preflight.json"), "w", encoding="utf-8") as f:
        json.dump(pre, f, indent=1)

    mine = [r for r in repos if r["commits"]]
    if gh.get("login"):
        t = gh.get("totals") or {}
        print(f"GitHub: {gh['login']}: {t.get('totalCommitContributions', 0)} commits on the contribution graph, "
              f"{gh.get('prs_opened') or 0} PRs ({gh.get('prs_merged') or 0} merged), "
              f"{t.get('totalPullRequestReviewContributions', 0)} reviews; {gh.get('repos_created', 0)} repos created, "
              f"{gh.get('stars', 0)} stars, {gh.get('releases', 0)} releases, {gh.get('orgs_contributed_to', 0)} orgs")
    elif gh.get("error"):
        print(f"GitHub: signed in, but the light pass failed: {gh['error']}")
    else:
        print("GitHub: " + ("gh isn't signed in" if gh_state.get("installed") else "gh isn't installed"))
    print(f"Local repos: {len(mine)} with your commits this year ({sum(r['commits'] for r in mine)} commits), "
          f"in {len(pre['local']['roots'])} code folders")
    print(f"Git identities: {', '.join(emails) or 'none set'}")
    since = {}
    for x in logs:  # one line per tool, though its logs may sit in several homes (WSL)
        if x["readable"]:
            since[x["tool"]] = min(since.get(x["tool"], x["oldest"]), x["oldest"])
    readable = [f"{tool} (logs since {d})" for tool, d in since.items()]
    unreadable = sorted({x["tool"] for x in logs if not x["readable"]})
    print(f"AI tool logs: {', '.join(readable) or 'none'}" +
          (f"; found but can't read yet: {', '.join(unreadable)}" if unreadable else ""))
    print(f"Timezone: {basics['timezone'] or 'unknown'}" +
          (f"; starting from the earlier wrap in {os.path.dirname(cfg['carried_from'])}" if cfg.get("carried_from") else ""))
    print("Next: list your attached MCP servers in a JSON file and run `intake --mcp <file>`.")


def cmd_intake(args):
    """What Intake asks about, as JSON for the agent's dialogs; with --answers, merge one round first."""
    cfg = load_config(args.dir)
    pre = _read_json(os.path.join(data_dir(cfg), "preflight.json"))
    if pre is None:
        sys.exit("No data/preflight.json yet. Run `wrapped.py preflight` first.")
    mcp_store = os.path.join(data_dir(cfg), "mcp.json")
    if args.mcp:
        mcp = _read_json(args.mcp)
        if not isinstance(mcp, list):
            sys.exit(f"--mcp {args.mcp}: expected a JSON list of servers")
        with open(mcp_store, "w", encoding="utf-8") as f:
            json.dump(mcp, f, indent=1)
    else:
        mcp = _read_json(mcp_store, [])
    notes = []
    if args.answers:
        answers = _read_json(args.answers)
        if not isinstance(answers, dict) or not set(answers) & {"about", "projects", "removed", "repos", "sources"}:
            sys.exit(f"--answers {args.answers}: expected a JSON object with about, projects/removed, repos or "
                     "sources (references/intake-format.md)")
        cfg, notes = intake.apply_answers(cfg, answers, pre, mcp)
        save_config(cfg)
    out = intake.proposal(cfg, pre, mcp)
    out["notes"] = notes
    print(json.dumps(out, indent=1, ensure_ascii=False))


def cmd_wrap(args):
    cfg = load_config(args.dir)
    stats = render.load_stats(cfg)
    defaults = render.default_slides(stats)
    md = os.path.join(cfg["_workdir"], render.WRAP_MD)
    base_path = os.path.join(data_dir(cfg), "wrap-base.json")
    if os.path.exists(md) and args.refresh:
        with open(md, encoding="utf-8") as f:
            text, report = wrapmd.refresh(f.read(), _read_json(base_path), defaults, stats)
        print("\n".join(f"- {r}" for r in report) or "No data changes for wrap.md.")
    elif os.path.exists(md) and not args.fresh:
        sys.exit(f"{md} already exists. `wrap --refresh` updates its numbers and rows from the data and keeps "
                 "every text line; `wrap --fresh` starts it over from the defaults.")
    else:
        cj = os.path.join(data_dir(cfg), "copy.json")  # a v0.1 wrap's copy, if any
        custom = _read_json(cj, {}) if args.from_copy else {}
        if os.path.exists(cj) and not args.from_copy:
            print("Ignored data/copy.json from an earlier version: its numbers and wording may be out of date "
                  "(`wrap --fresh --from-copy` starts from it anyway).")
        slides, _ = render.apply_copy([dict(sl, copy=dict(sl["copy"])) for sl in defaults], custom)
        text = wrapmd.write(slides, wrapmd.deck_title(stats), {sl["id"] for sl in defaults})
        print(f"wrote {md} ({len(slides)} slides)")
    with open(md, "w", encoding="utf-8") as f:
        f.write(text)
    with open(base_path, "w", encoding="utf-8") as f:
        json.dump(wrapmd.base(defaults, stats), f)


def cmd_collect(args):
    cfg = load_config(args.dir)
    contrib = extras.load_collectors(cfg)
    configured = {e["name"]: e for e in extras.configured_extras(cfg)}
    if args.only:
        wanted = args.only.split(",")
    else:
        wanted = [k for k, v in cfg["sources"].items()
                  if k != "extras" and isinstance(v, dict) and v.get("enabled")]
        wanted += [n for n, e in configured.items() if e["enabled"] and n not in wanted]
    copilot_org = (cfg["sources"].get("copilot") or {}).get("org")
    if copilot_org and "github" not in wanted:
        print("note: Copilot metrics are collected by the github source")
    have = extras.present(cfg)
    results = {}
    for name in wanted:
        extra = configured.get(name, {})
        # An extra gathered by the agent wins over a built-in of the same name (jira or linear over MCP).
        agent_collected = bool(extra) and extra.get("via", "manual") != "contrib"
        if name in COLLECTORS and not agent_collected:
            run = lambda n=name: COLLECTORS[n](cfg)  # noqa: E731
        elif name in contrib and not agent_collected:
            allow_hosts(*extras.COLLECTOR_HOSTS.get(name, ()))  # its declared API hosts, now it's enabled
            run = lambda n=name: contrib[n][0](cfg, configured.get(n, {}))  # noqa: E731
        elif extra.get("uncollectable"):
            results[name] = f"picked, can't be collected: {extra['uncollectable']}"
            continue
        elif extra:
            # Gathered by the agent (MCP, CLI, file, manual) and stored with `wrapped.py validate`.
            via = extra.get("via", "manual")
            results[name] = (f"agent-collected ({via}): present, collected {have[name]}" if name in have
                             else f"agent-collected ({via}): missing; gather it and run `wrapped.py validate`")
            continue
        else:
            if name != "copilot":
                results[name] = "unknown source (not built in, no drop-in collector, not in sources.extras)"
            continue
        print(f"> {name}", file=sys.stderr)
        try:
            run()
            gaps = (_read_json(os.path.join(data_dir(cfg), f"{name}.json"), {}) or {}).get("incomplete")
            results[name] = (f"incomplete ({'; '.join(gaps)}): rerun with --only {name}" if gaps else "ok")
        except SystemExit as e:
            results[name] = f"skipped: {e}"
        except Exception as e:  # keep going; one bad source shouldn't sink the wrap
            results[name] = f"failed: {e}"
            if args.verbose:
                traceback.print_exc()
    print(json.dumps(results, indent=1))


def cmd_validate(args):
    if not args.file:
        sys.exit("validate needs --file")
    cfg = load_config(args.dir)
    try:
        dest, summary = extras.ingest(cfg, args.file, args.name)
    except extras.Invalid as e:
        sys.exit(f"not stored, fix these and run validate again:\n{e}")
    except FileNotFoundError:
        sys.exit(f"not stored: no file at {args.file}")
    except ValueError as e:  # json.JSONDecodeError
        sys.exit(f"not stored: {args.file} isn't valid JSON ({e})")
    counts, _, questions = summary.partition("\n")
    print(f"stored {dest} ({counts})" + (f"\n{questions}" if questions else ""))


def cmd_sources(args):
    cfg = load_config(args.dir)
    have = extras.present(cfg)
    contrib = extras.load_collectors(cfg)
    configured = {e["name"]: e for e in extras.configured_extras(cfg)}
    rows = []
    for name in COLLECTORS:
        on = (cfg["sources"].get(name) or {}).get("enabled", False)
        rows.append((name, "built-in", "on" if on else "off", have.get(name, "")))
    for name, (_, path) in contrib.items():
        e = configured.get(name)
        where = "collectors/" if os.path.abspath(path).startswith(cfg["_workdir"]) else "contrib/"
        rows.append((name, f"drop-in ({where})",
                     "on" if e and e["enabled"] else "off", have.get(name, "")))
    for name, e in configured.items():
        if name not in contrib and name not in COLLECTORS:
            where = e["via"] + (f":{e['server']}" if e.get("server") else "")
            state = "can't" if e.get("uncollectable") else "on" if e["enabled"] else "off"
            rows.append((name, where, state, have.get(name, "") or e.get("uncollectable", "")))
    listed = {r[0] for r in rows}
    for name, when in have.items():
        if name not in listed:
            rows.append((name, "data file only", "-", when))
    w = max(len(r[0]) for r in rows) + 2
    print(f"{'source'.ljust(w)}{'kind'.ljust(28)}{'enabled'.ljust(9)}collected")
    for r in rows:
        print(f"{r[0].ljust(w)}{r[1].ljust(28)}{r[2].ljust(9)}{r[3]}")


def cmd_names(args):
    cfg = load_config(args.dir)
    src = aggregate._load_sources(cfg)
    if not src:
        sys.exit("No data collected yet. Run `wrapped.py collect` first.")
    print(projects.report(cfg, src))


def cmd_aggregate(args):
    s = aggregate.build(load_config(args.dir))
    c = s["commits"]
    print(f"{c['total']} commits ({c['unpushed']} unpushed) across {c['repos']} repos; "
          f"top language {s['top_languages'][0]['name'] if s['top_languages'] else 'n/a'}; "
          f"persona: {s['persona']['title']}")


def _print_deck(cfg, as_table=False):
    _, slides, warn, off, changed = render.deck(cfg)
    print(render.table(slides) if as_table else render.describe(slides))
    for w in warn:
        print(f"! {w}")
    for c in changed:
        print(f"~ differs from the data: {c}")
    if off:
        where = "add a section for it in wrap.md" if render.copy_source(cfg) != os.path.join(data_dir(cfg), "copy.json") \
            else "turn on with \"show\": [...] in copy.json"
        print(f"Off by default ({where}): {', '.join(off)}")


def cmd_slides(args):
    cfg = load_config(args.dir)
    _print_deck(cfg, args.table)
    if args.check:
        # the real check, in the browser: renders the site, then measures every line and joke
        render.build(cfg)
        export.build(cfg, check_only=True)


def cmd_render(args):
    cfg = load_config(args.dir)
    _print_deck(cfg, args.table)
    print(f"site: {render.build(cfg)}")
    if args.check:
        export.build(cfg, check_only=True)


def cmd_export(args):
    cfg = load_config(args.dir)
    render.build(cfg)  # export always shows the current copy, so `render` first is optional
    print(export.build(cfg))


def cmd_feedback(args):
    if not args.file:
        sys.exit("feedback: pass --file <notes.md> with the user's feedback")
    feedback.run(load_config(args.dir), args.file, submit=args.submit, allow_personal=args.allow_personal,
                 link_only=args.link, agent=args.agent)


def cmd_all(args):
    cmd_collect(args)
    cmd_aggregate(args)
    cmd_export(args)  # renders first


def main():
    for stream in (sys.stdout, sys.stderr):
        try:  # a console that can't show a character (cp1252 and a word joiner) prints "?", not a crash
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="dev-wrapped")
    ap.add_argument("command", choices=["preflight", "intake", "wrap", "discover", "init", "collect", "validate",
                                        "sources", "names", "aggregate", "slides", "render", "export", "feedback", "all"])
    ap.add_argument("--dir", default=None,
                    help=f"working folder for config, data and output (default: {DEFAULT_DIR}; for preflight, "
                         "the next free one if another run is using it)")
    ap.add_argument("--mcp", help="intake: JSON list of the MCP servers attached to the agent")
    ap.add_argument("--answers", help="intake: JSON file with one round's answers to merge into the config "
                                      "(references/intake-format.md)")
    ap.add_argument("--table", action="store_true", help="render, slides: print the deck as a markdown table")
    ap.add_argument("--refresh", action="store_true",
                    help="wrap: update wrap.md's numbers and rows from the data, keeping every text line")
    ap.add_argument("--resume", action="store_true", help="init: carry on in a folder this run already uses")
    ap.add_argument("--fresh", action="store_true",
                    help="init: ignore earlier years' answers; wrap: start wrap.md over from the defaults")
    ap.add_argument("--only", help="comma-separated sources to collect")
    ap.add_argument("--from-copy", action="store_true",
                    help="wrap: start a new wrap.md from data/copy.json (an earlier version's copy)")
    ap.add_argument("--file", help="validate: JSON file in the source format (references/source-format.md); "
                                   "feedback: Markdown file with the user's feedback")
    ap.add_argument("--submit", action="store_true", help="feedback: file the issue (only after the user says yes)")
    ap.add_argument("--check", action="store_true",
                    help="render, slides: also check every line and joke as laid out (needs Playwright)")
    ap.add_argument("--link", action="store_true",
                    help="feedback --submit: print a link to file it yourself instead of filing through gh")
    ap.add_argument("--allow-personal", action="store_true",
                    help="feedback: file even though it names something from the wrap (the user put it there)")
    ap.add_argument("--agent", help="feedback: the agent running the skill, e.g. 'Codex CLI 0.98'")
    ap.add_argument("--name", help="validate: source name to store it under (default: its 'source' field)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    if args.dir is None:
        args.dir = free_dir(DEFAULT_DIR) if args.command == "preflight" else DEFAULT_DIR
    writes = ("intake", "wrap", "collect", "validate", "aggregate", "render", "export", "all")
    if args.command in writes and os.path.exists(os.path.join(args.dir, CONFIG_NAME)):
        touch_lock(args.dir)  # keeps the folder marked as in use while this run works in it
    globals()[f"cmd_{args.command}"](args)


if __name__ == "__main__":
    main()
