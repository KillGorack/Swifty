# Swifty

A service supervisor (separate processes, one dashboard). Installed with pipx; data lives in the user profile.

## Dev and installed are separate
- **Dev:** this folder. Edits here do not change the running app.
- **Running app:** the pipx install (`~/.local/share/pipx/venvs/swifty`), started by systemd. It changes only after `~/dev/python/install.sh Swifty` (installs a copy of this folder) and `sudo systemctl restart swifty`. Other machines install from GitHub: version bump, push, then `pipx upgrade swifty`.
- Both use the same data folder, `~/.config/swifty/`. Test with a separate one: `SWIFTY_HOME=<scratch folder>`. Never run `swifty` from here while the service is running (same port 8765, same data).

## Where things are installed
- Program: `~/.local/share/pipx/venvs/swifty`
- Command: `~/.local/bin/swifty`
- Service file: `/etc/systemd/system/swifty.service` (made by `swifty service`)
- Data: `~/.config/swifty/` (`config.json`, `settings.db`, `secrets/`, `logs/`)

## Where settings live
- **Swifty's own (core) settings:** `config.json` (service on/off, dashboard host and port, log level).
- **Every service's settings:** `settings.db`. The `stg` table holds named settings, listed with their starting values in `STG_DEFAULTS` in `swifty_config.py`. Blank means "Not configured": the service reports it and waits.
- **Secrets:** files in `~/.config/swifty/secrets/` (mode 600). Never in the repo.
- Renaming a setting: add the old to new pair to `RENAMED` in `swifty_config.py` so existing databases upgrade in place.

## Conventions
- One install, no pip extras. Every service ships; `config.json` decides which run.
- A fresh machine starts with every service off.
- Tables are `stg`, `paths`, `backups`. Setting names use a short service prefix (`screens_`, `music_`, `backups_`, `speedtest_`, `portal_`, `drive_`) and say the unit when there is one (`..._seconds`, `..._gb`).
- The version is in `version.py`. Bump it for every release: pipx skips an unchanged version.
- When testing the supervisor, guard scripts with `if __name__ == "__main__":` (multiprocessing re-imports them) and use a timeout.
