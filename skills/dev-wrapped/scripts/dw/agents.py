"""Agentic coding sessions from local logs: Claude Code, OpenAI Codex CLI and VS Code Copilot Chat.

Only counts and timestamps leave this module. Prompts and responses are never stored.
"""
import glob
import json
import os
import re
import urllib.parse
from collections import Counter
from datetime import datetime, timezone

from . import discover
from .common import in_year, log, parse_ts, write_source

IDLE_GAP_MIN = 10  # gaps longer than this don't count as active time
SLASH_RE = re.compile(r"<command-name>/?([\w:.-]+)</command-name>")


def _active_minutes(stamps):
    stamps = sorted(s for s in stamps if s)
    total = 0.0
    for a, b in zip(stamps, stamps[1:]):
        gap = (b - a).total_seconds() / 60
        if gap <= IDLE_GAP_MIN:
            total += gap
    return round(total, 1)


def _iter_jsonl(path):
    try:
        with open(path, errors="replace") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue
    except OSError:
        return


# ---------------------------------------------------------------- Claude Code

def _project(cwd):
    """The folder a session ran in, as a project name. A session started in a home folder
    (C:\\Users\\me, /home/me) belongs to no project."""
    path = (cwd or "").rstrip("/\\")
    if not path:
        return None
    parent = os.path.basename(os.path.dirname(path.replace("\\", "/"))).lower()
    if parent in ("users", "home") or path.replace("\\", "/") == "/root":
        return None
    return os.path.basename(path.replace("\\", "/"))


def claude_code_sessions(cfg, roots):
    sessions = {}
    for root in roots:
        for path in glob.glob(os.path.join(os.path.expanduser(root), "*", "**", "*.jsonl"), recursive=True):
            for ev in _iter_jsonl(path):
                ts = parse_ts(ev.get("timestamp"))
                if not ts or not in_year(cfg, ts):
                    continue
                sid = ev.get("sessionId") or os.path.splitext(os.path.basename(path))[0]
                s = sessions.setdefault(sid, {"tool": "Claude Code", "id": sid, "project": None,
                                              "stamps": [], "prompts": 0, "turns": 0, "tokens_in": 0,
                                              "tokens_out": 0, "tokens_cache_read": 0, "tools": Counter(),
                                              "models": Counter(), "subagent_events": 0,
                                              "skills": Counter(), "commands": Counter()})
                if ev.get("cwd") and not s.get("_cwd_seen"):
                    s["_cwd_seen"] = True
                    s["project"] = _project(ev["cwd"])
                s["stamps"].append(ts)
                if ev.get("isSidechain"):
                    s["subagent_events"] += 1
                msg = ev.get("message") or {}
                if ev.get("type") == "user" and not ev.get("isSidechain") and not ev.get("isMeta"):
                    content = msg.get("content")
                    if isinstance(content, str) or (isinstance(content, list) and any(
                            isinstance(c, dict) and c.get("type") == "text" for c in content)):
                        s["prompts"] += 1
                    text = content if isinstance(content, str) else " ".join(
                        c.get("text", "") for c in content or [] if isinstance(c, dict))
                    for cmd in SLASH_RE.findall(text or ""):  # /name typed by the user
                        s["commands"][cmd] += 1
                elif ev.get("type") == "assistant":
                    s["turns"] += 1
                    u = msg.get("usage") or {}
                    s["tokens_in"] += (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
                    s["tokens_cache_read"] += u.get("cache_read_input_tokens") or 0
                    s["tokens_out"] += u.get("output_tokens") or 0
                    if msg.get("model") and not str(msg["model"]).startswith("<"):
                        s["models"][msg["model"]] += 1
                    for c in msg.get("content") or []:
                        if isinstance(c, dict) and c.get("type") == "tool_use":
                            s["tools"][c.get("name", "?")] += 1
                            if c.get("name") == "Skill":  # Claude invoking a skill on its own
                                inp = c.get("input") or {}
                                name = inp.get("skill") or inp.get("command") or inp.get("name")
                                if name:
                                    s["skills"][str(name).lstrip("/")] += 1
    return list(sessions.values())


# ---------------------------------------------------------------- Codex CLI

def codex_sessions(cfg, roots):
    out = []
    for root in roots:
        for path in glob.glob(os.path.join(os.path.expanduser(root), "**", "*.jsonl"), recursive=True):
            s = {"tool": "Codex", "id": path, "project": None, "stamps": [], "prompts": 0, "turns": 0,
                 "tokens_in": 0, "tokens_out": 0, "tokens_cache_read": 0, "tools": Counter(),
                 "models": Counter(), "subagent_events": 0}
            for ev in _iter_jsonl(path):
                ts = parse_ts(ev.get("timestamp"))
                if ts:
                    s["stamps"].append(ts)
                p = ev.get("payload") or {}
                t = ev.get("type")
                if t == "session_meta" and p.get("cwd"):
                    s["project"] = _project(p["cwd"])
                elif t == "turn_context" and p.get("model"):
                    s["models"][p["model"]] += 1
                elif t == "response_item":
                    if p.get("type") == "message" and p.get("role") == "user":
                        s["prompts"] += 1
                    elif p.get("type") == "message" and p.get("role") == "assistant":
                        s["turns"] += 1
                    elif p.get("type") in ("function_call", "local_shell_call", "custom_tool_call"):
                        s["tools"][p.get("name") or p.get("type")] += 1
                elif t == "event_msg" and p.get("type") == "token_count":
                    tot = ((p.get("info") or {}).get("total_token_usage") or {})
                    if tot:
                        s["tokens_in"] = tot.get("input_tokens", 0)
                        s["tokens_cache_read"] = tot.get("cached_input_tokens", 0)
                        s["tokens_out"] = tot.get("output_tokens", 0) + tot.get("reasoning_output_tokens", 0)
            if s["stamps"] and in_year(cfg, min(s["stamps"])):
                out.append(s)
    return out


# ---------------------------------------------------------------- VS Code Copilot Chat

def _new_session(tool, sid, project):
    return {"tool": tool, "id": sid, "project": project, "stamps": [], "prompts": 0, "turns": 0,
            "tokens_in": 0, "tokens_out": 0, "tokens_cache_read": 0, "tools": Counter(),
            "models": Counter(), "subagent_events": 0, "skills": Counter(), "commands": Counter()}


def _replay(path):
    """A chat session file: either one JSON object, or a JSONL log of edits to it (kind 0 sets the
    whole object, kind 1 sets the value at path k, kind 2 appends to the list at path k)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    if path.endswith(".json"):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None
    state = None
    for line in text.splitlines():
        try:
            op = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind, keys, val = op.get("kind"), op.get("k") or [], op.get("v")
        if kind == 0:
            state = val
            continue
        if state is None or not keys:
            continue
        try:
            node = state
            for key in keys[:-1]:
                node = node[key]
            last = keys[-1]
            if kind == 1:
                if isinstance(node, list) and last == len(node):
                    node.append(val)
                else:
                    node[last] = val
            elif kind == 2:
                target = node[last] if not (isinstance(node, list) and last >= len(node)) else None
                if isinstance(target, list):
                    target.extend(val if isinstance(val, list) else [val])
                else:
                    node[last] = list(val) if isinstance(val, list) else [val]
        except (KeyError, IndexError, TypeError):
            continue
    return state


def _workspace_project(session_file):
    """workspaceStorage/<id>/workspace.json names the folder the chat ran in."""
    ws = os.path.join(os.path.dirname(os.path.dirname(session_file)), "workspace.json")
    try:
        with open(ws, encoding="utf-8") as f:
            uri = (json.load(f) or {}).get("folder") or ""
    except (OSError, ValueError):
        return None
    return _project(urllib.parse.unquote(uri).split("://", 1)[-1])


def copilot_chat_sessions(cfg, user_dirs):
    """Chat and agent-mode sessions from VS Code's Copilot Chat. Counts only: never the prompt text."""
    out = []
    for ud in user_dirs:
        for path in discover.copilot_chat_files(ud):
            state = _replay(path)
            if not isinstance(state, dict):
                continue
            reqs = [r for r in state.get("requests") or [] if isinstance(r, dict)]
            if not reqs:
                continue
            s = _new_session("Copilot Chat", state.get("sessionId") or path, _workspace_project(path))
            for r in reqs:
                ts = r.get("timestamp")
                if not isinstance(ts, (int, float)):
                    continue
                start = datetime.fromtimestamp(ts / 1000, timezone.utc)
                if not in_year(cfg, start):
                    continue
                s["stamps"].append(start)
                result = r.get("result") or {}
                elapsed = (result.get("timings") or {}).get("totalElapsed")
                if isinstance(elapsed, (int, float)) and elapsed > 0:
                    s["stamps"].append(datetime.fromtimestamp((ts + elapsed) / 1000, timezone.utc))
                s["prompts"] += 1
                s["turns"] += 1
                meta = result.get("metadata") or {}
                s["tokens_in"] += meta.get("promptTokens") or 0
                s["tokens_out"] += meta.get("outputTokens") or 0
                model = meta.get("resolvedModel") or r.get("modelId")
                if model:
                    s["models"][str(model).split("/")[-1]] += 1
                for part in r.get("response") or []:
                    if not isinstance(part, dict) or part.get("kind") != "toolInvocationSerialized":
                        continue
                    tool = str(part.get("toolId") or "?")
                    src = part.get("source") or {}
                    if src.get("type") == "mcp" and src.get("serverLabel"):
                        # same shape as Claude Code's tool names, so MCP usage adds up across tools
                        tool = f"mcp__{src['serverLabel']}__{tool}"
                    s["tools"][tool] += 1
            if s["stamps"]:
                out.append(s)
    return out


def collect(cfg):
    src = cfg["sources"].get("agents", {})
    homes = discover.homes()  # this machine's home plus WSL homes on Windows
    cc_roots = src.get("claude_code_dirs") or [
        os.path.join(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude"), "projects"), "~/.config/claude/projects",
        *[os.path.join(h, ".claude", "projects") for h in homes[1:]]]
    codex_roots = src.get("codex_dirs") or [
        os.path.join(os.environ.get("CODEX_HOME", "~/.codex"), "sessions"),
        *[os.path.join(h, ".codex", "sessions") for h in homes[1:]]]
    sessions = []
    if src.get("claude_code", True):
        cc = claude_code_sessions(cfg, cc_roots)
        log(f"Claude Code: {len(cc)} sessions")
        sessions += cc
    if src.get("codex", True):
        cx = codex_sessions(cfg, codex_roots)
        log(f"Codex: {len(cx)} sessions")
        sessions += cx
    if src.get("copilot_chat", True):
        cp = copilot_chat_sessions(cfg, src.get("copilot_chat_dirs") or discover.vscode_user_dirs())
        log(f"Copilot Chat: {len(cp)} sessions")
        sessions += cp

    clean = []
    for s in sessions:
        s.pop("_cwd_seen", None)
        s.setdefault("skills", Counter())
        s.setdefault("commands", Counter())
        stamps = sorted(s.pop("stamps"))
        if not stamps:
            continue
        s["start"] = stamps[0].isoformat()
        s["end"] = stamps[-1].isoformat()
        s["active_minutes"] = _active_minutes(stamps)
        s["hours"] = Counter(t.astimezone().hour for t in stamps)
        s["tools"] = dict(s["tools"])
        s["skills"] = dict(s["skills"])
        s["commands"] = dict(s["commands"])
        s["models"] = dict(s["models"])
        s["hours"] = dict(s["hours"])
        clean.append(s)
    return write_source(cfg, "agents", {"sessions": clean, "installed_skills": installed_skills(cfg)})


def installed_skills(cfg):
    """Skills on this machine: personal ones in ~/.claude/skills (likely written by the user, though
    some are copied in) and ones that came with plugins. Names and dates only."""
    home = os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude"))
    out = []
    for p in glob.glob(os.path.join(home, "skills", "*", "SKILL.md")):
        d = os.path.dirname(p)
        name = os.path.basename(d)
        if name.startswith("."):
            continue
        mtime = datetime.fromtimestamp(os.path.getmtime(p), timezone.utc).isoformat()
        out.append({"name": name, "origin": "personal", "linked": os.path.islink(d), "modified": mtime})
    seen = set()
    for p in glob.glob(os.path.join(home, "plugins", "cache", "*", "*", "*", "skills", "*", "SKILL.md")):
        parts = p.replace("\\", "/").split("/")
        plugin, name = parts[-5], parts[-2]
        if (plugin, name) not in seen:
            seen.add((plugin, name))
            out.append({"name": name, "plugin": plugin, "origin": "plugin"})
    return out
