"""GitHub: commits, PRs, reviews, contribution calendar, languages, Copilot coding-agent PRs."""
from .common import HttpError, http, log, qs, secret, write_source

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


def collect(cfg):
    src = cfg["sources"].get("github", {})
    token = secret(src, default_env="GITHUB_TOKEN") or secret({"token_command": ["gh", "auth", "token"]})
    if not token:
        raise SystemExit("GitHub: no token. Set GITHUB_TOKEN or run `gh auth login`.")
    api = src.get("api_url", API).rstrip("/")
    gql_url = api[:-len("/v3")] + "/graphql" if api.endswith("/api/v3") else f"{api}/graphql"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
         "X-GitHub-Api-Version": "2022-11-28"}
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
    commits = []
    for m in range(1, 13):
        start = f"{y}-{m:02d}-01"
        end = f"{y + (m == 12)}-{(m % 12) + 1:02d}-01"
        q = f"author:{login} author-date:{start}..{end}"
        for page in range(1, 11):
            try:
                res, _ = http("GET", f"{api}/search/commits?" + qs({"q": q, "per_page": 100, "page": page}), h)
            except HttpError as e:
                log(f"commit search stopped ({e.status})")
                break
            for it in res.get("items", []):
                ts = it["commit"]["author"]["date"]
                if ts[:7] != start[:7]:
                    continue
                commits.append({"sha": it["sha"], "repo": it["repository"]["full_name"], "ts": ts,
                                "pushed": True})
            if len(res.get("items", [])) < 100:
                break

    prs = _search_issues(api, h, f"is:pr author:{login} created:{y}-01-01..{y}-12-31")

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
    issues = _search_issues(api, h, f"is:issue author:{login} created:{y}-01-01..{y}-12-31")
    copilot_prs = _search_issues(api, h, f"is:pr author:app/copilot-swe-agent involves:{login} created:{y}-01-01..{y}-12-31")

    copilot_metrics = None
    org = (cfg["sources"].get("copilot") or {}).get("org")
    if org:
        try:
            copilot_metrics, _ = http("GET", f"{api}/orgs/{org}/copilot/metrics?per_page=100", h)
        except HttpError as e:
            log(f"Copilot org metrics unavailable ({e.status}); needs org admin + Copilot Business/Enterprise")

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
    })


def _search_issues(api, h, q):
    out = []
    for page in range(1, 11):
        try:
            res, _ = http("GET", f"{api}/search/issues?" + qs({"q": q, "per_page": 100, "page": page}), h)
        except HttpError as e:
            log(f"search '{q[:40]}…' stopped ({e.status})")
            break
        out += res.get("items", [])
        if len(res.get("items", [])) < 100:
            break
    return out
