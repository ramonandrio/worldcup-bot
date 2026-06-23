# World Cup Daily

A bot that posts a daily World Cup briefing to a Telegram channel every morning: when Spain
plays and against whom, yesterday's results with their video highlights, today's fixtures and
the top-scorers table. It updates itself, hands-off.

> The published message is in Spanish (the channel targets a Spanish-speaking audience). The
> code and docs are in English.

## The recipe: the LLM curates, the sources provide the data

The core idea, and the reason this is more than a toy: **the model never decides the hard
facts.** Code pulls real data from authoritative sources, the model writes and formats, and
links are validated in code.

- **Scores, fixtures and standings:** football-data.org (complete and verified).
- **Top scorers:** an authoritative JSON feed (the one behind Marca's table).
- **Highlight links:** discovered via the YouTube API and validated (must be a DAZN video whose
  title matches the two teams). If none validates, the match goes linkless rather than wrong.
- The model only writes the prose, the "what it means" angle and the color.

## How it works

```
always-on machine (launchd, 07:30)
   └─ git pull
   └─ fifa-bot-telegram.py (uv)
        ├─ football-data.org      → results, fixtures, standings (verified)
        ├─ Unidad Editorial feed  → top scorers (verified)
        ├─ Claude                 → writes and formats the Spanish message
        ├─ YouTube API + checks   → adds validated DAZN highlight links
        └─ Telegram Bot API       → publishes to the channel
```

Deploys happen via `git pull`: you push, and the machine picks up the latest before it posts.

## Setup

See [SETUP.md](SETUP.md). In short: clone, fill `fifa-bot.env` (from `fifa-bot.env.example`)
and run `install.sh`.

## Stack

Python + uv · Claude API (Anthropic) · football-data.org · YouTube Data API v3 · Telegram Bot API · launchd.
