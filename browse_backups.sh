#!/bin/bash
# Shows the router drive backups as folders in ~/Backups (read-only), until you press Ctrl+C.
# Each snapshot is a folder by date: ~/Backups/snapshots/<date>/mnt/ssd225/Pictures/...
# Copy anything you need out of it; nothing there can be changed.

SWIFTY_HOME="${SWIFTY_HOME:-$HOME/.config/swifty}"
export RESTIC_REPOSITORY="$(sqlite3 "$SWIFTY_HOME/settings.db" "SELECT param FROM stg WHERE name = 'drive_restic_repository'")"
export RESTIC_PASSWORD_FILE="$SWIFTY_HOME/secrets/restic_pass.txt"

mkdir -p ~/Backups
echo "Opening ~/Backups ... (Ctrl+C here to close it)"
(sleep 3 && xdg-open ~/Backups/snapshots >/dev/null 2>&1) &
restic mount ~/Backups
