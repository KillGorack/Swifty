# Swifty

A small supervisor that runs background services as separate processes, restarts any that crash, and serves a dashboard (default port 8765) to see their state, read their recent activity, and turn them on or off.

Services: `backups` (zip backups on a schedule), `screens` (screenshot uploads), `organize_music`, `speed_test`, `portal_backup` (daily portal DB download), `drive_backup` (restic to the router drive).

## Quick start
Swifty installs with pipx, in its own private environment. pipx itself is a one-time setup per machine: `sudo dnf install pipx`, then `pipx ensurepath`.

```
1. pipx install git+https://github.com/KillGorack/Swifty

2. swifty init

3. Copy key.txt into ~/.config/swifty/secrets/, then:
   chmod 600 ~/.config/swifty/secrets/key.txt

4. Fill in settings.db by hand:
   ~/.config/swifty/settings.db

5. Set the services this machine runs to true in:
   ~/.config/swifty/config.json

6. Test: run "swifty", open http://localhost:8765, then press Ctrl+C.

7. Run in the background and at boot:
   swifty service | sudo tee /etc/systemd/system/swifty.service > /dev/null
   sudo systemctl daemon-reload && sudo systemctl enable --now swifty

8. Later, to update:
   pipx upgrade swifty
   sudo systemctl restart swifty
```
Notes:
- `swifty` runs Swifty itself, so a console running it stays busy until Ctrl+C. `swifty init` only creates the files and exits.
- `swifty init` creates `config.json` (every service off), `settings.db` with every setting at its starting value, and an empty `secrets/`. It is safe to run again: it adds anything missing and never changes a value.
- Close any console running `swifty` before step 7: two copies fight over port 8765. Check the service with `systemctl status swifty --no-pager`; logs are in `~/.config/swifty/logs/swiftsync.log`.
- The service file starts the pipx venv's `python -m swifty` instead of the `swifty` script, because SELinux (Fedora) blocks a system service from running programs in the home folder.
- System tools come from the package manager, not pipx: `restic` (drive_backup) and the Ookla `speedtest` binary (speed_test; its path is a setting). Leave a service off on a machine that lacks its tool.
- After changing a setting in `settings.db` while Swifty is running, press Restart on that service's tile in the dashboard.

## Settings
Swifty's own settings are in `config.json`: which services run, `dashboard` (host and port) and `log_level` (`problems` or `all`); the defaults are fine. Every service's settings are in `settings.db` (open it with any SQLite editor): the `backups` table (one row per backup job: name, sourcepath, archivepath, interval, archivecount), the `paths` table (screenshot folders), and the `stg` table, which holds every other service setting. The `stg` rows already exist with their starting values: edit the `param` column.

| Service | `stg` names (a blank value = "Not configured", the service waits) |
|---|---|
| screens | `screens_upload_url`, `screens_form_identifier` (**set these**); `screens_upload_delay_seconds` |
| organize_music | `music_drop_folder` (source), `music_library_folder` (destination) (**set these**); `music_file_types`, `music_copy_wait_seconds` |
| backups | `backups_interval_day` / `_week` / `_month` (what the interval names mean), `backups_exclude_patterns` |
| speed_test | `speedtest_results_url` (**set this**); `speedtest_schedule`, `speedtest_program_path`, `speedtest_server_list_url`, `speedtest_servers_to_ping`, `speedtest_ping_timeout_seconds` |
| portal_backup | `portal_api_url`, `portal_download_folder` (**set these**); `portal_keep_max_gb`, `portal_schedule` |
| drive_backup | `drive_restic_repository` (**set this**), `drive_extra_folders`, `drive_exclude_patterns`; `drive_schedule`, `drive_catch_up_after_days`, `drive_keep_weekly_snapshots`, `drive_keep_monthly_snapshots` |

Lists (`drive_extra_folders`, `drive_exclude_patterns`, `backups_exclude_patterns`) take one entry per line. Schedules are cron expressions: minute hour day-of-month month day-of-week.

Secrets are files in `secrets/` (mode 600): `key.txt` for screens and speed_test (portal role Swifty), `portal_key.txt` for portal_backup (portal role Backup download), both with the key's ID on line 1 and the key on line 2, `restic_pass.txt` for drive_backup.

## Update
On the dev machine: change the code, bump `VERSION` in `version.py`, commit and push. On each machine:
```
pipx upgrade swifty && sudo systemctl restart swifty
```
pipx skips the reinstall when the version number did not change, so always bump it. The dev machine installs from its own folder instead, no push needed: `~/dev/python/install.sh Swifty && sudo systemctl restart swifty`.

## Remove
```
sudo systemctl disable --now swifty && sudo rm /etc/systemd/system/swifty.service && sudo systemctl daemon-reload
pipx uninstall swifty                # ~/.config/swifty stays; delete it by hand if you want it gone
```

## Data: `~/.config/swifty/` (`SWIFTY_HOME` overrides)
| Path | What |
|---|---|
| `config.json` | Swifty's own settings: which services run, dashboard host and port, log level (see `config.example.json`) |
| `settings.db` | each service's settings: backup jobs, screenshot folders, and the `stg` rows (SQLite) |
| `secrets/` | `key.txt`, `portal_key.txt`, `restic_pass.txt` (mode 600). Keep a copy of the restic password off this PC |
| `logs/` | `swiftsync.log` |

None of it is in the repo. On first run, files from an old in-place install (current directory, the code folder, `/opt/swifty`) are copied in, never moved. A fresh machine starts with every service off: enable what it has in the dashboard or in `config.json`.

## Services on or off
Dashboard: Enable / Disable on each tile (saved in `config.json`, applied at once). All six services are installed on every machine; only the enabled ones run. System tools are not detected: `speed_test` needs the Ookla `speedtest` binary at `/usr/local/bin/speedtest`, and `drive_backup` needs `restic`. Leave a service off on a machine that lacks its tool.

## Adding a service
1. Add `services/<name>.py` with `main(queue, stop_event)`.
2. Add the name to `SERVICES` in `swifty_config.py`; add its pip dependencies to `pyproject.toml`.
3. Enable it on the machines that should run it.

`browse_backups.sh` mounts the restic repository read-only at `~/Backups`.
