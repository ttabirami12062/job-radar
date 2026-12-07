# Job Radar

Abi's personal job-search pipeline: fresh (≤24h), real, US, early-career (0-2 yrs) software / AI jobs that don't rule out visa sponsorship, matched to her 7 role-tailored resumes. Public repo: github.com/ttabirami12062/job-radar. Python 3.9 standard library only (no pip installs).

## Running
- `launchd/` agents (copied to ~/Library/LaunchAgents): `com.jobradar.collector` runs `run.py` every 3 hours, `com.jobradar.dashboard` keeps `server.py` up at http://localhost:8787. Both start at login.
- Manual: `python3 run.py` (`--no-linkedin`, `--limit N`), log in `data/last_run.txt`. A lock file stops overlapping runs.
- After editing server.py: `launchctl kickstart -k gui/$(id -u)/com.jobradar.dashboard`.

## Pipeline (run.py)
Daily lists → discover new company boards → fetch every board (radar/sources.py) → filters (radar/filters.py) → verify real dates for list/LinkedIn jobs (radar/verify.py) → merge duplicates → resume match (radar/match.py) → optional AI review (radar/ai_review.py, OFF: Abi dropped OpenAI for now; only runs if OPENAI_API_KEY is in .env) → Mac notification for new verified 80%+ matches.

## Sources
Seeds in `data/seed_slugs.txt` (~4,700): gh, lever, ashby, wd (tenant|wdN|site), wds (myworkdaysite: wdN|tenant|site), icims, sr, workable, oracle (host|site), ef (Eightfold host|domain, incl. Microsoft), rippling. Plus Amazon, TikTok, daily lists (Simplify, Jobright, SpeedyApply, Vansh) and LinkedIn guest search. New boards are auto-discovered from the lists every run.

## Accuracy rules Abi cares about most
- Dates: use the source's real posting date (Greenhouse first_published, Ashby publishedAt, Lever createdAt, Workday startDate, Microsoft postedTs). Day-only dates = noon that day. Lists and LinkedIn show their own (often months-later) date, so their jobs must be verified at the source or borrow the company board's date; unverifiable ones are hidden by default. First-seen time is only used when there's no date at all (iCIMS, TikTok, Rippling) or Workday's vague "Posted Yesterday", never on a board's first check.
- Level: main must-have years (not the smallest number), ignore "preferred", words-as-numbers, Master's option, "degree OR N years" = 0. **2+ years drops it, and so does 1+ year of *professional* / industry / non-internship experience** (Abi's call: titles say junior but posts ask for this). "1+ years (including internships)" is fine. Senior/experienced wording in the description drops it unless the title says new grad/junior/associate/entry. Not Product Engineer.
- Middle-ground level rule (Abi, 2026-12-07): for titles without new grad/junior/associate/entry/I, also drop when the post *prefers* 3+ years, describes experience in words ("you've shipped X to production and owned it", "operate production ... confidently", "track record of"; school/internship/project sentences don't count), or base pay starts at $180k+.
- Grad year: she finished her M.S. May 2026. Drop posts for students graduating after mid-2026 or currently enrolled only, unless recent grads are welcome. 2028+ in the title drops it.
- Wrong fields dropped by title: game, VR/XR, quant/trading, security, diagnostics, controls engineer.
- Sponsorship: any sentence mentioning sponsorship with a "no" in it (unless it's a yes or "not guaranteed"); clearance of any kind (security, customer, public trust, "obtain and maintain"); US citizens / green card / US persons / export control as a requirement (not EEO boilerplate); defense contractors dropped by name.
- Resume: chosen by job role from the title (AI→ai, ML→ml, ...); generic SWE picks among backend/fullstack/frontend/ai/ml by skills. Score is weighted: skills named in the title or repeated in the post count more. A job built around a platform none of her resumes have (SAP, Salesforce, ServiceNow, mainframe, Qlik/Tableau, ...) is dropped; missing a mainstream language (C#, Angular) only lowers the score.
- Order: newest first. "Posted Today" sources (Workday etc.) use the time we first saw the job, never the time of the latest run.

## Be polite to sites
- The dashboard shows only the last *finished* run (`jobs.shown` = that run's start time); a run in progress re-marks list jobs as keep=1 before checking them, so never show `keep=1` rows directly.
- Workday rate-limits by IP (429s, then DNS failures): 5 at a time, 2 searches, own lane with a 45-min budget. Workable has its own lane of 2. Don't run back-to-back full runs.
- List/LinkedIn jobs inherit the verdict of the company's own post, and the date check fetches that post's description so all checks run on it.
Jobright job pages sit behind a bot check: never open them. Workday and Workable rate-limit (semaphores in sources.py; Workable uses the public widget feed). Avoid back-to-back full runs while testing.

## Private, never commit
`resumes/` (tex versions in resumes/tex/<role>.tex), `data/jobs.db`, logs, `.env`.

## Working with Abi
Plain language, no jargon. Commit after each milestone. She wants accuracy over volume: show why jobs were dropped. Later: deploy so it works from her phone (plan: GitHub Actions + Supabase + Vercel, or Tailscale to the Mac).
