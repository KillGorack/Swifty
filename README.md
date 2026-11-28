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

**2. Install.** Pick the line that matches what this machine runs:
```
pipx install git+https://github.com/KillGorack/Swifty                        # core only
pipx install "swifty[music] @ git+https://github.com/KillGorack/Swifty"      # + organize_music
pipx install "swifty[screens] @ git+https://github.com/KillGorack/Swifty"    # + screens
pipx install "swifty[all] @ git+https://github.com/KillGorack/Swifty"        # everything
```
The core always includes flask, requests and croniter. `screens` adds watchdog, `music` adds watchdog and tinytag. To add one later, re-run the install line with `--force`. System tools come from the package manager, not pipx: `restic` (drive_backup) and the Ookla `speedtest` binary at `/usr/local/bin/speedtest` (speed_test).

**3. Create the data folder, then edit it**
```
swifty init                          # creates ~/.config/swifty/ and exits; starts nothing
```
It creates `config.json` (every service off), an empty `settings.db` and `secrets/`. Then edit, with Swifty stopped:
- `config.json`: set the services this machine runs to `true`; set `settings` paths for `portal_backup` / `drive_backup` if used (see `config.example.json`).
- `settings.db` (any SQLite editor): rows in `backups` (name, sourcepath, archivepath, interval, archivecount), `paths` (screenshot folders), and `stg` (`url` and `formIdent` for screens; optional `music_library`, `music_drop`).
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
pipx skips the reinstall when the version number did not change, so always bump it. The extras you installed with are kept. Test an unpushed change with `pipx install --force /home/dave/dev/python/Swifty`.

### Remove
```
sudo systemctl disable --now swifty && sudo rm /etc/systemd/system/swifty.service
pipx uninstall swifty                # ~/.config/swifty stays; delete it by hand if you want it gone
```

## Data: `~/.config/swifty/` (`SWIFTY_HOME` overrides)
| Path | What |
|---|---|
| `config.json` | which services run on this machine, per-machine paths (see `config.example.json`) |
| `settings.db` | backup jobs, screens and music settings (SQLite) |
| `secrets/` | `key.txt`, `portal_key.txt`, `restic_pass.txt` (mode 600). Keep a copy of the restic password off this PC |
| `logs/` | `swiftsync.log` |

None of it is in the repo. On first run, files from an old in-place install (current directory, the code folder, `/opt/swifty`) are copied in, never moved. A fresh machine starts with every service off: enable what it has in the dashboard or in `config.json`.

## Services on or off
Dashboard: Enable / Disable on each tile (saved in `config.json`, applied at once). A service whose Python packages are not installed shows as "not available" and cannot be enabled; install the matching extra (re-run the pipx install with `--force`). A missing system tool (`restic`, `speedtest`) is not detected: leave that service off. Extra packages: `screens` and `music` extras above. `speed_test` needs the Ookla `speedtest` binary at `/usr/local/bin/speedtest`; `drive_backup` needs `restic`.

## Adding a service
1. Add `services/<name>.py` with `main(queue, stop_event)`.
2. Add the name to `SERVICES` in `swifty_config.py`; add its pip dependencies to `pyproject.toml`.
3. Enable it on the machines that should run it.

`browse_backups.sh` mounts the restic repository read-only at `~/Backups`.
