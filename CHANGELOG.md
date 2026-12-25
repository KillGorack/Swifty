# Changelog

## 0.3.1
- `key.txt` now holds two lines, the key's ID and then the key, like `portal_key.txt`. A one-line `key.txt` no longer works.

## 0.3.0
- Clearer setting names in the `stg` table, with a short prefix per service: `screens_upload_url` (was `url`), `screens_form_identifier` (was `formIdent`), `screens_upload_delay_seconds`, `music_drop_folder`, `music_library_folder`, `music_file_types`, `music_copy_wait_seconds`, `backups_interval_day/week/month`, `backups_exclude_patterns`, `speedtest_results_url`, `speedtest_servers_to_ping`, `speedtest_ping_timeout_seconds`, `speedtest_program_path`, `portal_download_folder`, `portal_keep_max_gb`, `drive_restic_repository`, `drive_extra_folders`, `drive_exclude_patterns`, `drive_catch_up_after_days`, `drive_keep_weekly_snapshots`, `drive_keep_monthly_snapshots`.
- An existing database is renamed in place on the first start of this version, keeping every value (the start is logged as "Renamed settings"). Stop the service before upgrading.
- Table names are unchanged (`stg`, `paths`, `backups`).

## 0.2.7
- `swifty service` prints the systemd unit file for this install and user, so running at boot needs no clone of the repo: `swifty service | sudo tee /etc/systemd/system/swifty.service`. `swifty.service` is removed from the repo.

## 0.2.6
- One rule: Swifty's own (core) settings are in `config.json` (service on/off, `dashboard.host`, `dashboard.port`, `log_level`); every service's settings are in `settings.db`.
- Every setting that was fixed in a service's code is now a row in the `stg` table: paths and addresses (blank until set), schedules, retention, delays, file types, exclude lists, and the speedtest program location. A new database starts with all rows at their old values; an older database gets the missing rows added, never changing a value. A service whose required settings are blank reports "Not configured" and waits.
- `screens` skips a screenshot folder that does not exist (logged) instead of crashing.
- `browse_backups.sh` reads the restic repository from the database (needs the `sqlite3` command).

## 0.2.5
- `swifty` prints a start message with the dashboard address instead of showing a blank terminal.

## 0.2.4
- One install, no extras: every library is installed with Swifty (`pipx install git+https://github.com/KillGorack/Swifty`). Which services run is decided only by Enable / Disable in the dashboard (or `config.json`). The "not available" tile for missing packages is gone, as it can no longer happen.

## 0.2.3
- `swifty init` creates the data folder, an empty `settings.db` (tables `backups`, `paths`, `stg`) and a `config.json` with every service off, then exits. The first normal start does the same.

## 0.2.2
- A service whose Python packages are not installed (see the `screens` / `music` extras) shows as "not available" in the dashboard with no Enable button, and is not started.

## 0.2.1
- systemd unit starts `python -m swifty` from the pipx venv; the `swifty` script in `~/.local/bin` cannot be executed by systemd under SELinux.
- No machine paths in the code: `portal_backup.dest` and `drive_backup.repo/extra_sources/excludes` must be set in `config.json`; until then the service reports "Not configured" and idles.
- `browse_backups.sh` reads the restic repository from `config.json`.

## 0.2.0
- Data moved to `~/.config/swifty` (`SWIFTY_HOME` overrides): `config.json`, `settings.db`, `secrets/`, `logs/`. An old in-place install is copied over on first run.
- Per-machine on/off for each service (`config.json`, and Enable/Disable in the dashboard). A new machine starts with everything off.
- Machine-specific paths for `portal_backup` and `drive_backup` moved into `config.json`.
- Installable with pipx; `swifty.service` template for systemd.
- Removed the unused `speedtest-cli` dependency (the service calls the Ookla `speedtest` binary).
