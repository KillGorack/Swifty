# services/organize_music.py

import os
import sqlite3
import shutil
import time
import traceback
from pathlib import Path
from datetime import datetime
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from multiprocessing import Event
from tinytag import TinyTag

from swifty_config import db_path

SERVICE_NAME = "organize_music"

# Music file extensions to monitor
MUSIC_EXTENSIONS = {".mp3", ".flac", ".m4a", ".wav", ".opus", ".ogg"}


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
# String utilities
# -------------------------
def sanitize_filename(text):
    """Remove problematic characters from filenames."""
    if not text:
        return "Unknown"
    
    bad_chars = ['/', '\\', ':', '?', '"', '<', '>', '|', '*', '\n', '\r']
    sanitized = text.strip()
    
    for char in bad_chars:
        sanitized = sanitized.replace(char, '')
    
    return sanitized or "Unknown"


# -------------------------
# Core service logic
# -------------------------
class MusicOrganizer:
    def __init__(self, queue):
        self.queue = queue
        self.settings = {}
        self.con = self._db()
        self._load_settings()

    def _db(self):
        try:
            return sqlite3.connect(db_path(), check_same_thread=False)
        except Exception as e:
            log(self.queue, "NOK", f"Database error: {e}")
            raise

    def _load_settings(self):
        """Load music library settings from database."""
        cursor = self.con.cursor()
        try:
            cursor.execute("SELECT name, param FROM stg WHERE name LIKE 'music_%'")
            for name, value in cursor.fetchall():
                self.settings[name] = value
        except sqlite3.OperationalError:
            # Table might not have music settings, that's ok
            pass

    def organize_file(self, filepath, src_path):
        """
        Read metadata from music file and organize it into the library.
        Structure: library_path/Artist/Album/Title.ext
        """
        filepath = Path(filepath)
        
        if filepath.suffix.lower() not in MUSIC_EXTENSIONS:
            return False

        try:
            # Read metadata
            tag = TinyTag.get(str(filepath))
            
            if not tag:
                log(self.queue, "NOK", f"Could not read metadata: {filepath.name}")
                self._move_to_error(filepath, src_path)
                return False

            # Extract metadata with fallbacks
            artist = sanitize_filename(tag.artist or "Unknown Artist")
            album = sanitize_filename(tag.album or "Unknown Album")
            title = sanitize_filename(tag.title or filepath.stem)

            # Get library path from settings or use default
            library_path = Path(self.settings.get("music_library", os.path.expanduser("~/Music/Library")))
            library_path.mkdir(parents=True, exist_ok=True)

            # Build destination path
            dest_dir = library_path / artist / album
            dest_dir.mkdir(parents=True, exist_ok=True)

            dest_path = dest_dir / f"{title}{filepath.suffix}"

            # Handle file conflicts
            if dest_path.exists():
                timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
                name_parts = dest_path.stem.split('.')
                dest_path = dest_dir / f"{name_parts[0]}.{timestamp}{filepath.suffix}"

            # Copy file
            shutil.copy2(str(filepath), str(dest_path))
            self._delete_with_retry(filepath)

            log(self.queue, "OK", f"Organized: {title} by {artist}")
            return True

        except Exception as e:
            log(self.queue, "NOK", f"Failed to organize {filepath.name}: {e}")
            self._move_to_error(filepath, src_path)
            return False

    def _move_to_error(self, filepath, src_path):
        """Move file to error directory if organization fails."""
        try:
            error_dir = Path(src_path) / "_error"
            error_dir.mkdir(parents=True, exist_ok=True)
            
            dest = error_dir / filepath.name
            shutil.move(str(filepath), str(dest))
        except Exception as e:
            log(self.queue, "NOK", f"Failed to move error file {filepath.name}: {e}")

    def _delete_with_retry(self, path, max_retries=5):
        """Try to delete file with retries."""
        path = Path(path)
        for attempt in range(max_retries):
            try:
                path.unlink()
                return
            except Exception:
                if attempt < max_retries - 1:
                    time.sleep(1)
                else:
                    log(self.queue, "NOK", f"Failed to delete {path.name} after {max_retries} retries")


# -------------------------
# Watchdog handler
# -------------------------
class MusicHandler(FileSystemEventHandler):
    def __init__(self, organizer, src_path, delay, shutdown_event):
        self.organizer = organizer
        self.src_path = src_path
        self.delay = delay
        self.shutdown_event = shutdown_event
        self.processing = set()

    def _process_existing(self):
        """Process any existing files in the directory on startup."""
        try:
            for file in os.listdir(self.src_path):
                filepath = os.path.join(self.src_path, file)
                if os.path.isfile(filepath):
                    self.organizer.organize_file(filepath, self.src_path)
        except Exception as e:
            log(self.organizer.queue, "NOK", f"Error processing existing files: {e}")

    def on_created(self, event):
        if event.is_directory or self.shutdown_event.is_set():
            return

        # Skip if we're already processing this file
        if event.src_path in self.processing:
            return

        self.processing.add(event.src_path)
        
        try:
            # Wait for file to be fully written
            time.sleep(self.delay)
            
            if os.path.isfile(event.src_path):
                self.organizer.organize_file(event.src_path, self.src_path)
        finally:
            self.processing.discard(event.src_path)


# -------------------------
# Service entrypoint
# -------------------------
def main(queue, shutdown_event):
    observers = []
    
    try:
        log(queue, "OK", "Music Organizer service starting.")

        organizer = MusicOrganizer(queue)

        # Get music drop directory from settings or use default
        cursor = organizer.con.cursor()
        try:
            cursor.execute("SELECT param FROM stg WHERE name = 'music_drop'")
            result = cursor.fetchone()
            music_drop = result[0] if result else os.path.expanduser("~/Music/_drop")
        except sqlite3.OperationalError:
            music_drop = os.path.expanduser("~/Music/_drop")

        music_drop = Path(music_drop)
        music_drop.mkdir(parents=True, exist_ok=True)
        music_drop_error = music_drop / "_error"
        music_drop_error.mkdir(parents=True, exist_ok=True)

        # Setup file monitor
        handler = MusicHandler(
            organizer=organizer,
            src_path=str(music_drop),
            delay=2,  # Wait 2 seconds for file to finish writing
            shutdown_event=shutdown_event
        )
        
        # Process any existing files
        handler._process_existing()

        observer = Observer()
        observer.schedule(handler, path=str(music_drop), recursive=False)
        observer.start()
        observers.append(observer)

        log(queue, "OK", f"Watching music drop: {music_drop}")

        # Keep service running
        while not shutdown_event.is_set():
            time.sleep(1)

    except Exception as e:
        tb = traceback.format_exc()
        log(queue, "NOK", f"Music Organizer crashed:\n{tb}")

        # Sit idle so supervisor doesn't restart-loop
        while not shutdown_event.is_set():
            time.sleep(5)

    finally:
        log(queue, "OK", "Stopping Music Organizer service.")

        for observer in observers:
            observer.stop()

        for observer in observers:
            observer.join()

        log(queue, "OK", "Music Organizer service stopped cleanly.")
