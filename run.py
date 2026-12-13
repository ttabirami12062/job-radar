"""Collect fresh jobs from every company board, filter them, and save the keepers.

    python3 run.py            # full run
    python3 run.py --limit 50 # quick test on 50 companies
"""
import argparse
import fcntl
import re
import subprocess
import json
import os
import sqlite3
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from radar import ai_review, filters, lists, match, verify
from datetime import timedelta
from radar.sources import COARSE, FETCHERS

ROOT = Path(__file__).parent
DATA = ROOT / "data"
DB = DATA / "jobs.db"
SEEDS = DATA / "seed_slugs.txt"
ATS_NAMES = {"gh": "greenhouse", "lever": "lever", "ashby": "ashby", "wd": "workday", "icims": "icims",
             "sr": "smartrecruiters", "workable": "workable", "oracle": "oracle", "ef": "eightfold",
             "rippling": "rippling", "wds": "workday_site"}
# When the same job shows up in several places, keep the copy with the best data.
SOURCE_RANK = {"greenhouse": 0, "lever": 0, "ashby": 0, "smartrecruiters": 0, "workday": 1, "oracle": 1,
               "amazon": 1, "workable": 1, "icims": 1, "eightfold": 1, "workday_site": 1, "tiktok": 1,
               "rippling": 1, "list": 2, "linkedin": 3}


def load_companies():
    out = []
    for line in SEEDS.read_text().splitlines():
        if line.strip():
            ats, slug = line.split(maxsplit=1)
            out.append((ATS_NAMES[ats], slug.strip()))
    return out


def open_db():
    db = sqlite3.connect(DB)
    db.execute("""create table if not exists jobs (
        key text primary key, company text, ats text, title text, location text, url text,
        posted_at text, first_seen text, last_seen text, years int, sponsorship text,
        keep int, reason text, status text default 'new', description text)""")
    db.execute("create table if not exists runs (started text, finished text, boards int, failed int, jobs_read int, kept int)")
    for col in ("match", "real_posted", "date_check", "notified", "ai", "shown"):
        try:
            db.execute(f"alter table jobs add column {col} text")
        except sqlite3.OperationalError:
            pass  # already there
    db.execute("create table if not exists boards (ats text, slug text, ok int, jobs int, error text, checked text, first_ok text, primary key (ats, slug))")
    return db


def title_ok(t):
    return filters.check_title(t) is None


source_secs = Counter()


# Workday answers "too many requests" (and even stops resolving) when asked too fast.
LANES = {"workday": 5, "workable": 2, "other": 24}
# A slow lane gives up on the boards it hasn't reached after this long; they're read next run.
LANE_BUDGET_SECS = 45 * 60
RUN_START = time.time()


def lane_of(ats):
    if os.environ.get("WORKDAY_PREFETCHED") and ats in ("workday", "workday_site"):
        return "other"  # already read on other machines; just loading saved results
    return {"workday": "workday", "workday_site": "workday", "workable": "workable"}.get(ats, "other")


def fetch(ats, slug, list_texts):
    if lane_of(ats) != "other" and time.time() - RUN_START > LANE_BUDGET_SECS:
        raise TimeoutError(f"skipped: {ats} still busy after {LANE_BUDGET_SECS // 60} min")
    t = time.time()
    try:
        return _fetch(ats, slug, list_texts)
    finally:
        source_secs[ats] += time.time() - t


def _prefetched():
    """Workday results saved by tools/workday_shard.py on separate machines (GitHub Actions)."""
    folder = os.environ.get("WORKDAY_PREFETCHED")
    out = {}
    if folder:
        for f in Path(folder).glob("*.json"):
            for r in json.loads(f.read_text()):
                out[(r["ats"], r["slug"])] = r
        print(f"  using saved results for {len(out)} Workday boards")
    return out


PREFETCHED = None
_PREFETCH_LOCK = threading.Lock()


def _fetch(ats, slug, list_texts):
    global PREFETCHED
    with _PREFETCH_LOCK:  # many threads start at once; load the saved results only once
        if PREFETCHED is None:
            PREFETCHED = _prefetched()
    saved = PREFETCHED.get((ats, slug))
    if saved:
        if saved["error"]:
            raise RuntimeError(saved["error"])
        return saved["jobs"]
    if ats == "list":
        return lists.lists_source(list_texts, title_ok)
    if ats == "linkedin":
        return lists.linkedin(title_ok)
    if ats in ("greenhouse", "lever", "ashby", "amazon"):
        return FETCHERS[ats](slug)
    return FETCHERS[ats](slug, title_ok=title_ok)


def same_job(j):
    norm = lambda s: re.sub(r"\b(inc|llc|corp|corporation|company|co|technologies|the|usa|us)\b|[^a-z0-9]", "",
                            re.sub(r"\([^)]*\)", "", (s or "").lower()))
    # "New Grad 2027: Associate Software Engineer" and "Associate Software Engineer New Grad" are one job.
    title = re.sub(r"\b(new grad(uate)?|20\d\d|start|grads?)\b", "", (j["title"] or "").lower())
    return norm(j["company"]), norm(title)


def same_link(j):
    # The same posting linked two ways: ".../en-US/bcbsma/job/..." vs ".../bcbsma/job/...", ".../apply".
    url = re.sub(r"[?#].*$", "", (j.get("url") or "").lower())
    url = re.sub(r"/[a-z]{2}-[a-z]{2}(?=/)|/apply/?$|/$", "", re.sub(r"^https?://(www\.)?", "", url))
    return url if "jobright.ai" not in url and "go.vansh" not in url else None


def merge_duplicates(kept):
    """One job per real posting, from the best source. Jobs are the same if their company + title
    or their link match."""
    group = {}
    def find(i):
        while group.setdefault(i, i) != i:
            i = group[i]
        return i
    seen = {}
    for i, j in enumerate(kept):
        for k in (("t",) + same_job(j), ("u", same_link(j))):
            if k[-1] is None:
                continue
            if k in seen:
                group[find(i)] = find(seen[k])
            else:
                seen[k] = i
    best = {}
    for i, j in enumerate(kept):
        g = find(i)
        if g not in best or SOURCE_RANK[j["ats"]] < SOURCE_RANK[best[g]["ats"]]:
            best[g] = j
    return list(best.values())


def refresh_seeds(list_texts):
    known = set(l.strip() for l in SEEDS.read_text().splitlines() if l.strip())
    new = lists.discover_seeds(list_texts.values()) - known
    if new:
        SEEDS.write_text("\n".join(sorted(known | new)) + "\n")
    return len(new)


ALERT_SCORE = 80
DATE_REASON = re.compile(r"older than|no date")


def ai_second_opinion(db, kept, reasons):
    """AI review of each new job (once per job). Drops only on quoted evidence."""
    if not ai_review.available():
        return kept
    todo = []
    for j in kept:
        cached = db.execute("select ai from jobs where key=?", (j["key"],)).fetchone()
        if cached and cached[0]:
            j["ai"] = json.loads(cached[0])
        elif len(j.get("description") or "") > 300:
            todo.append(j)
    print(f"\nAI review of {len(todo)} new jobs...")

    def one(j):
        try:
            return ai_review.review(j)
        except Exception as e:
            print(f"  AI review failed for {j['company']}: {str(e)[:80]}")
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        for j, r in zip(todo, pool.map(one, todo)):
            if r:
                j["ai"] = r
                db.execute("update jobs set ai=? where key=?", (json.dumps(r), j["key"]))
    out = []
    for j in kept:
        drop = (j.get("ai") or {}).get("drop")
        if drop:
            reasons[drop.split(" (")[0]] += 1
            reasons["KEPT"] -= 1
            db.execute("update jobs set keep=0, reason=? where key=?", (drop, j["key"]))
            continue
        out.append(j)
    db.commit()
    return out


def notify(jobs):
    """Mac notification for new strong matches. Each job is announced once."""
    if not jobs or sys.platform != "darwin":
        return
    fit = lambda j: (j.get("ai") or {}).get("fit_score") or j["match"]["score"]
    top = sorted(jobs, key=lambda j: -fit(j))
    lines = [f"{fit(j)}% {j['company']}: {j['title']}" for j in top[:3]]
    more = f" (+{len(jobs) - 3} more)" if len(jobs) > 3 else ""
    title = f"{len(jobs)} new strong match{'es' if len(jobs) > 1 else ''}{more}"
    body = " · ".join(lines).replace('"', "'")[:230]
    subprocess.run(["osascript", "-e", f'display notification "{body}" with title "Job Radar" subtitle "{title}" sound name "Glass"'],
                   check=False)


def main():
    # Only one run at a time (the 3-hourly schedule and the dashboard button can overlap).
    lock = open(DATA / "run.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Another run is already going; skipping this one.")
        return
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, help="only check this many companies (for testing)")
    ap.add_argument("--no-linkedin", action="store_true", help="skip LinkedIn this run")
    args = ap.parse_args()

    print("Reading daily new-grad lists...")
    list_texts = lists.download_lists()
    print(f"  {refresh_seeds(list_texts)} new company boards discovered")
    companies = load_companies()[: args.limit] if args.limit else load_companies()
    companies += [("amazon", "amazon"), ("tiktok", "tiktok"), ("list", "all")] + ([] if args.no_linkedin else [("linkedin", "all")])
    db = open_db()
    now = datetime.now(timezone.utc)
    now_s = now.isoformat()
    # Forget jobs that left their boards days ago (keeps the database small); applied/saved/hidden stay.
    db.execute("delete from jobs where status='new' and last_seen < ?", ((now - timedelta(days=4)).isoformat(),))
    db.commit()
    start = time.time()
    reasons, kept, total, failed = Counter(), [], 0, 0
    seen_keys = set()
    # Real post dates of every job read straight from a company board, so a list or LinkedIn
    # copy of the same job can borrow the company's date.
    board_dates = {}
    # Why the company's own post of a job was dropped (5+ years, no sponsorship...). Lists carry no
    # description, so their copy of the same job gets the same verdict.
    board_verdict = {}

    print(f"Checking {len(companies)} company job boards...")
    # Rate-limited sources get their own lanes, so waiting on Workday or Workable never
    # holds up Greenhouse, Ashby and the rest.
    pools = {lane: ThreadPoolExecutor(max_workers=size) for lane, size in LANES.items()}
    with pools["workday"], pools["workable"], pools["other"]:
        futures = {pools[lane_of(ats)].submit(fetch, ats, slug, list_texts): (ats, slug) for ats, slug in companies}
        for n, fut in enumerate(as_completed(futures), 1):
            ats, slug = futures[fut]
            try:
                jobs = fut.result()
                prev = db.execute("select first_ok from boards where ats=? and slug=?", (ats, slug)).fetchone()
                first_ok = (prev and prev[0]) or now_s
                db.execute("insert or replace into boards values (?,?,?,?,?,?,?)", (ats, slug, 1, len(jobs), None, now_s, first_ok))
            except Exception as e:
                failed += 1
                prev = db.execute("select first_ok from boards where ats=? and slug=?", (ats, slug)).fetchone()
                db.execute("insert or replace into boards values (?,?,?,?,?,?,?)", (ats, slug, 0, 0, str(e)[:200], now_s, prev and prev[0]))
                continue
            for j in jobs:
                if j["key"] in seen_keys:
                    continue
                seen_keys.add(j["key"])
                total += 1
                if j["ats"] not in ("list", "linkedin") and j["posted_at"]:
                    k = same_job(j)
                    board_dates[k] = min(board_dates.get(k, j["posted_at"]), j["posted_at"])
                row = db.execute("select first_seen, status from jobs where key=?", (j["key"],)).fetchone()
                j["first_seen"] = row[0] if row else now_s
                j["baseline"] = j["first_seen"] <= first_ok
                # "Posted Today" style sources get stamped with the time of this run; the job was
                # already up when we first saw it, so that's the latest it can have been posted.
                if (j["ats"] in COARSE and j["posted_at"]
                        and datetime.fromisoformat(j["first_seen"]) < datetime.fromisoformat(j["posted_at"])):
                    j["posted_at"] = j["first_seen"]
                status = row[1] if row else "new"
                # Judged against the time this board was read, so a long run can't shift the 24h window.
                keep, reason = filters.evaluate(j, datetime.now(timezone.utc))
                if j["ats"] not in ("list", "linkedin") and reason and not DATE_REASON.search(reason):
                    board_verdict[same_job(j)] = reason
                    if same_link(j):
                        board_verdict[same_link(j)] = reason
                reasons[reason or "KEPT"] += 1
                db.execute(
                    """insert into jobs (key, company, ats, title, location, url, posted_at, first_seen, last_seen,
                                        years, sponsorship, keep, reason, status, description)
                       values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       on conflict(key) do update set title=excluded.title, location=excluded.location,
                       posted_at=excluded.posted_at, last_seen=excluded.last_seen, years=excluded.years,
                       sponsorship=excluded.sponsorship, keep=excluded.keep, reason=excluded.reason,
                       description=excluded.description""",
                    (j["key"], j["company"], j["ats"], j["title"], j["location"], j["url"], j["posted_at"],
                     j["first_seen"], now_s, j["years"], j["sponsorship"], int(keep), reason, status,
                     j["description"] if keep else ""),
                )
                if keep:
                    kept.append(j)
            if n % 50 == 0:
                print(f"  {n}/{len(companies)} boards, {len(kept)} matches so far")
                db.commit()
    db.commit()

    # Lists and LinkedIn show when *they* found a job, so look up its real date at the source.
    to_check = []
    still = []
    for j in kept:
        verdict = board_verdict.get(same_job(j)) or board_verdict.get(same_link(j))
        if j["ats"] in ("list", "linkedin") and verdict:
            reasons["company's own post says no"] += 1
            reasons["KEPT"] -= 1
            db.execute("update jobs set keep=0, reason=? where key=?", (f"company's own post: {verdict}", j["key"]))
        else:
            still.append(j)
    kept = still
    for j in kept:
        if j["ats"] not in ("list", "linkedin"):
            j["date_check"] = f"date from {j['ats']}"
            continue
        on_board = board_dates.get(same_job(j))
        if on_board:
            j["real_posted"], j["date_check"] = on_board, "same job on the company's own board"
            continue
        cached = db.execute("select real_posted, date_check from jobs where key=?", (j["key"],)).fetchone()
        if cached and cached[0]:  # only a real date is remembered; failed checks retry next run
            j["real_posted"], j["date_check"] = cached
        else:
            to_check.append(j)
    print(f"\nChecking the real posting date of {len(to_check)} jobs from lists and LinkedIn...")
    with ThreadPoolExecutor(max_workers=3) as pool:
        for j, (real, how) in zip(to_check, pool.map(verify.real_date, to_check)):
            j["real_posted"] = real.isoformat() if real else None
            j["date_check"] = how if real else f"not verified: {how}"
            if j.get("description"):
                ok, why = filters.content_ok(j)
                if not ok:
                    j["dropped"] = f"company's own post: {why}"
    still = []
    for j in kept:
        if j.get("dropped"):
            reasons["company's own post says no"] += 1
            reasons["KEPT"] -= 1
            db.execute("update jobs set keep=0, reason=?, description=? where key=?", (j["dropped"], j["description"], j["key"]))
            continue
        if j.get("real_posted"):
            age_h = (now - datetime.fromisoformat(j["real_posted"])).total_seconds() / 3600
            if age_h > filters.MAX_AGE_HOURS:
                reason = f"really posted {age_h / 24:.0f} days ago ({j['date_check']})"
                reasons["really older (list showed it as new)"] += 1
                reasons["KEPT"] -= 1
                db.execute("update jobs set keep=0, reason=?, real_posted=?, date_check=? where key=?",
                           (reason, j["real_posted"], j["date_check"], j["key"]))
                continue
            j["posted_at"] = j["real_posted"]
        db.execute("update jobs set real_posted=?, date_check=?, posted_at=coalesce(?, posted_at), "
                   "description=coalesce(nullif(?, ''), description) where key=?",
                   (j.get("real_posted"), j["date_check"], j.get("real_posted"), j.get("description") or "", j["key"]))
        still.append(j)
    kept = still
    db.commit()

    best = merge_duplicates(kept)
    dupes = len(kept) - len(best)
    chosen = {j["key"] for j in best}
    for j in kept:
        if j["key"] not in chosen:
            db.execute("update jobs set keep=0, reason='duplicate of another source' where key=?", (j["key"],))
    kept = sorted(best, key=lambda j: j["posted_at"] or j["first_seen"], reverse=True)
    for j in kept:
        match.match(j)
        db.execute("update jobs set match=? where key=?", (json.dumps(j["match"]), j["key"]))
        gap = j["match"].get("core_gap")
        if gap:
            reasons[f"built around {gap} (not on your resumes)"] += 1
            db.execute("update jobs set keep=0, reason=? where key=?",
                       (f"built around {gap} (not on your resumes)", j["key"]))
    kept = [j for j in kept if not j["match"].get("core_gap")]
    kept = ai_second_opinion(db, kept, reasons)
    strong = []
    for j in kept:
        score = (j.get("ai") or {}).get("fit_score") or j["match"].get("score") or 0
        verified = not j.get("date_check", "").startswith("not verified")
        seen = db.execute("select notified from jobs where key=?", (j["key"],)).fetchone()
        if score >= ALERT_SCORE and verified and not (seen and seen[0]):
            strong.append(j)
            db.execute("update jobs set notified='1' where key=?", (j["key"],))
    notify(strong)
    # The dashboard shows only this final list, so it never sees a run's half-checked jobs.
    db.executemany("update jobs set shown=? where key=?", [(now_s, j["key"]) for j in kept])
    run_row = dict(started=now_s, finished=datetime.now(timezone.utc).isoformat(), boards=len(companies),
                   failed=failed, jobs_read=total, kept=len(kept))
    db.execute("insert into runs values (?,?,?,?,?,?)", tuple(run_row.values()))
    db.commit()
    public = [{k: v for k, v in j.items() if k not in ("description", "baseline")} for j in kept]
    (DATA / "fresh_jobs.json").write_text(json.dumps(public, indent=2))
    (DATA / "run_summary.json").write_text(json.dumps(run_row))  # for the phone page

    print("\nTime spent per source (summed across parallel workers):",
          ", ".join(f"{a} {s / 60:.1f}m" for a, s in source_secs.most_common()))
    print(f"\nDone in {time.time() - start:.0f}s. {total} jobs read from {len(companies) - failed} boards ({failed} boards failed).")
    print("\nWhy jobs were dropped:")
    for r, c in reasons.most_common():
        print(f"  {c:>6}  {r}")
    print(f"\n{len(kept)} fresh jobs for you ({dupes} duplicates across sources merged):\n")
    print("  by source:", dict(Counter(j["ats"] for j in kept)))
    for j in kept:
        if j["ats"] in COARSE:
            when = j["posted_label"][:12]
        else:
            when = f"{(now - datetime.fromisoformat(j['posted_at'])).total_seconds() / 3600:.0f}h ago"
        m = j["match"]
        score = f"{m['score']}%" if m["score"] is not None else "?"
        yrs = f"{j['years']}y" if j["years"] else "-"
        print(f"  {score:>4} {when:>12} | {j['company'][:22]:22} | {j['title'][:52]:52} | {j['location'][:24]:24} | yrs {yrs:3} | visa {j['sponsorship']}")
        if m["best"]:
            gaps = f" | missing: {', '.join(m['missing'])}" if m["missing"] else ""
            print(f"       use {m['best']} resume{gaps}")
        print(f"       {j['url']}")

if __name__ == "__main__":
    sys.exit(main())
