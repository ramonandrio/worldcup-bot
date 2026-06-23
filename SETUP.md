# Deploying the bot (always-on host)

The bot posts once every morning. It needs a machine that is on at that time.

## 1. Prerequisites

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # uv, if not already installed
```

Nothing else to install: the script declares its dependencies inline and `uv` resolves them.

## 2. Get the code

```bash
git clone https://github.com/ramonandrio/worldcup-bot.git ~/.claude/jobs
```

## 3. Configure the .env

```bash
cp ~/.claude/jobs/fifa-bot.env.example ~/.claude/jobs/fifa-bot.env
nano ~/.claude/jobs/fifa-bot.env
```

Fill in:
- `TELEGRAM_CHAT_ID=` your chat id or `@channel`
- `TELEGRAM_BOT_TOKEN=` token from @BotFather
- `ANTHROPIC_API_KEY=` your Anthropic key
- `FOOTBALL_DATA_KEY=` your football-data.org key (results, fixtures, standings)
- `YOUTUBE_API_KEY=` your YouTube Data API v3 key (highlight links)

The `.env` is not versioned (it is in `.gitignore`): it lives only on each machine.

## 4. Install the daily run

```bash
bash ~/.claude/jobs/install.sh 7 30      # send time (07:30)
```

## 5. Test and keep the machine awake

```bash
launchctl start com.ramon.fifabot
sudo pmset -a sleep 0 disksleep 0 womp 1
```

Logs in `~/.claude/jobs/fifa-bot.out.log` and `fifa-bot.err.log`.

## Maintenance

- **Deploy changes:** `git push` from wherever you edit. The machine runs `git pull` on its own.
- **Change the time:** `bash install.sh 8 30` (regenerates and reloads the job).
- **Add or remove sources:** edit the `fetch_*` functions at the top of `fifa-bot-telegram.py`.
