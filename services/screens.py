# services/screens.py

import os
import sqlite3
import requests
import shutil
import time
import traceback
from datetime import datetime
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from multiprocessing import Event

from swifty_config import db_path, read_portal_key, read_stg

SERVICE_NAME = "screens"


# -------------------------
# Logging helper
# -------------------------
def log(queue, status, message):
    queue.put({
        "name": SERVICE_NAME,
        "status": status,
        "message": message
    })


# -------------------------
# Core service logic
# -------------------------
class ScreenPoster:
    def __init__(self, queue):
        self.queue = queue
        self.paths = {}
        self.settings = {}
        self.con = self._db()
        self._load_settings()
        self._load_paths()
        self._ensure_directories()

    def _db(self):
        try:
            return sqlite3.connect(db_path(), check_same_thread=False)
        except Exception as e:
            log(self.queue, "NOK", f"Database error: {e}")
            raise

    def _load_settings(self):
        cursor = self.con.cursor()
        cursor.execute("SELECT name, param FROM stg")
        for name, value in cursor.fetchall():
            self.settings[name] = value

        self.settings["apiKeyID"], self.settings["apiKey"] = read_portal_key("key.txt")

    def _load_paths(self):
        cursor = self.con.cursor()
        cursor.execute("SELECT game, path FROM paths")
        for game, path in cursor.fetchall():
            self.paths[game] = path

    def _ensure_directories(self):
        for game, path in self.paths.items():
            if not os.path.isdir(path):
                log(self.queue, "NOK", f"Invalid screenshot path: {path}")
                continue

            for suffix in ("_processed", "_error"):
                os.makedirs(path + suffix, exist_ok=True)

    # -------------------------
    # Screenshot handling
    # -------------------------
    def post_screenshot(self, filename, base_path, game):
        src = os.path.join(base_path, filename)

        try:
            with open(src, "rb") as f:
                files = {"files": f}
                data = {
                    "key": self.settings["apiKey"],
                    "game": game,
                    "formidentifier": self.settings["screens_form_identifier"]
                }

                url = (
                    self.settings["screens_upload_url"]
                    + "&apikeyid=" + self.settings["apiKeyID"] + "&vc="
                    + self.settings["apiKey"]
                )

                response = requests.post(url, files=files, data=data, timeout=30)
                response.raise_for_status()

            self._archive_file(src, base_path, game)
            log(self.queue, "OK", f"Screenshot posted ({game})")

        except Exception as e:
            log(self.queue, "NOK", f"Failed to post screenshot ({game}): {e}")
            self._move_error(src, base_path)

    def _archive_file(self, src, base_path, game):
        ext = os.path.splitext(src)[1]
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        dest = os.path.join(
            base_path + "_processed",
            f"{game}-{timestamp}{ext}"
        )

        shutil.copy(src, dest)
        self._delete_with_retry(src)

    def _move_error(self, src, base_path):
        dest = os.path.join(base_path + "_error", os.path.basename(src))
        shutil.move(src, dest)

    def _delete_with_retry(self, path):
        for _ in range(5):
            try:
                os.unlink(path)
                return
            except Exception:
                time.sleep(2)


# -------------------------
# Watchdog handler
# -------------------------
class ScreenshotHandler(FileSystemEventHandler):
    def __init__(self, poster, game, path, delay, shutdown_event):
        self.poster = poster
        self.game = game
        self.path = path
        self.delay = delay
        self.shutdown_event = shutdown_event

        # Process existing files at startup
        self._process_existing()

    def _process_existing(self):
        for file in os.listdir(self.path):
            if os.path.isfile(os.path.join(self.path, file)):
                self.poster.post_screenshot(file, self.path, self.game)

    def on_created(self, event):
        if event.is_directory or self.shutdown_event.is_set():
            return

        time.sleep(self.delay)
        filename = os.path.basename(event.src_path)
        self.poster.post_screenshot(filename, self.path, self.game)


# -------------------------
# Service entrypoint
# -------------------------
def main(queue, shutdown_event: Event):
    try:
        log(queue, "OK", "Screens service starting.")

        poster = ScreenPoster(queue)

        observers = []
        post_delay = int(read_stg("screens_upload_delay_seconds")["screens_upload_delay_seconds"])

        for game, path in poster.paths.items():
            if not os.path.isdir(path):
                log(queue, "NOK", f"Folder missing, skipped ({game}): {path}")
                continue
            handler = ScreenshotHandler(
                poster=poster,
                game=game,
                path=path,
                delay=post_delay,
                shutdown_event=shutdown_event
            )

            observer = Observer()
            observer.schedule(handler, path=path, recursive=False)
            observer.start()
            observers.append(observer)

            log(queue, "OK", f"Watching {game}")

        while not shutdown_event.is_set():
            time.sleep(1)

    except Exception as e:
        tb = traceback.format_exc()
        log(queue, "NOK", f"Screens crashed:\n{tb}")

        # IMPORTANT: do not exit immediately
        # Sit idle so supervisor doesn't restart-loop
        while not shutdown_event.is_set():
            time.sleep(5)

    finally:
        log(queue, "OK", "Stopping screens service.")

        for observer in observers if 'observers' in locals() else []:
            observer.stop()

        for observer in observers if 'observers' in locals() else []:
            observer.join()

        log(queue, "OK", "Screens service stopped cleanly.")
