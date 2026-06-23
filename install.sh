#!/bin/bash
# Installer for the World Cup bot (Telegram). Sets up the daily run with launchd.
#
# Usage:
#   bash ~/.claude/jobs/install.sh [HOUR] [MINUTE]
# Ex:  bash ~/.claude/jobs/install.sh 7 30     (daily send at 07:30)
#
# Prerequisites:
#   - uv installed
#   - ~/.claude/jobs/ with the scripts and fifa-bot.env filled in
#     (TELEGRAM_CHAT_ID, TELEGRAM_BOT_TOKEN, ANTHROPIC_API_KEY, FOOTBALL_DATA_KEY, YOUTUBE_API_KEY)
set -euo pipefail

HOUR="${1:-7}"
MINUTE="${2:-30}"

JOBS_DIR="$HOME/.claude/jobs"
LA="$HOME/Library/LaunchAgents"
mkdir -p "$LA"

if [ ! -f "$JOBS_DIR/fifa-bot.env" ]; then
  echo "ERROR: missing $JOBS_DIR/fifa-bot.env (copy it from fifa-bot.env.example and fill it in)."
  exit 1
fi

# --- LaunchAgent: daily job ---
cat > "$LA/com.ramon.fifabot.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>com.ramon.fifabot</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>$JOBS_DIR/fifa-bot.sh</string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key><integer>$HOUR</integer>
        <key>Minute</key><integer>$MINUTE</integer>
    </dict>
    <key>StandardOutPath</key><string>$JOBS_DIR/fifa-bot.out.log</string>
    <key>StandardErrorPath</key><string>$JOBS_DIR/fifa-bot.err.log</string>
    <key>RunAtLoad</key><false/>
</dict>
</plist>
PLIST

launchctl unload "$LA/com.ramon.fifabot.plist" 2>/dev/null || true
launchctl load "$LA/com.ramon.fifabot.plist"

echo "Installed. Daily job at $HOUR:$(printf '%02d' "$MINUTE")."
echo
echo "Test the send right now with:  launchctl start com.ramon.fifabot"
echo "Logs:  $JOBS_DIR/fifa-bot.out.log  and  fifa-bot.err.log"
echo
echo "IMPORTANT: keep the machine from sleeping so it fires on time:"
echo "  sudo pmset -a sleep 0 disksleep 0 womp 1"
