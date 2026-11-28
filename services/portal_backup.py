# services/portal_backup.py
# Pulls the portal's database backups (made on the server by the cron-job.org call)
# down to this machine. Only fetches files it doesn't already have.

import gzip
import json
import os
import re
import time
from pathlib import Path
from multiprocessing import Event

import requests

from swifty_config import read_stg, secret_path
from services.cron import CronJob, run_pending

SERVICE_NAME = "portal_backup"

# All of these are settings (stg table of settings.db), loaded when the service starts: see main().
API_URL = ""
DEST = None
MAX_BYTES = 1 << 30        # keep the newest copies that fit together in portal_max_gb (always at least one)
SCHEDULE = ""              # cron expression; the pull also runs once at service start

# Line 1: the API key's ID, line 2: the key. Its role on the portal must be "Backup download".
KEY_FILE = secret_path("portal_key.txt")


# -------------------------
# Utilities
# -------------------------
def log(queue, status: str, message: str):
    # requests errors carry the full URL, key and all
    queue.put({
        "name": SERVICE_NAME,
        "status": status,
        "message": re.sub(r"(vc=)[^&\s]+", r"\1***", message)
    })


def load_key():
    with open(KEY_FILE) as f:
        keyid, key = (line.strip() for line in f.readlines()[:2])
    return {"ap": "acs", "ala": "backup", "api": "json", "apikeyid": keyid, "vc": key}


def is_backup(path: Path) -> bool:
    """A complete gzip (CRC checked) that starts the way the portal writes them."""
    try:
        with gzip.open(path, "rb") as gz:
            if not gz.readline().startswith(b"-- Backup of "):
                return False
            while gz.read(1 << 20):
                pass
        return True
    except (OSError, EOFError):
        return False


# -------------------------
# Pulling
# -------------------------
def download(params, entry, queue):
    name = entry["file"]
    final = DEST / name
    part = DEST / f".{name}.part"

    try:
        with requests.get(API_URL, params={**params, "bak": name}, stream=True, timeout=(15, 300)) as r:
            r.raise_for_status()
            if r.headers.get("Content-Type", "") != "application/gzip":
                raise ValueError(f"not a file: {r.text[:200]}")
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)

        size = part.stat().st_size
        if size != entry["bytes"]:
            raise ValueError(f"got {size} bytes, expected {entry['bytes']}")
        if not is_backup(part):
            raise ValueError("not a valid backup file")

        os.utime(part, (entry["made"], entry["made"]))   # pruning goes by when the portal made it
        part.rename(final)
        log(queue, "OK", f"Pulled {name} ({size / 1048576:.2f} MB)")
    except Exception as e:
        part.unlink(missing_ok=True)
        log(queue, "NOK", f"Pull failed ({name}): {e}")


def local_copies():
    """The pulled copies, newest first (by when the portal made them)."""
    return sorted(DEST.glob("*.sql.gz"), key=lambda p: p.stat().st_mtime, reverse=True)


def prune(queue):
    for part in DEST.glob(".*.part"):
        part.unlink(missing_ok=True)

    total = 0
    for i, copy in enumerate(local_copies()):
        total += copy.stat().st_size
        if i == 0 or total <= MAX_BYTES:
            continue
        try:
            copy.unlink()
            log(queue, "OK", f"Deleted old copy: {copy.name}")
        except Exception as e:
            log(queue, "NOK", f"Failed to delete {copy}: {e}")


def pull(queue):
    try:
        DEST.mkdir(parents=True, exist_ok=True)
        params = load_key()

        r = requests.get(API_URL, params=params, timeout=30)
        r.raise_for_status()
        try:
            listing = r.json()
        except json.JSONDecodeError:
            raise ValueError(f"unexpected answer: {r.text[:200]}")
        if listing.get("status") != "ok":
            raise ValueError(listing.get("message", listing))

        # what we don't have; once full, nothing older than our oldest copy (it would only be pruned again)
        copies = local_copies()
        full = sum(p.stat().st_size for p in copies) >= MAX_BYTES
        oldest = copies[-1].stat().st_mtime if copies else 0
        wanted = [b for b in listing["backups"]
                  if not (DEST / b["file"]).exists() and not (full and b["made"] < oldest)]
        for entry in wanted:
            download(params, entry, queue)

        prune(queue)
        log(queue, "OK", f"Portal backups checked: {len(wanted)} new, {len(listing['backups'])} on the server.")

    except Exception as e:
        log(queue, "NOK", f"Portal backup pull failed: {e}")


# -------------------------
# Service entrypoint
# -------------------------
def main(queue, shutdown_event: Event):
    global API_URL, DEST, MAX_BYTES, SCHEDULE
    cfg = read_stg("portal_api_url", "portal_download_folder", "portal_keep_max_gb", "portal_schedule")
    API_URL = cfg["portal_api_url"]
    DEST = Path(cfg["portal_download_folder"]).expanduser() if cfg["portal_download_folder"] else None
    MAX_BYTES = int(float(cfg["portal_keep_max_gb"]) * (1 << 30))
    SCHEDULE = cfg["portal_schedule"]
    if DEST is None or not API_URL:
        log(queue, "NOK", "Not configured: set portal_api_url and portal_download_folder in settings.db (table stg), then restart.")
        shutdown_event.wait()
        return

    log(queue, "OK", "Portal backup service started.")

    job = CronJob(SCHEDULE, pull, queue)
    pull(queue)

    while not shutdown_event.is_set():
        try:
            run_pending([job])
            time.sleep(1)
        except Exception as e:
            log(queue, "NOK", f"Runtime error: {e}")
            time.sleep(5)

    log(queue, "OK", "Portal backup service shutting down cleanly.")
