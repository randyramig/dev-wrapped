"""Turn wrapped.json, plus the copy (wrap.md, or copy.json from v0.1), into a self-contained index.html."""
import json
import os
from datetime import date

from . import wrapmd
from .common import data_dir, log

WRAP_MD = "wrap.md"
SKILL_LINK = "github.com/randyramig/dev-wrapped"
WJ = "\u2060"  # word joiner: no line break here (wrap.md writes it as &wj;)
WBR = "\u200b"  # zero-width space: a line may break here (wrap.md writes it as &wbr;)

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "..", "..", "assets", "template.html")
COPILOT_SLIDE_MIN = 10  # fewer Copilot coding-agent PRs than this get no slide of their own


def _fmt(n):
    if n is None:
        return "0"
    n = float(n)
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= div * 10 or (suf != "K" and abs(n) >= div):
            return f"{n / div:.1f}".rstrip("0").rstrip(".") + suf
    return f"{int(n):,}"


def _hour(h):
    if h is None:
        return "?"
    return f"{(h % 12) or 12} {'AM' if h < 12 else 'PM'}"


def _nice_date(iso):
    if not iso:
        return ""
    d = date.fromisoformat(iso[:10])
    return d.strftime("%B %-d") if os.name != "nt" else d.strftime("%B %d").replace(" 0", " ")


def default_slides(s):
    """Each slide: id, kind, data, and default copy. Claude's copy.json overrides copy by id."""
    c = s["commits"]
    first = s["name"].split()[0]
    slides = [{
        "id": "intro", "kind": "intro",
        "copy": {"title": f"{first}'s {s['year']}, Wrapped",
                 "line": "A year of commits, branches, tickets and agents, counted for real."},
    }]
    if c["total"]:
        line = (f"{_fmt(c['additions'])} lines added, {_fmt(c['deletions'])} deleted, across {c['repos']} repos."
                if c["lines_measured"] else f"Across {c['repos']} repos.")
        slides.append({"id": "commits", "kind": "number", "number": c["total"],
                       "copy": {"title": "commits this year", "line": line,
                                "joke": "Every one of them a work of art. Most of them, anyway."}})
    if c["unpushed"] or s["graveyard"]["local_only_branches"]:
        g = s["graveyard"]
        bits = []
        if g["local_only_branches"]:
            bits.append(f"{g['local_only_branches']} branches that never met a remote")
        if g["stashes"]:
            bits.append(f"{g['stashes']} stashes, lovingly forgotten")
        if g["repos_never_pushed"]:
            n = g['repos_never_pushed']
            bits.append(f"{n} repo{'s' if n != 1 else ''} with no remote at all")
        slides.append({"id": "unpushed", "kind": "number", "number": c["unpushed"],
                       "copy": {"title": "commits never left the laptop",
                                "line": ", ".join(bits).capitalize() + "." if bits else "",
                                "joke": "The director's cut. Not for theatrical release."}})
    if s["top_repos"]:
        slides.append({"id": "repos", "kind": "list",
                       "items": [{"label": r["name"], "value": f"{_fmt(r['commits'])} commits"} for r in s["top_repos"]],
                       "copy": {"title": "Your top projects",
                                "joke": f"{s['top_repos'][0]['name']} was on repeat all year."}})
    if s["top_languages"]:
        slides.append({"id": "languages", "kind": "bars",
                       "items": [{"label": l["name"], "value": l["share"]} for l in s["top_languages"]],
                       "copy": {"title": "Your top genres",
                                "joke": f"{s['top_languages'][0]['name']} was your comfort listen."}})
    if s["active_days"]:
        slides.append({"id": "streak", "kind": "calendar", "number": s["streak"]["days"],
                       "copy": {"title": "day streak",
                                "line": (f"From {_nice_date(s['streak']['start'])} to {_nice_date(s['streak']['end'])}. "
                                         f"{s['active_days']} active days in all."),
                                "joke": (f"Busiest day: {_nice_date(s['busiest_day']['date'])}, "
                                         f"{s['busiest_day']['commits']} commits. What happened?")
                                if s.get("busiest_day") else ""}})
    if s["peak_hour"] is not None and c["total"] >= 20:
        h = s["peak_hour"]
        joke = ("Your bed misses you." if (h >= 22 or h < 5) else
                "Up before the standup. Respect." if h < 9 else
                "Peak focus right after lunch. Bold." if 12 <= h < 15 else "A sensible hour. Suspicious.")
        slides.append({"id": "hours", "kind": "clock", "hours": [s["hours"][str(i)] for i in range(24)],
                       "big": _hour(h),
                       "copy": {"title": "is when you ship most",
                                "line": f"{s['busiest_weekday']}s were your power day." if s["busiest_weekday"] else "",
                                "joke": joke}})
    if s.get("biggest_commit") and s["biggest_commit"]["lines"] >= 200:
        b = s["biggest_commit"]
        slides.append({"id": "biggest", "kind": "number", "number": b["lines"],
                       "copy": {"title": "lines in one commit",
                                "line": f"{b['repo']}, {_nice_date(b['date'])}. {b['files']} file{'s' if b['files'] != 1 else ''}.",
                                "joke": "Small, focused, easy to review. Said no one."}})
    p, t = s["prs"], s["tickets"]
    if p["opened"] or t["closed"]:
        items = []
        if p["opened"]:
            items.append({"label": "pull requests opened", "value": _fmt(p["opened"])})
        if p["merged"]:
            items.append({"label": "merged", "value": _fmt(p["merged"])})
        if p["reviews"] >= 5:  # a handful of reviews reads as a weak stat; let tickets or bugs take the slot
            items.append({"label": "reviews given", "value": _fmt(p["reviews"])})
        if t["closed"]:
            items.append({"label": "tickets closed", "value": _fmt(t["closed"])})
        if t["bugs_closed"]:
            items.append({"label": "bugs squashed", "value": _fmt(t["bugs_closed"])})
        slides.append({"id": "shipping", "kind": "grid", "items": items[:4],
                       "copy": {"title": "Shipped, merged, closed",
                                "joke": "The board never looked so clean."}})
    a = s.get("agent")
    if a:
        names = list(a["by_tool"].keys())
        tools = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        # Prompts and sessions, not tokens: tools count tokens differently (Copilot Chat counts the
        # whole context of every request), so tokens can't be added up or compared across tools.
        since = a.get("since_by_tool") or {}
        if len(names) > 1 and since:
            tools = " and ".join(f"{n} (since {_nice_date(since[n])})" if since.get(n, "")[5:] > "03-01" else n
                                 for n in names)
        line = f"{_fmt(a['sessions'])} sessions with {tools}."
        if len(names) == 1 and a.get("first_session") and a["first_session"][5:] > "03-01":
            line = f"Since {_nice_date(a['first_session'])}: " + line[0].lower() + line[1:]
        if a["top_projects"]:
            line += f" Most of them on {a['top_projects'][0]['name']}."
        slides.append({"id": "agents", "kind": "number", "number": a["prompts"],
                       "copy": {"title": "prompts to coding agents", "line": line,
                                "joke": "Pair programming, except the pair never needs coffee."}})
    cp = s.get("copilot")
    # A handful of agent PRs isn't a highlight; the numbers stay in wrapped.json for the copy.
    if cp and cp["agent_prs"] >= COPILOT_SLIDE_MIN:
        slides.append({"id": "copilot", "kind": "number", "number": cp["agent_prs"],
                       "copy": {"title": "PRs from the Copilot coding agent",
                                "line": f"{cp['agent_prs_merged']} of them merged.",
                                "joke": "Delegation is a leadership skill."}})
    ai = s.get("ai")
    if ai and (ai["skills_written"] or ai["mcp_servers_built"] or ai["mcp_servers_used"] >= 3):
        items = [{"label": "skills written", "value": _fmt(ai["skills_written"])},
                 {"label": "MCP servers built", "value": _fmt(ai["mcp_servers_built"])},
                 {"label": "skill invocations", "value": _fmt(ai["skill_invocations"])},
                 {"label": "MCP servers used", "value": _fmt(ai["mcp_servers_used"])}]
        line = ""
        if ai["top_mcp_servers"]:
            line = f"Most-called MCP server: {ai['top_mcp_servers'][0]['name']}, {_fmt(ai['top_mcp_servers'][0]['calls'])} calls."
        slides.append({"id": "ai", "kind": "grid", "items": items,
                       "copy": {"title": "Your AI toolchain", "line": line,
                                "joke": "Not just using the tools. Building them."
                                if ai["skills_written"] or ai["mcp_servers_built"] else "Fluent in tools."}})
    slides += extra_slides(s)
    per = s["persona"]
    summary = [{"label": "commits", "value": _fmt(c["total"])}]
    if s["top_languages"]:
        summary.append({"label": "top language", "value": s["top_languages"][0]["name"]})
    if s["streak"]["days"]:
        summary.append({"label": "day streak", "value": str(s["streak"]["days"])})
    if a:
        summary.append({"label": "agent hours", "value": _fmt(a["hours"])})
    elif p["merged"]:
        summary.append({"label": "PRs merged", "value": _fmt(p["merged"])})
    slides.append({"id": "persona", "kind": "persona", "items": summary[:4],
                   "copy": {"kicker": f"{first}'s {s['year']} dev personality", "title": per["title"],
                            "line": per["tagline"]}})
    slides.append({"id": "outro", "kind": "outro",
                   "copy": {"title": f"That's a wrap on {s['year']}.",
                            # the link may break after its last slash, never at the hyphen in "dev-wrapped"
                            "line": f"Make yours with dev-wrapped: {_breakable(SKILL_LINK)}"}})
    return slides


def _val(v, unit=None, at_least=False):
    text = _fmt(v) if isinstance(v, (int, float)) and abs(v) >= 1000 else (
        f"{v:g}" if isinstance(v, float) else str(v))
    text += "+" if at_least else ""
    return f"{text} {unit}" if unit else text


def _unit_unless_said(h):
    """The unit, unless the label already says it ("42 days on the clock", not "42 days days on...")."""
    u = h.get("unit")
    return None if not u or u.lower().rstrip("s") in h["label"].lower() else u


def _sentence(text):
    """A fun fact used as default copy reads as a sentence: capital first letter, closing period."""
    t = str(text).strip()
    if not t:
        return t
    t = t[0].upper() + t[1:]
    return t if t[-1] in ".!?)\"'" else t + "."


def _number(v):
    """copy.json numbers may come as "3,021" or "3021": accept both."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    try:
        f = float(str(v).replace(",", "").replace("_", "").strip())
    except ValueError:
        return None
    return int(f) if f.is_integer() else f


def extra_slides(s):
    """Slides for sources added through MCP, CLI, files or drop-in collectors (ids start with x-)."""
    out = []
    for name, x in (s.get("extras") or {}).items():
        hs = x.get("highlights") or []
        hero = next((h for h in hs if h.get("hero")), hs[0] if hs else None)
        rest = [h for h in hs if h is not hero]
        since = ""
        cov = x.get("coverage") or {}
        if cov.get("from") and cov["from"][5:] > "03-01":
            since = f"Since {_nice_date(cov['from'])}. "
        facts = x.get("fun_facts") or []
        if hero:
            # the next two highlights go in the hero's line; the rest wait on an optional stats slide
            line = " ".join(f"{_val(h['value'], _unit_unless_said(h), h.get('at_least'))} {h['label']}."
                            for h in rest[:2])
            out.append({"id": f"x-{name}", "kind": "number", "number": hero["value"],
                        "plus": bool(hero.get("at_least")),
                        "copy": {"title": hero["label"], "line": (since + line).strip(),
                                 "joke": _sentence(facts[0]) if facts else ""}})
            if len(rest) > 2:
                # off by default, so a deck with many extras doesn't run to 25 slides; copy.json turns
                # it on by mentioning its id (copy for it, `order`, or `show`)
                out.append({"id": f"x-{name}-stats", "kind": "grid", "optional": True,
                            # grid numbers are big: the label carries the meaning, so no unit
                            "items": [{"label": h["label"], "value": _val(h["value"], at_least=h.get("at_least"))}
                                      for h in rest[2:6]],
                            "copy": {"title": f"More from {x['label']}",
                                     "joke": _sentence(facts[1]) if len(facts) > 1 else ""}})
        rank = next((r for r in x.get("rankings") or [] if len(r.get("items") or []) >= 2), None)
        if rank:
            out.append({"id": f"x-{name}-{rank['id']}", "kind": "list",
                        "items": [{"label": it["name"], "value": _val(it["value"], it.get("unit"), it.get("at_least"))
                                   if it.get("value") is not None else ""} for it in rank["items"][:5]],
                        "copy": {"title": rank["label"], "joke": "" if hero else (_sentence(facts[0]) if facts else "")}})
    return out


COPY_FIELDS = ("title", "line", "joke", "kicker")
RESERVED = ("skip", "order", "add", "show")
ADD_KINDS = ("number", "grid", "list")


def _items(items):
    return [{"label": str(it.get("label", "")), "value": it.get("value", "")} for it in items or []
            if isinstance(it, dict)]


def apply_copy(slides, custom):
    """Apply copy.json. Per slide id: title, line, joke, kicker; `number` (the big number on number and
    calendar slides), `big` (the clock slide's big text), `items` (replace a list, grid or bars), and
    `hide_items` (labels to drop). Top level: `skip` (ids to drop), `add` (new slides, each with an id,
    a kind of number, grid or list, `after` an existing id, and copy), and `order` (ids in the order
    they should appear, among themselves). Returns the slides and a list of warnings."""
    warn = []
    ids = {sl["id"] for sl in slides}
    for add in custom.get("add") or []:
        if not isinstance(add, dict) or not add.get("id") or add.get("kind", "number") not in ADD_KINDS:
            warn.append(f"add: needs an id and a kind of {', '.join(ADD_KINDS)}: {add}")
            continue
        if add["id"] in ids:
            warn.append(f"add: id {add['id']} already exists")
            continue
        sl = {"id": add["id"], "kind": add.get("kind", "number"), "copy": {}}
        if sl["kind"] == "number":
            sl["number"] = _number(add.get("number", 0)) or 0
        else:
            sl["items"] = _items(add.get("items"))
        custom.setdefault(add["id"], {}).update({k: add[k] for k in COPY_FIELDS if add.get(k)})
        after = add.get("after")
        pos = next((i + 1 for i, x in enumerate(slides) if x["id"] == after), None)
        if after and pos is None:
            warn.append(f"add {add['id']}: no slide {after} to put it after; added before the persona")
        if pos is None:
            pos = next((i for i, x in enumerate(slides) if x["id"] == "persona"), len(slides))
        slides.insert(pos, sl)
        ids.add(sl["id"])

    skip = set(custom.get("skip") or [])
    wanted = set(custom) | set(custom.get("order") or []) | set(custom.get("show") or [])
    skip |= {sl["id"] for sl in slides if sl.get("optional") and sl["id"] not in wanted}
    for x in set(custom.get("show") or []) - ids:
        warn.append(f"show {x}: there's no slide with that id")
    for key in set(custom) - set(RESERVED) - ids:
        warn.append(f"copy for {key}: there's no slide with that id")
    for x in skip - ids:
        warn.append(f"skip {x}: there's no slide with that id")
    slides = [sl for sl in slides if sl["id"] not in skip]

    for sl in slides:
        c = custom.get(sl["id"]) or {}
        sl["copy"].update({k: v for k, v in c.items() if k in COPY_FIELDS and v is not None})
        if "number" in c:
            n = _number(c["number"])
            if n is not None and sl["kind"] in ("number", "calendar"):
                sl["number"] = n
            else:
                warn.append(f"{sl['id']}: number must be a number (like 3021), on a number or calendar slide")
        if "plus" in c and sl["kind"] in ("number", "calendar"):
            sl["plus"] = bool(c["plus"])
        if "big" in c and sl["kind"] == "clock":
            sl["big"] = str(c["big"])
        if "items" in c:
            if "items" in sl:
                sl["items"] = _items(c["items"])
            else:
                warn.append(f"{sl['id']}: this slide has no items to replace")
        if c.get("hide_items") and "items" in sl:
            hide = {h.lower() for h in c["hide_items"]}
            sl["items"] = [it for it in sl["items"] if str(it["label"]).lower() not in hide]

    order = [i for i in custom.get("order") or [] if i in {sl["id"] for sl in slides}]
    if order:
        slots = [i for i, sl in enumerate(slides) if sl["id"] in order]
        by_id = {sl["id"]: sl for sl in slides}
        for slot, sid in zip(slots, order):
            slides[slot] = by_id[sid]
    return slides, warn


def load_stats(cfg):
    with open(os.path.join(data_dir(cfg), "wrapped.json"), encoding="utf-8") as f:
        return json.load(f)


def copy_source(cfg):
    """Where the copy comes from: wrap.md in the working folder, else data/copy.json (v0.1), else none."""
    md = os.path.join(cfg["_workdir"], WRAP_MD)
    if os.path.exists(md):
        return md
    cj = os.path.join(data_dir(cfg), "copy.json")
    return cj if os.path.exists(cj) else None


def deck(cfg, use_copy=True):
    """The slides as they'll render: defaults, with wrap.md (or copy.json) applied. Also returns the
    warnings, the optional slides left off, and the numbers and rows that differ from the data."""
    stats = load_stats(cfg)
    slides, custom, warn = default_slides(stats), {}, []
    path = copy_source(cfg) if use_copy else None
    if path and path.endswith(".md"):
        with open(path, encoding="utf-8") as f:
            custom, warn = wrapmd.parse(f.read(), slides)
        warn = [f"wrap.md: {w}" for w in warn]
    elif path:
        with open(path, encoding="utf-8") as f:
            custom = json.load(f)
    changed = wrapmd.overrides(slides, custom)
    optional = [sl["id"] for sl in slides if sl.get("optional")]
    slides, more = apply_copy(slides, custom)
    warn += [f"{os.path.basename(path) if path else 'copy'}: {w}" for w in more]
    shown = {sl["id"] for sl in slides}
    off = [i for i in optional if i not in shown and i not in (custom.get("skip") or [])]
    return stats, slides, warn, off, changed


def describe(slides):
    """The deck as text, one block per slide, for the user to review in chat."""
    out = []
    for i, sl in enumerate(slides, 1):
        c = sl["copy"]
        if sl["kind"] in ("number", "calendar"):
            big = _fmt(sl.get("number")) + ("+" if sl.get("plus") else "")
        elif sl["kind"] == "clock":
            big = sl.get("big", "")
        elif sl.get("items"):
            big = "; ".join(f"{it['label']}: {it['value']}" for it in sl["items"])
        else:
            big = ""
        head = f"{i}. [{sl['id']}] " + (f"{c['kicker']} / " if c.get("kicker") else "") + (c.get("title") or "")
        out.append(head)
        if big:
            out.append(f"   {'big number' if sl['kind'] in ('number', 'calendar', 'clock') else 'items'}: {big}")
        if c.get("line") and sl["kind"] != "grid":  # grids don't show the line
            out.append(f"   line: {c['line']}")
        if c.get("joke"):
            out.append(f"   joke: {c['joke']}")
    return "\n".join(out)


def _breakable(link):
    head, _, tail = link.rpartition("/")
    return f"{head}/{WBR}{tail.replace('-', '-' + WJ)}" if head else link.replace("-", "-" + WJ)


def _cell(text):
    """Slide text for a chat table: word joiners and no-break spaces read as plain text there."""
    return str(text or "").replace(WJ, "").replace(WBR, "").replace("\u00a0", " ").replace("|", "\\|").replace("\n", " ")


def table(slides):
    """The deck as a markdown table, for Review in chat: what each slide shows, nothing it hides."""
    out = ["| # | Slide | Big number / rows | Title | Line | Joke |", "|---|---|---|---|---|---|"]
    for i, sl in enumerate(slides, 1):
        c, shows = sl["copy"], wrapmd.VISIBLE.get(sl["kind"], ())
        if sl["kind"] in ("number", "calendar"):
            big = _fmt(sl.get("number")) + ("+" if sl.get("plus") else "")
        elif sl["kind"] == "clock":
            big = sl.get("big", "")
        elif sl.get("items"):
            big = "; ".join(f"{it['label']}: {it['value']}" for it in sl["items"])
        else:
            big = ""
        title = (f"{c['kicker']} / " if c.get("kicker") and "kicker" in shows else "") + (c.get("title") or "")
        out.append(f"| {i} | {sl['id']} | {_cell(big)} | {_cell(title)} | "
                   f"{_cell(c.get('line') if 'line' in shows else '')} | "
                   f"{_cell(c.get('joke') if 'joke' in shows else '')} |")
    return "\n".join(out)


def build(cfg):
    stats, slides, warn, _, _ = deck(cfg)
    for w in warn:
        log(w)
    if copy_source(cfg):
        log(f"applied {os.path.basename(copy_source(cfg))}")
    payload = {"name": stats["name"], "year": stats["year"], "calendar": stats["calendar"],
               "theme": cfg.get("theme", {}), "slides": slides,
               "link": cfg.get("share_url") or "github.com/your-handle/dev-wrapped"}
    with open(TEMPLATE, encoding="utf-8") as f:
        html = f.read()
    blob = json.dumps(payload).replace("</", "<\\/")
    html = html.replace("/*__WRAPPED_DATA__*/null", blob)
    html = html.replace("__TITLE__", f"{stats['name']}'s {stats['year']} Wrapped")
    out_dir = os.path.join(cfg["_workdir"], "site")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    log(f"wrote {out} ({len(slides)} slides)")
    return out
