#!/bin/bash
# The trade project (github.com/kennybaer11/trade): scans the stock and crypto
# watchlist on daily and hourly bars, writes trade.scan for betken.cz's Trade
# pages, and tells Telegram about new Long setups. Nothing here trades.
#
# Self-contained like run_bpoints.sh: the first run clones the repo and builds
# its venv, later runs pull and reinstall only when requirements.txt changes.
# The database and the Telegram bot are this app's, read from its .env.
set -u
TR=/home/app/trade
echo "== $(date '+%F %T') trade"

if [ ! -d "$TR/.git" ]; then
    git clone -q https://github.com/kennybaer11/trade.git "$TR" || exit 1
else
    git -C "$TR" pull -q --ff-only || echo "!! git pull failed - running the code already here"
fi
cd "$TR" || exit 1

if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv || exit 1
    rm -f .venv/.requirements
fi
if ! cmp -s requirements.txt .venv/.requirements; then
    .venv/bin/pip install -q -r requirements.txt && cp requirements.txt .venv/.requirements \
        || { echo "!! pip install failed"; exit 1; }
fi

env_value() {
    .venv/bin/python -c "from dotenv import dotenv_values; print(dotenv_values('/home/app/scraper/.env').get('$1') or '')"
}
DATABASE_URL="$(env_value DATABASE_URL)"
[ -n "$DATABASE_URL" ] || { echo "!! no DATABASE_URL in /home/app/scraper/.env"; exit 1; }
TELEGRAM_BOT_TOKEN="$(env_value TELEGRAM_BOT_TOKEN)"
TELEGRAM_CHAT_ID="$(env_value TELEGRAM_CHAT_ID)"
export DATABASE_URL TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID
export PYTHONUTF8=1

timeout 15m .venv/bin/python publish.py || echo "!! publish.py exited $?"
echo "== $(date '+%F %T') done"
