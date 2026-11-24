"""Second opinion on each fresh job from an OpenAI model: real seniority, sponsorship,
best resume, fit, and true must-have gaps.

Anything that would drop a job must come with an exact quote from the post, and the quote
is checked against the post before it counts, so a made-up reason can never hide a job.
Needs OPENAI_API_KEY in job-radar/.env (never committed). OPENAI_MODEL picks the model.
"""
import json
import os
import re
import urllib.request
from pathlib import Path

from radar.resumes import load

ROOT = Path(__file__).parent.parent
MAX_DESC_CHARS = 12000


def _env():
    env = {}
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return {**env, **{k: v for k, v in os.environ.items() if k.startswith("OPENAI_")}}


def available():
    return bool(_env().get("OPENAI_API_KEY"))


PROMPT = """You screen job posts for an early-career software engineer.
Candidate: M.S. in Computer Science (May 2026), about 1 year of industry experience (5-month SWE job + 3-month AI startup internship + research), needs future US visa sponsorship (F-1 OPT now, H-1B later).

She has role-tailored resumes named: {names}. The one below is "{chosen}".

Read the job post and answer ONLY with JSON:
{{
  "entry_level": true/false,            // can someone with 0-2 years realistically get this?
  "required_years": number or null,     // the main MUST-HAVE years (ignore "preferred"; use the Master's option if offered)
  "years_quote": "exact sentence from the post" or "",
  "sponsorship": "no" | "yes" | "unknown",   // "no" if it won't sponsor, needs citizenship/green card, or a security clearance
  "sponsorship_quote": "exact sentence from the post" or "",
  "best_resume": one of {names},
  "fit_score": 0-100,                   // how well HER experience matches the must-haves
  "strengths": ["up to 3 short points from her resume that match"],
  "missing_must_haves": ["skills or experience the post requires that her resume lacks"],
  "missing_nice_to_haves": ["preferred items she lacks"],
  "verdict": "one plain sentence: apply or not, and why"
}}
Quotes must be copied word for word from the post. If the post doesn't say, use "" and null/"unknown".

JOB: {title} at {company} ({location})
{description}

RESUME ({chosen}):
{resume}"""


def _call(prompt):
    env = _env()
    body = {
        "model": env.get("OPENAI_MODEL", "gpt-4o-mini"),
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions", data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {env['OPENAI_API_KEY']}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(json.loads(r.read())["choices"][0]["message"]["content"])


def _norm(s):
    return re.sub(r"\W+", " ", (s or "").lower()).strip()


def _quoted(quote, text):
    # A reason only counts if its quote really appears in the post (ignoring punctuation).
    q = _norm(quote)
    return len(q) >= 15 and q in _norm(text)


def review(job):
    """Returns the AI review dict, with 'drop' set to a reason only when backed by a real quote."""
    resumes = load()
    chosen = (job.get("match") or {}).get("best") or next(iter(resumes))
    prompt = PROMPT.format(names=list(resumes), chosen=chosen, title=job["title"], company=job["company"],
                           location=job["location"], description=job["description"][:MAX_DESC_CHARS],
                           resume=resumes[chosen])
    r = _call(prompt)
    text = job["description"]
    r["drop"] = None
    if r.get("sponsorship") == "no" and _quoted(r.get("sponsorship_quote"), text):
        r["drop"] = f"AI: no sponsorship (\"{r['sponsorship_quote'][:120]}\")"
    elif (r.get("required_years") or 0) > 2 and _quoted(r.get("years_quote"), text):
        r["drop"] = f"AI: needs {r['required_years']}+ years (\"{r['years_quote'][:120]}\")"
    if r.get("best_resume") not in resumes:
        r["best_resume"] = chosen
    return r
