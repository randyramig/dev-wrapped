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
