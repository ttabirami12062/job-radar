"""Build the phone page (GitHub Actions only): copy docs/ to site/ and add the job list,
locked with JOBS_PASSWORD so only someone with the password can read it.

AES-GCM with a key from PBKDF2-SHA256; the page unlocks it with the browser's built-in WebCrypto.
Needs the `cryptography` package, which the workflow installs (the Mac pipeline stays stdlib-only).
"""
import base64
import hashlib
import json
import os
import shutil
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parent.parent
ITERATIONS = 310_000


def lock(obj, password):
    salt, iv = os.urandom(16), os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS, 32)
    data = AESGCM(key).encrypt(iv, json.dumps(obj).encode(), None)
    b64 = lambda b: base64.b64encode(b).decode()
    return {"v": 1, "iter": ITERATIONS, "salt": b64(salt), "iv": b64(iv), "data": b64(data)}


def main():
    password = os.environ.get("JOBS_PASSWORD", "")
    if len(password) < 12:
        raise SystemExit("JOBS_PASSWORD secret is missing or shorter than 12 characters; not publishing.")
    site = ROOT / "site"
    shutil.rmtree(site, ignore_errors=True)
    shutil.copytree(ROOT / "docs", site)
    jobs = json.loads((ROOT / "data" / "fresh_jobs.json").read_text())
    run = json.loads((ROOT / "data" / "run_summary.json").read_text())
    (site / "jobs.json").write_text(json.dumps(lock({"jobs": jobs, "run": run}, password)))
    print(f"Phone page built with {len(jobs)} jobs (locked).")


if __name__ == "__main__":
    main()
