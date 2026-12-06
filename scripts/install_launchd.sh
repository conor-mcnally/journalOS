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

launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
launchctl bootstrap "$DOMAIN" "$PLIST"

echo
echo "journalOS is running and will start at login."
echo "  Log:        $LOG_DIR/journalos.log"
echo "  Status:     launchctl print $DOMAIN/$LABEL | grep state"
echo "  Uninstall:  scripts/uninstall_launchd.sh"
