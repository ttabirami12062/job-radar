"""Read jobs straight from company job boards (Greenhouse, Lever, Ashby, Workday).

Every fetcher returns the same shape, so the filters never care where a job came from.
"""
import html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

UA = {"User-Agent": "Mozilla/5.0 (job-radar personal job search)"}


# Workday rate-limits hard (HTTP 429) when many companies are asked at once.
WORKDAY_SLOTS = threading.Semaphore(5)
# Workday refuses an address after a quick burst, so space its requests out. 0 on the Mac;
# the GitHub Workday slices set WORKDAY_INTERVAL (seconds between requests on that machine).
_WD_LOCK = threading.Lock()
_WD_NEXT = [0.0]
# url -> description of Workday jobs already read on an earlier run (filled by the GitHub
# Workday slices from jobs.db), so a job seen again isn't asked for a second time.
WORKDAY_KNOWN = {}


def workday_json(url, body=None):
    interval = float(os.environ.get("WORKDAY_INTERVAL") or 0)
    for attempt in range(3):
        if interval:
            with _WD_LOCK:
                wait = _WD_NEXT[0] - time.time()
                if wait > 0:
                    time.sleep(wait)
                _WD_NEXT[0] = time.time() + interval
        try:
            return get_json(url, body)
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 2 or not interval:
                raise
            # Told to slow down: pause this whole machine's Workday requests for a minute.
            with _WD_LOCK:
                _WD_NEXT[0] = time.time() + 60
WORKABLE_SLOTS = threading.Semaphore(2)


def get_json(url, body=None, timeout=20, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {**UA, **(headers or {})}
    if data:
        headers["Content-Type"] = "application/json"
    for attempt in range(4):
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 3:
                raise
            # Wait as long as the site asks (capped), else 4s, 8s, 16s.
            wait = e.headers.get("Retry-After") if e.headers else None
            time.sleep(min(int(wait), 60) if wait and wait.isdigit() else 2 ** (attempt + 2))


def parse_time(s):
    # Python 3.9's fromisoformat can't read "Z" or 2-digit fractions, so tidy first.
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    m = re.match(r"(.*T\d\d:\d\d:\d\d)(\.\d+)?(.*)", s)
    if m:
        frac = (m.group(2) or ".0")[1:7].ljust(6, "0")
        s = f"{m.group(1)}.{frac}{m.group(3)}"
    try:
        t = datetime.fromisoformat(s)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def strip_html(s):
    s = html.unescape(s or "")
    s = re.sub(r"<(br|/p|/li|/div|/h\d)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"[ \t]+", " ", html.unescape(s)).strip()


def job(company, ats, job_id, title, location, url, posted_at, description, posted_label=""):
    return {
        "key": f"{ats}:{company}:{job_id}",
        "company": company,
        "ats": ats,
        "title": (title or "").strip(),
        "location": (location or "").strip(),
        "url": url,
        "posted_at": posted_at.astimezone(timezone.utc).isoformat() if posted_at else None,
        "posted_label": posted_label,
        "description": description or "",
    }


def greenhouse(slug):
    d = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", timeout=40)
    out = []
    for j in d.get("jobs", []):
        # first_published is the real post date; updated_at changes on every edit,
        # which is how old jobs sneak back in as "new" on other sites.
        posted = parse_time(j.get("first_published")) or parse_time(j.get("updated_at"))
        out.append(job(j.get("company_name") or slug, "greenhouse", j["id"], j["title"],
                       (j.get("location") or {}).get("name"), j["absolute_url"], posted,
                       strip_html(j.get("content"))))
    return out


def lever(slug):
    d = get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json", timeout=40)
    out = []
    for j in d:
        posted = datetime.fromtimestamp(j["createdAt"] / 1000, tz=timezone.utc) if j.get("createdAt") else None
        lists = "\n".join(f"{l.get('text', '')}\n{strip_html(l.get('content'))}" for l in j.get("lists", []))
        desc = "\n".join([j.get("descriptionPlain") or "", lists, j.get("additionalPlain") or ""])
        cats = j.get("categories") or {}
        loc = cats.get("location") or ", ".join(cats.get("allLocations") or [])
        out.append(job(slug, "lever", j["id"], j["text"], loc, j["hostedUrl"], posted, desc))
    return out


def ashby(slug):
    d = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=40)
    out = []
    for j in d.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        if j.get("isRemote") and "remote" not in " ".join(locs).lower():
            locs.append("Remote")
        out.append(job(slug, "ashby", j["id"], j["title"], " / ".join(l for l in locs if l),
                       j["jobUrl"], parse_time(j.get("publishedAt")), j.get("descriptionPlain")))
    return out


WORKDAY_MAX_RESULTS = 400  # newest first, so this only matters for very big employers


def workday_posted(label, now):
    # Workday only says "Posted Today" / "Posted Yesterday" / "Posted 3 Days Ago".
    label = (label or "").lower()
    if "today" in label:
        return now
    if "yesterday" in label:
        # Could be anywhere from 24 to 47 hours ago, so don't count it as fresh by date alone.
        return now - timedelta(hours=36)
    m = re.search(r"(\d+)\+? days", label)
    return now - timedelta(days=int(m.group(1))) if m else None


def workday(slug, title_ok=None):
    with WORKDAY_SLOTS:
        return _workday(slug, title_ok)


def _workday(slug, title_ok=None, host=None, link_base=None):
    tenant, wd, site = slug.split("|")
    base = host or f"https://{tenant}.{wd}.myworkdayjobs.com"
    link_base = link_base or f"{base}/{site}"
    api = f"{base}/wday/cxs/{tenant}/{site}"
    now = datetime.now(timezone.utc)
    seen, out = set(), []
    # With no search word Workday lists the newest jobs first (after a few pinned ones), so read
    # pages only while they still hold jobs from the last 2 days: usually 1-2 requests per company
    # instead of ~10, which keeps Workday from refusing us.
    pages, offset = [], 0
    while offset < WORKDAY_MAX_RESULTS:
        d = workday_json(f"{api}/jobs", {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": ""})
        pages.append(d)
        offset += 20
        posts = d.get("jobPostings") or []
        dates = [workday_posted(p.get("postedOn", ""), now) for p in posts]
        recent = [t for t in dates if t is not None and now - t <= timedelta(days=2)]
        if not posts or not recent or offset >= (d.get("total") or 0):
            break
    for d in pages:
        for p in d.get("jobPostings", []):
            path = p.get("externalPath")
            if not path or path in seen:
                continue
            seen.add(path)
            label = p.get("postedOn", "")
            posted = workday_posted(label, now)
            # Descriptions cost one extra request each, so only fetch them for
            # fresh jobs whose title already looks right.
            # "Posted Today"/"Yesterday" only: older ones are past the 24-hour window anyway.
            desc = WORKDAY_KNOWN.get(f"{link_base}{path}", "")
            if (not desc and (not posted or now - posted <= timedelta(hours=36))
                    and (title_ok is None or title_ok(p.get("title", "")))):
                try:
                    info = workday_json(f"{api}{path}").get("jobPostingInfo", {})
                    desc = strip_html(info.get("jobDescription"))
                except Exception:
                    pass
            # The same job shows up under several career sites (External, external, annarbor),
            # so key it on the requisition id at the end of the path.
            req = re.sub(r"-\d+$", "", path.rsplit("_", 1)[-1]).lower()
            loc = p.get("locationsText") or ""
            if not loc or re.match(r"\d+ locations", loc, re.I):
                loc = f"{loc} {path.split('/')[2].replace('-', ' ')}".strip()
            out.append(job(tenant, "workday", req, p.get("title"), loc,
                           f"{link_base}{path}", posted, desc, label))
    return out


FETCHERS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "workday": workday}


# ── MORE COMPANY JOB SYSTEMS ──
# Sources whose dates are only a day (or missing) are "coarse": the filters lean on
# when we first saw the job instead of trusting the date alone.
COARSE = {"workday", "amazon", "oracle", "workable", "icims", "list", "linkedin", "tiktok", "rippling", "eightfold"}


def day_to_time(d, now):
    # A date with no time counts as noon local time that day (never in the future):
    # today's jobs are fresh, the day before yesterday's never are.
    if not d:
        return None
    noon = datetime(d.year, d.month, d.day, 12).astimezone(timezone.utc)
    return min(noon, now)


def amazon(_slug="amazon"):
    now = datetime.now(timezone.utc)
    out = []
    for cat in ["software-development", "machine-learning-science"]:
        for offset in range(0, 300, 100):
            d = get_json("https://www.amazon.jobs/en/search.json?base_query=&sort=recent&country=USA"
                         f"&result_limit=100&offset={offset}&category%5B%5D={cat}")
            for j in d.get("jobs", []):
                try:
                    day = datetime.strptime(j["posted_date"], "%B %d, %Y").date()
                except (KeyError, ValueError):
                    day = None
                desc = "\n".join(strip_html(j.get(k)) for k in ("description", "basic_qualifications", "preferred_qualifications"))
                out.append(job("Amazon", "amazon", j["id_icims"], j["title"], j.get("normalized_location"),
                               "https://www.amazon.jobs" + j["job_path"], day_to_time(day, now), desc,
                               j.get("posted_date", "")))
            if len(d.get("jobs", [])) < 100:
                break
    return out


def smartrecruiters(slug, title_ok=None):
    out, offset = [], 0
    while offset < 500:
        d = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&offset={offset}")
        for p in d.get("content", []):
            loc = p.get("location") or {}
            posted = parse_time(p.get("releasedDate"))
            desc = ""
            if posted and datetime.now(timezone.utc) - posted <= timedelta(days=1) and (title_ok is None or title_ok(p["name"])):
                try:
                    ad = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{p['id']}").get("jobAd", {})
                    desc = "\n".join(strip_html(s.get("text")) for s in (ad.get("sections") or {}).values() if isinstance(s, dict))
                except Exception:
                    pass
            # Country codes like "MA" (Morocco) or "TN" (Tunisia) look like US states, so spell it out.
            country = (loc.get("country") or "").lower()
            country = "United States" if country == "us" else f"{country.upper()} (abroad)" if country else ""
            place = ", ".join(x for x in [loc.get("city"), loc.get("region"), country] if x)
            if loc.get("remote"):
                place += " (Remote)"
            out.append(job((p.get("company") or {}).get("name") or slug, "smartrecruiters", p["id"], p["name"],
                           place, f"https://jobs.smartrecruiters.com/{slug}/{p['id']}", posted, desc))
        offset += 100
        if offset >= d.get("totalFound", 0):
            break
    return out


def workable(slug, title_ok=None):
    with WORKABLE_SLOTS:
        return _workable(slug, title_ok)


def _workable(slug, title_ok=None):
    # The public widget feed (what companies embed on their sites) has dates and descriptions
    # in one request; the v3 search API rate-limits for a whole day.
    d = get_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true")
    now = datetime.now(timezone.utc)
    out = []
    for p in d.get("jobs", []):
        try:
            day = datetime.strptime(p.get("published_on") or p.get("created_at") or "", "%Y-%m-%d").date()
        except ValueError:
            day = None
        place = ", ".join(x for x in [p.get("city"), p.get("state"), p.get("country")] if x)
        if p.get("telecommuting"):
            place += " (Remote)"
        out.append(job(d.get("name") or slug, "workable", p["shortcode"], p["title"], place,
                       p.get("url") or f"https://apply.workable.com/{slug}/j/{p['shortcode']}/",
                       day_to_time(day, now), strip_html(p.get("description")), p.get("published_on", "")))
    return out


def oracle(slug, title_ok=None):
    host, site = slug.split("|")
    base = f"https://{host}/hcmRestApi/resources/latest"
    now = datetime.now(timezone.utc)
    seen, out = set(), []
    for term in ["software", "machine learning", "developer"]:
        d = get_json(f"{base}/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations"
                     f"&finder=findReqs;siteNumber={site},keyword={urllib.request.quote(term)},sortBy=POSTING_DATES_DESC,limit=50")
        for r in (d.get("items") or [{}])[0].get("requisitionList", []):
            if r["Id"] in seen:
                continue
            seen.add(r["Id"])
            try:
                day = datetime.strptime(r.get("PostedDate", ""), "%Y-%m-%d").date()
            except ValueError:
                day = None
            desc = ""
            if day and day >= (now - timedelta(days=1)).date() and (title_ok is None or title_ok(r["Title"])):
                try:
                    det = get_json(f"{base}/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
                                   f"&finder=ById;Id=%22{r['Id']}%22,siteNumber={site}")["items"][0]
                    desc = "\n".join(strip_html(det.get(k)) for k in ("ExternalDescriptionStr", "ExternalQualificationsStr", "ExternalResponsibilitiesStr"))
                except Exception:
                    pass
            locs = [r.get("PrimaryLocation") or ""] + [s.get("Name", "") for s in r.get("secondaryLocations") or []]
            out.append(job(host.split(".")[0], "oracle", r["Id"], r["Title"], " / ".join(l for l in locs if l),
                           f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{r['Id']}",
                           day_to_time(day, now), desc, r.get("PostedDate", "")))
    return out


def get_text(url, timeout=20):
    return get_page(url, timeout)[0]


def get_page(url, timeout=20):
    """Returns (text, final url after redirects)."""
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace"), r.geturl()


def icims(host, title_ok=None):
    # iCIMS has no feed and usually no dates; links on the search page are the jobs.
    out, seen = [], set()
    for term in ["software", "machine learning", "developer"]:
        page = get_text(f"https://{host}/jobs/search?ss=1&in_iframe=1&searchKeyword={urllib.request.quote(term)}")
        for m in re.finditer(r'href="(https://[^"]+?/jobs/(\d+)/[^"]+?/job)[^"]*"[^>]*>(.*?)</a>', page, re.S):
            url, jid = m.group(1), m.group(2)
            title = re.sub(r"\s+", " ", re.sub(r"(External )?Job (Posting )?Title", "", strip_html(m.group(3)), flags=re.I)).strip()
            if jid in seen or not title or title.lower() in ("apply", "view job"):
                continue
            seen.add(jid)
            out.append(job(host.split(".")[0].replace("careers-", ""), "icims", jid, title, "", url, None, ""))
    # Descriptions only for titles that already look right (one request each).
    for j in out:
        if title_ok is None or title_ok(j["title"]):
            try:
                page = get_text(j["url"] + "?in_iframe=1")
                j["description"] = strip_html(page)[:20000]
                loc = re.search(r"(?:Job Locations?|Location)\s*</?[^>]*>\s*(?:<[^>]+>\s*)*([^<]{3,80})", page)
                if loc:
                    j["location"] = loc.group(1).strip()
            except Exception:
                pass
    return out


FETCHERS.update({"amazon": amazon, "smartrecruiters": smartrecruiters, "workable": workable,
                 "oracle": oracle, "icims": icims})


def eightfold(slug, title_ok=None):
    # Eightfold career sites (Microsoft, Qualcomm, John Deere...) share one search API.
    host, domain = slug.split("|")
    now = datetime.now(timezone.utc)
    out, seen = [], set()
    for term in ["software engineer", "machine learning", "developer"]:
        for start in range(0, 100, 10):
            d = get_json(f"https://{host}/api/pcsx/search?domain={domain}&query={urllib.request.quote(term)}"
                         f"&location=United%20States&start={start}&sort_by=timestamp").get("data") or {}
            positions = d.get("positions") or []
            for p in positions:
                if p["id"] in seen:
                    continue
                seen.add(p["id"])
                posted = datetime.fromtimestamp(p["postedTs"], tz=timezone.utc) if p.get("postedTs") else None
                desc = ""
                if posted and now - posted <= timedelta(days=1) and (title_ok is None or title_ok(p["name"])):
                    try:
                        det = get_json(f"https://{host}/api/pcsx/position_details?position_id={p['id']}&domain={domain}")
                        desc = strip_html((det.get("data") or {}).get("jobDescription"))
                    except Exception:
                        pass
                url = p.get("positionUrl") or f"/careers/job/{p['id']}"
                out.append(job(domain.split(".")[0], "eightfold", p["id"], p["name"],
                               " / ".join(p.get("standardizedLocations") or p.get("locations") or []),
                               url if url.startswith("http") else f"https://{host}{url}", posted, desc))
            # Sorted newest first: once a page is all older than 2 days, the rest are too.
            if len(positions) < 10 or all(p.get("postedTs", 0) < (now - timedelta(days=2)).timestamp() for p in positions):
                break
    return out


def tiktok(_slug="tiktok", title_ok=None):
    # No dates in TikTok's feed, so freshness comes from when we first saw each job.
    out, seen = [], set()
    for term in ["software engineer", "machine learning", "graduate"]:
        for offset in range(0, 1000, 100):
            d = get_json("https://api.lifeattiktok.com/api/v1/public/supplier/search/job/posts",
                         {"recruitment_id_list": [], "job_category_id_list": [], "subject_id_list": [],
                          "location_code_list": [], "keyword": term, "limit": 100, "offset": offset},
                         headers={"website-path": "tiktok"}).get("data") or {}
            posts = d.get("job_post_list") or []
            for p in posts:
                if p["id"] in seen:
                    continue
                seen.add(p["id"])
                places, c = [], p.get("city_info")
                while c:
                    places.append(c.get("en_name") or "")
                    c = c.get("parent")
                desc = f"{p.get('description') or ''}\n{p.get('requirement') or ''}"
                out.append(job("TikTok", "tiktok", p["id"], p["title"], ", ".join(dict.fromkeys(places)),
                               f"https://lifeattiktok.com/search/{p['id']}", None, desc))
            if len(posts) < 100:
                break
    return out


def rippling(slug, title_ok=None):
    # Rippling boards have no dates either; first-seen time decides freshness.
    out, page = [], 0
    while page < 10:
        d = get_json(f"https://ats.rippling.com/api/v2/board/{slug}/jobs?page={page}&pageSize=100")
        for p in d.get("items", []):
            locs = p.get("locations") or []
            out.append(job(slug, "rippling", p["id"], p["name"], " / ".join(l.get("name", "") for l in locs),
                           p["url"], None, ""))
        page += 1
        if page >= d.get("totalPages", 1):
            break
    return out


def workday_site(slug, title_ok=None):
    # Same Workday API on the wdN.myworkdaysite.com address some companies use.
    wd, tenant, site = slug.split("|")
    with WORKDAY_SLOTS:
        return _workday(f"{tenant}|{wd}|{site}", title_ok, host=f"https://{wd}.myworkdaysite.com",
                        link_base=f"https://{wd}.myworkdaysite.com/recruiting/{tenant}/{site}")


FETCHERS.update({"eightfold": eightfold, "tiktok": tiktok, "rippling": rippling, "workday_site": workday_site})
