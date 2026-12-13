"""Collect commits from git repos on this machine, including work that never got pushed."""
import os
import re
import subprocess

from . import discover
from .common import in_year, is_me, lang_for, log, write_source

SKIP_DIRS = {"node_modules", ".venv", "venv", "env", "__pycache__", "build", "dist", "target", "Pods",
             ".gradle", ".next", ".cache", "vendor", "DerivedData", ".dart_tool", "Library", "AppData"}

FLAG_PATTERNS = {
    "wip": re.compile(r"\bwip\b", re.I),
    "fix": re.compile(r"\bfix(e[sd])?\b", re.I),
    "typo": re.compile(r"\btypo", re.I),
    "revert": re.compile(r"\brevert", re.I),
    "oops": re.compile(r"\b(oops|whoops|ugh|argh|please work|pls work|why|again|actually)\b", re.I),
    "tiny": re.compile(r"^.{0,4}$"),
}


# Every call only reads. safe.directory=* lets git read repos owned by another user, which is how
# Windows git sees repos on a WSL filesystem (\\wsl.localhost\...), without touching the user's config.
GIT = ["git", "-c", "safe.directory=*", "-c", "core.quotepath=off"]

# Which history counts: branches, tags, remote branches and a detached HEAD. Not `--all`, which also
# takes in refs that tools write behind the user's back: agent checkpoints (refs/agents/*,
# refs/sessions/*), stashes, notes, and the original refs filter-branch keeps.
REFS = ["--branches", "--tags", "--remotes", "HEAD"]
COUNTED_REF_PREFIXES = ("refs/heads/", "refs/tags/", "refs/remotes/")


# Dependency markers for the MCP SDKs, looked for in a repo's manifests.
MCP_MANIFESTS = ("package.json", "go.mod", "pyproject.toml", "requirements.txt", "Cargo.toml", "setup.py")
MCP_MARKER = re.compile(r"@modelcontextprotocol/sdk|modelcontextprotocol/go-sdk|mark3labs/mcp-go|"
                        r"\bfastmcp\b|[\"']mcp(\[|[<>=~!]|[\"'])|^\s*mcp\s*([<>=~!\[]|$)|\brmcp\b",
                        re.M | re.I)


def git(repo, *args):
    r = subprocess.run([*GIT, "-C", repo, *args], capture_output=True, text=True, errors="replace")
    return r.stdout if r.returncode == 0 else ""


def unreadable(repo):
    """git's complaint if it can't read this repo at all, else None."""
    r = subprocess.run([*GIT, "-C", repo, "rev-parse", "--git-dir"], capture_output=True, text=True,
                       errors="replace")
    if r.returncode == 0:
        return None
    return (r.stderr.strip().splitlines() or ["unknown error"])[0]


def find_repos(roots, max_depth=4):
    found = []
    for root in roots:
        root = os.path.expanduser(root)
        if not os.path.isdir(root):
            log(f"skip missing folder {root}")
            continue
        base_depth = root.rstrip(os.sep).count(os.sep)
        for dirpath, dirnames, _ in os.walk(root):
            if ".git" in dirnames or os.path.isfile(os.path.join(dirpath, ".git")):
                found.append(dirpath)
                dirnames[:] = []  # don't descend into a repo (submodules are their own thing)
                continue
            if dirpath.count(os.sep) - base_depth >= max_depth:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
    return sorted(set(found))


def repo_name(path):
    url = git(path, "remote", "get-url", "origin").strip()
    if url:
        m = re.search(r"[:/]([^/:]+/[^/]+?)(\.git)?/?$", url)
        if m:
            return m.group(1), url
    return os.path.basename(path.rstrip(os.sep)), url


def collect(cfg):
    src = cfg["sources"].get("local_git", {})
    roots = src.get("roots") or [r["path"] for r in discover.code_roots() if r["kind"] == "usual name"]
    repos = find_repos(roots, src.get("max_depth", 4))
    log(f"found {len(repos)} git repos")
    ignored_refs = 0
    year = int(cfg["year"])
    since, until = f"{year}-01-01", f"{year + 1}-01-01"
    keep_subjects = cfg["privacy"].get("store_commit_subjects", False)

    commits, branches, stashes, repo_meta, paths = [], [], [], {}, {}
    failed = []
    for path in repos:
        err = unreadable(path)
        if err:
            log(f"warning: can't read {path}: {err}")
            failed.append({"path": path, "error": err})
            continue
        name, url = repo_name(path)
        paths[path] = name  # every clone and worktree, so other sources' folder names can be matched
        other = [r for r in git(path, "for-each-ref", "--format=%(refname)").splitlines()
                 if r and not r.startswith(COUNTED_REF_PREFIXES) and r != "refs/stash"]
        ignored_refs += len(other)
        has_remote = bool(git(path, "remote").strip())
        unpushed = set()
        if has_remote:
            unpushed = set(git(path, "rev-list", "--branches", "--tags", "HEAD", "--not", "--remotes",
                               f"--since={since}").split())
        fmt = "%x1e%H%x1f%ae%x1f%an%x1f%aI%x1f%s%x1f%(trailers:key=Co-authored-by,valueonly,separator=%x1d)"
        out = git(path, "log", *REFS, "--no-merges", f"--since={since}", f"--until={until}",
                  f"--format={fmt}", "--numstat")
        n = 0
        for chunk in out.split("\x1e")[1:]:
            lines = chunk.strip("\n").split("\n")
            parts = lines[0].split("\x1f")
            if len(parts) < 6:
                continue
            sha, email, aname, ts, subject, coauth = parts[:6]
            if not is_me(cfg, email, aname) or not in_year(cfg, ts):
                continue
            adds = dels = 0
            langs = {}
            files = 0
            for ln in lines[1:]:
                bits = ln.split("\t")
                if len(bits) != 3:
                    continue
                a, d, fpath = bits
                files += 1
                if a == "-":
                    continue
                a, d = int(a), int(d)
                adds += a
                dels += d
                lang = lang_for(fpath.split(" => ")[-1].rstrip("}"))
                if lang:
                    langs[lang] = langs.get(lang, 0) + a + d
            c = {
                "sha": sha, "repo": name, "ts": ts, "additions": adds, "deletions": dels,
                "files": files, "langs": langs,
                "pushed": has_remote and sha not in unpushed,
                "has_remote": has_remote,
                "coauthors": [x.strip() for x in coauth.split("\x1d") if x.strip()],
                "flags": [k for k, p in FLAG_PATTERNS.items() if p.search(subject or "")],
            }
            if keep_subjects:
                c["subject"] = subject
            commits.append(c)
            n += 1

        # Local branches that exist only on this machine.
        for ln in git(path, "for-each-ref", "refs/heads",
                      "--format=%(refname:short)%1f%(upstream)%1f%(committerdate:iso-strict)").splitlines():
            bname, upstream, cdate = (ln.split("\x1f") + ["", ""])[:3]
            if not in_year(cfg, cdate):
                continue
            ahead = git(path, "rev-list", "--count", bname, "--not", "--remotes").strip() if has_remote else "1"
            if not upstream and ahead not in ("", "0"):
                branches.append({"repo": name, "branch": bname, "last_commit": cdate,
                                 "commits_only_here": int(ahead) if ahead.isdigit() else None})

        for ln in git(path, "stash", "list", "--format=%aI").splitlines():
            if in_year(cfg, ln):
                stashes.append({"repo": name, "ts": ln.strip()})

        prev = repo_meta.get(name)
        meta = {"path": path, "has_remote": has_remote, "commits": n, **_ai_artifacts(cfg, path, since, until)}
        if prev:  # another clone of the same repo: keep the busiest path, add up what it found
            meta["path"] = prev["path"] if prev["commits"] >= n else path
            meta["commits"] = prev["commits"] + n  # SHAs are deduped later; this is only a hint
            meta["mcp_server"] = prev["mcp_server"] or meta["mcp_server"]
            meta["skills_changed"] = sorted(set(prev["skills_changed"]) | set(meta["skills_changed"]))
        repo_meta[name] = meta

    # the same commit shows up once per clone and worktree; say how many distinct ones are the user's
    unique = len({c["sha"] for c in commits})
    dupes = f" ({len(commits)} counting each clone and worktree)" if unique != len(commits) else ""
    log(f"{unique} of your commits{dupes}, {len(branches)} local-only branches, {len(stashes)} stashes"
        + (f"; {len(failed)} repos unreadable (see warnings)" if failed else ""))
    if ignored_refs:
        log(f"ignored {ignored_refs} refs outside branches and tags (agent checkpoints and the like)")
    return write_source(cfg, "local_git", {
        "commits": commits, "local_branches": branches, "stashes": stashes, "repos": repo_meta, "paths": paths,
        "unreadable": failed, "ignored_refs": ignored_refs,
    })


def _ai_artifacts(cfg, path, since, until):
    """Skills (SKILL.md) the user changed this year, and whether the repo is an MCP server."""
    files = git(path, "ls-files").splitlines()
    manifests = [f for f in files if os.path.basename(f) in MCP_MANIFESTS and "node_modules" not in f][:20]
    mcp = any(MCP_MARKER.search(git(path, "show", f"HEAD:{f}")) for f in manifests)
    skills = set()
    if any(f.endswith("SKILL.md") for f in files):
        out = git(path, "log", *REFS, f"--since={since}", f"--until={until}",
                  "--format=%x1e%ae%x1f%an", "--name-only", "--", "*SKILL.md")
        for chunk in out.split("\x1e")[1:]:
            lines = chunk.strip("\n").split("\n")
            email, aname = (lines[0].split("\x1f") + [""])[:2]
            if is_me(cfg, email, aname):
                for f in lines[1:]:
                    if f.endswith("SKILL.md"):
                        parent = os.path.dirname(f).replace("\\", "/")
                        skills.add(os.path.basename(parent) if parent else
                                   os.path.basename(path.rstrip("/\\")))
    return {"mcp_server": mcp, "skills_changed": sorted(skills)}
