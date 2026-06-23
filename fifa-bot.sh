#!/bin/bash
# Runs the World Cup bot via API. Portable: uses $HOME, works on any Mac/user.
# Meant to be triggered by launchd (see com.ramon.fifabot.plist).
set -euo pipefail

JOBS_DIR="$HOME/.claude/jobs"

# Self-update the scripts from the repo before posting. origin/main is given explicitly so it
# does not depend on the branch tracking config. Never blocks sending on failure (no network,
# no repo, or local changes): in that case it just uses whatever is already there.
git -C "$JOBS_DIR" pull --quiet --ff-only origin main 2>/dev/null || true

# Load keys and config (create it from fifa-bot.env.example):
#   TELEGRAM_CHAT_ID, TELEGRAM_BOT_TOKEN, ANTHROPIC_API_KEY, FOOTBALL_DATA_KEY, YOUTUBE_API_KEY...
set -a
# shellcheck disable=SC1091
source "$JOBS_DIR/fifa-bot.env"

# If there is no token in the .env, reuse the Claude Code channel token (if present).
if [ -z "${TELEGRAM_BOT_TOKEN:-}" ] && [ -f "$HOME/.claude/channels/telegram/.env" ]; then
  # shellcheck disable=SC1091
  source "$HOME/.claude/channels/telegram/.env"
fi
set +a

# uv usually lives in ~/.local/bin; Homebrew in /opt/homebrew (Apple Silicon) or /usr/local
# (Intel). Cover all three.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

exec uv run "$JOBS_DIR/fifa-bot-telegram.py"
