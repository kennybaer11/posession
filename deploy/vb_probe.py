#!/usr/bin/env python
"""One-off feasibility probe for moving the volleyball tracker onto this server.

Claude has no shell here, so the answers go into vb.probe, which it can read
from the PC: (1) does OddsPortal answer this server, or block it like Betano?
(2) does a headless Chromium start and render OddsPortal's volleyball list?
Run by run_vb_probe.sh; remove both once the tracker job replaces them.
"""

import os
import sys
import traceback
import urllib.request

import psycopg

ROWS = []


def note(step, ok, detail):
    ROWS.append((step, ok, str(detail)[:4000]))
    print(step, ok, str(detail)[:300], flush=True)


def plain_http():
    req = urllib.request.Request("https://www.oddsportal.com/volleyball/", headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                      "Chrome/131.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode("utf-8", "replace")
            blocked = any(s in body for s in ("Just a moment", "cf-chl", "Access denied", "captcha"))
            note("http", r.status == 200 and not blocked,
                 f"status {r.status}, {len(body)} bytes, blocked-marker {blocked}, title "
                 + body.split("<title>", 1)[-1].split("</title>", 1)[0][:120])
    except Exception as e:
        note("http", False, repr(e))


def browser():
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        note("browser", False, "playwright import: " + repr(e))
        return
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
            page = b.new_page(viewport={"width": 1280, "height": 2000}, locale="en-US",
                              timezone_id="Europe/Prague")
            page.goto("https://www.oddsportal.com/volleyball/", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(8000)
            n = page.eval_on_selector_all('a[href*="/h2h/"][href*="#"]', "els => els.length")
            text = page.inner_text("body")
            note("browser", n > 0, f"{n} match links; geo/books seen: "
                 + ", ".join(k for k in ("Tipsport", "iFortuna", "Chance", "Betano", "bet365", "Pinnacle")
                             if k in text) + " | " + text[:300].replace("\n", " / "))
            b.close()
    except Exception:
        note("browser", False, traceback.format_exc()[-3000:])


def main():
    note("env", True, f"python {sys.version.split()[0]}, missing libs: {os.environ.get('VB_MISSING_LIBS', '?')}")
    plain_http()
    browser()
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn, conn.cursor() as cur:
        cur.execute("""CREATE SCHEMA IF NOT EXISTS vb;
                       CREATE TABLE IF NOT EXISTS vb.probe (at timestamptz DEFAULT now(),
                           step text, ok boolean, detail text)""")
        cur.executemany("INSERT INTO vb.probe (step, ok, detail) VALUES (%s, %s, %s)", ROWS)


if __name__ == "__main__":
    main()
