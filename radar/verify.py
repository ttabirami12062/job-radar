"""Check a job's real posting date at its source, the way you'd check Ashby's publishedAt
or Greenhouse's first_published by hand. Lists and LinkedIn show when *they* found or
reposted a job, which can be months after the company posted it.

real_date(job) -> (datetime or None, how)   None means it couldn't be verified.
"""
import re
import threading
import urllib.request
from datetime import datetime, timezone

import html

from radar.sources import UA, day_to_time, get_json, get_text, parse_time, strip_html

_ashby_cache, _lock = {}, threading.Lock()


def resolve(url):
    # Short links (go.vansh.nyc) redirect to the company's real job page.
    if "go.vansh.nyc" not in url:
        return url
    req = urllib.request.Request(url, headers=UA, method="HEAD")
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.geturl()


def _day(s):
    try:
        return day_to_time(datetime.strptime(s[:10], "%Y-%m-%d").date(), datetime.now(timezone.utc))
    except (TypeError, ValueError):
        return None


def ats_date(url):
    """(date, how, description) from the company's own job board."""
    m = re.search(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/([\w-]+)/jobs/(\d+)", url)
    if m:
        j = get_json(f"https://boards-api.greenhouse.io/v1/boards/{m[1]}/jobs/{m[2]}")
        return parse_time(j.get("first_published")), "greenhouse first_published", strip_html(html.unescape(j.get("content") or ""))
    m = re.search(r"jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})", url)
    if m:
        slug = m[1]
        with _lock:
            board = _ashby_cache.get(slug)
        if board is None:
            board = {j["id"]: j for j in get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}").get("jobs", [])}
            with _lock:
                _ashby_cache[slug] = board
        j = board.get(m[2])
        if not j:
            return None, "no longer on the Ashby board", ""
        return parse_time(j.get("publishedAt")), "ashby publishedAt", j.get("descriptionPlain") or strip_html(j.get("descriptionHtml") or "")
    m = re.search(r"jobs\.lever\.co/([^/?#]+)/([0-9a-f-]{36})", url)
    if m:
        j = get_json(f"https://api.lever.co/v0/postings/{m[1]}/{m[2]}")
        desc = "\n".join([j.get("descriptionPlain") or ""] + [l.get("text", "") + "\n" + strip_html(l.get("content", "")) for l in j.get("lists") or []])
        return datetime.fromtimestamp(j["createdAt"] / 1000, tz=timezone.utc), "lever createdAt", desc
    m = re.search(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)(/job/[^?#]+)", url)
    if m:
        info = get_json(f"https://{m[1]}.{m[2]}.myworkdayjobs.com/wday/cxs/{m[1]}/{m[3]}{m[4]}").get("jobPostingInfo", {})
        return _day(info.get("startDate")), "workday startDate", strip_html(info.get("jobDescription") or "")
    m = re.search(r"jobs\.smartrecruiters\.com/([\w-]+)/(\d+)", url)
    if m:
        j = get_json(f"https://api.smartrecruiters.com/v1/companies/{m[1]}/postings/{m[2]}")
        sections = (j.get("jobAd") or {}).get("sections") or {}
        desc = "\n".join(strip_html(v.get("text", "")) for v in sections.values() if isinstance(v, dict))
        return parse_time(j.get("releasedDate")), "smartrecruiters releasedDate", desc
    return None, "company site we can't read dates from", ""


def linkedin_apply_url(job_id):
    page = get_text(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}")
    m = re.search(r'id="applyUrl"[^>]*>\s*<!--"([^"]+)"', page)
    if not m:
        return None
    m2 = re.search(r"[?&]url=([^&]+)", m[1])
    return urllib.request.unquote(m2[1]) if m2 else None


def real_date(job):
    """(date, how). Fills job['description'] from the company's board when it can."""
    try:
        if "jobright.ai" in job["url"]:
            return None, "Jobright link (no company page to check)"
        if job["ats"] == "linkedin":
            target = linkedin_apply_url(job["key"].split(":")[-1])
            if not target:
                return None, "LinkedIn Easy Apply (no company page to check)"
            target_url = target
        else:
            target_url = resolve(job["url"])
        date, how, desc = ats_date(target_url)
        if desc and not job.get("description"):
            job["description"] = desc[:20000]
        return date, how
    except Exception as e:
        return None, f"couldn't check ({str(e)[:60]})"
