# services/backups.py

import sqlite3
import time
import zipfile
from pathlib import Path
import os
from multiprocessing import Event

from swifty_config import db_path
from services.cron import CronJob, run_pending

EPOCH_1980 = 315532800  # 1980-01-01 UTC
SERVICE_NAME = "backups"

# The backups.interval column takes a cron expression or one of these names
INTERVAL_ALIASES = {
    "day":   "0 1 * * *",   # daily 01:00
    "week":  "0 2 * * 1",   # Monday 02:00
    "month": "0 3 1 * *",   # 1st of the month 03:00
}

# Folders left out of every zip (matched from the right, like Path.match): editor caches, rebuilt on open
EXCLUDES = ["Unity/*/Library", "Unity/*/Temp", "Unity/*/Logs", "Unity/*/obj", ".godot"]


# -------------------------
# Utilities
# -------------------------
def normalize_path(p: str) -> Path:
    return Path(p.replace("\\", "/")).expanduser().resolve()


def log(queue, status: str, message: str):
    queue.put({
        "name": SERVICE_NAME,
        "status": status,
        "message": message
    })


# -------------------------
# Backup helpers
# -------------------------
def excluded(path: Path) -> bool:
    return any(path.match(pattern) for pattern in EXCLUDES)


def walk(sourcepath: Path):
    """Every folder and file under sourcepath, minus the excluded folders."""
    for root, dirs, files in os.walk(sourcepath):
        dirs[:] = [d for d in dirs if not excluded(Path(root, d))]
        for name in dirs + files:
            yield Path(root, name)


def write_zip(sourcepath: Path, zipfile_path: Path):
    with zipfile.ZipFile(zipfile_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in walk(sourcepath):
            if path.is_dir() or path.is_file():
                zf.write(path, path.relative_to(sourcepath))


def sanitize_timestamps(sourcepath: Path, queue):
    # folders too: the zip stores their timestamps as well
    for path in walk(sourcepath):
        try:
            mtime = path.stat().st_mtime
            if mtime < EPOCH_1980:
                now = time.time()
                os.utime(path, (now, now))
                log(queue, "OK", f"Timestamp corrected: {path}")
        except Exception as e:
            log(queue, "NOK", f"Failed to sanitize {path}: {e}")


def cleanup_archives(archivepath: Path, keep: int, queue):
    archives = sorted(
        archivepath.glob("*.zip"),
        key=lambda p: p.stat().st_mtime,
        reverse=True
    )

    for old in archives[keep:]:
        try:
            old.unlink()
            log(queue, "OK", f"Deleted old archive: {old.name}")
        except Exception as e:
            log(queue, "NOK", f"Failed to delete {old}: {e}")


def backup_directory(sourcepath, archivepath, name, narchives, queue):
    try:
        sourcepath = normalize_path(sourcepath)
        archivepath = normalize_path(archivepath)

        if not sourcepath.is_dir():
            log(queue, "NOK", f"Invalid source directory: {sourcepath}")
            return

        archivepath.mkdir(parents=True, exist_ok=True)

        log(queue, "OK", f"Backup started: {name}")

        sanitize_timestamps(sourcepath, queue)

        filename = f"{name}_backup_{time.strftime('%Y%m%d-%H%M%S')}"
        archivefile = archivepath / f"{filename}.zip"
        partfile = archivepath / f"{filename}.part.zip"

        # built under a temporary name: a run that fails part way leaves no complete-looking zip behind
        for stale in archivepath.glob("*.part.zip"):
            stale.unlink(missing_ok=True)
        try:
            write_zip(sourcepath, partfile)
        except Exception:
            partfile.unlink(missing_ok=True)
            raise
        partfile.rename(archivefile)

        cleanup_archives(archivepath, narchives, queue)

        log(queue, "OK", f"Backup completed: {name}")

    except Exception as e:
        log(queue, "NOK", f"Backup failed ({name}): {e}")


# -------------------------
# Scheduling
# -------------------------
def schedule_backups(queue):
    with sqlite3.connect(db_path()) as conn:
        c = conn.cursor()
        c.execute("""
            SELECT name, sourcepath, archivepath, interval, archivecount
            FROM backups
        """)
        rows = c.fetchall()

    jobs = []
    for name, source, archive, interval, narchives in rows:
        expr = INTERVAL_ALIASES.get(interval, interval)
        try:
            job = CronJob(expr, backup_directory, source, archive, name, narchives, queue)
        except ValueError as e:
            log(queue, "NOK", f"Not scheduled ({name}): {e}")
            continue

        jobs.append(job)
        log(queue, "OK", f"{name}: {expr}, next {job.next_run:%a %Y-%m-%d %H:%M}")

    log(queue, "OK", f"{len(jobs)} backup job(s) scheduled.")
    return jobs


# -------------------------
# Service entrypoint
# -------------------------
def main(queue, shutdown_event: Event):
    log(queue, "OK", "Backup service started.")

    try:
        jobs = schedule_backups(queue)
    except Exception as e:
        log(queue, "NOK", f"Failed to schedule backups: {e}")
        return

    while not shutdown_event.is_set():
        try:
            run_pending(jobs)
            time.sleep(1)
        except Exception as e:
            log(queue, "NOK", f"Runtime error: {e}")
            time.sleep(5)

    log(queue, "OK", "Backup service shutting down cleanly.")
