"""GitHub: commits, PRs, reviews, contribution calendar, languages, Copilot coding-agent PRs."""
import urllib.parse

from .common import HttpError, allow_hosts, http, log, qs, secret, write_source

API = "https://api.github.com"

GQL = """
query($from: DateTime!, $to: DateTime!) {
  viewer {
    login name
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions totalPullRequestContributions
      totalPullRequestReviewContributions totalIssueContributions
      totalRepositoriesWithContributedCommits restrictedContributionsCount
      contributionCalendar { totalContributions weeks { contributionDays { date contributionCount } } }
      commitContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate primaryLanguage { name }
                     languages(first: 10, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name } } } }
        contributions { totalCount }
      }
    }
  }
}"""


BRAG_GQL = """
query($from: DateTime!, $to: DateTime!) {
  viewer {
    login
    repositories(ownerAffiliations: OWNER, first: 100, orderBy: {field: CREATED_AT, direction: DESC}) {
      nodes { nameWithOwner isPrivate isFork createdAt stargazerCount forkCount
              releases(first: 50, orderBy: {field: CREATED_AT, direction: DESC}) { nodes { publishedAt } } }
    }
    contributionsCollection(from: $from, to: $to) {
      commitContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate owner { __typename login } } contributions { totalCount } }
      pullRequestContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate owner { __typename login } } contributions { totalCount } }
    }
  }
}"""


def session(cfg):
    """(api, graphql url, headers) for the signed-in user: a token from GITHUB_TOKEN or `gh auth token`."""
    src = cfg["sources"].get("github", {})
    token = secret(src, default_env="GITHUB_TOKEN") or secret({"token_command": ["gh", "auth", "token"]})
    if not token:
        raise SystemExit("GitHub: no token. Set GITHUB_TOKEN or run `gh auth login`.")
    api = src.get("api_url", API).rstrip("/")
    allow_hosts(urllib.parse.urlparse(api).hostname)  # the API of a source the user has, now it's in use
    gql_url = api[:-len("/v3")] + "/graphql" if api.endswith("/api/v3") else f"{api}/graphql"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
         "X-GitHub-Api-Version": "2022-11-28"}
    return api, gql_url, h


def _count(api, h, q):
    """How many issues or PRs a search matches (one call; no items kept)."""
    try:
        res, _ = http("GET", f"{api}/search/issues?" + qs({"q": q, "per_page": 1}), h)
        return res.get("total_count", 0)
    except HttpError as e:
        log(f"search '{q[:40]}...' failed ({e.status})")
        return None


def brag(api, gql_url, h, y):
    """Humblebrag counts for the copy (not new slides): repos created this year, stars and forks on the
    user's own repos, releases published, orgs contributed to, and which repos are private."""
    gql, _ = http("POST", gql_url, h, {"query": BRAG_GQL, "variables": {
        "from": f"{y}-01-01T00:00:00Z", "to": f"{y}-12-31T23:59:59Z"}})
    if gql.get("errors"):
        raise SystemExit(f"GitHub GraphQL error: {gql['errors']}")
    v = gql["data"]["viewer"]
    login = v["login"]
    own = [r for r in v["repositories"]["nodes"] if not r["isFork"]]
    cc = v["contributionsCollection"]
    contributed = cc["commitContributionsByRepository"] + cc["pullRequestContributionsByRepository"]
    orgs = sorted({c["repository"]["owner"]["login"] for c in contributed
                   if c["repository"]["owner"]["__typename"] == "Organization"})
    private = {r["nameWithOwner"]: r["isPrivate"] for r in v["repositories"]["nodes"]}
    private.update({c["repository"]["nameWithOwner"]: c["repository"]["isPrivate"] for c in contributed})
    return {
        "login": login,
        "repos_created": sum(1 for r in own if r["createdAt"][:4] == str(y)),
        "stars": sum(r["stargazerCount"] for r in own),
        "forks": sum(r["forkCount"] for r in own),
        "releases": sum(1 for r in own for rel in r["releases"]["nodes"]
                        if (rel.get("publishedAt") or "")[:4] == str(y)),
        "orgs_contributed_to": len(orgs), "orgs": orgs,
        "private": private,
    }


def preflight(cfg, other_repos=()):
    """A light pass for Intake: who is signed in, the year's totals, and the brag counts. No commit
    search (that's `collect`), so it takes seconds. other_repos: `owner/name` of local repos owned by
    someone else, whose visibility Intake shows (orgs that restrict contribution data hide it)."""
    api, gql_url, h = session(cfg)
    y = int(cfg["year"])
    gql, _ = http("POST", gql_url, h, {"query": GQL, "variables": {
        "from": f"{y}-01-01T00:00:00Z", "to": f"{y}-12-31T23:59:59Z"}})
    if gql.get("errors"):
        raise SystemExit(f"GitHub GraphQL error: {gql['errors']}")
    viewer = gql["data"]["viewer"]
    cc, login = viewer["contributionsCollection"], viewer["login"]
    out = {"login": login, "name": viewer.get("name"),
           "totals": {k: v for k, v in cc.items() if k.startswith("total") or k.startswith("restricted")},
           "repos": {r["repository"]["nameWithOwner"]: r["contributions"]["totalCount"]
                     for r in cc["commitContributionsByRepository"]},
           "prs_opened": _count(api, h, f"is:pr author:{login} created:{y}-01-01..{y}-12-31"),
           "prs_merged": _count(api, h, f"is:pr author:{login} is:merged created:{y}-01-01..{y}-12-31"),
           "copilot_agent_prs": _count(api, h, f"is:pr author:app/copilot-swe-agent involves:{login} "
                                               f"created:{y}-01-01..{y}-12-31")}
    out.update({k: v for k, v in brag(api, gql_url, h, y).items() if k != "login"})
    for full in [r for r in other_repos if r not in out["private"]][:30]:
        try:
            meta, _ = http("GET", f"{api}/repos/{full}", h)
            out["private"][full] = bool(meta.get("private"))
        except HttpError as e:
            if e.status == 404:  # GitHub says 404 for a private repo the token can't see
                out["private"][full] = True
    return out


def collect(cfg):
    api, gql_url, h = session(cfg)
    y = int(cfg["year"])

    gql, _ = http("POST", gql_url, h, {"query": GQL, "variables": {
        "from": f"{y}-01-01T00:00:00Z", "to": f"{y}-12-31T23:59:59Z"}})
    if gql.get("errors"):
        raise SystemExit(f"GitHub GraphQL error: {gql['errors']}")
    viewer = gql["data"]["viewer"]
    login = viewer["login"]
    cc = viewer["contributionsCollection"]
    log(f"signed in as {login}")

    calendar = {d["date"]: d["contributionCount"]
                for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]}
    repos = {}
    for r in cc["commitContributionsByRepository"]:
        repo = r["repository"]
        repos[repo["nameWithOwner"]] = {
            "private": repo["isPrivate"],
            "primary_language": (repo["primaryLanguage"] or {}).get("name"),
            "languages": {e["node"]["name"]: e["size"] for e in repo["languages"]["edges"]},
            "commit_contributions": r["contributions"]["totalCount"],
        }

    # Commit timestamps + SHAs, month by month (search caps each query at 1000 results).
    commits, gaps = [], []  # gaps: what a failed search left out, so the result isn't a silent 0
    for m in range(1, 13):
        start = f"{y}-{m:02d}-01"
        end = f"{y + (m == 12)}-{(m % 12) + 1:02d}-01"
        q = f"author:{login} author-date:{start}..{end}"
        for page in range(1, 11):
            try:
                res, _ = http("GET", f"{api}/search/commits?" + qs({"q": q, "per_page": 100, "page": page}), h)
            except HttpError as e:
                log(f"commit search stopped ({e.status})")
                gaps.append(f"commits for {start[:7]}: {_why(e)}")
                break
            for it in res.get("items", []):
                ts = it["commit"]["author"]["date"]
                if ts[:7] != start[:7]:
                    continue
                commits.append({"sha": it["sha"], "repo": it["repository"]["full_name"], "ts": ts,
                                "pushed": True})
            if len(res.get("items", [])) < 100:
                break

    prs = _search_issues(api, h, f"is:pr author:{login} created:{y}-01-01..{y}-12-31", "PRs", gaps)

    # contributionsCollection leaves out repos in orgs that restrict contribution data, so any repo
    # the user committed to or opened PRs in without language info gets it from the REST API.
    touched = {c["repo"] for c in commits} | {p["repository_url"].split("/repos/")[-1] for p in prs}
    for full in sorted(touched - set(repos))[:100]:
        try:
            langs, _ = http("GET", f"{api}/repos/{full}/languages", h)
            meta, _ = http("GET", f"{api}/repos/{full}", h)
        except HttpError as e:
            log(f"languages for {full} unavailable ({e.status})")
            continue
        repos[full] = {"private": meta.get("private"), "primary_language": meta.get("language"),
                       "languages": langs or {}, "commit_contributions": None}
    issues = _search_issues(api, h, f"is:issue author:{login} created:{y}-01-01..{y}-12-31", "issues", gaps)
    copilot_prs = _search_issues(api, h, f"is:pr author:app/copilot-swe-agent involves:{login} created:{y}-01-01..{y}-12-31",
                                 "Copilot agent PRs", gaps)

    copilot_metrics = None
    org = (cfg["sources"].get("copilot") or {}).get("org")
    if org:
        try:
            copilot_metrics, _ = http("GET", f"{api}/orgs/{org}/copilot/metrics?per_page=100", h)
        except HttpError as e:
            log(f"Copilot org metrics unavailable ({e.status}); needs org admin + Copilot Business/Enterprise")

    try:
        extra = brag(api, gql_url, h, y)
    except (HttpError, SystemExit, KeyError, TypeError) as e:  # brag counts are copy material, never a blocker
        log(f"repo stars, releases and orgs unavailable ({e})")
        extra = None
    log(f"{len(commits)} commits, {len(prs)} PRs, {len(issues)} issues, {len(copilot_prs)} Copilot agent PRs")
    return write_source(cfg, "github", {
        "login": login, "name": viewer.get("name"),
        "totals": {k: v for k, v in cc.items() if k.startswith("total") or k.startswith("restricted")},
        "calendar": calendar, "repos": repos, "commits": commits,
        "prs": [{"repo": p["repository_url"].split("/repos/")[-1], "ts": p["created_at"],
                 "merged": bool((p.get("pull_request") or {}).get("merged_at")),
                 "closed_ts": p.get("closed_at")} for p in prs],
        "issues": [{"project": i["repository_url"].split("/repos/")[-1], "created": i["created_at"],
                    "closed": i.get("closed_at"), "kind": "issue"} for i in issues],
        "copilot_agent_prs": [{"repo": p["repository_url"].split("/repos/")[-1], "ts": p["created_at"],
                               "merged": bool((p.get("pull_request") or {}).get("merged_at"))} for p in copilot_prs],
        "copilot_metrics": copilot_metrics,
        "brag": extra,
        **({"incomplete": gaps} if gaps else {}),
    })


def _why(e):
    return "rate limit" if "rate limit" in str(e).lower() else f"HTTP {e.status}"


def _search_issues(api, h, q, label="search", gaps=None):
    out = []
    for page in range(1, 11):
        try:
            res, _ = http("GET", f"{api}/search/issues?" + qs({"q": q, "per_page": 100, "page": page}), h)
        except HttpError as e:
            log(f"search '{q[:40]}…' stopped ({e.status})")
            if gaps is not None:
                gaps.append(f"{label}: {_why(e)}")
            break
        out += res.get("items", [])
        if len(res.get("items", [])) < 100:
            break
    return out
