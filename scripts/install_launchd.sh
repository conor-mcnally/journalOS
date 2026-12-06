#!/usr/bin/env bash
# Install (or reinstall) journalOS as a launchd agent that starts at login.
# Safe to run again after pulling changes or editing .env.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.journalos.watcher"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG_DIR="$HOME/Library/Logs/journalOS"
DOMAIN="gui/$(id -u)"

cd "$REPO"
echo "Installing dependencies..."
uv sync --frozen

echo "Checking config..."
"$REPO/.venv/bin/journalos" --env-file "$REPO/.env" check

mkdir -p "$LOG_DIR" "$HOME/Library/LaunchAgents"
sed -e "s|__REPO__|$REPO|g" -e "s|__LOG_DIR__|$LOG_DIR|g" \
    "$REPO/launchd/$LABEL.plist.template" > "$PLIST"
plutil -lint "$PLIST" > /dev/null

# Stop the old copy if running. bootout returns before launchd has fully
# unloaded it, so wait for it to disappear before starting the new one.
launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
for _ in $(seq 1 20); do
    launchctl print "$DOMAIN/$LABEL" > /dev/null 2>&1 || break
    sleep 0.5
done

# Start it, retrying briefly in case launchd is still busy.
for attempt in 1 2 3 4 5; do
    if launchctl bootstrap "$DOMAIN" "$PLIST" 2>/dev/null; then
        break
    fi
    if [ "$attempt" -eq 5 ]; then
        echo "Could not start journalOS. Try: launchctl bootstrap $DOMAIN \"$PLIST\"" >&2
        exit 1
    fi
    sleep 1
done

echo
echo "journalOS is running and will start at login."
echo "  Log:        $LOG_DIR/journalos.log"
echo "  Status:     launchctl print $DOMAIN/$LABEL | grep state"
echo "  Uninstall:  scripts/uninstall_launchd.sh"
