#!/bin/bash
# Betano's WTA ace and double-fault odds for the aces project
# (github.com/kennybaer11/aces), which betken.cz's Tennis page shows.
#
# It runs here rather than on GitHub Actions because Betano refuses GitHub's
# runners. Self-contained: the first run clones the repo and builds its venv,
# later runs pull and reinstall only when requirements.txt changes. The
# database is posession's own, so DATABASE_URL is read from this app's .env
# rather than copied into a second file.
set -u
ACES=/home/app/aces
echo "== $(date '+%F %T') aces odds"

if [ ! -d "$ACES/.git" ]; then
    git clone -q https://github.com/kennybaer11/aces.git "$ACES" || exit 1
else
    git -C "$ACES" pull -q --ff-only || echo "!! git pull failed - running the code already here"
fi
cd "$ACES" || exit 1

if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv || exit 1
    rm -f .venv/.requirements
fi
if ! cmp -s requirements.txt .venv/.requirements; then
    .venv/bin/pip install -q -r requirements.txt && cp requirements.txt .venv/.requirements \
        || { echo "!! pip install failed"; exit 1; }
fi

DATABASE_URL="$(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values("/home/app/scraper/.env")["DATABASE_URL"])')" \
    || { echo "!! no DATABASE_URL in /home/app/scraper/.env"; exit 1; }
export DATABASE_URL

# Results first: the WTA's finished matches, then settle the stored lines, so
# a bet's result is in within three hours of the match - not at the mercy of
# GitHub's schedule - and still arrives if Betano refuses this server.
timeout 20m .venv/bin/python collect.py --years recent || echo "!! collect.py exited $?"
timeout 5m .venv/bin/python price.py --settle || echo "!! price.py --settle exited $?"

# --advise: aces only, WTA (since 1 Oct) and ATP (since 2 Oct), at +10% EV or more (odds.py VALIDATED_TOURS,
# ADVISE_MARKETS, EDGE, MIN_P).
timeout 20m .venv/bin/python odds.py --advise || echo "!! odds.py exited $?"

# Chance.cz's two-sided ATP ace lines, through webscraper.io's browser - the
# site refuses plain requests, and this replaces the collection that had to be
# run in an open tab. It reads the listing (one page) and only the matches
# starting soon whose players we have enough history for, and skips those
# whose lines it already holds: about ten pages a run, a credit each, out of
# the 5,000 a month the possession scraper does not use.
WEBSCRAPER_TOKEN="$(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values("/home/app/scraper/.env").get("WEBSCRAPER_TOKEN") or "")')"
export WEBSCRAPER_TOKEN
# Once a day since 19 Dec 2026, on the 09:40 run, reading a day and a half
# ahead: every three hours it used about half the 5,000 monthly credits, and
# the possession scraper ran short. Raise it back once the tennis season and
# Chance's tennis listing are back and credits allow.
if [ "$(date +%H)" = "09" ]; then
    timeout 40m .venv/bin/python chance_scrape.py --hours 36 || echo "!! chance_scrape.py exited $?"
else
    echo "-- chance_scrape: once a day, on the 09:40 run"
fi

# Telegram, same bot and chat as the possession tips: new tennis tips, and the
# ones whose advice moved before the match started. Credentials come from the
# web app's .env, like DATABASE_URL above.
TELEGRAM_BOT_TOKEN="$(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values("/home/app/scraper/.env").get("TELEGRAM_BOT_TOKEN") or "")')"
TELEGRAM_CHAT_ID="$(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values("/home/app/scraper/.env").get("TELEGRAM_CHAT_ID") or "")')"
export TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID
timeout 5m .venv/bin/python notify.py || echo "!! notify.py exited $?"
echo "== $(date '+%F %T') done"
