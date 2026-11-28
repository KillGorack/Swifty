"""Where Swifty keeps its data, and the per-machine configuration.

Everything lives in one folder outside the code, so the code can be reinstalled
or updated (pipx, git) without touching it:

    ~/.config/swifty/            (override with the SWIFTY_HOME environment variable)
        config.json              core settings: which services run, dashboard address, log level
        settings.db              backup paths, screens and music settings
        secrets/                 key.txt, portal_key.txt, restic_pass.txt  (chmod 600)
        logs/swiftsync.log
"""
import copy
import json
import os
import shutil
import tempfile
from pathlib import Path

SERVICES = ["backups", "screens", "organize_music", "speed_test", "portal_backup", "drive_backup"]

SECRET_FILES = ["key.txt", "portal_key.txt", "restic_pass.txt"]

# Core settings (Swifty itself), kept in config.json next to the on/off switches.
# Service settings are not here: they are in settings.db.
CORE_DEFAULTS = {
    "dashboard": {"host": "0.0.0.0", "port": 8765},   # host: 127.0.0.1 = this machine only, 0.0.0.0 = reachable from the LAN
    "log_level": "problems",                          # "problems" = only NOK/CRASH go in the log file, "all" = every message
}


# -------------------------
# Locations
# -------------------------
def home() -> Path:
    env = os.environ.get("SWIFTY_HOME")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base).expanduser() if base else Path.home() / ".config") / "swifty"


def config_path() -> Path:
    return home() / "config.json"


def db_path() -> Path:
    return home() / "settings.db"


def log_path() -> Path:
    return home() / "logs" / "swiftsync.log"


def secret_path(name: str) -> Path:
    return home() / "secrets" / name


# -------------------------
# First run: create the folder, bring over data from an old in-place install
# -------------------------
def _legacy_dirs():
    dirs = [Path.cwd(), Path(__file__).resolve().parent, Path("/opt/swifty")]
    seen, out = set(), []
    for d in dirs:
        if d not in seen and d != home():
            seen.add(d)
            out.append(d)
    return out


def _copy_private(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    os.chmod(dst, 0o600)


# Every service setting: its row name in the stg table of settings.db, and the value a new database starts with.
# Blank means "you must set it" (paths, addresses): the service says "Not configured" until you do.
# Lists take one entry per line. Cron schedules are: minute hour day-of-month month day-of-week.
STG_DEFAULTS = {
    # screens
    "url": "",                                   # upload address
    "formIdent": "",                             # form ID
    "screens_post_delay": "5",                   # seconds to wait after a new screenshot appears
    # organize_music
    "music_drop": "",                            # source: folder you drop files into
    "music_library": "",                         # destination: the organized library
    "music_extensions": ".mp3 .flac .m4a .wav .opus .ogg",   # file types it sorts (space separated)
    "music_settle_delay": "2",                   # seconds to wait for a file to finish copying
    # backups (the jobs themselves are rows of the backups table)
    "backups_schedule_day": "0 1 * * *",         # what interval "day" means: daily 01:00
    "backups_schedule_week": "0 2 * * 1",        # "week": Monday 02:00
    "backups_schedule_month": "0 3 1 * *",       # "month": the 1st at 03:00
    "backups_excludes": "Unity/*/Library\nUnity/*/Temp\nUnity/*/Logs\nUnity/*/obj\n.godot",   # folders left out of every zip
    # speed_test
    "speedtest_schedule": "0 * * * *",           # every hour
    "speedtest_api_url": "",                     # where results are posted
    "speedtest_server_list_url": "https://www.speedtest.net/api/js/servers",
    "speedtest_ping_candidates": "5",            # nearest servers to ping before picking the fastest
    "speedtest_ping_timeout": "1",               # seconds
    "speedtest_binary": "/usr/local/bin/speedtest",   # the Ookla speedtest program
    # portal_backup
    "portal_api_url": "",
    "portal_dest": "",                           # folder the downloads go to
    "portal_max_gb": "1",                        # keep the newest copies that fit in this many GB (always at least one)
    "portal_schedule": "30 5 * * *",             # daily 05:30, and once at start
    # drive_backup (restic)
    "drive_repo": "",                            # restic repository
    "drive_extra_sources": "",                   # folders to back up besides the backups table's sources
    "drive_excludes": "",                        # patterns to skip
    "drive_schedule": "0 1 * * 2",               # Tuesday 01:00
    "drive_catch_up_days": "8",                  # at start, run now if the last snapshot is older than this
    "drive_keep_weekly": "8",
    "drive_keep_monthly": "12",
}


def read_stg(*names) -> dict:
    """The named settings from the stg table. A blank or missing row gives that setting's default."""
    import sqlite3
    marks = ",".join("?" * len(names))
    with sqlite3.connect(db_path()) as con:
        rows = dict(con.execute(f"SELECT name, param FROM stg WHERE name IN ({marks})", names))
    out = {}
    for n in names:
        value = (rows.get(n) or "").strip()
        out[n] = value if value else STG_DEFAULTS[n]
    return out


def split_lines(text: str) -> list:
    """A multi-line setting as a list: one entry per non-empty line."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def _seed_stg(con):
    """Add any missing stg rows, with their default value, so you can see what there is to set. Never changes a value."""
    have = {r[0] for r in con.execute("SELECT name FROM stg")}
    con.executemany("INSERT INTO stg (name, param) VALUES (?, ?)",
                    [(n, v) for n, v in STG_DEFAULTS.items() if n not in have])


def _create_db():
    """An empty settings database with the tables the services read."""
    import sqlite3
    con = sqlite3.connect(db_path())
    with con:
        con.executescript("""
            CREATE TABLE IF NOT EXISTS backups (
                name TEXT, sourcepath TEXT, archivepath TEXT, interval TEXT, archivecount INTEGER);
            CREATE TABLE IF NOT EXISTS paths (
                ID INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT, game TEXT);
            CREATE TABLE IF NOT EXISTS stg (
                ID INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, param TEXT);
        """)
        _seed_stg(con)
    con.close()
    os.chmod(db_path(), 0o600)


def ensure_home() -> list:
    """Create the data folder and copy old files into it (never overwrites, never deletes).

    Returns a list of messages about what was migrated, for the log.
    """
    notes = []
    root = home()
    (root / "secrets").mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir(parents=True, exist_ok=True)
    os.chmod(root / "secrets", 0o700)

    legacy_found = False
    wanted = [("settings.db", db_path())] + [(n, secret_path(n)) for n in SECRET_FILES]
    for fname, dst in wanted:
        if dst.exists():
            continue
        for d in _legacy_dirs():
            src = d / fname
            if src.is_file():
                _copy_private(src, dst)
                notes.append(f"Migrated {src} -> {dst}")
                legacy_found = True
                break

    if not db_path().exists():
        _create_db()
        notes.append(f"Created empty {db_path()}: add your backup jobs, screenshot folders and settings")
    else:
        import sqlite3
        try:
            with sqlite3.connect(db_path()) as con:
                _seed_stg(con)   # an older database gets the music rows added, blank
        except sqlite3.Error as e:
            notes.append(f"Could not check {db_path()}: {e}")

    if not config_path().exists():
        # An existing install keeps running everything; a fresh machine starts with nothing on.
        save_config({**copy.deepcopy(CORE_DEFAULTS), "services": {s: legacy_found for s in SERVICES}})
        notes.append("Created config.json " +
                     ("(all services on, migrated install)" if legacy_found
                      else "(all services off: turn them on in the dashboard or config.json)"))
    return notes


# -------------------------
# Config file
# -------------------------
def load_config() -> dict:
    try:
        with open(config_path(), encoding="utf-8") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        cfg = {}
    cfg.setdefault("services", {})
    cfg["dashboard"] = {**CORE_DEFAULTS["dashboard"], **cfg.get("dashboard", {})}
    cfg.setdefault("log_level", CORE_DEFAULTS["log_level"])
    return cfg


def save_config(cfg: dict):
    """Atomic write, so a crash or two writers never leave half a file."""
    config_path().parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=config_path().parent, prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
            f.write("\n")
        os.replace(tmp, config_path())
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def is_enabled(name: str) -> bool:
    return bool(load_config()["services"].get(name, False))


def set_enabled(name: str, enabled: bool):
    cfg = load_config()
    cfg["services"][name] = bool(enabled)
    save_config(cfg)
