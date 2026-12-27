#!/usr/bin/env python
"""The volleyball tracker, on the server: settle past tips, collect new ones.

Paper trading - nothing is ever bet. Twice a day (deploy/run_vb.sh) this opens
OddsPortal in a headless Chromium and runs the two page scripts beside it,
unchanged from the PC version that was tested in the browser:

  settle.js   for each open tip whose match started 3+ hours ago: the final
              score, won/lost, P/L at 1 unit, and the same bookmaker's closing
              price (closing-line value).
  collect.js  today's and tomorrow's indoor and beach matches with Czech
              bookmakers' correct-score and set-handicap prices; a tip is a
              price at least 8% above the fair odds from the historical tables.

Everything lands in vb.tip, which betken.cz's Volleyball page reads, and each
run leaves a line in vb.run. vb.set_price keeps the set prices of every match
seen, tip or not, with the final score, to test later whether the historical
tables or the bookmakers' prices predict sets better. OddsPortal shows the bookmakers of the visitor's
country, so the server being in the Czech Republic is what gives Czech books.
"""

import json
import os
import sys
import time
import traceback
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sazka  # noqa: E402

HERE = Path(__file__).resolve().parent
START = "https://www.oddsportal.com/volleyball/"

SCHEMA = """
CREATE SCHEMA IF NOT EXISTS vb;
CREATE TABLE IF NOT EXISTS vb.tip (
    key text PRIMARY KEY, event_id text NOT NULL, url text, created timestamptz NOT NULL,
    kickoff timestamptz NOT NULL, league text, match text NOT NULL,
    beach boolean NOT NULL DEFAULT false, p_home numeric, market text NOT NULL, sel text NOT NULL,
    price numeric NOT NULL, book text NOT NULL, fair numeric, p numeric, ev numeric,
    all_books jsonb, ml_books jsonb, status text NOT NULL DEFAULT 'open', score text, won boolean,
    pnl numeric, close_same numeric, close_best numeric, clv_same numeric, clv_best numeric,
    settled_at timestamptz, placed boolean NOT NULL DEFAULT false);
ALTER TABLE vb.tip ADD COLUMN IF NOT EXISTS label text;    -- the OddsPortal row the settler expands
ALTER TABLE vb.tip ADD COLUMN IF NOT EXISTS col integer;   -- AH: which price column the tip took
CREATE TABLE IF NOT EXISTS vb.run (
    at timestamptz NOT NULL DEFAULT now(), scanned integer, with_markets integer,
    new_tips integer, settled integer, log text, err text);
CREATE TABLE IF NOT EXISTS vb.set_price (
    event_id text NOT NULL, seen_at timestamptz NOT NULL DEFAULT now(), kickoff timestamptz NOT NULL,
    league text, match text NOT NULL, beach boolean NOT NULL DEFAULT false, p_home numeric,
    ml_books jsonb,                       -- [[book, home, away], ...]
    cs jsonb,                             -- best price per score: {"3:0": 2.1, ...}
    ah jsonb,                             -- best prices per home set line: {"-1.5": [home, away], ...}
    sazka jsonb,                          -- SazkaBet's set lines: {"home -1.5": 2.0, ...}
    score text,                           -- final sets, home:away
    PRIMARY KEY (event_id, seen_at));
"""


def lean(route):
    """Load only what the scan reads: OddsPortal's own documents, scripts and
    data (some from its owner Livesport's livesportmedia.eu). Images, fonts, video and every third-party host (ads, trackers) are
    refused - they are most of a page's weight, and on the 2 GB server a long
    scan with them crashed the page."""
    req = route.request
    host = req.url.split("/")[2] if "://" in req.url else ""
    own = host == "oddsportal.com" or host.endswith(".oddsportal.com") or host.endswith(".livesportmedia.eu")
    if req.resource_type in ("image", "media", "font") or not own:
        return route.abort()
    return route.continue_()


def run_script(page, name, result_var, timeout_s, log):
    """Start a page script and wait for window.<result_var>.done."""
    page.add_script_tag(content=(HERE / name).read_text(encoding="utf-8"))
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        page.wait_for_timeout(10000)
        if page.evaluate(f"window.{result_var} && window.{result_var}.done"):
            return page.evaluate(f"window.{result_var}")
    log.append(f"{name}: gave up after {timeout_s}s")
    return page.evaluate(f"window.{result_var}")


def connect():
    """A fresh autocommit cursor. Neon drops a connection left idle through a
    10-20 minute scan, so each write phase opens its own."""
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True).cursor()


def same_bet(t):
    """One key per outcome: a 3:0 correct score is the same bet as -2.5 sets."""
    sel = t["sel"]
    if sel in ("3:0", "home -2.5"):
        sel = "H0"
    elif sel in ("0:3", "away -2.5"):
        sel = "A0"
    return f"{t['id']}|{sel}"


def merge(op_tips, sz_tips, cur):
    """OddsPortal's tips and SazkaBet's, one per outcome at the better price, and
    none for an outcome an earlier run already logged."""
    best = {}
    for t in op_tips:
        best[same_bet(t)] = t
    for s in sz_tips:
        k = same_bet(s)
        t = best.get(k)
        if t is None:
            best[k] = s
        elif s["price"] > t["price"]:
            s["allBooks"] = (t.get("allBooks") or []) + s["allBooks"]
            best[k] = s
        else:
            t["allBooks"] = (t.get("allBooks") or []) + s["allBooks"]
    ids = sorted({t["id"] for t in best.values()})
    logged = set()
    if ids:
        cur.execute("SELECT event_id, sel FROM vb.tip WHERE event_id = ANY(%s)", (ids,))
        logged = {same_bet({"id": i, "sel": sel}) for i, sel in cur.fetchall()}
    return [t for k, t in best.items() if k not in logged]


def save_prices(matches, cur):
    """One vb.set_price row per match with set prices; returns how many."""
    n = 0
    for m in matches:
        if not (m.get("csPrices") or m.get("ahPrices") or m.get("szPrices")):
            continue
        cur.execute("""INSERT INTO vb.set_price (event_id, kickoff, league, match, beach, p_home, ml_books, cs, ah, sazka)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (m["id"], m["kickoff"], m.get("league"), m["match"], bool(m.get("beach")), m.get("pH"),
                     Jsonb(m.get("mlBooks")), Jsonb(m.get("csPrices") or {}), Jsonb(m.get("ahPrices") or {}),
                     Jsonb(m["szPrices"]) if m.get("szPrices") else None))
        n += 1
    return n


# Finished matches on a day page: [event id, home, away, home sets, away sets].
DAY_JS = r"""() => [...document.querySelectorAll('a[href*="/h2h/"][href*="#"]')].map((a) => {
  const m = a.innerText.match(/^\s*Finished\s+(\d)\s*\n+\s*([^\n]+?)\s*\n+\s*-\s*\n+\s*([^\n]+?)\s*\n+\s*(\d)\s*$/);
  return m && [a.getAttribute('href').split('#')[1].split(':')[0], m[2], m[3], +m[1], +m[4]];
}).filter(Boolean)"""


def final_score(match, home, away, h, a):
    """The score in the stored match's home/away order; None if the teams differ
    or the sets are not a finished match."""
    if max(h, a) not in (2, 3) or h == a:
        return None
    if match == f"{home} - {away}":
        return f"{h}:{a}"
    if match == f"{away} - {home}":
        return f"{a}:{h}"
    return None


def save_scores(page, log):
    """Yesterday's final scores for vb.set_price, from OddsPortal's one page of
    yesterday's results (a second for beach) - only when a score is missing."""
    cur = connect()
    cur.execute("""SELECT DISTINCT event_id, match, beach FROM vb.set_price
                    WHERE score IS NULL AND (kickoff AT TIME ZONE 'Europe/Prague')::date
                          = (now() AT TIME ZONE 'Europe/Prague')::date - 1""")
    due = cur.fetchall()
    done = 0
    for beach, path in ((False, "volleyball"), (True, "beach-volleyball")):
        want = {i: match for i, match, b in due if b == beach}
        if not want:
            continue
        page.goto(f"https://www.oddsportal.com/{path}/yesterday/", wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(5000)
        for i in range(10):
            page.evaluate(f"window.scrollTo(0, {i * 1500})")
            page.wait_for_timeout(300)
        cur = connect()
        for i, home, away, h, a in page.evaluate(DAY_JS):
            s = final_score(want[i], home, away, h, a) if i in want else None
            if s:
                cur.execute("UPDATE vb.set_price SET score = %s WHERE event_id = %s AND score IS NULL", (s, i))
                done += 1
    log.append(f"set prices: {len(due)} scores due, {done} found")


def open_start(page):
    page.goto(START, wait_until="domcontentloaded", timeout=90000)
    page.wait_for_timeout(4000)
    for sel in ("#onetrust-reject-all-handler", "button:has-text('Reject All')"):
        try:
            if page.locator(sel).first.is_visible(timeout=2000):
                page.locator(sel).first.click()
                page.wait_for_timeout(1500)
                break
        except Exception:
            pass


def main():
    log, err = [], None
    if os.environ.get("VB_SETUP_LOG"):
        log += os.environ["VB_SETUP_LOG"].splitlines()[-20:]
    scanned = with_markets = new_tips = settled = 0
    cur = connect()
    cur.execute(SCHEMA)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
            ctx = browser.new_context(viewport={"width": 1400, "height": 1100}, locale="en-GB",
                                      timezone_id="Europe/Prague")
            if not os.environ.get("VB_NO_BLOCK"):
                ctx.route("**/*", lean)
            page = ctx.new_page()
            open_start(page)

            # 1. settle
            cur.execute("""SELECT key, event_id AS id, url, market, sel, label, col, book, price::float AS price
                             FROM vb.tip WHERE status = 'open' AND kickoff < now() - interval '3 hours'
                              AND label IS NOT NULL ORDER BY kickoff""")
            cols = [d.name for d in cur.description]
            pending = [dict(zip(cols, r)) for r in cur.fetchall()]
            if pending:
                page.evaluate("p => { window.__vbPending = p; }", pending)
                res = run_script(page, "settle.js", "__vbS", 30 * 60, log)
                log += [f"settle: {x}" for x in (res.get("log") or [])][-20:]
                cur = connect()                    # the scan outlasts Neon's idle timeout
                for s in res.get("out") or []:
                    if s.get("status") not in ("settled", "void"):
                        continue
                    cur.execute("""UPDATE vb.tip SET status = %s, score = %s, won = %s, pnl = %s,
                                          close_same = %s, close_best = %s, clv_same = %s, clv_best = %s,
                                          settled_at = now()
                                    WHERE key = %s AND status = 'open'""",
                                (s["status"], s.get("score"), s.get("won"), s.get("pnl"), s.get("closeSame"),
                                 s.get("closeBest"), s.get("clvSame"), s.get("clvBest"), s["key"]))
                    settled += cur.rowcount
                open_start(page)
            log.append(f"settle: {len(pending)} due, {settled} settled or void")

            # 2. collect. A run that lists no match at all (OddsPortal now and then
            # serves an empty day page) waits 5 minutes and tries again, at most twice.
            for attempt in (1, 2, 3):
                try:
                    res = run_script(page, "collect.js", "__vb", 50 * 60, log)
                except Exception as e:             # "Page crashed": out of memory on a small server
                    log.append(f"collect attempt {attempt} failed: {str(e).splitlines()[0][:200]}")
                    if attempt == 3:
                        raise
                    try:
                        page.close()
                    except Exception:
                        pass
                    page = ctx.new_page()
                    open_start(page)
                    continue
                if res.get("scanned") or res.get("tips") or res.get("matches") or attempt == 3:
                    break
                log.append(f"collect attempt {attempt}: nothing listed, retrying in 5 minutes")
                page.wait_for_timeout(5 * 60 * 1000)
                try:
                    page.close()
                except Exception:
                    pass
                page = ctx.new_page()
                open_start(page)
            scanned, with_markets = res.get("scanned") or 0, res.get("withMarkets") or 0
            log += [f"collect: {x}" for x in (res.get("log") or [])][-40:]
            log.append(f"collect: {len(res.get('tips') or [])} tips found")
            if res.get("err"):
                log.append(f"collect error: {res['err']}")
            szt, szlog = sazka.tips(res.get("matches") or [])
            log += szlog
            cur = connect()
            for t in merge(res.get("tips") or [], szt, cur):
                cur.execute("""
                    INSERT INTO vb.tip (key, event_id, url, created, kickoff, league, match, beach, p_home,
                                        market, sel, label, col, price, book, fair, p, ev, all_books, ml_books)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (key) DO NOTHING""",
                    (t["key"], t["id"], t.get("url"), t["created"], t["kickoff"], t.get("league"), t["match"],
                     bool(t.get("beach")), t.get("pH"), t["market"], t["sel"], t.get("label"), t.get("col"),
                     t["price"], t["book"], t.get("fair"), t.get("p"), t.get("ev"),
                     Jsonb(t.get("allBooks")), Jsonb(t.get("mlBooks"))))
                new_tips += cur.rowcount

            # 3. every match's set prices, and yesterday's scores. Extras: a failure
            # here is logged and never costs the run its tips.
            try:
                log.append(f"set prices: {save_prices(res.get('matches') or [], cur)} matches saved")
                save_scores(page, log)
            except Exception as e:
                log.append(f"set prices failed: {str(e).splitlines()[0][:200] if str(e) else type(e).__name__}")
            browser.close()
    except Exception:
        err = traceback.format_exc()[-3000:]
    cur = connect()
    cur.execute("INSERT INTO vb.run (scanned, with_markets, new_tips, settled, log, err) VALUES (%s,%s,%s,%s,%s,%s)",
                (scanned, with_markets, new_tips, settled, "\n".join(log)[-8000:], err))
    print(f"scanned {scanned}, with markets {with_markets}, new tips {new_tips}, settled {settled}")
    print("\n".join(log[-15:]))
    if err:
        print(err, file=sys.stderr)
        sys.exit(1)
    if scanned == 0:
        print("!! nothing scanned - OddsPortal blocked or its layout changed", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
