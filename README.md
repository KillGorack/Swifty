# Swifty

A small supervisor that runs background services as separate processes, restarts any that crash, and serves a dashboard (default port 8765) to see their state, read their recent activity, and turn them on or off.

Services: `backups` (zip backups on a schedule), `screens` (screenshot uploads), `organize_music`, `speed_test`, `portal_backup` (daily portal DB download), `drive_backup` (restic to the router drive).

## Install (pipx)
```
sudo dnf install pipx
pipx install git+https://github.com/<you>/Swifty        # or: pipx install /path/to/Swifty
pipx install "git+https://github.com/<you>/Swifty#egg=swifty[music]"   # extras: screens, music, all
swifty                                                  # runs in the foreground
```
Update: bump `version.py`, push, then on each machine `pipx upgrade swifty && sudo systemctl restart swifty`
(pipx skips the reinstall if the version number did not change).

## Run at boot (no login needed)
```
sudo cp swifty.service /etc/systemd/system/      # check User= and the paths first
sudo systemctl daemon-reload && sudo systemctl enable --now swifty
sudo systemctl restart swifty                    # logs: ~/.config/swifty/logs/swiftsync.log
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
Dashboard: Enable / Disable on each tile (saved in `config.json`, applied at once). A service that needs a package or tool this machine lacks can simply stay off. Extra packages: `screens` and `music` extras above. `speed_test` needs the Ookla `speedtest` binary at `/usr/local/bin/speedtest`; `drive_backup` needs `restic`.

## Adding a service
1. Add `services/<name>.py` with `main(queue, stop_event)`.
2. Add the name to `SERVICES` in `swifty_config.py`; add its pip dependencies to `pyproject.toml`.
3. Enable it on the machines that should run it.

`browse_backups.sh` mounts the restic repository read-only at `~/Backups`.
