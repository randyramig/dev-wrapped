"""Extra data sources: the normalized source-file contract, its validator, and drop-in collectors.

Anything the agent gathers (from an MCP server, a CLI, an export file, or numbers the user typed) is
written through `ingest`, which checks it against the contract in references/source-format.md and
writes data/<name>.json. Python collectors dropped into scripts/dw/contrib/ or <workdir>/collectors/
are found by `load_collectors` and run by `wrapped.py collect` like the built-in ones.
"""
import glob
import importlib.util
import json
import os
import re

from .common import data_dir, in_year, log, parse_ts, write_source

CATEGORIES = ("time_tracking", "deploys", "builds", "database", "issues", "errors",
              "calendar", "music", "reviews", "other")
VIA_KINDS = ("mcp", "cli", "api", "file", "manual", "contrib")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
SECRETISH_RE = re.compile(r"(sk|pk|ghp|gho|ghs|xox[bp]|eyJ)[A-Za-z0-9_\-]{16,}")
MAX_LABEL = 60       # ranking names, highlight labels
MAX_FACT = 160       # fun facts
MAX_EVENTS = 200000

# Built-in source names an extra may not shadow (they have their own collectors and slides).
RESERVED = {"local_git", "github", "azure_devops", "agents", "copilot", "wrapped", "copy"}
# Names that may carry the shared keys collected by the agent instead of an API collector.
SHARED_KEYS = ("commits", "prs", "issues")


class Invalid(Exception):
    pass


def _short(s, limit, where, errors):
    if not isinstance(s, str):
        s = str(s)
    s = s.strip()
    if EMAIL_RE.search(s):
        errors.append(f"{where}: looks like it contains an email address ({s[:40]!r}); remove it")
    if SECRETISH_RE.search(s):
        errors.append(f"{where}: looks like it contains a token or key; remove it")
    if len(s) > limit:
        errors.append(f"{where}: {len(s)} characters; keep it under {limit} (aggregates only, no raw text)")
    return s


def _num(v, where, errors):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        try:
            v = float(v)
        except (TypeError, ValueError):
            errors.append(f"{where}: value must be a number, got {v!r}")
            return None
    return int(v) if float(v).is_integer() else round(float(v), 2)


OUTLIER_MINUTES = 8 * 60  # one item longer than a workday: a timer left running, most likely
CANCELED_STATES = {"canceled", "cancelled", "duplicate", "won't do", "wont do", "won't fix", "wontfix", "rejected"}
# an identifier quoted in a fun fact or label (a migration, a table, a function name) can say what a
# private project does: `anonymous_posting_hardening`, 'add_billing_table'
IDENT_RE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b"      # snake_case
                      r"|(?<!\w)'[^'\s][^']*[^'\s]'(?!\w)"       # 'quoted', not an apostrophe in "didn't"
                      r"|`[^`]{3,}`")
COVERAGE_SLACK_DAYS = 45


def _confirmed(payload, name, cfg):
    """Answers the user already gave to validate's questions, from the draft or the source's entry in
    the config: ["long", "spike:2026-09-20", "coverage"]. Answered questions aren't asked again.
    `confirmed` may sit on the entry itself or inside its `card`; both count."""
    keys = set(payload.get("confirmed") or [])
    for e in (cfg.get("sources", {}).get("extras") or []):
        if isinstance(e, dict) and e.get("name") == name:
            card = e.get("card") if isinstance(e.get("card"), dict) else {}
            keys |= set(e.get("confirmed") or []) | set(card.get("confirmed") or [])
    return {str(k).lower() for k in keys}


def _issue(r):
    """Canceled tickets (won't do, duplicate) count as touched but not closed: `canceled: true`, or a
    `state` the service uses for it. A canceled ticket's close date is dropped."""
    r = dict(r)
    if str(r.get("state") or "").strip().lower() in CANCELED_STATES:
        r["canceled"] = True
    if r.get("canceled"):
        r["canceled"] = True
        r.pop("closed", None)
    return r


def _spike(per_day):
    """(day, count, median) when one day is far above the rest, else None."""
    if len(per_day) < 10:
        return None
    counts = sorted(per_day.values())
    median = counts[len(counts) // 2]
    day, top = max(per_day.items(), key=lambda kv: kv[1])
    if top >= 10 and top > 5 * max(median, 1):
        return day, top, median
    return None


def validate(payload, name, cfg):
    """Return (clean_payload, warnings, questions). Raises Invalid with every problem found.
    `questions` are things only the user can settle (an overnight timer, one wild day) before counting.
    Each names the key that records the answer, so the next run doesn't ask again."""
    errors, warnings, questions = [], [], []
    done = _confirmed(payload if isinstance(payload, dict) else {}, name, cfg)
    from .aggregate import _timezone  # aggregate doesn't import this module, so no cycle
    tz = _timezone(cfg.get("timezone"))

    def day_of(ts):
        dt = parse_ts(ts)
        return str((dt.astimezone(tz) if tz else dt.astimezone()).date())

    def ask(key, text):
        if key.lower() not in done:
            questions.append(f"{text} Once settled, add \"{key}\" to `confirmed` on this source's entry "
                             f"in sources.extras in the config, so it isn't asked again.")
    if not isinstance(payload, dict):
        raise Invalid("top level must be a JSON object")
    if not NAME_RE.match(name):
        errors.append(f"name {name!r}: use lowercase letters, digits, - or _ (max 40)")
    if name in RESERVED:
        errors.append(f"name {name!r} is a built-in source; pick another name (e.g. {name}-mcp)")

    out = {"source": name}
    out["label"] = _short(payload.get("label") or name.replace("_", " ").title(), MAX_LABEL, "label", errors)
    cat = payload.get("category", "other")
    if cat not in CATEGORIES:
        warnings.append(f"category {cat!r} unknown; using 'other' (known: {', '.join(CATEGORIES)})")
        cat = "other"
    out["category"] = cat
    via = str(payload.get("via") or "manual")
    if via.split(":")[0] not in VIA_KINDS:
        errors.append(f"via {via!r}: start with one of {', '.join(VIA_KINDS)} (e.g. 'mcp:mcpToggl')")
    out["via"] = via
    out["counts_as_activity"] = bool(payload.get("counts_as_activity", True))

    # coverage: the dates the data really spans. Services cut history short (a 90-day plan, an API that
    # refuses older dates), and the slides say "since" when it starts late, so it's required.
    cov = payload.get("coverage") or {}
    if not (cov.get("from") and cov.get("to")) and not via.startswith("manual"):
        errors.append("coverage: give 'from' and 'to', the first and last dates the data covers. Ask the "
                      "service for the start of the year; if it refuses or returns nothing that far back, "
                      "'from' is where it starts")
    for k in ("from", "to"):
        if cov.get(k) and not parse_ts(cov[k]):
            errors.append(f"coverage.{k}: not a date ({cov[k]!r})")
    if cov:
        out["coverage"] = {k: str(cov[k])[:10] for k in ("from", "to") if cov.get(k)}
    if cov.get("capped"):
        # a list that stopped at a round number with no next page: the counts are minimums
        out.setdefault("coverage", {})["capped"] = _short(cov["capped"], 120, "coverage.capped", errors)

    # events: dated activity, feeds the calendar and streak
    events, dropped = [], 0
    raw_events = payload.get("events") or []
    if len(raw_events) > MAX_EVENTS:
        errors.append(f"events: {len(raw_events)} rows; pre-aggregate to at most {MAX_EVENTS}")
        raw_events = []
    for i, e in enumerate(raw_events):
        if not isinstance(e, dict) or not parse_ts(e.get("ts")):
            errors.append(f"events[{i}]: needs a parseable 'ts'")
            if len(errors) > 20:
                break
            continue
        if not in_year(cfg, e["ts"]):
            dropped += 1
            continue
        ev = {"ts": e["ts"]}
        if e.get("type"):
            ev["type"] = _short(e["type"], 40, f"events[{i}].type", errors)
        for k in ("minutes", "count"):
            if e.get(k) is not None:
                ev[k] = _num(e[k], f"events[{i}].{k}", errors)
        if e.get("project"):
            ev["project"] = _short(e["project"], MAX_LABEL, f"events[{i}].project", errors)
        events.append(ev)
    if dropped:
        warnings.append(f"events: dropped {dropped} outside {cfg['year']}")
    long_ones = [e for e in events if (e.get("minutes") or 0) > OUTLIER_MINUTES]
    if long_ones:
        worst = max(long_ones, key=lambda e: e["minutes"])
        ask("long", f"{len(long_ones)} item(s) ran over 8 hours (longest {worst['minutes'] / 60:.1f}h, "
                    f"{str(worst['ts'])[:10]}). Left running overnight? Ask whether to count them, "
                    f"cap them at 8 hours, or drop them.")
    per_day = {}
    for e in events:
        day = day_of(e["ts"])  # in the user's timezone, like the calendar
        per_day[day] = per_day.get(day, 0) + (e.get("count") or 1)
    spike = _spike(per_day)
    if spike:
        ask(f"spike:{spike[0]}", f"{spike[0]} has {spike[1]} items against a usual {spike[2]} a day. Real "
                                 f"(a release day) or an import or cleanup that shouldn't count? Ask the user.")
    if events:
        out["events"] = events

    highlights = []
    for i, h in enumerate(payload.get("highlights") or []):
        if not isinstance(h, dict) or "label" not in h or "value" not in h:
            errors.append(f"highlights[{i}]: needs 'label' and 'value'")
            continue
        hv = {"id": str(h.get("id") or f"h{i}"),
              "label": _short(h["label"], MAX_LABEL, f"highlights[{i}].label", errors),
              "value": _num(h["value"], f"highlights[{i}].value", errors)}
        if h.get("unit"):
            hv["unit"] = _short(h["unit"], 20, f"highlights[{i}].unit", errors)
        if h.get("hero"):
            hv["hero"] = True
        if h.get("at_least"):
            hv["at_least"] = True  # shown as "65+": the service capped the list
        highlights.append(hv)
    if sum(1 for h in highlights if h.get("hero")) > 1:
        errors.append("highlights: mark at most one as hero")
    if highlights and not any(h.get("hero") for h in highlights):
        highlights[0]["hero"] = True
        warnings.append(f"highlights: no hero set; using {highlights[0]['label']!r}")
    if highlights:
        out["highlights"] = highlights

    rankings = []
    for i, r in enumerate(payload.get("rankings") or []):
        if not isinstance(r, dict) or not isinstance(r.get("items"), list):
            errors.append(f"rankings[{i}]: needs 'items' (a list)")
            continue
        items = []
        for j, it in enumerate(r["items"][:10]):
            if not isinstance(it, dict) or "name" not in it:
                errors.append(f"rankings[{i}].items[{j}]: needs 'name'")
                continue
            item = {"name": _short(it["name"], MAX_LABEL, f"rankings[{i}].items[{j}].name", errors)}
            if it.get("value") is not None:
                item["value"] = _num(it["value"], f"rankings[{i}].items[{j}].value", errors)
            if it.get("unit"):
                item["unit"] = _short(it["unit"], 20, f"rankings[{i}].items[{j}].unit", errors)
            if it.get("at_least"):
                item["at_least"] = True
            items.append(item)
        rankings.append({"id": str(r.get("id") or f"r{i}"),
                         "label": _short(r.get("label") or "Top items", MAX_LABEL, f"rankings[{i}].label", errors),
                         "kind": r.get("kind") if r.get("kind") in ("projects", "other") else "other",
                         "items": items})
    if rankings:
        out["rankings"] = rankings

    facts = [_short(f, MAX_FACT, f"fun_facts[{i}]", errors) for i, f in enumerate(payload.get("fun_facts") or [])]
    if facts:
        out["fun_facts"] = facts[:12]

    # shared keys: same shapes the built-in collectors write
    for key in SHARED_KEYS:
        rows = payload.get(key)
        if rows is None:
            continue
        if not isinstance(rows, list):
            errors.append(f"{key}: must be a list")
            continue
        need = {"commits": ("sha", "repo", "ts"), "prs": ("ts",), "issues": ("created",)}[key]
        for i, r in enumerate(rows):
            miss = [k for k in need if not (isinstance(r, dict) and r.get(k))]
            if miss:
                errors.append(f"{key}[{i}]: missing {', '.join(miss)}")
                if len(errors) > 20:
                    break
        if key == "issues":
            rows = [_issue(r) if isinstance(r, dict) else r for r in rows]
            n_cancel = sum(1 for r in rows if isinstance(r, dict) and r.get("canceled"))
            if n_cancel:
                warnings.append(f"issues: {n_cancel} canceled (won't do, duplicate); they count as touched, "
                                "not closed and not open")
            per_day = {}
            for r in rows:
                if isinstance(r, dict) and r.get("closed") and not r.get("canceled") and parse_ts(r["closed"]):
                    d = day_of(r["closed"])
                    per_day[d] = per_day.get(d, 0) + 1
            spike = _spike(per_day)
            if spike:
                ask(f"spike:{spike[0]}", f"{spike[0]} has {spike[1]} issues closed against a usual {spike[2]} "
                                         f"a day. A real push, or a bulk cleanup that shouldn't count? Ask the user.")
        out[key] = rows

    if not any(k in out for k in ("events", "highlights", "rankings", "fun_facts") + SHARED_KEYS):
        errors.append("nothing to show: add at least one of highlights, rankings, events, issues, prs, commits")

    # identifiers in free text: fun facts and labels aren't run through the project naming rules
    texts = [(f"fun_facts[{i}]", f) for i, f in enumerate(out.get("fun_facts") or [])]
    texts += [(f"highlights[{i}].label", h["label"]) for i, h in enumerate(highlights)]
    texts += [(f"rankings[{i}].label", r["label"]) for i, r in enumerate(rankings)]
    for where, text in texts:
        hit = IDENT_RE.search(text)
        if hit:
            warnings.append(f"{where} quotes {hit.group(0)!r}: a migration, table or repo name can reveal what "
                            "a private project does, and this text skips the project naming rules. Use a count "
                            "or describe it instead, unless the user has said it can show")

    # coverage against the data: 'from' is the earliest date the service could return (Jan 1 when it
    # reaches back that far), 'to' is the day it was collected (or when the service stopped)
    dated = [parse_ts(e["ts"]) for e in events]
    # issues touched this year may have been created years ago, so only dates inside the year count
    dated += [parse_ts(r[k]) for r in out.get("issues") or [] if isinstance(r, dict)
              for k in ("created", "closed") if r.get(k) and in_year(cfg, r[k])]
    dated = sorted(d for d in dated if d)
    cov_out = out.get("coverage") or {}
    if dated and cov_out.get("from") and cov_out.get("to"):
        from datetime import date, timedelta
        first, last = (date.fromisoformat(day_of(d.isoformat())) for d in (dated[0], dated[-1]))
        c_from, c_to = parse_ts(cov_out["from"]).date(), parse_ts(cov_out["to"]).date()
        one = timedelta(days=1)  # a UTC timestamp can land on the next or previous local day
        if first < c_from - one or last > c_to + one:
            errors.append(f"coverage {c_from}..{c_to} doesn't include the data's own dates ({first}..{last})")
        elif (first - c_from).days > COVERAGE_SLACK_DAYS:
            ask("coverage", f"coverage starts {c_from} but the first item is {first}. Does the service reach "
                            f"back to {c_from} (so nothing happened before {first}), or does its history start "
                            f"later? If later, set coverage.from to where it starts, so the slide says 'since'.")
    if errors:
        raise Invalid("\n".join(errors[:25]) + ("\n..." if len(errors) > 25 else ""))
    if out.get("coverage", {}).get("capped") and not any(h.get("at_least") for h in highlights):
        warnings.append("coverage.capped is set but no highlight has at_least: mark the counts the cap "
                        "affects, so the slide says '65+'")
    return out, warnings, questions


def ingest(cfg, path, name=None):
    """Validate a JSON file the agent wrote and store it as data/<name>.json."""
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)
    name = name or payload.get("source") or os.path.splitext(os.path.basename(path))[0]
    return ingest_payload(cfg, name, payload)


def ingest_payload(cfg, name, payload):
    """Validate an in-memory payload (from a contrib collector, say) and store it."""
    clean, warnings, questions = validate(payload, name, cfg)
    for w in warnings:
        log(f"warning: {w}")
    dest = write_source(cfg, name, clean)
    summary = ", ".join(f"{len(clean[k])} {k}" for k in ("events", "highlights", "rankings") + SHARED_KEYS
                        if clean.get(k))
    if questions:
        summary += "\nAsk the user before writing the copy:\n" + "\n".join(f"- {q}" for q in questions)
    return dest, summary


# ---------------------------------------------------------------- drop-in collectors

COLLECTOR_HOSTS = {}  # name -> API hosts a collector declares in HOSTS; allowed only when it runs


def _collector_files(cfg):
    """Bundled collectors in contrib/ always; the user's own in <workdir>/collectors/ only when the
    config lists them by file name in `custom_collectors`, since loading one runs its code."""
    here = os.path.dirname(os.path.abspath(__file__))
    files = sorted(glob.glob(os.path.join(here, "contrib", "*.py")))
    if cfg:
        wanted = set(cfg.get("custom_collectors") or [])
        d = os.path.join(cfg["_workdir"], "collectors")
        for p in sorted(glob.glob(os.path.join(d, "*.py"))):
            stem = os.path.splitext(os.path.basename(p))[0]
            if stem in wanted:
                files.append(p)
            else:
                log(f"note: not loading {p}: add \"{stem}\" to custom_collectors in the config to run it")
    return files


def load_collectors(cfg=None):
    """{name: (collect_fn, path)} for every collector module with NAME + collect that may load."""
    found = {}
    for p in _collector_files(cfg):
        if os.path.basename(p).startswith("_"):
            continue
        mod_name = f"dw_collector_{os.path.splitext(os.path.basename(p))[0]}"
        try:
            spec = importlib.util.spec_from_file_location(mod_name, p)
            mod = importlib.util.module_from_spec(spec)
            # bundled code, or a file the user listed in custom_collectors themselves
            spec.loader.exec_module(mod)
        except Exception as e:  # a broken personal collector shouldn't stop the wrap
            log(f"warning: could not load collector {p}: {e}")
            continue
        name = getattr(mod, "NAME", None)
        if name and callable(getattr(mod, "collect", None)):
            found[name] = (mod.collect, p)
            COLLECTOR_HOSTS[name] = tuple(getattr(mod, "HOSTS", ()) or ())
    return found


def configured_extras(cfg):
    """The `sources.extras` list from the config, normalized."""
    out = []
    for e in (cfg.get("sources", {}).get("extras") or []):
        if isinstance(e, dict) and e.get("name"):
            out.append(dict(e, via=e.get("via", "manual"), enabled=e.get("enabled", True)))
    return out


def present(cfg):
    """{name: collected_at} for every data/<name>.json except the aggregate outputs."""
    out = {}
    for p in glob.glob(os.path.join(data_dir(cfg), "*.json")):
        name = os.path.splitext(os.path.basename(p))[0]
        if name in ("wrapped", "copy"):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                out[name] = (json.load(f).get("collected_at") or "")[:10]
        except (OSError, ValueError):
            out[name] = "unreadable"
    return out
