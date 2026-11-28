# Changelog

## 0.2.0
- Data moved to `~/.config/swifty` (`SWIFTY_HOME` overrides): `config.json`, `settings.db`, `secrets/`, `logs/`. An old in-place install is copied over on first run.
- Per-machine on/off for each service (`config.json`, and Enable/Disable in the dashboard). A new machine starts with everything off.
- Machine-specific paths for `portal_backup` and `drive_backup` moved into `config.json`.
- Installable with pipx; `swifty.service` template for systemd.
- Removed the unused `speedtest-cli` dependency (the service calls the Ookla `speedtest` binary).
