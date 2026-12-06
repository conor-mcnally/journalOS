#!/usr/bin/env bash
# Stop journalOS and remove the launchd agent. Leaves logs, archive and notes alone.
set -euo pipefail

LABEL="com.journalos.watcher"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$PLIST"
echo "journalOS stopped and removed from login items."
