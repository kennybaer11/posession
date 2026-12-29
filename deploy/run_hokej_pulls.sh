#!/bin/bash
# The daily statistics of betken.cz/hockey/pulls (github.com/kennybaer11/hokej, `nhlmodel pulls-server`).
#
# Reads the new game reports of all leagues in the morning, after the last NHL
# games, and replaces the tables behind the page. Cron starts it three times:
# the later runs read only the leagues that failed, and end at once when there
# are none. What is still missing at 10:00 the laptop does. A site that refuses
# this server is left alone for the day. The clone and the Python are the ones
# run_hokej.sh uses.
set -u
HK=/home/app/hokej
PY=/home/app/vb/.venv/bin/python
[ -x "$PY" ] && [ -f "$HK/nhlmodel/pullserver.py" ] || exit 0   # run_hokej.sh hasn't fetched it yet
cd "$HK" || exit 1

DATABASE_URL="$("$PY" -c "from dotenv import dotenv_values; print(dotenv_values('/home/app/scraper/.env').get('DATABASE_URL') or '')")"
[ -n "$DATABASE_URL" ] || { echo "!! no DATABASE_URL in /home/app/scraper/.env"; exit 1; }
export DATABASE_URL HOKEJ_ROLE=backup PYTHONUTF8=1

# nice: the website shares the one CPU. -k: a hung site can't hold up the next run.
timeout -k 60 50m nice -n 10 "$PY" -m nhlmodel pulls-server || echo "!! $(date '+%F %T') pulls-server exited $?"
