"""WakaTime: coding time by day, top projects, languages and editors.

A drop-in collector, and the template for writing your own. Any .py file in scripts/dw/contrib/ (or in
<workdir>/collectors/ for personal ones, listed by file name in the config's "custom_collectors") that
defines NAME and collect(cfg, src_cfg) is picked up by `wrapped.py collect`. HOSTS names the API hosts it
calls; requests anywhere else are refused. Enable it in the config:

    "extras": [{"name": "wakatime", "via": "contrib", "enabled": true}]

Auth: WAKATIME_API_KEY in <workdir>/.env (https://wakatime.com/settings/api-key). Free accounts
only keep recent history, so the coverage field says what the numbers cover.
"""
import base64
from collections import Counter
from datetime import date, timedelta

from dw.common import HttpError, http, log, secret
from dw.extras import ingest_payload

NAME = "wakatime"
HOSTS = ("wakatime.com",)
API = "https://wakatime.com/api/v1/users/current/summaries"


def collect(cfg, src_cfg):
    key = secret(src_cfg, default_env="WAKATIME_API_KEY")
    if not key:
        raise SystemExit("WakaTime: set WAKATIME_API_KEY (https://wakatime.com/settings/api-key).")
    # HTTP Basic auth with the API key, as WakaTime documents: base64 is encoding, not hiding
    h = {"Authorization": "Basic " + base64.b64encode(key.encode()).decode()}
    y = int(cfg["year"])
    end_of_year = min(date(y, 12, 31), date.today())

    days = []
    start = date(y, 1, 1)
    while start <= end_of_year:  # a month per request keeps responses small
        end = min(date(start.year + start.month // 12, start.month % 12 + 1, 1) - timedelta(days=1), end_of_year)
        try:
            res, _ = http("GET", f"{API}?start={start}&end={end}", h)
            days += res.get("data", [])
        except HttpError as e:
            if e.status not in (402, 403):  # 402/403: outside the plan's history window
                raise
        start = end + timedelta(days=1)

    projects, langs, editors = Counter(), Counter(), Counter()
    events, total = [], 0.0
    for d in days:
        secs = (d.get("grand_total") or {}).get("total_seconds") or 0
        if not secs:
            continue
        total += secs
        events.append({"ts": d["range"]["date"] + "T12:00:00Z", "type": "coding", "minutes": round(secs / 60)})
        for p in d.get("projects", []):
            projects[p["name"]] += p["total_seconds"]
        for l in d.get("languages", []):
            langs[l["name"]] += l["total_seconds"]
        for e in d.get("editors", []):
            editors[e["name"]] += e["total_seconds"]
    if not events:
        raise SystemExit("WakaTime: no coding time recorded this year (or outside your plan's history).")
    log(f"WakaTime: {len(events)} days, {round(total / 3600)} hours")

    best = max(events, key=lambda e: e["minutes"])
    hours = lambda s: round(s / 3600, 1)  # noqa: E731
    payload = {
        "label": "WakaTime", "category": "time_tracking", "via": "contrib:wakatime",
        "coverage": {"from": events[0]["ts"][:10], "to": events[-1]["ts"][:10]},
        "events": events,
        "highlights": [
            {"id": "hours", "label": "hours of coding time", "value": hours(total), "unit": "hours", "hero": True},
            {"id": "days", "label": "days with coding time", "value": len(events), "unit": "days"},
            {"id": "best_day", "label": "longest day", "value": round(best["minutes"] / 60, 1), "unit": "hours"},
        ],
        "rankings": [
            {"id": "projects", "kind": "projects", "label": "Top WakaTime projects",
             "items": [{"name": n, "value": hours(s), "unit": "hours"} for n, s in projects.most_common(5)]},
            {"id": "editors", "label": "Editors",
             "items": [{"name": n, "value": hours(s), "unit": "hours"} for n, s in editors.most_common(5)]},
        ],
        "fun_facts": [f"Longest coding day: {round(best['minutes'] / 60, 1)} hours on {best['ts'][:10]}"] +
                     ([f"Most-used language: {langs.most_common(1)[0][0]}"] if langs else []),
    }
    return ingest_payload(cfg, NAME, payload)
