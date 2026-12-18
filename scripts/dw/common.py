"""Shared helpers: config, secrets, HTTP, time ranges, privacy."""
import base64
import json
import os
import shlex
import shutil
# Runs sign-in CLIs (gh, az) as argument lists, never through a shell.
import subprocess  # nosec B404
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

CONFIG_NAME = "dev-wrapped.config.json"
# Files in data/ that aren't collected sources: the aggregate, the copy, and the working files of
# Preflight, Intake and the wrap.md review
NOT_SOURCES = ("wrapped", "copy", "preflight", "mcp", "wrap-base")


# ---------------------------------------------------------------- config

def load_config(workdir):
    path = os.path.join(workdir, CONFIG_NAME)
    if not os.path.exists(path):
        sys.exit(f"No {CONFIG_NAME} in {workdir}. Run `wrapped.py init` first.")
    with open(path, encoding="utf-8-sig") as f:  # save_config writes UTF-8; -sig: an editor's byte-order mark
        cfg = json.load(f)
    cfg.setdefault("year", datetime.now().year)
    cfg.setdefault("author_emails", [])
    cfg.setdefault("author_names", [])
    cfg.setdefault("sources", {})
    cfg.setdefault("privacy", {})
    cfg["_workdir"] = os.path.abspath(workdir)
    load_dotenv(os.path.join(workdir, ".env"))
    allow_config_hosts(cfg)
    return cfg


def data_dir(cfg):
    d = os.path.join(cfg["_workdir"], "data")
    os.makedirs(d, exist_ok=True)
    return d


def write_source(cfg, name, payload):
    payload.setdefault("source", name)
    payload["collected_at"] = datetime.now(timezone.utc).isoformat()
    path = os.path.join(data_dir(cfg), f"{name}.json")
    with open(path, "w") as f:
        json.dump(payload, f, indent=1, default=str)
    return path


def load_dotenv(path):
    """Minimal .env loader. Never overrides variables already set."""
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            v = v.strip().strip('"').strip("'")
            os.environ.setdefault(k, v)


def _argv(cmd):
    """A command as an argument list, never a shell string: ["gh", "auth", "token"], or a string split
    the way a POSIX shell would split it (no pipes, globs or variables). The program is looked up on
    PATH so Windows wrappers such as az.cmd are found without a shell."""
    argv = list(cmd) if isinstance(cmd, (list, tuple)) else shlex.split(str(cmd))
    if argv:
        argv[0] = shutil.which(argv[0]) or argv[0]
    return argv


def secret(src_cfg, key="token_env", default_env=None, command_key="token_command"):
    """Resolve a secret from an env var name or a command the user already signs in with (`gh auth
    token`). Never from the config file itself, and the command never runs through a shell."""
    env_name = src_cfg.get(key) or default_env
    if env_name and os.environ.get(env_name):
        return os.environ[env_name]
    cmd = src_cfg.get(command_key)
    if cmd:
        try:
            # An argument list from the user's own config, run without a shell.
            out = subprocess.run(_argv(cmd), shell=False, capture_output=True, text=True, timeout=60)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return None


# ---------------------------------------------------------------- time

def year_bounds(cfg):
    y = int(cfg["year"])
    return f"{y}-01-01T00:00:00Z", f"{y}-12-31T23:59:59Z"


def parse_ts(s):
    if s is None:
        return None
    if isinstance(s, (int, float)):
        v = s / 1000 if s > 1e12 else s
        return datetime.fromtimestamp(v, tz=timezone.utc)
    s = str(s).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    # Jira style +0000 offsets
    if len(s) > 5 and (s[-5] in "+-") and s[-4:].isdigit() and s[-3] != ":":
        s = s[:-2] + ":" + s[-2:]
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def in_year(cfg, ts):
    dt = parse_ts(ts) if not isinstance(ts, datetime) else ts
    return dt is not None and dt.year == int(cfg["year"])


# ---------------------------------------------------------------- http

# The only hosts `http()` will call: the APIs of sources enabled in the config, plus hosts a bundled
# collector declares (HOSTS) when it's enabled. Anything else is refused, so a config typo or a
# tampered file can't send data somewhere unexpected.
_allowed_hosts = set()


def allow_hosts(*hosts):
    _allowed_hosts.update(h.lower() for h in hosts if h)


def _host(url):
    return (urllib.parse.urlparse(url).hostname or "").lower()


def allow_config_hosts(cfg):
    src = cfg.get("sources") or {}
    on = lambda name: isinstance(src.get(name), dict) and src[name].get("enabled")  # noqa: E731
    if on("github"):
        allow_hosts(_host(src["github"].get("api_url") or "https://api.github.com"))
    if on("azure_devops"):
        org = str(src["azure_devops"].get("organization") or "")
        allow_hosts(_host(org) if org.startswith("http") else "dev.azure.com")
    if on("jira") and src["jira"].get("base_url"):
        allow_hosts(_host(src["jira"]["base_url"]))
    if on("linear"):
        allow_hosts("api.linear.app")


class HttpError(Exception):
    def __init__(self, status, body, url):
        super().__init__(f"HTTP {status} for {url}: {body[:300]}")
        self.status = status
        self.body = body


RATE_WAIT_MAX = 65  # seconds: a search window resets within a minute


def _rate_limited(code, text, headers):
    """Seconds until a rate limit resets, or None when the error isn't one (GitHub: a 403 or 429
    saying "rate limit", or X-RateLimit-Remaining: 0, with the reset time in X-RateLimit-Reset)."""
    headers = headers or {}
    if code not in (403, 429):
        return None
    if "rate limit" not in (text or "").lower() and str(headers.get("X-RateLimit-Remaining")) != "0":
        return None
    try:
        return max(1, int(headers.get("X-RateLimit-Reset")) - int(time.time()) + 1)
    except (TypeError, ValueError):
        try:
            return max(1, int(headers.get("Retry-After")))
        except (TypeError, ValueError):
            return 61


def http(method, url, headers=None, body=None, retries=3):
    if not url.lower().startswith("https://"):
        raise ValueError(f"refusing {url}: only https:// API calls are made")
    if _host(url) not in _allowed_hosts:
        raise ValueError(f"refusing {url}: {_host(url) or 'that host'} isn't the API of a source enabled in the config "
                         f"(allowed: {', '.join(sorted(_allowed_hosts)) or 'none'})")
    data = None
    headers = dict(headers or {})
    headers.setdefault("User-Agent", "dev-wrapped")
    if body is not None:
        data = json.dumps(body).encode()
        headers.setdefault("Content-Type", "application/json")
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            # https only, and the host is on the allowlist (checked above).
            with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310
                raw = r.read().decode() or "null"
                return json.loads(raw), dict(r.headers)
        except urllib.error.HTTPError as e:
            text = e.read().decode(errors="replace")
            limited = _rate_limited(e.code, text, e.headers)
            if limited is not None:
                # GitHub's search allows 30 calls a minute and answers the 31st with a 403: wait for
                # the window to reset. The hourly limit is too long to wait for here.
                if limited <= RATE_WAIT_MAX and attempt < retries:
                    log(f"waiting {limited}s for the API's rate limit")
                    time.sleep(limited)
                    continue
                reset = time.strftime("%H:%M", time.localtime(time.time() + limited))
                raise HttpError(e.code, f"rate limit; resets at {reset}. {text[:200]}", url) from None
            if e.code in (429, 502, 503, 504) and attempt < retries:
                wait = int(e.headers.get("Retry-After") or 2 ** (attempt + 1))
                time.sleep(min(wait, 60))
                continue
            raise HttpError(e.code, text, url) from None
        except urllib.error.URLError:
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise


def basic(user, pw):
    # HTTP Basic auth (RFC 7617) for Jira and Azure DevOps tokens: base64 here is encoding, not hiding
    return "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()


def qs(params):
    return urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})


def log(msg):
    print(f"  {msg}", file=sys.stderr)


# ---------------------------------------------------------------- authors

def is_me(cfg, email=None, name=None):
    emails = [e.lower() for e in cfg.get("author_emails", [])]
    names = [n.lower() for n in cfg.get("author_names", [])]
    if not emails and not names:
        return True
    if email and email.lower() in emails:
        return True
    if name and name.lower() in names:
        return True
    return False


# ---------------------------------------------------------------- languages

EXT_LANG = {
    ".py": "Python", ".ipynb": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".dart": "Dart", ".go": "Go",
    ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".swift": "Swift", ".m": "Objective-C",
    ".c": "C", ".h": "C", ".cc": "C++", ".cpp": "C++", ".cxx": "C++", ".hpp": "C++", ".hh": "C++",
    ".cs": "C#", ".fs": "F#", ".vb": "Visual Basic", ".rb": "Ruby", ".php": "PHP", ".scala": "Scala",
    ".ex": "Elixir", ".exs": "Elixir", ".erl": "Erlang", ".clj": "Clojure", ".hs": "Haskell", ".lua": "Lua",
    ".r": "R", ".jl": "Julia", ".sql": "SQL", ".sh": "Shell", ".bash": "Shell", ".zsh": "Shell",
    ".ps1": "PowerShell", ".html": "HTML", ".htm": "HTML", ".css": "CSS", ".scss": "SCSS", ".sass": "SCSS",
    ".less": "CSS", ".vue": "Vue", ".svelte": "Svelte", ".astro": "Astro", ".tf": "HCL", ".hcl": "HCL",
    ".bicep": "Bicep", ".yml": "YAML", ".yaml": "YAML", ".toml": "TOML", ".json": "JSON", ".md": "Markdown",
    ".mdx": "Markdown", ".gradle": "Groovy", ".groovy": "Groovy", ".zig": "Zig", ".nim": "Nim",
    ".sol": "Solidity", ".graphql": "GraphQL", ".gql": "GraphQL", ".proto": "Protocol Buffers",
    ".dockerfile": "Dockerfile",
}
# Languages that count as "code" for top-language rankings (config/markup is still tracked).
NON_CODE = {"JSON", "YAML", "TOML", "Markdown"}


def lang_for(path):
    base = os.path.basename(path).lower()
    if base == "dockerfile":
        return "Dockerfile"
    if base in ("makefile", "gnumakefile"):
        return "Makefile"
    _, ext = os.path.splitext(base)
    return EXT_LANG.get(ext)
