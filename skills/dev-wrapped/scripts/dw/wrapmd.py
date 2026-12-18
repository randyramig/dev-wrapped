"""wrap.md: the deck as one editable file, one section per slide.

    ## commits
    number: 819
    title: commits this year
    line: 394,312 lines added, 71,344 deleted, across 13 repos.
    joke: 140 of them say 'fix'. Honesty is a feature.

`write()` turns the slides into the file, `parse()` turns the file into the copy.json structure
(`skip`, `order`, `add` and per-slide fields) that `render.apply_copy` applies, and `refresh()`
updates the data in it (numbers, rows) after the data changed, keeping every line someone wrote.

The file is the deck: a section's text keys are its whole text (a joke left out is no joke), a slide
left out is skipped, and the order of the sections is the order of the slides. Data-only parts (the
calendar, the clock's hours, the language bars) aren't in the file. Anything it can't use is
reported, never dropped quietly.
"""
import difflib
import re
from collections import OrderedDict

# The text each kind of slide shows (assets/template.html). A key a kind doesn't show is reported.
VISIBLE = {
    "intro": ("title", "line"),
    "number": ("title", "line", "joke"),
    "list": ("title", "joke"),
    "bars": ("title", "joke"),
    "calendar": ("title", "line", "joke"),
    "clock": ("title", "line", "joke"),
    "grid": ("title", "joke"),
    "persona": ("kicker", "title", "line"),
    "outro": ("title", "line"),
}
TEXT_KEYS = ("kicker", "title", "line", "joke")
ROW_KINDS = ("list", "grid", "persona")  # rows the file can change; bars come from the data
ADD_KINDS = ("number", "grid", "list")
KEYS = set(TEXT_KEYS) | {"number", "big", "kind"}
NBSP = " "
WJ = "\u2060"  # word joiner
WBR = "\u200b"  # zero-width space
HELP = ("<!-- This file is your deck. Edit any line; delete a section to drop a slide; move sections to "
        "reorder them. Keys: title, line, joke (kicker on the persona), number on number slides, big on the "
        "clock, and `- label: value` rows. A slide shows only the keys it lists. &nbsp; keeps two words "
        "together on one row; &wj; after a hyphen keeps it from breaking there (dev-&wj;wrapped); &wbr; lets a long link break there (github.com/&wbr;you). New slide: a section with a new id and `kind: number`, `grid` or `list`. -->")
KEY_RE = re.compile(r"^([A-Za-z][A-Za-z _-]{0,19}):(?:\s(.*)|)$")
ITEM_RE = re.compile(r"^[-*]\s+(.+?):\s+(.*)$")
NUM_RE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def _out(text):
    return " ".join(str(text).replace(NBSP, "&nbsp;").replace(WJ, "&wj;").replace(WBR, "&wbr;").split())


def _in(text):
    return text.replace("&nbsp;", NBSP).replace("&wj;", WJ).replace("&wbr;", WBR).strip()


def _fmt_number(n, plus=False):
    if isinstance(n, float) and n.is_integer():
        n = int(n)
    return f"{n}{'+' if plus else ''}"


def _number(text):
    """(number, plus) from "3,021", "65+" or "163.5"; (None, False) if it isn't one."""
    t = text.strip()
    plus = t.endswith("+")
    t = t.rstrip("+").replace(",", "").replace("_", "").strip()
    try:
        f = float(t)
    except ValueError:
        return None, False
    return (int(f) if f.is_integer() else f), plus


# ---------------------------------------------------------------- sections

def _sections(text):
    """(title, [section]) where a section is {id, fields: {key: value}, items: [(label, value)] or
    None, other: [lines it couldn't read], dup: bool}."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    title, out, cur = None, [], None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("## "):
            sid = line[3:].strip().strip("`")
            cur = {"id": sid, "fields": OrderedDict(), "items": None, "other": []}
            out.append(cur)
        elif line.startswith("# ") and cur is None:
            title = line[2:].strip()
        elif cur is None:
            continue
        elif ITEM_RE.match(line) and not KEY_RE.match(line):
            label, value = ITEM_RE.match(line).groups()
            cur["items"] = (cur["items"] or []) + [(_in(label), _in(value))]
        elif KEY_RE.match(line):
            k, v = KEY_RE.match(line).groups()
            k = k.strip().lower()
            if k in KEYS:
                cur["fields"][k] = _in(v or "")
            else:
                cur["other"].append(line)
        else:
            cur["other"].append(line)
    return title, out


def _section_of(sl, with_kind=False):
    c = sl.get("copy") or {}
    f = OrderedDict()
    if with_kind:
        f["kind"] = sl["kind"]
    if sl["kind"] in ("number", "calendar"):
        f["number"] = _fmt_number(sl.get("number", 0), sl.get("plus"))
    if sl["kind"] == "clock":
        f["big"] = str(sl.get("big", ""))
    for k in TEXT_KEYS:
        if k in VISIBLE.get(sl["kind"], ()) and c.get(k):
            f[k] = c[k]
    items = None
    if sl["kind"] in ROW_KINDS:
        items = [(str(it.get("label", "")), str(it.get("value", ""))) for it in sl.get("items") or []]
    return {"id": sl["id"], "fields": f, "items": items, "other": []}


def _emit(title, sections):
    out = [f"# {title or 'Your year, Wrapped'}", HELP]
    for s in sections:
        out += ["", f"## {s['id']}"]
        f = s["fields"]
        for k in ("kind", "number", "big", "kicker", "title"):
            if k in f:
                out.append(f"{k}: {_out(f[k])}")
        for label, value in s["items"] or []:
            out.append(f"- {_out(label)}: {_out(value)}")
        for k in ("line", "joke"):
            if k in f:
                out.append(f"{k}: {_out(f[k])}")
        out += s.get("other") or []
    return "\n".join(out) + "\n"


def deck_title(stats):
    first = (stats.get("name") or "You").split()[0]
    return f"{first}'s {stats.get('year')}, Wrapped"


def write(slides, title=None, default_ids=None):
    """The deck as wrap.md. Slides whose id isn't one of default_ids get a `kind:` line (added ones)."""
    return _emit(title, [_section_of(sl, default_ids is not None and sl["id"] not in default_ids)
                         for sl in slides])


# ---------------------------------------------------------------- parse

def parse(text, defaults):
    """wrap.md as the copy.json structure, plus warnings. `defaults` are the default slides
    (render.default_slides), optional ones included: they say each slide's kind and which slides
    a missing section skips."""
    _, sections = _sections(text)
    by_id = {sl["id"]: sl for sl in defaults}
    custom, warn, seen = {"order": [], "skip": [], "add": []}, [], set()
    prev = None
    for s in sections:
        sid, f = s["id"], s["fields"]
        if sid in seen:
            warn.append(f"## {sid} appears twice; only the first one is used")
            continue
        seen.add(sid)
        for line in s["other"]:
            k = KEY_RE.match(line)
            warn.append(f"{sid}: unknown key `{k.group(1)}` (keys: {', '.join(sorted(KEYS))})" if k
                        else f"{sid}: can't read `{line[:60]}` (write `key: value` or `- label: value`)")
        if sid in by_id:
            kind = by_id[sid]["kind"]
            if "kind" in f and f["kind"] != kind:
                warn.append(f"{sid}: kind can't change on a built-in slide (it's {kind})")
            entry = {}
        else:
            kind = f.get("kind")
            if kind not in ADD_KINDS:
                close = difflib.get_close_matches(sid, list(by_id), n=1)
                warn.append(f"## {sid}: no slide has that id" + (f" (did you mean {close[0]}?)" if close else "")
                            + f"; to add a slide, give it `kind: {' | '.join(ADD_KINDS)}`")
                continue
            entry = {"id": sid, "kind": kind, "after": prev}
            custom["add"].append(entry)
        custom["order"].append(sid)
        prev = sid
        target = entry if "kind" in entry else custom.setdefault(sid, {})
        for k in TEXT_KEYS:
            if k in f:
                if k in VISIBLE[kind]:
                    target[k] = f[k]
                else:
                    shows = ", ".join(VISIBLE[kind])
                    warn.append(f"{sid}: a {kind} slide doesn't show a {k} (it shows {shows}); not used")
            elif k in VISIBLE[kind] and "kind" not in entry:
                target[k] = ""  # the file is the deck: a key left out is no text
        if "number" in f:
            n, plus = _number(f["number"])
            if kind not in ("number", "calendar"):
                warn.append(f"{sid}: only number slides have a number; not used")
            elif n is None:
                warn.append(f"{sid}: number `{f['number']}` isn't a number (like 3021 or 65+)")
            else:
                target["number"] = n
                if plus or by_id.get(sid, {}).get("plus"):
                    target["plus"] = plus
        if "big" in f:
            if kind == "clock":
                target["big"] = f["big"]
            else:
                warn.append(f"{sid}: only the clock slide has `big`; not used")
        if s["items"] is not None:
            if kind in ROW_KINDS or kind in ADD_KINDS and kind != "number":
                target["items"] = [{"label": a, "value": b} for a, b in s["items"]]
            elif kind == "bars":
                warn.append(f"{sid}: the bars come from the data; rows here aren't used")
            else:
                warn.append(f"{sid}: a {kind} slide has no rows; not used")
    custom["skip"] = [sl["id"] for sl in defaults if sl["id"] not in seen and not sl.get("optional")]
    if not custom["add"]:
        custom.pop("add")
    return custom, warn


def overrides(defaults, custom):
    """Numbers and rows in wrap.md that differ from the data, so nothing changes silently."""
    out = []
    for sl in defaults:
        c = custom.get(sl["id"])
        if not c:
            continue
        if "number" in c and c["number"] != sl.get("number"):
            out.append(f"{sl['id']}: number {_fmt_number(c['number'])} (the data says {_fmt_number(sl.get('number'))})")
        if "items" in c and sl["kind"] in ROW_KINDS:
            mine = [(str(i["label"]), str(i["value"])) for i in c["items"]]
            data = [(str(i["label"]), str(i["value"])) for i in sl.get("items") or []]
            if mine != data:
                out.append(f"{sl['id']}: rows differ from the data ("
                           + "; ".join(f"{a}: {b}" for a, b in data) + ")")
    return out


# ---------------------------------------------------------------- refresh

def numbers_in(obj, out=None):
    """Every number in a structure (wrapped.json), as floats: the numbers a line may quote."""
    out = set() if out is None else out
    if isinstance(obj, bool):
        return out
    if isinstance(obj, (int, float)):
        out.add(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            numbers_in(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            numbers_in(v, out)
    return out


def base(defaults, stats):
    """What `refresh` compares against next time: the default slides' data, and every number in stats."""
    return {"slides": [{k: sl.get(k) for k in ("id", "kind", "number", "plus", "big", "items", "copy", "optional")}
                       for sl in defaults],
            "numbers": sorted(numbers_in(stats))}


def _quoted(text):
    return {float(m.replace(",", "")) for m in NUM_RE.findall(text or "")}


def refresh(text, old, defaults, stats):
    """Update wrap.md's data after the data changed: a number or rows still equal to the old data
    take the new data; ones someone changed stay, with a note. Text lines are kept; any that quote a
    number the data no longer has are listed. New slides (a new source) are added with default text,
    slides with no data left are removed. Returns (text, report lines)."""
    title, sections = _sections(text)
    old_by = {sl["id"]: sl for sl in (old or {}).get("slides") or []}
    new_by = {sl["id"]: sl for sl in defaults}
    gone = numbers_in((old or {}).get("numbers") or []) - numbers_in(stats)
    report, keep = [], []
    for s in sections:
        sid, f = s["id"], s["fields"]
        if sid not in new_by:
            if sid in old_by:
                report.append(f"removed {sid}: the data for it is gone")
                continue
            keep.append(s)  # a slide someone added
            continue
        new, was = new_by[sid], old_by.get(sid)
        fresh = _section_of(new)
        for key in ("number", "big"):
            if key not in fresh["fields"]:
                continue
            old_val = _section_of(was)["fields"].get(key) if was else None
            mine, data = f.get(key), fresh["fields"][key]
            if mine is None:
                f[key] = data
            elif mine != data:
                if old_val is not None and mine == old_val:
                    report.append(f"{sid}: {key} {mine} -> {data}")
                    f[key] = data
                elif old_val is None or old_val != data:
                    report.append(f"{sid}: kept your {key} {mine} (the data now says {data})")
        if fresh["items"] is not None and s["items"] is not None:
            old_items = _section_of(was)["items"] if was else None
            if s["items"] != fresh["items"]:
                if old_items is not None and s["items"] == old_items:
                    report.append(f"{sid}: rows updated from the data")
                    s["items"] = fresh["items"]
                elif old_items is None or old_items != fresh["items"]:
                    report.append(f"{sid}: kept your rows (the data now says "
                                  + "; ".join(f"{a}: {b}" for a, b in fresh["items"]) + ")")
        for k in TEXT_KEYS:
            old_text = ((was or {}).get("copy") or {}).get(k)
            new_text = (new.get("copy") or {}).get(k)
            if k in f and old_text and _out(f[k]) == _out(old_text) and new_text != old_text:
                f[k] = new_text  # still the default text: it follows the data
                report.append(f"{sid}: {k} updated from the data")
                continue
            stale = sorted(_quoted(f.get(k)) & gone)
            if stale:
                nums = ", ".join(_fmt_number(n) for n in stale)
                report.append(f"{sid}: the {k} quotes {nums}, which the data no longer has; rewrite it")
        keep.append(s)
    # new slides (a source added in Intake): in their default place, after the slide before them
    have = {s["id"] for s in keep}
    for i, sl in enumerate(defaults):
        if sl["id"] in have or sl["id"] in old_by or sl.get("optional"):
            continue
        before = next((defaults[j]["id"] for j in range(i - 1, -1, -1) if defaults[j]["id"] in have), None)
        pos = next((n + 1 for n, s in enumerate(keep) if s["id"] == before), 0)
        keep.insert(pos, _section_of(sl))
        have.add(sl["id"])
        report.append(f"added {sl['id']} with default text; write its copy")
    return _emit(title, keep), report
