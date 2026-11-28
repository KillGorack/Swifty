"""Where Swifty keeps its data, and the per-machine configuration.

Everything lives in one folder outside the code, so the code can be reinstalled
or updated (pipx, git) without touching it:

    ~/.config/swifty/            (override with the SWIFTY_HOME environment variable)
        config.json              which services run on this machine, per-service settings
        settings.db              backup paths, screens and music settings
        secrets/                 key.txt, portal_key.txt, restic_pass.txt  (chmod 600)
        logs/swiftsync.log
"""
import json
import os
import shutil
import tempfile
from pathlib import Path

SERVICES = ["backups", "screens", "organize_music", "speed_test", "portal_backup", "drive_backup"]

SECRET_FILES = ["key.txt", "portal_key.txt", "restic_pass.txt"]

# Per-service settings that differ from machine to machine. They have no usable
# default: the service says "not configured" until config.json provides them:
#   "settings": {"portal_backup": {"dest": "..."}, "drive_backup": {"repo": "...", ...}}
# See config.example.json.
SERVICE_DEFAULTS = {
    "portal_backup": {"dest": ""},
    "drive_backup": {"repo": "", "extra_sources": [], "excludes": []},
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
        # Screens needs these two filled in; the music paths are optional (defaults under ~/Music)
        con.executemany("INSERT INTO stg (name, param) VALUES (?, ?)",
                        [("url", ""), ("formIdent", "")])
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

    if not config_path().exists():
        # An existing install keeps running everything; a fresh machine starts with nothing on.
        save_config({"services": {s: legacy_found for s in SERVICES}, "settings": {}})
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
    cfg.setdefault("settings", {})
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


def service_settings(name: str) -> dict:
    """The service's defaults with this machine's overrides from config.json applied."""
    merged = dict(SERVICE_DEFAULTS.get(name, {}))
    merged.update(load_config()["settings"].get(name, {}))
    return merged


# -------------------------
# Optional packages (pip extras): a service whose packages are missing is shown as unavailable
# -------------------------
REQUIRES = {
    "backups": ["croniter"],
    "screens": ["watchdog", "requests"],
    "organize_music": ["watchdog", "tinytag"],
    "speed_test": ["croniter", "requests"],
    "portal_backup": ["croniter", "requests"],
    "drive_backup": ["croniter"],
}


def missing_packages(name: str) -> list:
    import importlib.util
    return [m for m in REQUIRES.get(name, []) if importlib.util.find_spec(m) is None]
