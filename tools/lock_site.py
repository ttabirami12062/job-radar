"""Build the phone page (GitHub Actions only): copy docs/ to site/ and add the job list.

The job list is not locked (Abi's choice). lock() is kept for reference only; the page locks
Applied / Saved / Hidden itself with the GitHub sync key, so those stay private.
"""
import base64
import hashlib
import json
import os
import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
ITERATIONS = 310_000


def lock(obj, password):
    salt, iv = os.urandom(16), os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS, 32)
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    data = AESGCM(key).encrypt(iv, json.dumps(obj).encode(), None)
    b64 = lambda b: base64.b64encode(b).decode()
    return {"v": 1, "iter": ITERATIONS, "salt": b64(salt), "iv": b64(iv), "data": b64(data)}


def main():
    site = ROOT / "site"
    shutil.rmtree(site, ignore_errors=True)
    shutil.copytree(ROOT / "docs", site)
    jobs = json.loads((ROOT / "data" / "fresh_jobs.json").read_text())
    run = json.loads((ROOT / "data" / "run_summary.json").read_text())
    # Abi asked for no password on the page (2026-12-13): the job list is public at the link.
    (site / "jobs.json").write_text(json.dumps({"jobs": jobs, "run": run}))
    print(f"Phone page built with {len(jobs)} jobs.")


if __name__ == "__main__":
    main()
