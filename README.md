# Swifty

A small supervisor that runs background services as separate processes, restarts any that crash, and serves a dashboard (default port 8765) to see their state, read their recent activity, and turn them on or off.

Services: `backups` (zip backups on a schedule), `screens` (screenshot uploads), `organize_music`, `speed_test`, `portal_backup` (daily portal DB download), `drive_backup` (restic to the router drive).

## Install (pipx)
Swifty is installed with pipx from the GitHub repo, into its own private environment. Nothing else on the system is touched, and the data (`~/.config/swifty`) is never removed.

**1. Once per machine**
```
sudo dnf install pipx
pipx ensurepath                      # puts ~/.local/bin on the PATH; open a new terminal after
```

**2. Install** (everything is included; there is nothing to choose)
```
pipx install git+https://github.com/KillGorack/Swifty
pipx list | grep swifty              # shows the version
```
All six services are installed. None of them run until you turn them on (step 3). System tools come from the package manager, not pipx: `restic` (drive_backup) and the Ookla `speedtest` binary at `/usr/local/bin/speedtest` (speed_test).

**3. Create the data folder, then edit it**
```
swifty init                          # creates ~/.config/swifty/ and exits; starts nothing
```
It creates `config.json` (every service off), an empty `settings.db` and `secrets/`. Then edit, with Swifty stopped:
- `config.json` (Swifty itself): set the services this machine runs to `true`. Also `dashboard` (host and port) and `log_level` (`problems` or `all`); the defaults are fine.
- `settings.db` (any SQLite editor): the `backups` table (one row per backup job: name, sourcepath, archivepath, interval, archivecount), the `paths` table (screenshot folders), and the `stg` table, which holds every other service setting. The `stg` rows are already there with their starting values. Edit the `param` column; restart the service to apply (Restart in the dashboard).

| Service | `stg` names (a blank value = "Not configured", the service waits) |
|---|---|
| screens | `url`, `formIdent` (**set these**); `screens_post_delay` |
| organize_music | `music_drop` (source), `music_library` (destination) (**set these**); `music_extensions`, `music_settle_delay` |
| backups | `backups_schedule_day` / `_week` / `_month` (what the interval names mean), `backups_excludes` |
| speed_test | `speedtest_api_url` (**set this**); `speedtest_schedule`, `speedtest_binary`, `speedtest_server_list_url`, `speedtest_ping_candidates`, `speedtest_ping_timeout` |
| portal_backup | `portal_api_url`, `portal_dest` (**set these**); `portal_max_gb`, `portal_schedule` |
| drive_backup | `drive_repo` (**set this**), `drive_extra_sources`, `drive_excludes`; `drive_schedule`, `drive_catch_up_days`, `drive_keep_weekly`, `drive_keep_monthly` |

Lists (`drive_extra_sources`, `drive_excludes`, `backups_excludes`) take one entry per line. Schedules are cron expressions: minute hour day-of-month month day-of-week.
- `secrets/`: `key.txt` for screens (mode 600), `portal_key.txt` and `restic_pass.txt` only if those services run here.

**4. Start**
```
swifty                               # foreground; dashboard at http://localhost:8765; Ctrl+C stops it
```
Or run it at boot, next step. A service whose packages are not installed shows as "not available".

**5. Run at boot (no login needed).** The unit file is in the repo, not in the pipx install:
```
git clone https://github.com/KillGorack/Swifty /tmp/swifty-src
sudo cp /tmp/swifty-src/swifty.service /etc/systemd/system/     # edit User= and the paths if the account is not "dave"
sudo systemctl daemon-reload && sudo systemctl enable --now swifty
```
The unit starts the pipx venv's `python -m swifty` rather than the `swifty` script: SELinux (Fedora) blocks a system service from executing files in the home folder (`status=203/EXEC`, "Permission denied"). Logs: `~/.config/swifty/logs/swiftsync.log`. Stop the foreground `swifty` first; two copies fight over port 8765 and run every job twice.

### Update
On the dev machine: change the code, bump `VERSION` in `version.py`, commit and push. On each machine:
```
pipx upgrade swifty && sudo systemctl restart swifty
```
pipx skips the reinstall when the version number did not change, so always bump it. Test an unpushed change with `pipx install --force /home/dave/dev/python/Swifty`.

### Remove
```
sudo systemctl disable --now swifty && sudo rm /etc/systemd/system/swifty.service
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
