#!/bin/bash
# The volleyball tracker (volleyball/job.py in this repo): settles past tips and
# collects new ones from OddsPortal in a headless Chromium, into vb.tip, which
# betken.cz's Volleyball pages read. Paper trading - it never bets.
#
# Its venv and browser live outside the repo in /home/app/vb, built here on the
# first run (Playwright's user install, no root). The code is this checkout's,
# so a push to main is what updates it.
set -u
VB=/home/app/vb
APP=/home/app/scraper
[ "${1:-}" = once ] && [ -f "$VB/.first-run-done" ] && exit 0
echo "== $(date '+%F %T') volleyball ${1:-}"
mkdir -p "$VB" && cd "$VB" || exit 1

if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv || exit 1
    rm -f .venv/.requirements
fi
if ! cmp -s "$APP/volleyball/requirements.txt" .venv/.requirements; then
    .venv/bin/pip install -q -r "$APP/volleyball/requirements.txt" \
        && cp "$APP/volleyball/requirements.txt" .venv/.requirements \
        || { echo "!! pip install failed"; exit 1; }
fi
export PLAYWRIGHT_BROWSERS_PATH="$VB/browsers"
.venv/bin/python -m playwright install chromium >/dev/null 2>&1 || echo "!! playwright install failed"
# System libraries Chromium needs that the server lacks, unpacked without root
# into $VB/libs by setup_libs.py (apt-get download + dpkg-deb -x). Quick when
# nothing is missing; its output goes into vb.run with the job's own log.
BIN="$(find "$VB/browsers" -type f -name 'chrome-headless-shell' 2>/dev/null | head -1)"
[ -n "$BIN" ] || BIN="$(find "$VB/browsers" -type f -name chrome 2>/dev/null | head -1)"
if [ -n "$BIN" ]; then
    VB_SETUP_LOG="$(python3 "$APP/volleyball/setup_libs.py" "$BIN" "$VB/libs" 2>&1 | tail -40)"
else
    VB_SETUP_LOG="no chromium binary under $VB/browsers"
fi
echo "$VB_SETUP_LOG"
export VB_SETUP_LOG
LIBDIRS="$(find "$VB/libs" -name '*.so*' -printf '%h\n' 2>/dev/null | sort -u | tr '\n' ':')"
export LD_LIBRARY_PATH="${LIBDIRS}${LD_LIBRARY_PATH:-}"

DATABASE_URL="$(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values("/home/app/scraper/.env")["DATABASE_URL"])')" \
    || { echo "!! no DATABASE_URL in /home/app/scraper/.env"; exit 1; }
export DATABASE_URL
if timeout 90m .venv/bin/python "$APP/volleyball/job.py"; then
    touch "$VB/.first-run-done"
else
    echo "!! job.py exited $?"
fi
echo "== $(date '+%F %T') done"
