"""Find what this machine knows about the user's year, before the interview asks anything.

Looks for code folders (including WSL homes on Windows), git identities, a signed-in gh, and the
local logs of AI coding tools. Only paths, names and counts: nothing is read from inside the logs.
"""
import glob
import json
import os
import re
import subprocess
import sys
from collections import Counter

# Folder names people keep code in, relative to a home folder.
CODE_DIRS = ["code", "src", "repos", "projects", "dev", "source/repos", "work", "git", "github",
             "workspace", "workspaces", "Developer", "Documents/GitHub", "Documents/code"]
SKIP = {"node_modules", "AppData", "Library", "Applications", "Music", "Pictures", "Videos", "Movies",
        "Downloads", "snap", "go", "miniconda3", "anaconda3", "venv", ".venv"}


def _run(cmd, timeout=15):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.SubprocessError):
        return None, b"", b""


# ---------------------------------------------------------------- homes

def wsl_distros():
    """Installed WSL distros (Windows only), minus Docker's internal ones."""
    if os.name != "nt":
        return []
    code, out, _ = _run(["wsl.exe", "-l", "-q"])
    if code != 0:
        return []
    text = out.decode("utf-16-le", errors="ignore") if b"\x00" in out else out.decode(errors="ignore")
    names = [n.strip().strip("\x00") for n in text.splitlines()]
    return [n for n in dict.fromkeys(names) if n and not n.lower().startswith("docker-desktop")]


def wsl_homes():
    """Home folders inside WSL, as paths Windows can read (\\\\wsl.localhost\\<distro>\\home\\<user>)."""
    homes = []
    for distro in wsl_distros():
        for base in ("\\\\wsl.localhost", "\\\\wsl$"):
            root = f"{base}\\{distro}\\home"
            try:
                users = [u for u in os.listdir(root) if not u.startswith(".")]
            except OSError:
                continue
            homes += [os.path.join(root, u) for u in users]
            break
    return homes


def homes():
    return [os.path.expanduser("~")] + wsl_homes()


# ---------------------------------------------------------------- code folders

def _is_repo(path):
    return os.path.isdir(os.path.join(path, ".git")) or os.path.isfile(os.path.join(path, ".git"))


def _find_repos(root, max_depth=3):
    found, base = [], root.rstrip("\\/").count(os.sep)
    for dirpath, dirnames, _ in os.walk(root):
        if _is_repo(dirpath):
            found.append(dirpath)
            dirnames[:] = []
            continue
        if dirpath.count(os.sep) - base >= max_depth:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d not in SKIP and not d.startswith(".")]
    return found


REMOTE_RE = re.compile(r"url\s*=\s*\S*?[:/]([^/:\s]+)/[^/\s]+?(?:\.git)?\s*$", re.M)


def _remote_owner(repo):
    """Owner in the repo's first remote URL (github.com/<owner>/<name>), read straight from .git/config."""
    cfg = os.path.join(repo, ".git", "config")
    if os.path.isfile(os.path.join(repo, ".git")):  # a worktree: "gitdir: <main>/.git/worktrees/<name>"
        try:
            with open(os.path.join(repo, ".git"), errors="ignore") as f:
                gitdir = f.read().split("gitdir:", 1)[-1].strip()
        except OSError:
            return None
        cfg = os.path.join(os.path.dirname(os.path.dirname(gitdir)), "config")
    try:
        with open(cfg, errors="ignore") as f:
            m = REMOTE_RE.search(f.read())
    except OSError:
        return None
    return m.group(1) if m else None


def _owners(repos):
    """Who owns the repos in a folder: tells your code from a cloned SDK (flutter) or someone else's project."""
    c = Counter(_remote_owner(r) or "(no remote)" for r in repos)
    return [f"{o} ({n})" for o, n in c.most_common(5)]


def code_roots():
    """Known code folders in every home, plus other top-level folders that hold repos."""
    out = []
    for home in homes():
        known = set()
        for d in CODE_DIRS:
            p = os.path.join(home, *d.split("/"))
            if os.path.isdir(p):
                known.add(os.path.normcase(p))
                repos = _find_repos(p)
                out.append({"path": p, "repos": len(repos), "owners": _owners(repos), "kind": "usual name"})
        try:
            entries = sorted(os.listdir(home))
        except OSError:
            continue
        for e in entries:
            p = os.path.join(home, e)
            if e.startswith(".") or e in SKIP or os.path.normcase(p) in known or not os.path.isdir(p):
                continue
            repos = [p] if _is_repo(p) else _find_repos(p, max_depth=1)
            if repos:
                out.append({"path": p, "repos": len(repos), "owners": _owners(repos),
                            "kind": "repo" if _is_repo(p) else "other folder"})
    return out


# ---------------------------------------------------------------- identity

def _gitconfig_user(path):
    email = name = None
    try:
        with open(path, errors="ignore") as f:
            section = ""
            for ln in f:
                s = ln.strip()
                if s.startswith("["):
                    section = s.lower()
                elif section.startswith("[user") and "=" in s:
                    k, v = (x.strip() for x in s.split("=", 1))
                    if k.lower() == "email":
                        email = v
                    elif k.lower() == "name":
                        name = v
    except OSError:
        pass
    return email, name


def identities():
    """Git identities per home. A home with none set (often a WSL home) is listed too: commits made
    there may carry another email, so ask."""
    seen, out = set(), []
    for home in homes():
        email, name = _gitconfig_user(os.path.join(home, ".gitconfig"))
        if not (email or name):
            out.append({"email": None, "name": None, "from": home, "note": "no git identity set in this home"})
        elif (email, name) not in seen:
            seen.add((email, name))
            out.append({"email": email, "name": name, "from": os.path.join(home, ".gitconfig")})
    return out


def gh_status():
    code, out, _ = _run(["gh", "api", "user", "--jq", ".login"])
    if code is None:
        return {"installed": False}
    return {"installed": True, "signed_in": code == 0, "login": out.decode().strip() if code == 0 else None}


# ---------------------------------------------------------------- AI tool logs

def vscode_user_dirs():
    """User folders of VS Code and its forks, for every OS layout."""
    apps = ["Code", "Code - Insiders", "VSCodium"]
    bases = []
    if os.name == "nt":
        bases.append(os.environ.get("APPDATA") or os.path.expanduser("~/AppData/Roaming"))
    elif sys.platform == "darwin":
        bases.append(os.path.expanduser("~/Library/Application Support"))
    else:
        bases.append(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"))
    return [os.path.join(b, a, "User") for b in bases for a in apps if os.path.isdir(os.path.join(b, a, "User"))]


def copilot_chat_files(user_dir):
    pats = [("workspaceStorage", "*", "chatSessions", "*.json*"),
            ("globalStorage", "emptyWindowChatSessions", "*.json*")]
    return [p for pat in pats for p in glob.glob(os.path.join(user_dir, *pat))]


def _app_dir(name):
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA") or "", name, "User")
    if sys.platform == "darwin":
        return os.path.expanduser(f"~/Library/Application Support/{name}/User")
    return os.path.expanduser(f"~/.config/{name}/User")


def ai_logs():
    """Which AI coding tools left logs here. `readable` says whether dev-wrapped can count them yet."""
    found = []

    def add(tool, path, files, readable):
        if files:
            newest = max(os.path.getmtime(f) for f in files)
            oldest = min(os.path.getmtime(f) for f in files)
            from datetime import datetime
            found.append({"tool": tool, "path": path, "files": len(files), "readable": readable,
                          "oldest": datetime.fromtimestamp(oldest).date().isoformat(),
                          "newest": datetime.fromtimestamp(newest).date().isoformat()})

    for home in homes():
        cc = os.path.join(home, ".claude", "projects")
        add("Claude Code", cc, glob.glob(os.path.join(cc, "*", "*.jsonl")), True)
        cx = os.path.join(home, ".codex", "sessions")
        add("Codex", cx, glob.glob(os.path.join(cx, "**", "*.jsonl"), recursive=True), True)
        gm = os.path.join(home, ".gemini", "tmp")
        add("Gemini CLI", gm, glob.glob(os.path.join(gm, "*", "*.json*")), False)
        cn = os.path.join(home, ".continue", "sessions")
        add("Continue", cn, glob.glob(os.path.join(cn, "*.json")), False)
    for ud in vscode_user_dirs():
        add("Copilot Chat", ud, copilot_chat_files(ud), True)
        cline = os.path.join(ud, "globalStorage", "saoudrizwan.claude-dev", "tasks")
        add("Cline", cline, glob.glob(os.path.join(cline, "*", "*.json")), False)
    for app, tool in (("Cursor", "Cursor"), ("Windsurf", "Windsurf")):
        ud = _app_dir(app)
        add(tool, ud, glob.glob(os.path.join(ud, "workspaceStorage", "*", "state.vscdb")), False)
    return found


# ---------------------------------------------------------------- preflight: per repo, per person

GIT = ["git", "-c", "safe.directory=*", "-c", "core.quotepath=off"]
REMOTE_NAME_RE = re.compile(r"url\s*=\s*\S*?[:/]([^/:\s]+/[^/\s]+?)(?:\.git)?/?\s*$", re.M)


def _git_config_path(repo):
    if os.path.isfile(os.path.join(repo, ".git")):  # a worktree
        try:
            with open(os.path.join(repo, ".git"), errors="ignore") as f:
                gitdir = f.read().split("gitdir:", 1)[-1].strip()
        except OSError:
            return None
        return os.path.join(os.path.dirname(os.path.dirname(gitdir)), "config")
    return os.path.join(repo, ".git", "config")


def remote_name(repo):
    """`owner/name` from the repo's first remote, or None when it has no remote."""
    try:
        with open(_git_config_path(repo) or "", errors="ignore") as f:
            m = REMOTE_NAME_RE.search(f.read())
    except OSError:
        return None
    return m.group(1) if m else None


def repo_rows(roots, emails, names, year, max_depth=4):
    """One row per repo with this year's activity by the user: clones and worktrees of one remote
    collapse into one row, and a commit found in two of them counts once. Counts and dates only."""
    emails = {e.lower() for e in emails if e}
    names = {n.lower() for n in names if n}
    since, until = f"{year}-01-01", f"{year + 1}-01-01"
    rows = {}
    seen_paths = set()
    for root in roots:
        for path in _find_repos(root, max_depth=max_depth):
            key = os.path.normcase(os.path.abspath(path))
            if key in seen_paths:
                continue
            seen_paths.add(key)
            remote = remote_name(path)
            name = remote or os.path.basename(path.rstrip("/\\"))
            try:
                r = subprocess.run([*GIT, "-C", path, "log", "--branches", "--tags", "--remotes", "HEAD",
                                    "--no-merges", f"--since={since}", f"--until={until}",
                                    "--format=%H%x1f%ae%x1f%an%x1f%aI"],
                                   capture_output=True, text=True, errors="replace", timeout=60)
                out = r.stdout if r.returncode == 0 else ""
            except (OSError, subprocess.SubprocessError):
                out = ""
            row = rows.setdefault(name.lower(), {"repo": name, "owner": name.split("/")[0] if remote else None,
                                                 "paths": [], "shas": set(), "last_commit": None,
                                                 "has_remote": bool(remote)})
            row["paths"].append(path)
            for ln in out.splitlines():
                parts = ln.split("\x1f")
                if len(parts) < 4 or not parts[3].startswith(str(year)):
                    continue
                sha, email, aname, ts = parts[:4]
                if (emails or names) and email.lower() not in emails and aname.lower() not in names:
                    continue
                row["shas"].add(sha)
                if not row["last_commit"] or ts > row["last_commit"]:
                    row["last_commit"] = ts
    # a repo with no remote in a folder named after an owner (~/repos/acme/x) is that owner's, as
    # projects.Namer resolves it, so Intake and the slides agree on its name
    owners = {r["owner"].lower(): r["owner"] for r in rows.values() if r["owner"]}
    for row in list(rows.values()):
        parent = os.path.basename(os.path.dirname(row["paths"][0].rstrip("/\\"))).lower()
        if not row["has_remote"] and parent in owners:
            row["owner"] = owners[parent]
            row["repo"] = f"{owners[parent]}/{row['repo']}"
    out = []
    for row in rows.values():
        out.append({"repo": row["repo"], "owner": row["owner"], "commits": len(row.pop("shas")),
                    "last_commit": (row["last_commit"] or "")[:10] or None, "has_remote": row["has_remote"],
                    "never_pushed": not row["has_remote"], "paths": row["paths"]})
    return sorted(out, key=lambda r: (-r["commits"], r["repo"].lower()))


def _first_line_with(path, pick, limit=40):
    """The first value pick(event) returns in the first `limit` lines of a JSONL log, or None."""
    try:
        with open(path, errors="replace") as f:
            for i, line in enumerate(f):
                if i >= limit:
                    break
                try:
                    v = pick(json.loads(line))
                except (ValueError, AttributeError, TypeError):
                    continue
                if v:
                    return v
    except OSError:
        pass
    return None


def _folder(cwd):
    path = (cwd or "").replace("\\", "/").rstrip("/")
    if not path:
        return None
    parent = os.path.basename(os.path.dirname(path)).lower()
    if parent in ("users", "home") or path == "/root":
        return None  # a session started in a home folder belongs to no project
    return os.path.basename(path)


def ai_folders(year):
    """{folder name: sessions this year} from AI tool logs, judged by file dates, so Intake can list
    folders only an AI session opened. Reads only each log's working folder, never prompt text."""
    from datetime import datetime
    out = Counter()

    def this_year(p):
        try:
            return datetime.fromtimestamp(os.path.getmtime(p)).year == year
        except OSError:
            return False

    for home in homes():
        for p in glob.glob(os.path.join(home, ".claude", "projects", "*", "*.jsonl")):
            if this_year(p):
                f = _folder(_first_line_with(p, lambda e: e.get("cwd")))
                if f:
                    out[f] += 1
        for p in glob.glob(os.path.join(home, ".codex", "sessions", "**", "*.jsonl"), recursive=True):
            if this_year(p):
                f = _folder(_first_line_with(p, lambda e: (e.get("payload") or {}).get("cwd")
                                             if e.get("type") == "session_meta" else None))
                if f:
                    out[f] += 1
    for ud in vscode_user_dirs():
        for p in copilot_chat_files(ud):
            if not this_year(p) or "workspaceStorage" not in p:
                continue
            ws = os.path.join(os.path.dirname(os.path.dirname(p)), "workspace.json")
            try:
                with open(ws, encoding="utf-8") as fh:
                    uri = (json.load(fh) or {}).get("folder") or ""
            except (OSError, ValueError):
                continue
            from urllib.parse import unquote
            f = _folder(unquote(uri).split("://", 1)[-1])
            if f:
                out[f] += 1
    return dict(out)


# Windows names its zones its own way ("Pacific Standard Time"); the common ones, as IANA names.
WINDOWS_ZONES = {
    "Pacific Standard Time": "America/Los_Angeles", "Mountain Standard Time": "America/Denver",
    "US Mountain Standard Time": "America/Phoenix", "Central Standard Time": "America/Chicago",
    "Eastern Standard Time": "America/New_York", "Alaskan Standard Time": "America/Anchorage",
    "Hawaiian Standard Time": "Pacific/Honolulu", "Atlantic Standard Time": "America/Halifax",
    "Newfoundland Standard Time": "America/St_Johns", "Canada Central Standard Time": "America/Regina",
    "SA Pacific Standard Time": "America/Bogota", "Central Standard Time (Mexico)": "America/Mexico_City",
    "E. South America Standard Time": "America/Sao_Paulo", "Argentina Standard Time": "America/Buenos_Aires",
    "GMT Standard Time": "Europe/London", "Greenwich Standard Time": "Atlantic/Reykjavik",
    "W. Europe Standard Time": "Europe/Berlin", "Romance Standard Time": "Europe/Paris",
    "Central Europe Standard Time": "Europe/Budapest", "Central European Standard Time": "Europe/Warsaw",
    "E. Europe Standard Time": "Europe/Chisinau", "FLE Standard Time": "Europe/Kiev",
    "GTB Standard Time": "Europe/Bucharest", "Russian Standard Time": "Europe/Moscow",
    "Turkey Standard Time": "Europe/Istanbul", "Israel Standard Time": "Asia/Jerusalem",
    "South Africa Standard Time": "Africa/Johannesburg", "Arabian Standard Time": "Asia/Dubai",
    "India Standard Time": "Asia/Kolkata", "SE Asia Standard Time": "Asia/Bangkok",
    "China Standard Time": "Asia/Shanghai", "Singapore Standard Time": "Asia/Singapore",
    "Tokyo Standard Time": "Asia/Tokyo", "Korea Standard Time": "Asia/Seoul",
    "AUS Eastern Standard Time": "Australia/Sydney", "E. Australia Standard Time": "Australia/Brisbane",
    "W. Australia Standard Time": "Australia/Perth", "New Zealand Standard Time": "Pacific/Auckland",
    "UTC": "UTC", "Coordinated Universal Time": "UTC",
}


def system_timezone():
    """This machine's time zone as an IANA name, or None when it can't tell."""
    tz = os.environ.get("TZ")
    if tz and "/" in tz:
        return tz.lstrip(":")
    if os.name == "nt":
        code, out, _ = _run(["tzutil", "/g"])
        return WINDOWS_ZONES.get(out.decode(errors="ignore").strip()) if code == 0 else None
    try:
        link = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in link:
            return link.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    try:
        with open("/etc/timezone") as f:
            return f.read().strip() or None
    except OSError:
        return None


def discover():
    return {
        "wsl_distros": wsl_distros(),
        "homes": homes(),
        "code_roots": code_roots(),
        "identities": identities(),
        "gh": gh_status(),
        "ai_logs": ai_logs(),
    }


def print_report(wraps=None, suggested_dir=None):
    report = discover()
    report["earlier_wraps"] = wraps or []
    # the default wrap folder, or the next free one if another run is using it
    report["suggested_dir"] = suggested_dir
    print(json.dumps(report, indent=1))
