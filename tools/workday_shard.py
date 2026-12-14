"""Check one slice of the Workday boards and save what they returned (GitHub Actions).

    python tools/workday_shard.py 3/8 out/workday-3.json

Workday blocks one address that asks about ~1,800 companies, so the workflow runs 20 of these
at once on separate machines (separate addresses). run.py then reads the saved results
(WORKDAY_PREFETCHED=<folder>) instead of asking Workday itself.
"""
import json
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from run import load_companies, title_ok  # noqa: E402
from radar.sources import FETCHERS, WORKDAY_KNOWN  # noqa: E402

WORKDAY = ("workday", "workday_site")
BUDGET_SECS = 80 * 60


def main():
    i, n = map(int, sys.argv[1].split("/"))
    out = Path(sys.argv[2])
    boards = [c for c in load_companies() if c[0] in WORKDAY][i::n]
    start = time.time()
    db = ROOT / "data" / "jobs.db"
    if db.exists():
        con = sqlite3.connect(db)
        WORKDAY_KNOWN.update(con.execute(
            "select url, description from jobs where ats='workday' and coalesce(description,'') != ''"))
        con.close()
    print(f"{len(WORKDAY_KNOWN)} Workday descriptions already known")

    def one(board):
        ats, slug = board
        if time.time() - start > BUDGET_SECS:
            return {"ats": ats, "slug": slug, "jobs": None, "error": "skipped: slice out of time"}
        try:
            return {"ats": ats, "slug": slug, "jobs": FETCHERS[ats](slug, title_ok=title_ok), "error": None}
        except Exception as e:
            return {"ats": ats, "slug": slug, "jobs": None, "error": f"{type(e).__name__}: {e}"[:200]}

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(one, boards))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results))
    bad = [r for r in results if r["error"]]
    print(f"Slice {i}/{n}: {len(boards)} Workday boards, {len(boards) - len(bad)} ok, {len(bad)} failed "
          f"in {time.time() - start:.0f}s")
    kinds = {}
    for r in bad:
        k = r["error"].split(":")[0]
        kinds[k] = kinds.get(k, 0) + 1
    for k, c in sorted(kinds.items(), key=lambda x: -x[1]):
        print(f"  {c:>5}  {k}")


if __name__ == "__main__":
    main()
