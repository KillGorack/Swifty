# services/drive_backup.py
# Weekly restic backup of the backup sources (the backups table) to the drive on the router.
# restic only stores what changed, encrypted with the password in restic_pass.txt.

import json
import re
import signal
import sqlite3
import subprocess
import os
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from multiprocessing import Event

from swifty_config import db_path, secret_path, service_settings
from services.cron import CronJob, run_pending

SERVICE_NAME = "drive_backup"

_CFG = service_settings(SERVICE_NAME)    # per-machine: ~/.config/swifty/config.json
REPO = _CFG["repo"]
PASS_FILE = secret_path("restic_pass.txt")   # without it the backups can't be read: keep a copy off this PC
SCHEDULE = "0 1 * * 2"                 # Tuesday 01:00, after Monday's zips
CATCH_UP = timedelta(days=8)           # at start, run now if the last snapshot is older than this

EXTRA_SOURCES = _CFG["extra_sources"]
EXCLUDES = _CFG["excludes"]            # editor caches, rebuilt on open
KEEP = ["--keep-weekly", "8", "--keep-monthly", "12"]


# -------------------------
# Utilities
# -------------------------
def log(queue, status: str, message: str):
    queue.put({
        "name": SERVICE_NAME,
        "status": status,
        "message": message
    })


def restic(args, shutdown_event):
    """Run restic; returns (exit code, stdout), or None if the service is stopping."""
    env = {**os.environ, "RESTIC_REPOSITORY": REPO, "RESTIC_PASSWORD_FILE": str(PASS_FILE)}
    proc = subprocess.Popen(["restic", *args], env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    while True:
        try:
            out, err = proc.communicate(timeout=1)
            return proc.returncode, out, err
        except subprocess.TimeoutExpired:
            if shutdown_event.is_set():
                # restic stops cleanly on SIGINT; the manager only waits 10 s
                proc.send_signal(signal.SIGINT)
                try:
                    proc.communicate(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                return None


def sources(queue):
    with sqlite3.connect(db_path()) as conn:
        paths = [row[0] for row in conn.execute("SELECT sourcepath FROM backups")]

    found = []
    for p in paths + EXTRA_SOURCES:
        path = Path(p.replace("\\", "/")).expanduser()
        if path.is_dir():
            found.append(str(path))
        else:
            log(queue, "NOK", f"Source missing, skipped: {path}")
    return found


def last_snapshot(shutdown_event):
    r = restic(["snapshots", "--json", "--latest", "1"], shutdown_event)
    if not r or r[0] != 0:
        return None
    snaps = json.loads(r[1] or "[]")
    if not snaps:
        return datetime.min.replace(tzinfo=timezone.utc)
    # restic writes nanoseconds; fromisoformat wants at most microseconds
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", snaps[-1]["time"]))


# -------------------------
# The backup
# -------------------------
def run_backup(queue, shutdown_event):
    if not Path(REPO, "config").exists():
        log(queue, "NOK", f"Backup drive not reachable ({REPO}).")
        return

    log(queue, "OK", "Drive backup started.")
    started = time.time()
    restic(["unlock"], shutdown_event)   # only clears locks left by a run that died

    excludes = [arg for pattern in EXCLUDES for arg in ("--exclude", pattern)]
    r = restic(["backup", "--json", "--quiet", *excludes, *sources(queue)], shutdown_event)
    if r is None:
        log(queue, "NOK", "Drive backup interrupted by shutdown.")
        return

    code, out, err = r
    if code not in (0, 3):   # 3: snapshot made, but some files couldn't be read
        log(queue, "NOK", f"Drive backup failed ({code}): {err.strip()[-300:]}")
        return

    summary = next((json.loads(line) for line in reversed(out.splitlines())
                    if '"summary"' in line), {})
    log(queue, "NOK" if code == 3 else "OK",
        f"Drive backup done in {(time.time() - started) / 60:.0f} min: "
        f"{summary.get('files_new', '?')} new, {summary.get('files_changed', '?')} changed files, "
        f"{summary.get('data_added', 0) / 1e9:.2f} GB added"
        + (f". Some files unreadable: {err.strip()[-300:]}" if code == 3 else ""))

    r = restic(["forget", "--prune", *KEEP], shutdown_event)
    if r and r[0] != 0:
        log(queue, "NOK", f"Pruning old snapshots failed: {r[2].strip()[-300:]}")

    r = restic(["check"], shutdown_event)
    if r and r[0] != 0:
        log(queue, "NOK", f"Repository check failed: {r[2].strip()[-300:]}")


# -------------------------
# Service entrypoint
# -------------------------
def main(queue, shutdown_event: Event):
    if not REPO:
        log(queue, "NOK", "Not configured: set settings.drive_backup.repo in config.json, then restart.")
        shutdown_event.wait()
        return

    log(queue, "OK", "Drive backup service started.")

    job = CronJob(SCHEDULE, run_backup, queue, shutdown_event)

    try:
        last = last_snapshot(shutdown_event)
        if last is None:
            log(queue, "NOK", f"Can't read the backup repository ({REPO}).")
        elif datetime.now(timezone.utc) - last > CATCH_UP:
            run_backup(queue, shutdown_event)
        else:
            log(queue, "OK", f"Last snapshot {last:%a %Y-%m-%d %H:%M}, next run {job.next_run:%a %Y-%m-%d %H:%M}")
    except Exception as e:
        log(queue, "NOK", f"Startup check failed: {e}")

    while not shutdown_event.is_set():
        try:
            run_pending([job])
            time.sleep(1)
        except Exception as e:
            log(queue, "NOK", f"Runtime error: {e}")
            time.sleep(5)

    log(queue, "OK", "Drive backup service shutting down cleanly.")
