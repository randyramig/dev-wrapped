"""One name per project, whichever source mentions it, and the privacy rules applied to that name.

Sources name the same project differently: local git uses `owner/name` from the remote (or the folder
name when there's none), agent logs use the folder the session ran in (`acme_mobile3`, a clone),
GitHub uses `owner/name`, and a time tracker uses whatever the user typed (`ZapApp`). `canonical()`
resolves all of them to one project, so a project gets one name, and one secret number, on every slide.

Privacy is set per owner (`privacy.owners`): "show", "secret", "hide", or a label such as
"Secret client app" that every project of that owner is shown as. Owners not listed default to "show"
for the user's own account and for owners whose repos are all public, and to "secret" otherwise, so
a client's or employer's private repo never goes out by name unless the user says so.
"""
import fnmatch
import os
from collections import Counter, defaultdict

OWNER_PREFIX = "@"  # canonical form of a bare owner name used as a project ("Acme" in Toggl)
PROJECT_PREFIX = "+"  # canonical form of a project named in Intake ("Acme"), which may span repos
BUILTIN_ORDER = ("local_git", "github", "azure_devops", "jira", "linear", "agents")


def ordered_sources(src, cfg):
    """Source names: built-ins first (local_git wins commit merges: it has line counts), then extras
    in config order, then anything else found in data/. `names` and `aggregate` both merge in this
    order, so a commit found in two repos is credited to the same one in the table and on the slides."""
    conf = [e.get("name") for e in (cfg.get("sources", {}).get("extras") or []) if isinstance(e, dict)]
    rank = {n: i for i, n in enumerate(list(BUILTIN_ORDER) + conf)}
    return sorted(src, key=lambda n: (rank.get(n, len(rank)), n))


def _match(name, patterns):
    return bool(name) and any(fnmatch.fnmatch(name.lower(), p.lower()) for p in patterns)


def _short(name):
    return name.split("/")[-1]


def _squash(name):
    return "".join(ch for ch in name.lower() if ch.isalnum())


class Namer:
    def __init__(self, cfg, src):
        p = cfg.get("privacy", {})
        self.hide = p.get("hide_repos", [])
        self.anon = p.get("anonymize_repos", [])
        self.anon_private = p.get("anonymize_private_repos", False)
        self.rename = {k.lower(): v for k, v in (p.get("rename_repos") or {}).items()}
        self.aliases = {k.lower(): v for k, v in (p.get("aliases") or {}).items()}
        self.owner_rules = {k.lower(): v for k, v in (p.get("owners") or {}).items()}
        self.keep_owner = p.get("show_repo_owner", False)
        # projects from Intake (`projects` in the config): a name an extra source tags its events with
        # ("Acme"), covering one or more repos. Numbers group by project ("440 commits for Acme").
        self.projects, self.repo_project = {}, {}
        for pname, proj in (cfg.get("projects") or {}).items():
            if not isinstance(proj, dict):
                continue
            self.projects[pname.lower()] = pname
            for r in proj.get("repos") or []:
                self.repo_project.setdefault(str(r).lower(), pname)

        lg, gh = src.get("local_git", {}), src.get("github", {})
        self.login = (gh.get("login") or cfg.get("github_login") or "").lower()
        self.private = {k.lower() for k, v in (gh.get("repos") or {}).items() if v.get("private")}
        self.public = {k.lower() for k, v in (gh.get("repos") or {}).items() if v.get("private") is False}
        full = set(lg.get("repos") or {}) | set(gh.get("repos") or {})
        for s in src.values():
            full |= {c.get("repo") for c in s.get("commits") or [] if c.get("repo")}
        self.full = {n.lower(): n for n in full if "/" in n}
        self.by_short = defaultdict(set)
        for n in self.full.values():
            self.by_short[_short(n).lower()].add(n)
        # every local folder (clones and worktrees included) -> the repo it belongs to
        self.folders = {}
        for path, name in (lg.get("paths") or {}).items():
            self.folders.setdefault(os.path.basename(path.rstrip("/\\")).lower(), name)
        for name, meta in (lg.get("repos") or {}).items():
            if meta.get("path"):
                self.folders.setdefault(os.path.basename(meta["path"].rstrip("/\\")).lower(), name)
        self.owners = {n.split("/")[0].lower(): n.split("/")[0] for n in self.full.values()}
        for o in (p.get("owners") or {}):
            self.owners.setdefault(o.lower(), o)
        # a repo with no remote, in a folder named after an owner (~/repos/acme/x), belongs to that owner
        self.local_owner = {}
        for name, meta in (lg.get("repos") or {}).items():
            parent = os.path.basename(os.path.dirname((meta.get("path") or "").rstrip("/\\"))).lower()
            if "/" not in name and parent in self.owners:
                self.local_owner[name.lower()] = self.owners[parent]
        self.secret_ids = {}
        # answers given under one spelling of a name (Intake lists `playground`, the data
        # resolves it to `you/playground`) hold for the name the slides use too
        for table in (self.repo_project, self.rename):
            for k, v in list(table.items()):
                table.setdefault(self.canonical(k).lower(), v)
        self.hide = self.hide + [self.canonical(h) for h in self.hide
                                 if not any(ch in h for ch in "*?[") and self.canonical(h) != h]

    # ------------------------------------------------------------ resolving

    def canonical(self, raw):
        """An alias can be keyed by the raw name a source used (`dev_wrapped`) or by the name as the
        `names` table shows it (`you/dev_wrapped`), so resolve, then look the result up again."""
        if not raw:
            return raw
        name = self._resolve(raw)
        for _ in range(3):
            nxt = self.aliases.get(name.lower())
            if not nxt or nxt.lower() == name.lower():
                break
            name = self._resolve(nxt)
        return name

    def _resolve(self, raw):
        name = str(raw).strip()
        for _ in range(3):  # aliases may point at a folder or short name; follow a couple of hops
            nxt = self.aliases.get(name.lower())
            if not nxt or nxt == name:
                break
            name = nxt
        low = name.lower()
        if "/" in name:
            return self.full.get(low, name)
        if low in self.folders:
            name, low = self.folders[low], self.folders[low].lower()
            if "/" in name:
                return name
        if low in self.local_owner:
            return f"{self.local_owner[low]}/{name}"
        if len(self.by_short.get(low, ())) == 1:
            return next(iter(self.by_short[low]))
        if low in self.projects:
            return PROJECT_PREFIX + self.projects[low]
        if low in self.owners:
            return OWNER_PREFIX + self.owners[low]
        return name

    def owner(self, canon):
        if canon.startswith(OWNER_PREFIX):
            return canon[1:]
        return canon.split("/")[0] if "/" in canon else None

    def owner_rule(self, owner):
        """(rule, whether it was set by the user)."""
        if owner is None:
            return "show", False
        if owner.lower() in self.owner_rules:
            return self.owner_rules[owner.lower()], True
        if owner.lower() == self.login:
            return "show", False
        repos = [n for n in self.full if n.split("/")[0] == owner.lower()]
        if repos and all(r in self.public for r in repos):
            return "show", False
        return "secret", False

    # ------------------------------------------------------------ privacy

    def hidden(self, raw):
        c = self.canonical(raw)
        if _match(raw, self.hide) or _match(c, self.hide):
            return True
        return self.owner_rule(self.owner(c))[0] == "hide"

    def matched(self, raw):
        """Whether a name resolved to a known repo or owner."""
        c = self.canonical(raw)
        return "/" in c or c.startswith((OWNER_PREFIX, PROJECT_PREFIX)) or c.lower() in self.aliases

    def show(self, raw, unmatched="show"):
        """unmatched="secret" for names from trackers and other extras: a project name nobody has
        tied to a repo or owner yet ('ZapApp' in Toggl) might be a client's, so it doesn't go out."""
        c = self.canonical(raw)
        for key in (str(raw).lower(), c.lower()):
            if key in self.rename:
                return self.rename[key]
        if _match(raw, self.anon) or _match(c, self.anon) or (self.anon_private and c.lower() in self.private):
            return self._secret(c)
        rule, _ = self.owner_rule(self.owner(c))
        if unmatched == "secret" and not self.matched(raw) and str(raw).lower() not in self.rename:
            rule = "secret"
        if rule == "secret":
            return self._secret(c)
        if rule not in ("show", "hide"):
            return rule  # a label for everything this owner has
        if c.startswith((OWNER_PREFIX, PROJECT_PREFIX)):
            return c[1:]
        return c if self.keep_owner else _short(c)

    def project(self, raw):
        """The Intake project a name belongs to: the project itself (`+Acme`), or the one listing the
        repo. None for a name no project covers."""
        c = self.canonical(raw)
        if c.startswith(PROJECT_PREFIX):
            return c[1:]
        for key in (str(raw).lower(), c.lower()):
            if key in self.repo_project:
                return self.repo_project[key]
        return None

    def _secret(self, canon):
        key = canon.lower()
        if key not in self.secret_ids:
            self.secret_ids[key] = len(self.secret_ids) + 1
        return f"Secret project #{self.secret_ids[key]}"

    def prime(self, names_busiest_first):
        """Hand out secret numbers in order of activity, so #1 is the biggest secret project."""
        for n in names_busiest_first:
            if not self.hidden(n):
                self.show(n)


def merge_ranked(items, key="value"):
    """Ranking items whose names now collide (two clones, two repos under one label) become one."""
    totals, order = Counter(), []
    for it in items:
        if it["name"] not in totals:
            order.append(it)
        totals[it["name"]] += it.get(key) or 0
    merged = [dict(it, **{key: round(totals[it["name"]], 1)}) for it in order]
    return sorted(merged, key=lambda it: -(it.get(key) or 0))


# ---------------------------------------------------------------- `wrapped.py names`

def _cell(text):
    return str(text).replace("|", "/")


def _guess(namer, raw, candidates):
    """A best guess for a name that matches no repo ('field-notes' -> 'FieldNotes'): a repo or
    owner whose letters and digits equal, contain or sit inside the name's. Only ever a suggestion:
    the user confirms before anything is aliased."""
    sq = _squash(_short(str(raw)))
    if len(sq) < 3:
        return None
    hits = []
    for c in candidates:
        if c == raw:
            continue
        cs = _squash(_short(c[1:] if c.startswith(OWNER_PREFIX) else c))
        if len(cs) < 3:
            continue
        if cs == sq:
            hits.append((0, c))
        elif len(min(cs, sq, key=len)) >= 4 and (cs in sq or sq in cs):
            hits.append((1, c))
    hits.sort(key=lambda h: (h[0], h[1].lower()))
    return hits[0][1] if hits else None


def report(cfg, src):
    """The project review table: every project any source mentions, one row each, with the facts
    the user needs to decide how it shows (owner, visibility, commits, where it appears) and how it
    will show now. Rows needing an answer are flagged."""
    namer = Namer(cfg, src)
    commits = {}
    excluded = [x.lower() for x in cfg.get("exclude_commits", [])]
    for sname in ordered_sources(src, cfg):
        for c in src[sname].get("commits") or []:
            sha = c.get("sha") or ""
            if not any(sha.lower().startswith(x) for x in excluded):
                commits.setdefault(sha, c.get("repo"))
    per_project = Counter(namer.canonical(r) for r in commits.values() if r)

    mentions = defaultdict(lambda: defaultdict(set))  # canonical -> source -> raw names
    from_extras = set()
    for sname, s in src.items():
        raws = {c.get("repo") for c in s.get("commits") or []}
        raws |= {x.get("project") for x in s.get("sessions") or []}
        # names a tracker, build or deploy service uses: they decide `by_project`, so they need an answer too
        # (built-in sources' issues are skipped: GitHub lists issues filed on anyone's repo, which never show)
        built_in = sname in ("local_git", "github", "agents", "azure_devops")
        named = {x.get("project") for k in ("events", "issues") for x in s.get(k) or []
                 if isinstance(x, dict) and not built_in}
        for r in s.get("rankings") or []:
            if r.get("kind") == "projects":
                named |= {it.get("name") for it in r.get("items") or []}
        named -= {None, ""}
        if not built_in:
            from_extras |= {namer.canonical(n) for n in named}
        raws |= named
        for raw in raws - {None, ""}:
            mentions[namer.canonical(raw)][sname].add(raw)

    namer.prime([c for c, _ in per_project.most_common()])

    def owner_key(c):
        o = namer.owner(c)
        # the name breaks ties, so row numbers don't move between runs ("hide 19" stays row 19)
        return (o is None, -sum(per_project[x] for x in mentions if namer.owner(x) == o), o or "",
                -per_project[c], c.lower())

    # rows only an AI session mentions, with no commits (someone else's repo opened once): listed after
    # the table, numbered on from it, so they don't crowd the projects that matter
    session_only = {c for c, by in mentions.items() if set(by) == {"agents"} and not per_project[c]}
    ordered = sorted(mentions, key=lambda c: (c in session_only, owner_key(c)))
    candidates = [c for c in mentions if c not in session_only and ("/" in c or c.startswith(OWNER_PREFIX))]
    candidates += [OWNER_PREFIX + o for o in namer.owners.values() if OWNER_PREFIX + o not in candidates]

    rows, side, flags, owners_seen = [], [], [], {}
    for i, canon in enumerate(ordered, 1):
        owner = namer.owner(canon)
        rule, set_by_user = namer.owner_rule(owner)
        owners_seen.setdefault(owner, (rule, set_by_user))
        vis = ("private" if canon.lower() in namer.private else
               "public" if canon.lower() in namer.public else "no remote" if owner is None else "unknown")
        unmatched = "secret" if canon in from_extras else "show"
        shown = "(hidden)" if namer.hidden(canon) else namer.show(canon, unmatched)
        if unmatched == "secret" and not namer.matched(canon) and not namer.hidden(canon):
            guess = _guess(namer, canon, candidates)
            flags.append(f"#{i} `{canon}` comes from {', '.join(sorted(mentions[canon]))} and matches no repo: "
                         "which project is it, or is it fine to show?"
                         + (f" Best guess: `{guess[1:] if guess.startswith(OWNER_PREFIX) else guess}`"
                            f" (alias it only once the user says yes)." if guess else ""))
        if canon in session_only:
            side.append(f"- {i} `{canon}`: shown as {shown}, project {namer.project(canon) or '-'}")
            continue
        where = ", ".join(f"{s}" + (f" ({', '.join(sorted(r))})" if r != {canon} else "")
                          for s, r in sorted(mentions[canon].items()))
        rows.append(f"| {i} | {_cell(canon)} | {_cell(owner or '-')} | {vis} | {per_project[canon]} | "
                    f"{_cell(where)} | {_cell(shown)} | {_cell(namer.project(canon) or '-')} |")

    # two names that differ only in case, dashes or underscores (dev-wrapped, dev_wrapped) are
    # probably one project; the user decides
    numbered = {canon: i for i, canon in enumerate(ordered, 1)}
    groups = defaultdict(list)
    for canon in mentions:
        if not namer.hidden(canon):
            groups[_squash(_short(canon))].append(canon)
    for same in groups.values():
        if len(same) > 1:
            same.sort(key=lambda c: (-per_project[c], "/" not in c))
            keep, rest = same[0], same[1:]
            flags.append(f"#{', #'.join(str(numbered[c]) for c in rest)} "
                         f"`{'`, `'.join(rest)}` look{'s' if len(rest) == 1 else ''} like #{numbered[keep]} `{keep}`: one project? "
                         f"(alias them in privacy.aliases)")

    out = ["| # | Project | Owner | Visibility | Commits | Appears in | Shown as | Project |",
           "|---|---|---|---|---|---|---|---|", *rows]
    if side:
        out += ["", f"Only opened in AI sessions, no commits ({len(side)}; they count toward agent stats, "
                    "and a name shows only if it tops the agents' project list):", *side]
    out += ["", "Owner rules now:"]
    for owner, (rule, by_user) in owners_seen.items():
        out.append(f"- {owner or '(no owner)'}: {rule}{'' if by_user else ' (default)'}")
    if flags:
        out += ["", "Needs an answer:", *[f"- {f}" for f in flags]]
    return "\n".join(out)
