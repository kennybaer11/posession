#!/bin/bash
# One-off: can the volleyball tracker run on this server? See vb_probe.py.
# Builds /home/app/vb/.venv with Playwright and its headless Chromium (user
# install, no root), lists any system libraries Chromium lacks, then probes.
# Stops itself after one complete run (the .done marker); delete with the probe.
set -u
VB=/home/app/vb
[ -f "$VB/.probe-done" ] && exit 0
echo "== $(date '+%F %T') vb probe"
mkdir -p "$VB" && cd "$VB" || exit 1

if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv || exit 1
fi
.venv/bin/pip install -q playwright psycopg[binary] python-dotenv || echo "!! pip install failed"
export PLAYWRIGHT_BROWSERS_PATH="$VB/browsers"
.venv/bin/python -m playwright install chromium-headless-shell 2>&1 | tail -3 \
    || .venv/bin/python -m playwright install chromium 2>&1 | tail -3

SHELL_BIN="$(find "$VB/browsers" -type f \( -name headless_shell -o -name chrome \) 2>/dev/null | head -1)"
if [ -n "$SHELL_BIN" ]; then
    VB_MISSING_LIBS="$(ldd "$SHELL_BIN" 2>/dev/null | awk '/not found/ {print $1}' | tr '\n' ' ')"
else
    VB_MISSING_LIBS="(no chromium binary found)"
fi
export VB_MISSING_LIBS="${VB_MISSING_LIBS:-none}"

DATABASE_URL="$(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values("/home/app/scraper/.env")["DATABASE_URL"])')" \
    || { echo "!! no DATABASE_URL"; exit 1; }
export DATABASE_URL
timeout 10m .venv/bin/python /home/app/scraper/deploy/vb_probe.py && touch "$VB/.probe-done"
echo "== $(date '+%F %T') vb probe done"
