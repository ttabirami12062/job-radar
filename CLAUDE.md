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
- Level: main must-have years (not the smallest number), ignore "preferred", words-as-numbers, Master's option, "degree OR N years" = 0; senior/experienced wording in the description drops it unless the title says new grad/junior/associate/entry. Not Product Engineer.
- Sponsorship: drop on explicit no / citizens only / clearance / ITAR; defense contractors dropped by name.
- Resume: chosen by job role from the title (AI→ai, ML→ml, ...); generic SWE picks among backend/fullstack/frontend/ai/ml by skills.

## Be polite to sites
Jobright job pages sit behind a bot check: never open them. Workday and Workable rate-limit (semaphores in sources.py; Workable uses the public widget feed). Avoid back-to-back full runs while testing.

## Private, never commit
`resumes/` (tex versions in resumes/tex/<role>.tex), `data/jobs.db`, logs, `.env`.

## Working with Abi
Plain language, no jargon. Commit after each milestone. She wants accuracy over volume: show why jobs were dropped. Later: deploy so it works from her phone (plan: GitHub Actions + Supabase + Vercel, or Tailscale to the Mac).
