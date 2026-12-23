#!/bin/bash
# The NHL line-change watcher's backup (github.com/kennybaer11/hokej, `nhlmodel backup`).
#
# The laptop does the watching. Cron starts this every five minutes; it ends at
# once while the laptop is alive or no NHL game is near, and says nothing. When
# the laptop has been silent for 15 minutes it watches the line news and
# Fortuna's prices itself until the laptop is back or the last game starts.
# Paper tips only - it never bets. Betano refuses this server, so it isn't read;
# if Fortuna refuses it too, the reader stays off for the day.
#
# Python, Playwright and Chromium are the volleyball tracker's (run_vb.sh).
set -u
HK=/home/app/hokej
VB=/home/app/vb
PY="$VB/.venv/bin/python"
[ -x "$PY" ] || exit 0                     # run_vb.sh hasn't built it yet

if [ ! -d "$HK/.git" ]; then
    git clone -q https://github.com/kennybaer11/hokej.git "$HK" || exit 1
else
    git -C "$HK" pull -q --ff-only || echo "!! $(date '+%F %T') git pull failed - running the code already here"
fi
cd "$HK" || exit 1

export PLAYWRIGHT_BROWSERS_PATH="$VB/browsers"
LIBDIRS="$(find "$VB/libs" -name '*.so*' -printf '%h\n' 2>/dev/null | sort -u | tr '\n' ':')"
export LD_LIBRARY_PATH="${LIBDIRS}${LD_LIBRARY_PATH:-}"

env_value() {
    "$PY" -c "from dotenv import dotenv_values; print(dotenv_values('/home/app/scraper/.env').get('$1') or '')"
}
DATABASE_URL="$(env_value DATABASE_URL)"
[ -n "$DATABASE_URL" ] || { echo "!! no DATABASE_URL in /home/app/scraper/.env"; exit 1; }
TELEGRAM_BOT_TOKEN="$(env_value TELEGRAM_BOT_TOKEN)"
TELEGRAM_CHAT_ID="$(env_value TELEGRAM_CHAT_ID)"
export DATABASE_URL TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID
export HOKEJ_ROLE=backup PYTHONUTF8=1

# nice: the website shares the one CPU. -k: a hung browser can't outlive the night.
timeout -k 60 16h nice -n 10 "$PY" -m nhlmodel backup || echo "!! $(date '+%F %T') backup exited $?"
