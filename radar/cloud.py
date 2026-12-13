"""Send each finished run's job list to Supabase so the phone page can show it.

Only active when SUPABASE_URL and SUPABASE_SERVICE_KEY are set (GitHub Actions secrets).
Uses Supabase's REST API with the standard library, like the rest of Job Radar.
"""
import json
import os
import urllib.parse
import urllib.request


def _cfg():
    return os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_SERVICE_KEY", "")


def enabled():
    url, key = _cfg()
    return bool(url and key)


def _req(method, path, body=None, prefer=None):
    url, key = _cfg()
    headers = {"apikey": key, "Content-Type": "application/json"}
    if key.count(".") == 2:  # older JWT-style keys also go in Authorization
        headers["Authorization"] = f"Bearer {key}"
    if prefer:
        headers["Prefer"] = prefer
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{url}/rest/v1/{path}", data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def publish(jobs, run):
    """Replace the phone page's list with this run's jobs, then record the run."""
    rows = [{"key": j["key"], "job": j, "run_started": run["started"]} for j in jobs]
    for i in range(0, len(rows), 200):
        _req("POST", "shown_jobs?on_conflict=key", rows[i:i + 200], "resolution=merge-duplicates,return=minimal")
    _req("DELETE", "shown_jobs?run_started=neq." + urllib.parse.quote(run["started"]), prefer="return=minimal")
    _req("POST", "runs", [run], "resolution=merge-duplicates,return=minimal")
