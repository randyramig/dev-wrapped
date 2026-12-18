"""Azure DevOps, Jira and Linear collectors."""
import urllib.parse

from .common import HttpError, basic, http, in_year, is_me, log, qs, secret, write_source


# ================================================================ Azure DevOps

def collect_azure_devops(cfg):
    src = cfg["sources"]["azure_devops"]
    org = src["organization"].rstrip("/")
    base = org if org.startswith("http") else f"https://dev.azure.com/{org}"
    pat = secret(src, default_env="AZURE_DEVOPS_PAT")
    if pat:
        h = {"Authorization": basic("", pat)}
    else:
        tok = secret({"token_command": src.get("token_command") or
                      ["az", "account", "get-access-token", "--resource", "499b84ac-1321-427f-aa17-267ca6975798",
                       "--query", "accessToken", "-o", "tsv"]})
        if not tok:
            raise SystemExit("Azure DevOps: set AZURE_DEVOPS_PAT, or sign in with `az login`.")
        h = {"Authorization": f"Bearer {tok}"}
    v = "api-version=7.1"
    y = int(cfg["year"])

    me, _ = http("GET", f"{base}/_apis/connectionData", h)
    my_id = me["authenticatedUser"]["id"]
    projects = src.get("projects")
    if not projects:
        res, _ = http("GET", f"{base}/_apis/projects?{v}&$top=500", h)
        projects = [p["name"] for p in res["value"]]
    log(f"Azure DevOps: {len(projects)} projects")

    commits, prs, items = [], [], []
    emails = cfg.get("author_emails") or [None]
    for proj in projects:
        pq = urllib.parse.quote(proj)
        try:
            repos, _ = http("GET", f"{base}/{pq}/_apis/git/repositories?{v}", h)
        except HttpError as e:
            log(f"{proj}: repos unavailable ({e.status})")
            repos = {"value": []}
        for repo in repos["value"]:
            if repo.get("isDisabled"):
                continue
            rname = f"{proj}/{repo['name']}"
            seen = set()
            for email in emails:
                skip = 0
                while True:
                    params = {"searchCriteria.fromDate": f"{y}-01-01", "searchCriteria.toDate": f"{y}-12-31T23:59:59",
                              "searchCriteria.$top": 1000, "searchCriteria.$skip": skip,
                              "searchCriteria.author": email}
                    try:
                        res, _ = http("GET", f"{base}/{pq}/_apis/git/repositories/{repo['id']}/commits?{v}&" + qs(params), h)
                    except HttpError:
                        break
                    for c in res["value"]:
                        a = c.get("author", {})
                        if c["commitId"] in seen or not is_me(cfg, a.get("email"), a.get("name")):
                            continue
                        seen.add(c["commitId"])
                        cc = c.get("changeCounts") or {}
                        commits.append({"sha": c["commitId"], "repo": rname, "ts": a.get("date"), "pushed": True,
                                        "files": sum(cc.values()) if cc else None})
                    if len(res["value"]) < 1000:
                        break
                    skip += 1000
        # Pull requests I created
        skip = 0
        while True:
            params = {"searchCriteria.creatorId": my_id, "searchCriteria.status": "all",
                      "$top": 500, "$skip": skip}
            try:
                res, _ = http("GET", f"{base}/{pq}/_apis/git/pullrequests?{v}&" + qs(params), h)
            except HttpError:
                break
            for p in res["value"]:
                if in_year(cfg, p.get("creationDate")):
                    prs.append({"repo": f"{proj}/{p['repository']['name']}", "ts": p["creationDate"],
                                "merged": p.get("status") == "completed", "closed_ts": p.get("closedDate")})
            if len(res["value"]) < 500:
                break
            skip += 500
        # Work items assigned to me, touched this year. WIQL sent to Azure DevOps, not SQL;
        # the only value put in is the year, an int.
        since = f"{int(y)}-01-01"
        query = ("SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = @project "  # nosec B608
                 "AND [System.AssignedTo] = @Me AND [System.ChangedDate] >= '" + since + "'")
        wiql = {"query": query}
        try:
            res, _ = http("POST", f"{base}/{pq}/_apis/wit/wiql?{v}", h, wiql)
            ids = [w["id"] for w in res.get("workItems", [])]
        except HttpError as e:
            log(f"{proj}: work items unavailable ({e.status})")
            ids = []
        fields = "System.WorkItemType,System.State,System.CreatedDate,Microsoft.VSTS.Common.ClosedDate"
        for i in range(0, len(ids), 200):
            batch = ",".join(map(str, ids[i:i + 200]))
            res, _ = http("GET", f"{base}/_apis/wit/workitems?ids={batch}&fields={fields}&{v}", h)
            for w in res["value"]:
                f = w["fields"]
                items.append({"project": proj, "kind": f.get("System.WorkItemType"),
                              "created": f.get("System.CreatedDate"),
                              "closed": f.get("Microsoft.VSTS.Common.ClosedDate")})

    log(f"ADO: {len(commits)} commits, {len(prs)} PRs, {len(items)} work items")
    return write_source(cfg, "azure_devops", {"commits": commits, "prs": prs, "issues": items})


# ================================================================ Jira

def collect_jira(cfg):
    src = cfg["sources"]["jira"]
    base = src["base_url"].rstrip("/")
    token = secret(src, default_env="JIRA_API_TOKEN")
    if not token:
        raise SystemExit("Jira: set JIRA_API_TOKEN (Cloud API token, or a Server/DC personal access token).")
    cloud = "atlassian.net" in base or src.get("cloud")
    h = {"Accept": "application/json",
         "Authorization": basic(src["email"], token) if cloud else f"Bearer {token}"}
    y = int(cfg["year"])
    jql = src.get("jql") or (f'(assignee = currentUser() OR reporter = currentUser()) '
                             f'AND updated >= "{y}-01-01" ORDER BY created ASC')
    fields = "created,resolutiondate,issuetype,status,project,assignee"
    issues = []
    if cloud:
        token_ = None
        while True:
            params = {"jql": jql, "fields": fields, "maxResults": 100, "nextPageToken": token_}
            res, _ = http("GET", f"{base}/rest/api/3/search/jql?" + qs(params), h)
            issues += res.get("issues", [])
            token_ = res.get("nextPageToken")
            if not token_ or res.get("isLast"):
                break
    else:
        start = 0
        while True:
            res, _ = http("GET", f"{base}/rest/api/2/search?" + qs(
                {"jql": jql, "fields": fields, "maxResults": 100, "startAt": start}), h)
            issues += res.get("issues", [])
            start += len(res.get("issues", []))
            if start >= res.get("total", 0) or not res.get("issues"):
                break
    out = []
    for i in issues:
        f = i["fields"]
        out.append({"project": (f.get("project") or {}).get("key"),
                    "kind": (f.get("issuetype") or {}).get("name"),
                    "created": f.get("created"), "closed": f.get("resolutiondate"),
                    "status": ((f.get("status") or {}).get("statusCategory") or {}).get("key")})
    log(f"Jira: {len(out)} issues")
    return write_source(cfg, "jira", {"issues": out})


# ================================================================ Linear

LINEAR_Q = """
query($after: String, $since: DateTimeOrDuration!) {
  viewer { name assignedIssues(first: 100, after: $after, filter: {updatedAt: {gte: $since}}) {
    nodes { createdAt completedAt canceledAt estimate team { key name } project { name } labels { nodes { name } } }
    pageInfo { hasNextPage endCursor } } }
}"""


def collect_linear(cfg):
    src = cfg["sources"].get("linear", {})
    key = secret(src, default_env="LINEAR_API_KEY")
    if not key:
        raise SystemExit("Linear: set LINEAR_API_KEY (Settings → Security & access → Personal API keys).")
    h = {"Authorization": key}
    after, nodes = None, []
    while True:
        res, _ = http("POST", "https://api.linear.app/graphql", h,
                      {"query": LINEAR_Q, "variables": {"after": after, "since": f"{cfg['year']}-01-01T00:00:00Z"}})
        if res.get("errors"):
            raise SystemExit(f"Linear error: {res['errors']}")
        ai = res["data"]["viewer"]["assignedIssues"]
        nodes += ai["nodes"]
        if not ai["pageInfo"]["hasNextPage"]:
            break
        after = ai["pageInfo"]["endCursor"]
    out = [{"project": (n.get("project") or {}).get("name") or (n.get("team") or {}).get("name"),
            "kind": "issue", "created": n["createdAt"], "closed": n.get("completedAt"),
            "estimate": n.get("estimate"),
            "labels": [l["name"] for l in (n.get("labels") or {}).get("nodes", [])]} for n in nodes]
    log(f"Linear: {len(out)} issues")
    return write_source(cfg, "linear", {"issues": out})
