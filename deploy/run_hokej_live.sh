#!/bin/bash
# The live box of betken.cz/hockey/pulls (github.com/kennybaer11/hokej, `nhlmodel live-server`).
#
# Reads the hockey games being played now, all day, so the box does not depend
# on the laptop. Cron starts it every five minutes; flock lets only one run, so
# in practice this only brings it back after a reboot or a crash. It starts
# itself anew when run_hokej.sh has pulled newer code. The clone and the Python
# are the ones run_hokej.sh uses; a site that refuses this server is left alone.
set -u
HK=/home/app/hokej
PY=/home/app/vb/.venv/bin/python
[ -x "$PY" ] && [ -f "$HK/nhlmodel/liveserver.py" ] || exit 0   # run_hokej.sh hasn't fetched it yet
cd "$HK" || exit 1

DATABASE_URL="$("$PY" -c "from dotenv import dotenv_values; print(dotenv_values('/home/app/scraper/.env').get('DATABASE_URL') or '')")"
[ -n "$DATABASE_URL" ] || { echo "!! no DATABASE_URL in /home/app/scraper/.env"; exit 1; }
export DATABASE_URL HOKEJ_ROLE=backup PYTHONUTF8=1

# nice: the website shares the one CPU.
exec nice -n 10 "$PY" -m nhlmodel live-server
