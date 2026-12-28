"""Local web UI for the Premier League scraper.

    python app.py     ->  http://127.0.0.1:5000

Read-only. Every page is a thin wrapper over the views in views.sql; no
business logic lives here, so the UI can never disagree with the modelling
layer about what a number means.
"""

import os
import re
import secrets
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv
from functools import wraps

from flask import (Flask, abort, flash, g, make_response, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash

load_dotenv()

import i18n
from i18n import _

app = Flask(__name__)
i18n.install(app)

# Sessions need a stable secret. A random one per process would log the admin
# out on every restart, so this is read from the environment and only falls
# back to a random value when unset - in which case the admin is unusable,
# which is the right failure: a predictable default secret is worse.
app.secret_key = os.getenv("SECRET_KEY") or os.urandom(32)
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024   # an odds sheet is tiny

ADMIN_USER = os.getenv("ADMIN_USER")
ADMIN_PASSWORD_HASH = os.getenv("ADMIN_PASSWORD_HASH")

# Hardening that only matters once this is reachable from the internet, and
# costs nothing locally. Set DEPLOYED=1 on the host.
DEPLOYED = os.getenv("DEPLOYED", "").lower() in ("1", "true", "yes")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,   # JavaScript cannot read the session
    SESSION_COOKIE_SAMESITE="Lax",  # not sent on cross-site POSTs
    # Only over HTTPS when deployed. Setting this locally would break the
    # session on plain-http://127.0.0.1, so it is conditional rather than
    # always-on.
    SESSION_COOKIE_SECURE=DEPLOYED,
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),   # SESSION_DAYS, see admin_login
)

app.config["DEPLOYED_SITE"] = DEPLOYED

if DEPLOYED:
    # Behind a host's proxy, Flask sees plain HTTP and would build http://
    # redirects and refuse to send a Secure cookie. This trusts the one proxy
    # in front of the app to report the real scheme.
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# The site moved to betken.cz, which carries the tennis lines as well as the
# possession ones. Both domains reach this one app; once CANONICAL_HOST is set,
# a request on any other public domain is sent to the same path there,
# permanently. Left unset until betken.cz answers with a certificate, so a
# push cannot strand posession.cz visitors on a domain that does not work yet.
CANONICAL_HOST = "betken.cz"
OLD_HOSTS = ("posession.cz", "www.posession.cz", "www.betken.cz")


def site_name():
    """The domain to put in the brand and page titles."""
    if CANONICAL_HOST:
        return CANONICAL_HOST
    host = request.host.split(":")[0].lower() if request else ""
    return "betken.cz" if host.endswith("betken.cz") else "posession.cz"


@app.before_request
def _canonical_host():
    if not (DEPLOYED and CANONICAL_HOST):
        return None
    if request.host.split(":")[0].lower() in OLD_HOSTS:
        return redirect(f"https://{CANONICAL_HOST}{request.full_path.rstrip('?')}", code=301)
    return None

# Login throttling. A password exposed to the internet gets guessed at, and
# without a limit the only defence is password length. Keyed by IP, in memory:
# good enough for a single small instance, and it resets on restart, which is
# an acceptable trade for having no dependency.
_LOGIN_ATTEMPTS = {}
LOGIN_MAX_ATTEMPTS = 8
LOGIN_WINDOW_SECONDS = 300


def _login_blocked(ip):
    now = time.time()
    hits = [t for t in _LOGIN_ATTEMPTS.get(ip, []) if now - t < LOGIN_WINDOW_SECONDS]
    _LOGIN_ATTEMPTS[ip] = hits
    return len(hits) >= LOGIN_MAX_ATTEMPTS


def _record_login_failure(ip):
    _LOGIN_ATTEMPTS.setdefault(ip, []).append(time.time())


def admin_configured():
    return bool(ADMIN_USER and ADMIN_PASSWORD_HASH and os.getenv("SECRET_KEY"))


def login_required(view):
    """Gate a view behind the admin session.

    Fails closed: with no credentials configured the admin is unreachable
    rather than open. An unconfigured admin panel that anyone can use is a
    worse outcome than one that does not work.
    """
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not admin_configured():
            return render_template("admin_setup.html"), 503
        if not session.get("admin"):
            return redirect(url_for("admin_login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)
    return wrapper



def members_only(view):
    """Everything except the advice record sits behind the admin login on the
    public server. Locally (DEPLOYED unset) the pages stay open, so the app
    and the static build work without credentials."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not DEPLOYED:
            return view(*args, **kwargs)
        return login_required(view)(*args, **kwargs)
    return wrapper

# -- database ---------------------------------------------------------------

_pool = None


def _get_pool():
    """Connections kept open and reused, one pool per worker process.

    Opening a connection to Neon (Ohio) from the Prague server costs about a
    second of TLS and auth round trips - it was the floor under every page
    when each request opened its own. check_connection tests a connection
    before lending it, so one Neon closed while idle is replaced, not handed
    out broken.
    """
    global _pool
    if _pool is None:
        from psycopg_pool import ConnectionPool
        dsn = os.getenv("DATABASE_URL")
        if not dsn:
            raise RuntimeError("DATABASE_URL is not set - see .env.example")
        _pool = ConnectionPool(dsn, min_size=1, max_size=6, max_idle=240,
                               kwargs={"row_factory": dict_row},
                               check=ConnectionPool.check_connection, open=True)
        import atexit
        atexit.register(_pool.close)
    return _pool


def db():
    """The request's connection, borrowed from the pool."""
    if "conn" not in g:
        g.conn = _get_pool().getconn()
    return g.conn


@app.teardown_appcontext
def _close(_exc):
    conn = g.pop("conn", None)
    if conn is not None:
        # putconn rolls back anything left open, so a read's transaction never
        # leaks into the next request.
        if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            conn.rollback()
        _get_pool().putconn(conn)


def query(sql, params=None):
    with db().cursor() as cur:
        cur.execute(sql, params or ())
        return cur.fetchall()


def one(sql, params=None):
    rows = query(sql, params)
    return rows[0] if rows else None


# -- template helpers -------------------------------------------------------

@app.template_filter("num")
def _num(value, places=2):
    """Numerics arrive as Decimal with a long tail; show them like a human."""
    if value is None:
        return "-"
    try:
        return f"{float(value):.{places}f}"
    except (TypeError, ValueError):
        return value


@app.template_filter("pct")
def _pct(value):
    return "-" if value is None else f"{float(value):.1f}%"


@app.template_filter("dt")
def _dt(value, fmt="%d %b %Y"):
    return "-" if value is None else i18n.strftime(value, fmt)


@app.template_filter("signed")
def _signed(value, places=2):
    if value is None:
        return "-"
    return f"{float(value):+.{places}f}"


@app.template_filter("ago")
def _ago(value, now=None):
    """"in 2h 40m" / "18m ago", for a timezone-aware timestamp."""
    if not value:
        return "-"
    now = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    secs = (value - now).total_seconds()
    ahead, secs = secs > 0, abs(secs)
    if secs < 90:
        return _("just now")
    d, rem = divmod(int(secs), 86400)
    h, rem = divmod(rem, 3600)
    mins = rem // 60
    part = (_("%(d)sd %(h)sh", d=d, h=h) if d else
            _("%(h)sh %(m)sm", h=h, m=mins) if h else _("%(m)sm", m=mins))
    return _("in %(t)s", t=part) if ahead else _("%(t)s ago", t=part)


@app.template_filter("season")
def _season(value):
    """season is a text column holding the start year: 2025 -> 2025/26."""
    if value is None:
        return "-"
    try:
        start = int(value)
    except (TypeError, ValueError):
        return value
    return f"{start}/{(start + 1) % 100:02d}"


def _code_version():
    """Short commit id of the running code, read once at startup - shown in
    the footer so anyone can see whether a push has gone live yet."""
    try:
        from advice import code_version
        return (code_version() or "")[:7]
    except Exception:
        return ""


CODE_VERSION = _code_version()


@app.context_processor
def _globals():
    return {"now": datetime.now(timezone.utc), "code_version": CODE_VERSION,
            "site_name": site_name()}



# -- leagues -----------------------------------------------------------------

LEAGUES = (("PL", "Premier League"), ("LaLiga", "LaLiga"),
           ("BL1", "Bundesliga"))
LEAGUE_NAMES = dict(LEAGUES)


def league():
    """The league being viewed. Defaults to the Premier League.

    Every page is scoped to one league rather than showing all three together:
    possession baselines differ between them, so a combined table would invite
    comparisons that are not like for like.
    """
    want = request.args.get("league", "PL")
    return want if want in LEAGUE_NAMES else "PL"


ALL = "all"


def scope():
    """The league scope for the Bets page, which alone may span all three.

    Every other page stays single-league on purpose: possession baselines
    differ between competitions, so a combined teams or matches table invites
    comparisons that are not like for like. A settled bet is different. It is
    just a bet, and the track record reads better whole than cut into three
    short pieces - especially while each piece is only a handful of rows.
    """
    return ALL if request.args.get("league") == ALL else league()


@app.context_processor
def _members():
    # Whether the full menu shows: always locally, only when signed in on the
    # public server.
    local = not DEPLOYED and not app.config.get("STATIC_EXPORT")
    return {"members": local or bool(session.get("admin")),
            # Which sport's categories the second menu row shows.
            "section": next((s for s in ("tennis", "esport", "basketball", "hockey", "volleyball", "trade")
                             if (request.endpoint or "").startswith(s)), "football")}


@app.context_processor
def _league_globals():
    return {"leagues": LEAGUES, "league": league(),
            "league_name": LEAGUE_NAMES.get(league(), league())}


# -- pages ------------------------------------------------------------------

@app.route("/overview")
@members_only
def index():
    lg = league()
    totals = one("""
        SELECT (SELECT count(*) FROM pl_teams WHERE competition = %(c)s) AS teams,
               (SELECT count(*) FROM pl_matches WHERE competition = %(c)s) AS matches,
               (SELECT count(*) FROM pl_matches
                 WHERE competition = %(c)s AND kickoff > now())          AS fixtures,
               (SELECT count(*) FROM pl_team_match WHERE competition = %(c)s) AS stat_rows,
               (SELECT count(*) FROM pl_team_appearance)                 AS appearances
    """, {"c": lg})

    # Integrity checks worth surfacing: possession is zero-sum inside a match,
    # so a mean far from 50 means rows were dropped or paired wrongly.
    health = one("""
        SELECT count(*) FILTER (WHERE xg IS NULL)         AS missing_xg,
               count(*) FILTER (WHERE possession IS NULL) AS missing_poss,
               round(avg(possession)::numeric, 2)         AS avg_possession,
               round(min(xg)::numeric, 2)                 AS min_xg,
               round(max(xg)::numeric, 2)                 AS max_xg,
               round(avg(xg)::numeric, 2)                 AS avg_xg
        FROM pl_team_match WHERE competition = %(c)s
    """, {"c": lg})

    # A match should contribute exactly two stat rows. Anything else is a bug.
    orphans = one("""
        SELECT count(*) AS n FROM (
            SELECT match_id FROM pl_team_match WHERE competition = %(c)s
            GROUP BY match_id HAVING count(*) <> 2
        ) x
    """, {"c": lg})

    seasons = query("""
        SELECT season,
               count(*)                                 AS matches,
               count(*) FILTER (WHERE kickoff <= now()) AS played,
               min(kickoff)                             AS first_kickoff,
               max(kickoff)                             AS last_kickoff
        FROM pl_matches WHERE competition = %(c)s
        GROUP BY season ORDER BY season DESC
    """, {"c": lg})

    coverage = query("""
        SELECT t.team_id, t.name, t.abbr, count(tm.match_id) AS matches,
               max(tm.kickoff) AS last_played
        FROM pl_teams t
        LEFT JOIN pl_team_match tm ON tm.team_id = t.team_id
        WHERE t.competition = %(c)s
        GROUP BY t.team_id, t.name, t.abbr
        ORDER BY matches ASC, t.name
    """, {"c": lg})

    freshness = one("SELECT max(last_seen) AS last_scrape FROM pl_team_match "
                    "WHERE competition = %(c)s", {"c": lg})

    recent = query("""
        SELECT match_id, kickoff, season,
               max(team_name) FILTER (WHERE is_home = 1)     AS home,
               max(goals_for) FILTER (WHERE is_home = 1)     AS home_goals,
               max(xg_for)    FILTER (WHERE is_home = 1)     AS home_xg,
               max(team_name) FILTER (WHERE is_home = 0) AS away,
               max(goals_for) FILTER (WHERE is_home = 0) AS away_goals,
               max(xg_for)    FILTER (WHERE is_home = 0) AS away_xg
        FROM v_team_match WHERE competition = %(c)s
        GROUP BY match_id, kickoff, season
        ORDER BY kickoff DESC LIMIT 10
    """, {"c": lg})

    return render_template("index.html", totals=totals, health=health,
                           orphans=orphans["n"], seasons=seasons,
                           coverage=coverage, freshness=freshness,
                           recent=recent)


@app.route("/teams")
@members_only
def teams():
    rows = query("""
        SELECT f.*, t.name, t.abbr, t.short_name
        FROM v_team_form_current f
        JOIN pl_teams t ON t.team_id = f.team_id
        WHERE t.competition = %(c)s
        ORDER BY f.possession_l5 DESC NULLS LAST
    """, {"c": league()})
    return render_template("teams.html", rows=rows)


@app.route("/team/<team_id>")
@members_only
def team(team_id):
    info = one("SELECT * FROM pl_teams WHERE team_id = %s", (team_id,))
    if not info:
        abort(404)
    form = one("SELECT * FROM v_team_form_current WHERE team_id = %s", (team_id,))
    matches = query(
        "SELECT * FROM v_team_match WHERE team_id = %s ORDER BY kickoff DESC",
        (team_id,))
    h2h = query("""
        SELECT h.*, o.name AS opponent_name, o.abbr AS opponent_abbr
        FROM v_h2h h JOIN pl_teams o ON o.team_id = h.opponent_id
        WHERE h.team_id = %s ORDER BY h.meetings DESC, o.name
    """, (team_id,))
    return render_template("team.html", info=info, form=form,
                           matches=matches, h2h=h2h)


@app.route("/matches")
@members_only
def matches():
    season = request.args.get("season")   # text column, keep it text
    sql = """
        SELECT match_id, kickoff, season, match_week,
               max(team_name) FILTER (WHERE is_home = 1)      AS home,
               max(team_abbr) FILTER (WHERE is_home = 1)      AS home_abbr,
               max(goals_for) FILTER (WHERE is_home = 1)      AS home_goals,
               max(xg_for)    FILTER (WHERE is_home = 1)      AS home_xg,
               max(possession_for) FILTER (WHERE is_home = 1) AS home_poss,
               max(team_name) FILTER (WHERE is_home = 0)  AS away,
               max(team_abbr) FILTER (WHERE is_home = 0)  AS away_abbr,
               max(goals_for) FILTER (WHERE is_home = 0)  AS away_goals,
               max(xg_for)    FILTER (WHERE is_home = 0)  AS away_xg
        FROM v_team_match
        {where}
        GROUP BY match_id, kickoff, season, match_week
        ORDER BY kickoff DESC
    """
    lg = league()
    where = "WHERE competition = %(c)s"
    params = {"c": lg}
    if season:
        where += " AND season = %(s)s"
        params["s"] = season
    rows = query(sql.format(where=where), params)
    seasons = query("SELECT DISTINCT season FROM pl_matches WHERE competition = %(c)s "
                    "ORDER BY season DESC", {"c": lg})
    return render_template("matches.html", rows=rows, seasons=seasons,
                           current=season)


@app.route("/match/<match_id>")
@members_only
def match(match_id):
    sides = query(
        "SELECT * FROM v_team_match WHERE match_id = %s ORDER BY is_home DESC",
        (match_id,))
    if len(sides) != 2:
        # No stat line yet - an upcoming fixture that already has a betting
        # line recorded against it. Show what is known rather than 404ing a
        # page the Bets table links to.
        fixture = one("""
            SELECT m.match_id, m.kickoff, m.season, m.match_week, m.competition,
                   ht.name AS home_name, ht.abbr AS home_abbr,
                   at_.name AS away_name, at_.abbr AS away_abbr
            FROM pl_matches m
            JOIN pl_teams ht  ON ht.team_id = m.home_team_id
            JOIN pl_teams at_ ON at_.team_id = m.away_team_id
            WHERE m.match_id = %s""", (match_id,))
        if not fixture:
            abort(404)
        return render_template("match_pending.html", fixture=fixture)
    home, away = sides
    state = {r["team_id"]: r for r in query(
        "SELECT * FROM v_match_game_state WHERE match_id = %s", (match_id,))}
    mid = {r["team_id"]: r for r in query(
        "SELECT * FROM v_team_midfield WHERE match_id = %s", (match_id,))}
    goals = query("""
        SELECT g.*, p.first_name, p.last_name, t.abbr
        FROM pl_match_goal g
        LEFT JOIN pl_player p ON p.player_id = g.player_id
        LEFT JOIN pl_teams t ON t.team_id = g.team_id
        WHERE g.match_id = %s ORDER BY g.minute
    """, (match_id,))
    # Rows rendered as a head-to-head comparison bar: (label, key, decimals).
    metrics = [
        ("Goals", "goals_for", 0), ("xG", "xg_for", 2),
        ("xG on target", "xgot_for", 2), ("Possession", "possession_for", 1),
        ("Shots", "shots_for", 0), ("On target", "shots_on_target_for", 0),
        ("Big chances", "big_chances_for", 0), ("Corners", "corners_for", 0),
        ("Passes", "passes", 0), ("Accurate passes", "passes_accurate", 0),
        ("Touches in opp box", "touches_opp_box", 0),
        ("Final third entries", "final_third_entries", 0),
        ("Tackles won", "tackles_won", 0), ("Interceptions", "interceptions", 0),
        ("Clearances", "clearances", 0), ("Saves", "saves", 0),
        ("Duels won", "duels_won", 0), ("Aerials won", "aerials_won", 0),
        ("Fouls", "fouls", 0), ("Yellows", "yellows", 0),
        ("Reds", "reds", 0), ("Offsides", "offsides", 0),
    ]
    metrics = [(_(label), key, places) for label, key, places in metrics]
    return render_template("match.html", home=home, away=away, metrics=metrics,
                           state=state, mid=mid, goals=goals)


@app.route("/fixtures")
@members_only
def fixtures():
    # The combined view is horizon-limited where the per-league ones are not.
    # Both other leagues store a whole season of fixtures - 281 and 332 against
    # the Premier League's 21 - so "all leagues" unbounded is 634 rows of mostly
    # May. A fortnight is what the page is actually for: what is coming up that
    # might be worth a bet. The per-league tabs still hold the full list.
    want = scope()
    horizon = FIXTURE_HORIZON_DAYS if want == ALL else None
    rows = query(
        "SELECT * FROM v_fixture_features "
        " WHERE (%(c)s = 'all' OR competition = %(c)s)"
        "   AND (%(d)s::int IS NULL"
        "        OR kickoff <= now() + (%(d)s * INTERVAL '1 day'))"
        " ORDER BY kickoff", {"c": want, "d": horizon})

    # Whether a line has been recorded against each fixture, and what the model
    # makes of it. Taken from the same helper the Model and Bets pages use, so
    # the three cannot show different verdicts for one match.
    open_lines, graded = stake_guidance(want)
    open_lines = _explained(open_lines)
    by_match = {}
    for r in open_lines:
        by_match.setdefault(r["match_id"], []).append(r)

    rows = [dict(r, lines=by_match.get(r["match_id"], [])) for r in rows]
    return render_template("fixtures.html", rows=rows, graded=graded,
                           all_leagues=(want == ALL), scope=want,
                           league_names=LEAGUE_NAMES, horizon=horizon,
                           with_lines=sum(1 for r in rows if r["lines"]))


def settles_over(actual, line):
    """Does this figure settle as OVER at chance.cz?

    The boundary belongs to OVER, not UNDER. Their two sides read "Mene nez
    54,5" (less than 54.5) and "54,5 a vice" (54.5 AND MORE), so a figure
    landing exactly on the line is a winner for the over.

    Not a hypothetical: Arsenal returned exactly 54.5% against Chelsea on
    6 September 2026 with the line at 54.5, and chance.cz settled it as over.
    A strict > would have recorded that as a loss and quietly corrupted the
    record the whole model is being judged on.

    Possession is published to one decimal place, so an exact hit on a .5 line
    is rare but perfectly reachable.
    """
    return actual >= line


# How far ahead the all-leagues fixture view looks. Only that view: a league on
# its own shows its whole stored season.
FIXTURE_HORIZON_DAYS = 14


# The fit thresholds and sigma defaults live in calibration.py, which measures
# per-league sigma and must count rows exactly as the fit does. One source, so
# the readiness table, the predictor and the calibration cannot disagree.
from calibration import (MIN_FIT_ROWS, FIT_MIN_HISTORY, DEFAULT_SIGMA,  # noqa: E402
                         NAIVE_BIAS, NAIVE_SIGMA)
import calibration as calib  # noqa: E402


def league_status():
    """Per-league modelling readiness, for the all-leagues Model view.

    Counted in SQL rather than by loading each league's training frame: the
    page only needs to say which leagues are modelled and which are not, and
    three pandas loads plus three fits to answer that would double the cost of
    the slowest page on the site.
    """
    rows = {r["competition"]: r for r in query("""
        SELECT competition,
               count(*) FILTER (WHERE home_matches_before >= %(n)s
                                  AND away_matches_before >= %(n)s
                                  AND home_possession IS NOT NULL) AS train_rows,
               count(*) AS all_rows
        FROM v_match_features GROUP BY competition
    """, {"n": FIT_MIN_HISTORY})}
    lines = {r["competition"]: r for r in query("""
        SELECT m.competition,
               count(DISTINCT l.match_id) AS lines,
               count(DISTINCT l.match_id) FILTER (WHERE tm.possession IS NOT NULL) AS settled
        FROM pl_possession_line l
        JOIN pl_matches m ON m.match_id = l.match_id
        LEFT JOIN pl_team_match tm ON tm.match_id = l.match_id
                                  AND tm.team_id = l.team_id
        GROUP BY 1
    """)}
    cal = calib.stored(query)
    # One model spans the leagues, so what has to clear MIN_FIT_ROWS is the
    # pooled training set - a league needs only enough of its own matches for
    # its indicator to mean anything.
    pooled_rows = sum((r.get("train_rows") or 0) for r in rows.values())
    out = []
    for code, name in LEAGUES:
        n = (rows.get(code) or {}).get("train_rows") or 0
        out.append({
            "code": code, "name": name, "rows": n,
            "needed": MIN_FIT_ROWS,
            "fitted": n > 0 and pooled_rows >= MIN_FIT_ROWS,
            "pooled_rows": pooled_rows,
            "lines": (lines.get(code) or {}).get("lines") or 0,
            "settled": (lines.get(code) or {}).get("settled") or 0,
            "cal": cal.get(code),
        })
    return out


# Loaded frames per league, reused for a few minutes. Loading is the whole cost
# of a prediction - six to nine seconds for a league's training set and five for
# its fixtures once two seasons were stored, against about 0.01s per fit - and
# the Bets, Model and Fixtures pages each asked for the same frames again. A
# static build renders a dozen of those pages in one process, so without this
# it reloaded every league a dozen times. The data changes hourly at most, and
# ten minutes is well inside that.
_FRAME_TTL_SECONDS = 600
_frames = {}
_frames_lock = threading.Lock()
_refreshing = set()


def _cached(key, load):
    """load() once, then reuse; after the TTL, serve the old value and reload
    in the background.

    Stale-while-revalidate, so an expired entry never makes a visitor wait:
    only the very first load in a worker does, and warm_caches() does that at
    startup. A failed background reload keeps the old value and tries again on
    the next request.
    """
    hit = _frames.get(key)
    if hit is None:
        value = load()
        _frames[key] = (time.monotonic(), value)
        return value
    if time.monotonic() - hit[0] >= _FRAME_TTL_SECONDS:
        with _frames_lock:
            start = key not in _refreshing
            _refreshing.add(key)
        if start:
            def refresh():
                try:
                    _frames[key] = (time.monotonic(), load())
                except Exception:
                    app.logger.exception("background reload of %s failed", key)
                finally:
                    with _frames_lock:
                        _refreshing.discard(key)
            threading.Thread(target=refresh, daemon=True).start()
    return hit[1]


def _league_frames(competition):
    import load as loader
    return _cached(("frames", competition), lambda: (
        loader.training_set(season="all", competition=competition,
                            min_history=FIT_MIN_HISTORY),
        loader.fixtures(competition=competition)))


def _pooled_frames():
    """Every league's matches and fixtures in one pair of frames.

    One model is fitted across all three leagues, with an indicator for each -
    see load.with_league_columns for the measurement behind it.
    """
    import load as loader
    return _cached(("pooled",), lambda: (
        loader.training_set(season="all", competition="all",
                            min_history=FIT_MIN_HISTORY),
        loader.fixtures(competition="all")))


def _model_frames(competition):
    """The Model page's own view: the configured season and history rule."""
    import load as loader
    return _cached(("model", competition), lambda: (
        loader.training_set(competition=competition),
        loader.fixtures(competition=competition)))


def warm_caches():
    """Load every league's frames in the background when a worker starts, so
    the first visitor after a deploy or restart does not pay for it."""
    def run():
        try:
            _pooled_frames()
        except Exception:
            app.logger.exception("cache warm-up for the pooled frames failed")
        for code, _ in LEAGUES:
            for fn in (_league_frames, _model_frames):
                try:
                    fn(code)
                except Exception:
                    app.logger.exception("cache warm-up for %s failed", code)
    threading.Thread(target=run, daemon=True).start()


def _fitted_predictor(competition, settled_ids=()):
    """Fit the model for this league and return match_id -> prediction.

    Fitted per request rather than cached: 300-odd rows and ten columns costs
    milliseconds, and a stale model that silently disagrees with the Model page
    would cost far more than that to notice.

    Upcoming fixtures are predicted by the model fitted on everything played.
    A PLAYED match must never be: that model has already seen its result. The
    Bets page used to grade settled lines exactly that way, and hindsight made
    the record look far better than any bet placed at the time could have been.
    So each match in settled_ids gets its own fit on the matches that kicked off
    BEFORE it - the prediction the site would actually have shown - and none if
    that earlier history was too short to fit, in which case the row falls back
    to the naive midpoint like any other unfittable prediction.

    Returns None when there is too little history to fit, which is a real
    state early in a season rather than an error.

    The fit spans all three leagues (19 Oct 2026), with an indicator for each:
    three times the rows per fit, and a smaller error in every league.
    """
    try:
        import load as loader
        import model as m
        pooled_train, pooled_upcoming = _pooled_frames()
        feats = m.pooled_features(pooled_train)
        train = pooled_train
        upcoming = pooled_upcoming[pooled_upcoming["competition"] == competition]
        if len(train) < MIN_FIT_ROWS or not feats or not len(upcoming):
            return None
        fitted = m.build(alpha=1.0)
        fitted.fit(train[feats], train[loader.TARGET],
                   ridge__sample_weight=train["weight"])
        preds = dict(zip(upcoming["match_id"].astype(str),
                         fitted.predict(upcoming[feats])))
        # Fixtures whose 1X2 odds are not out yet: predicted without them.
        odds_cols = [c for c in m.ODDS_FEATURES if c in feats]
        if odds_cols:
            missing = upcoming[upcoming[odds_cols].isna().any(axis=1)]
            base = [c for c in feats if c not in odds_cols]
            if len(missing) and base:
                plain = m.build(alpha=1.0)
                plain.fit(train[base], train[loader.TARGET],
                          ridge__sample_weight=train["weight"])
                preds.update(zip(missing["match_id"].astype(str),
                                 plain.predict(missing[base])))

        # Settled lines: one out-of-sample fit each, on strictly earlier matches.
        wanted = {str(x) for x in settled_ids}
        ids = train["match_id"].astype(str)
        # Earlier matches in ANY league now count as history for the refit.
        for i in train.index[ids.isin(wanted)]:
            earlier = train[train["kickoff"] < train.at[i, "kickoff"]]
            if len(earlier) < MIN_FIT_ROWS:
                continue
            past = m.build(alpha=1.0)
            past.fit(earlier[feats], earlier[loader.TARGET],
                     ridge__sample_weight=earlier["weight"])
            preds[str(train.at[i, "match_id"])] = float(
                past.predict(train.loc[[i], feats])[0])
        return lambda mid: preds.get(str(mid))
    except Exception:
        return None


def _line_rows(want=None):
    """Every recorded line with the model's view of it, settled or not.

    want is a competition code, or ALL to span every league.
    """
    from scipy.stats import norm
    import model as m

    want = want or league()

    # Ridge on the ten possession columns at a 90-day half-life, measured over
    # 322 walk-forward matches. The naive midpoint's 0.98 bias and 8.40 sigma
    # belonged to a model that only looked better because a 30-day half-life
    # had cut the training set to an effective 28 rows.
    #
    # NAIVE_* is the fallback for a league with too little history to fit
    # anything, which is Bundesliga's situation for another few matchdays.
    # Per league: the measured width of that league's own prediction errors,
    # or the default where a league has too little history to measure.
    sigmas = {c: float(r["sigma"]) for c, r in calib.stored(query).items()}
    # Measured against the bookmaker's own lines; None until there are enough
    # settled ones, and then the raw prediction is used as before.
    line_cal = calib.stored_line_calibration(query)
    comps = ([c for c, _ in LEAGUES] if want == ALL else [want])
    # One line per match. When the market moves, a second line for the same
    # match gets recorded (Dortmund at 57.0, then 58.0 a day later), and grading
    # both would count one bet twice. Kept: the line a placed bet was made at;
    # otherwise the LATEST line seen before kickoff. It used to be the first,
    # but from 11 Dec 2026 priced fixtures are re-read, and tips priced on a
    # two-day-old line (Liverpool 56.5 when Chance offered 57.5) cannot be bet.
    # Other lines stay in the table as line-movement history.
    rows = query("""
        SELECT * FROM (
            SELECT DISTINCT ON (l.match_id, l.bookmaker)
                   l.line, l.over_odds, l.under_odds, l.captured_at,
                   t.name AS team, l.team_id,
                   m.match_id, m.kickoff, m.competition, ht.abbr AS home_abbr,
                   at_.abbr AS away_abbr, m.home_team_id,
                   ht.name AS home_name, at_.name AS away_name,
                   f.poss_naive_l5 AS naive,
                   tm.possession AS actual
            FROM pl_possession_line l
            JOIN pl_teams t   ON t.team_id = l.team_id
            JOIN pl_matches m ON m.match_id = l.match_id
            JOIN pl_teams ht  ON ht.team_id = m.home_team_id
            JOIN pl_teams at_ ON at_.team_id = m.away_team_id
            LEFT JOIN v_match_features f ON f.match_id = l.match_id
            LEFT JOIN pl_team_match tm ON tm.match_id = l.match_id
                                      AND tm.team_id = l.team_id
            WHERE m.competition = ANY(%(cs)s)
              -- A postponed match voids the line that was priced for the old
              -- date: Levante v Athletic was suspended on 16 Sep 2026 and
              -- rescheduled to 21 Oct, and its September line hung around as
              -- an upcoming tip. pl_advice keeps the kickoff the advice was
              -- given for, so a mismatch with the fixture's kickoff is the
              -- postponement. The new date gets a new market, and a new line.
              -- Only the line priced for the old date: one captured after
              -- the match was moved belongs to the new market and counts.
              AND NOT EXISTS (SELECT 1 FROM pl_advice a
                              WHERE a.match_id = l.match_id
                                AND a.kickoff <> m.kickoff
                                AND l.captured_at <= a.kickoff)
            ORDER BY l.match_id, l.bookmaker,
                     -- the line a placed bet was made at, if there is one
                     EXISTS (SELECT 1 FROM pl_advice pa
                             WHERE pa.match_id = l.match_id
                               AND pa.bookmaker = l.bookmaker AND pa.placed
                               AND pa.team_id = l.team_id
                               AND pa.line = l.line) DESC,
                     -- otherwise the latest line seen before kickoff
                     (l.captured_at < m.kickoff) DESC,
                     l.last_seen DESC NULLS LAST, l.line
        ) first_lines
        ORDER BY kickoff DESC
    """, {"cs": comps})

    # One fit per league in scope, plus an out-of-sample fit per settled line.
    # A league with too little history returns None and its rows fall back to
    # the midpoint - which the rows say.
    settled = {}
    for r in rows:
        if r["actual"] is not None:
            settled.setdefault(r["competition"], set()).add(r["match_id"])
    predictors = {c: _fitted_predictor(c, settled.get(c, ())) for c in comps}
    fixture_naive = {r["match_id"]: r["poss_naive_l5"] for r in query(
        "SELECT match_id, poss_naive_l5 FROM v_fixture_features "
        "WHERE competition = ANY(%(cs)s)", {"cs": comps})}

    # Grade first, so the stake ratings below know how much evidence exists.
    # Counted per league, not across the scope: a rating is a claim about this
    # model in this competition, and pooling three leagues' settled bets would
    # let the Premier League's record vouch for a Bundesliga prediction.
    graded_by = {}
    for r in rows:
        if r["actual"] is not None:
            graded_by[r["competition"]] = graded_by.get(r["competition"], 0) + 1
    graded = sum(1 for r in rows if r["actual"] is not None)

    out = []
    for r in rows:
        naive = r["naive"] if r["naive"] is not None             else fixture_naive.get(r["match_id"])
        over_odds = float(r["over_odds"]) if r["over_odds"] else None
        under_odds = float(r["under_odds"]) if r["under_odds"] else None
        line = float(r["line"])

        pred = p_over = None
        side = None
        p_side = edge = None
        rating, why = 0, "no prediction available"
        book_over = margin = None
        predictor = predictors.get(r["competition"])
        graded_here = graded_by.get(r["competition"], 0)
        fallback = False

        if naive is not None:
            # The fitted model where one exists, the midpoint plus its own
            # bias where it does not. Mixing the two - a ridge bias applied to
            # a midpoint estimate - would be a number with no meaning.
            home_pred = (predictor(r["match_id"]) if predictor else None)
            if home_pred is None:
                home_pred = float(naive) + NAIVE_BIAS
                sigma = NAIVE_SIGMA
                fallback = True
            else:
                sigma = sigmas.get(r["competition"], DEFAULT_SIGMA)
            pred = home_pred if r["team_id"] == r["home_team_id"]                 else 100 - home_pred
            # The probability comes from the model's view SHRUNK toward the
            # line, because only about three quarters of its disagreement with
            # a line comes true (calibration.line_calibration). The raw pred is
            # what the pages show and what the Model page scores; this is what
            # any edge or stake is built on.
            p_mean, p_sigma = m.against_line(pred, line, line_cal)
            p_over = float(1 - norm.cdf(line, p_mean, p_sigma or sigma))
            side, p_side, edge, rating, why = m.choose_side(
                p_over, over_odds, under_odds, graded_here, r["competition"])

        # With both prices we can strip the margin out and see what the
        # bookmaker actually thinks, rather than what the price alone implies.
        if over_odds and under_odds:
            book_over, _, margin = m.devig(over_odds, under_odds)

        actual = float(r["actual"]) if r["actual"] is not None else None
        hit = None
        if actual is not None and side:
            hit = settles_over(actual, line) if side == "OVER" \
                else not settles_over(actual, line)

        out.append({**r, "side": side, "over_odds": over_odds,
                    "under_odds": under_odds, "odds": (
                        over_odds if side == "OVER" else
                        under_odds if side == "UNDER" else None),
                    "line": line, "pred": pred, "p_over": p_over,
                    "p_side": p_side, "edge": edge, "actual": actual,
                    "hit": hit, "backed": bool(side) and (edge or 0) > 0,
                    "rating": rating, "why": why, "fallback": fallback,
                    "sigma": sigma if naive is not None else None,
                    "book_over": book_over, "margin": margin})
    return out, graded


def vs_bookmaker(rows):
    """How close the model's prediction and the bookmaker's line each came to
    the actual possession, over every settled line - per league and overall.

    The honest scoreboard for the whole project. A model whose predictions are
    no closer than the line has no edge whatever the stake guidance says: any
    gap between the two is then its own error, not the bookmaker's.
    """
    settled = [r for r in rows
               if r["actual"] is not None and r["pred"] is not None]

    def summary(sub):
        if not sub:
            return None
        n = len(sub)
        model_err = [abs(r["pred"] - r["actual"]) for r in sub]
        line_err = [abs(r["line"] - r["actual"]) for r in sub]
        return {"n": n, "model": sum(model_err) / n, "line": sum(line_err) / n,
                "closer": sum(1 for a, b in zip(model_err, line_err) if a < b)}

    def information(sub):
        """actual - line = a + b * (pred - line), fitted by least squares.

        b is how much of the model's disagreement with the line comes true:
        0 means the model knows nothing the bookmaker does not, 1 that the
        line is off by as much as the model says. Measured 19 Sep 2026 on 51
        lines at 0.42 +- 0.32 - undecided; ~230 lines should settle it.
        """
        if len(sub) < 10:
            return None
        import numpy as np
        x = np.array([r["pred"] - r["line"] for r in sub], dtype=float)
        y = np.array([r["actual"] - r["line"] for r in sub], dtype=float)
        X = np.column_stack([np.ones(len(x)), x])
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ beta
        cov = (resid @ resid / (len(x) - 2)) * np.linalg.inv(X.T @ X)
        b, se = float(beta[1]), float(np.sqrt(cov[1, 1]))
        return {"b": b, "se": se, "lo": b - 1.96 * se, "hi": b + 1.96 * se}

    out = []
    for code, name in LEAGUES:
        sub = [r for r in settled if r["competition"] == code]
        out.append(dict(code=code, name=name, info=information(sub),
                        **(summary(sub) or {"n": 0})))
    total = summary(settled)
    if total:
        total["info"] = information(settled)
    return out, total


def stake_guidance(want=None, with_rows=False):
    """Lines on matches that have not been played yet."""
    rows, graded = _line_rows(want)
    open_lines = [r for r in rows if r["actual"] is None]
    open_lines.sort(key=lambda r: (-r["rating"],
                                   -(r["edge"] if r["edge"] is not None else -9)))
    return (open_lines, graded, rows) if with_rows else (open_lines, graded)


# model.choose_side and model.verdict explain themselves in English, and that
# English is also what advice.py freezes into pl_advice - so it is translated
# here, on the way to a page, never where it is made. Each pattern is one of
# the fixed sentences model.py builds; its numbers are carried over as-is.
_NUM = r"(?P<{}>[-+]?[\d.]+%?)"
_EXPLAIN = [(re.compile(p.format(**{k: _NUM.format(k) for k in (
                "odds", "gap", "be", "score", "cap", "n", "edge", "w", "rate",
                "z", "k")}) + "$"), msgid) for p, msgid in (
    (r"best side is (?P<side>OVER|UNDER) at {odds}, still {gap} short of its "
     r"{be} breakeven",
     "best side is %(side)s at %(odds)s, still %(gap)s short of its %(be)s "
     "breakeven"),
    (r"edge alone suggests {score}/10, capped at {cap} by (?P<label>.+) "
     r"\({n} settled\)",
     "edge alone suggests %(score)s/10, capped at %(cap)s %(by)s (%(n)s settled)"),
    (r"edge of {edge} at {odds}", "edge of %(edge)s at %(odds)s"),
    (r"{w}/{n} at {rate} against a {be} breakeven - {z} standard errors clear, "
     r"which luck does not explain",
     "%(w)s/%(n)s at %(rate)s against a %(be)s breakeven - %(z)s standard "
     "errors clear, which luck does not explain"),
    (r"{w}/{n} at {rate}, below the {be} breakeven - the model is losing to "
     r"the price",
     "%(w)s/%(n)s at %(rate)s, below the %(be)s breakeven - the model is "
     "losing to the price"),
    (r"{w}/{n} at {rate} against {be} breakeven, but only {z} standard errors "
     r"clear; about {k} settled bets at this rate would settle it",
     "%(w)s/%(n)s at %(rate)s against %(be)s breakeven, but only %(z)s "
     "standard errors clear; about %(k)s settled bets at this rate would "
     "settle it"),
    (r"{w}/{n} at {rate} against {be} breakeven, but only {z} standard errors "
     r"clear",
     "%(w)s/%(n)s at %(rate)s against %(be)s breakeven, but only %(z)s "
     "standard errors clear"),
)]
_ONLY_N = re.compile(r"only (\d+) settled bets?\. Below about 50 the result is "
                     r"noise whichever way it falls$")


def explain(text):
    """A stake or verdict explanation from model.py, in the page's language."""
    if not text:
        return text
    m = _ONLY_N.match(text)
    if m:
        return i18n.ngettext(
            "only %(num)s settled bet. Below about 50 the result is noise "
            "whichever way it falls",
            "only %(num)s settled bets. Below about 50 the result is noise "
            "whichever way it falls", int(m.group(1)))
    for pattern, msgid in _EXPLAIN:
        m = pattern.match(text)
        if m:
            params = m.groupdict()
            if "side" in params:
                params["side"] = _(params["side"])
            if "label" in params:
                params["by"] = _("by " + params.pop("label"))
            return _(msgid, **params)
    return _(text)


def _explained(rows):
    """Copies of line rows with `why` in the page's language, for display."""
    return [dict(r, why=explain(r["why"])) for r in rows]


# -- scraper status ---------------------------------------------------------

WORKFLOW = Path(__file__).resolve().parent / ".github" / "workflows" / "odds.yml"


def next_scrapes(n=4, now=None):
    """When the odds workflow is next due, read from its own cron lines.

    Parsed from the workflow rather than restated here. A schedule written in
    two places drifts, and a status page that confidently names a time nothing
    runs at is worse than one that says nothing.

    GitHub's scheduler is best-effort - runs are routinely minutes late and can
    be dropped under load - so these are "due at", not "will run at".
    """
    import re
    from datetime import date, time as _time, timedelta
    try:
        text = WORKFLOW.read_text(encoding="utf-8")
    except OSError:
        return []
    slots = sorted({(int(h), int(m)) for m, h in
                    re.findall(r'cron:\s*"(\d+)\s+(\d+)\s+\*\s+\*\s+\*"', text)})
    if not slots:
        return []
    now = now or datetime.now(timezone.utc)
    out = []
    for day in range(3):
        d = now.date() + timedelta(days=day)
        for h, mi in slots:
            when = datetime.combine(d, _time(h, mi), tzinfo=timezone.utc)
            if when > now:
                out.append(when)
    return sorted(out)[:n]


@app.route("/status")
@members_only
def status():
    """What the odds scraper has been doing, and whether it worked.

    The question this answers is not "did webscraper.io run" - their dashboard
    shows that - but "did anything reach the database". A job can finish
    perfectly and still store nothing, because the market was not offered or
    the slug matched no fixture, and only this side knows which.
    """
    runs = query("""
        SELECT * FROM pl_scrape_run ORDER BY started_at DESC LIMIT 25
    """)
    last = runs[0] if runs else None

    coverage = query("""
        SELECT m.competition,
               count(*) AS fixtures,
               count(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM pl_possession_line l
                   WHERE l.match_id = m.match_id)) AS priced
        FROM pl_matches m
        WHERE m.kickoff BETWEEN now() AND now() + INTERVAL '72 hours'
        GROUP BY 1 ORDER BY 1
    """)
    # Parked fixtures are shown as parked. A throttle that quietly stops
    # scraping things is indistinguishable from a scraper that has broken.
    import odds_pipeline as op
    unpriced = query("""
        SELECT m.kickoff, m.competition, ht.name AS home, at_.name AS away,
               COALESCE(a.attempts, 0) AS attempts,
               a.last_attempt,
               (COALESCE(a.attempts, 0) >= %(max)s
                AND m.kickoff > now() + (%(near)s * INTERVAL '1 hour')
                AND a.last_attempt >= now() - """ + op.recheck_sql() + """) AS parked,
               ml.url AS href,
               LEAST(a.last_attempt + """ + op.recheck_sql() + """,
                     m.kickoff - (%(near)s * INTERVAL '1 hour')) AS next_read
        FROM pl_matches m
        JOIN pl_teams ht  ON ht.team_id = m.home_team_id
        JOIN pl_teams at_ ON at_.team_id = m.away_team_id
        LEFT JOIN pl_odds_attempt a ON a.match_id = m.match_id
        LEFT JOIN pl_match_link ml ON ml.match_id = m.match_id
        WHERE m.kickoff BETWEEN now() AND now() + INTERVAL '72 hours'
          AND NOT EXISTS (SELECT 1 FROM pl_possession_line l
                              WHERE l.match_id = m.match_id
                                -- A line priced for a date the match no longer
                                -- kicks off at is void: Levante v Athletic was
                                -- suspended on 16 Sep 2026 and replayed on
                                -- 21 Oct, and its September line made the
                                -- fixture look priced, so the scraper never
                                -- read the new market at all.
                                AND NOT EXISTS (SELECT 1 FROM pl_advice a
                                                WHERE a.match_id = m.match_id
                                                  AND a.kickoff <> m.kickoff
                                                  AND l.captured_at <= a.kickoff))
        ORDER BY m.kickoff
    """, {"max": op.MAX_EMPTY_ATTEMPTS, "near": op.ALWAYS_RETRY_WITHIN_HOURS,
          "recheck": op.PARKED_RECHECK_HOURS})

    # A run started by the runner proves the schedule is armed - that the
    # secret is present and the cron fired. Nothing else on this page can.
    ci_runs = [r for r in runs if r["source"] == "github-actions"]
    return render_template(
        "status.html", runs=runs, last=last, coverage=coverage,
        unpriced=unpriced, upcoming=next_scrapes(),
        max_attempts=op.MAX_EMPTY_ATTEMPTS,
        retry_within=op.ALWAYS_RETRY_WITHIN_HOURS,
        recheck_hours=op.PARKED_RECHECK_HOURS,
        parked_n=sum(1 for r in unpriced if r["parked"]),
        ci_runs=len(ci_runs), last_ci=(ci_runs[0] if ci_runs else None),
        now=datetime.now(timezone.utc),
        totals={"fixtures": sum(c["fixtures"] for c in coverage),
                "priced": sum(c["priced"] for c in coverage)})


@app.route("/bets")
@members_only
def bets():
    """Every recorded line, what the model said, and how it settled.

    The point of this page is to build a track record before any money is
    staked on one. A model's own edge estimate is a claim about itself; this
    is the only thing that can check it.
    """
    want = scope()
    rows, graded = _line_rows(want)

    staked = returned = 0.0
    settled = won = 0
    for r in rows:
        if r["actual"] is None:
            continue
        settled += 1
        won += bool(r["hit"])
        if r["backed"] and r["odds"]:
            staked += 1
            returned += r["odds"] if r["hit"] else 0.0

    import model as m
    graded_bets = [(bool(r["hit"]), r["odds"]) for r in rows
                   if r["actual"] is not None and r["backed"] and r["odds"]]
    call = m.verdict(graded_bets)
    call = dict(call, reason=explain(call["reason"]))
    rows = _explained(rows)

    totals = {
        "recorded": len(rows), "settled": settled, "won": won,
        "staked": staked, "returned": returned,
        "pnl": returned - staked,
        "roi": (returned - staked) / staked if staked else None,
        "both_prices": sum(1 for r in rows
                           if r["over_odds"] and r["under_odds"]),
    }
    return render_template("bets.html", rows=rows, totals=totals,
                           verdict=call, calibrations=calib.stored(query),
                           default_sigma=DEFAULT_SIGMA,
                           scope=want, all_leagues=(want == ALL),
                           league_names=LEAGUE_NAMES,
                           fallback_n=sum(1 for r in rows if r["fallback"]))


@app.route("/model")
@members_only
def model():
    """Readiness of the modelling layer - no model is trained yet."""
    import load as loader

    # All-leagues is a different page, not a wider version of this one. The
    # training set, the feature inventory and the baselines are each about one
    # league's own data, and stacking three leagues' rows into them would
    # describe a model that does not exist. What DOES span leagues is the stake
    # guidance and the question of which leagues are modelled at all, so that
    # is what the combined view shows.
    want = scope()
    if want == ALL:
        open_lines, graded, all_rows = stake_guidance(ALL, with_rows=True)
        vs_leagues, vs_total = vs_bookmaker(all_rows)
        open_lines = _explained(open_lines)
        return render_template(
            "model.html", all_leagues=True, scope=ALL,
            vs_leagues=vs_leagues, vs_total=vs_total,
            statuses=league_status(), open_lines=open_lines, graded=graded,
            default_sigma=DEFAULT_SIGMA,
            fallback_n=sum(1 for r in open_lines if r["fallback"]),
            league_names=LEAGUE_NAMES,
            n_train=0, n_features=0, n_fit=0, n_holdout=0, n_fixtures=0,
            baselines=None, stats=None, coverage=None, shortfall=None,
            sparse=None, groups={}, speculative=False, preview=[])

    lg = league()
    train, upcoming = _model_frames(lg)
    feats = loader.feature_columns(train, upcoming)

    # A league early in its season has no training rows at all: min_history
    # asks for prior matches nobody has played yet. Show what the model WOULD
    # use, derived from the fixture side, rather than rendering an empty page
    # that looks broken.
    speculative = False
    if not feats and len(upcoming):
        feats = loader.feature_columns(upcoming, upcoming)
        speculative = bool(feats)

    shortfall = None
    if not len(train):
        played = one("""SELECT count(*) AS n FROM pl_matches
                        WHERE competition = %(c)s AND period = 'FullTime'""",
                     {"c": lg})["n"]
        cfg = loader.training_config()
        shortfall = {"played": played, "min_history": cfg["min_history"],
                     "season": cfg["season"]}
    fit, holdout = loader.time_split(train)
    target = loader.TARGET

    stats = None
    if len(train):
        y = train[target]
        stats = {"mean": y.mean(), "min": y.min(), "max": y.max(),
                 "std": y.std()}

    # Group the feature list so the page reads as an inventory, not a dump.
    # Possession inputs lead, because that is what is being predicted.
    groups = {
        "Possession": [c for c in feats if "poss" in c or "pass" in c
                       or "touch" in c or "long_balls" in c
                       or "dispossessed" in c or "recoveries" in c],
        "Attacking form": [c for c in feats if "xg" in c and "xga" not in c
                           and "edge" not in c and "gap" not in c],
        "Defensive form": [c for c in feats if "xga" in c],
        "Points and results": [c for c in feats if "ppg" in c],
        "Volume": [c for c in feats if any(k in c for k in
                   ("shots", "sot", "corners"))],
        "Matchup edges": [c for c in feats if "edge" in c or "_vs_" in c],
        "Head to head": [c for c in feats if c.startswith("h2h")],
        "Schedule and fatigue": [c for c in feats if any(k in c for k in
                                ("rest", "last_14d", "european", "break"))],
    }
    ordered, seen = {}, set()
    for name, cols in groups.items():
        cols = [c for c in cols if c not in seen]
        seen.update(cols)
        if cols:
            ordered[_(name)] = cols
    rest = [c for c in feats if c not in seen]
    if rest:
        ordered[_("Other")] = rest

    coverage = None
    if len(train):
        coverage = {"first": train["kickoff"].min(),
                    "last": train["kickoff"].max()}

    # Open lines, with a stake rating. Kept on this page because it is the
    # model's own recommendation; the Bets page is the record of how such
    # recommendations turned out.
    open_lines, graded = stake_guidance(lg)
    open_lines = _explained(open_lines)

    # How much of the training set each h2h column actually covers - in a
    # single season most pairs have not met yet, so these are mostly empty.
    sparse = []
    for c in feats:
        if len(train) and train[c].notna().sum() < len(train) * 0.5:
            sparse.append((c, int(train[c].notna().sum())))

    return render_template(
        "model.html", target=target, n_train=len(train),
        n_fixtures=len(upcoming), n_features=len(feats), n_fit=len(fit),
        n_holdout=len(holdout), stats=stats, groups=ordered, coverage=coverage,
        baselines=loader.baselines(train), sparse=sparse,
        open_lines=open_lines, graded=graded,
        all_leagues=False, scope=lg, statuses=None,
        league_names=LEAGUE_NAMES,
        fallback_n=sum(1 for r in open_lines if r["fallback"]),
        speculative=speculative, shortfall=shortfall,
        preview=upcoming.head(10).to_dict("records") if len(upcoming) else [])


# -- admin -------------------------------------------------------------------
#
# Deliberately NOT part of the published site. export_static.py renders a fixed
# list of routes, and these are not on it, so nothing under /admin is ever
# written into the static build - the Pages site stays a read-only snapshot
# with no login form on it to attack.

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if not admin_configured():
        return render_template("admin_setup.html"), 503
    error = None
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "?")
    ip = ip.split(",")[0].strip()

    if request.method == "POST":
        if _login_blocked(ip):
            return render_template(
                "admin_login.html",
                error=_("Too many attempts. Wait five minutes.")), 429

        user = request.form.get("username", "")
        password = request.form.get("password", "")
        if user == ADMIN_USER and check_password_hash(ADMIN_PASSWORD_HASH,
                                                      password):
            session["admin"] = user
            # Stay signed in for SESSION_DAYS, not just until the browser
            # closes: a session cookie dies with the browser - on a phone,
            # often - and signed out the tennis page hides the "placed" ticks,
            # which then looked lost. The cookie stays HttpOnly, Secure and
            # SameSite=Lax; "sign out" ends it at once.
            session.permanent = True
            target = request.args.get("next") or url_for("admin")
            # Only ever redirect within this app: an attacker-supplied ?next=
            # pointing elsewhere would turn the login into an open redirect.
            if not target.startswith("/") or target.startswith("//"):
                target = url_for("admin")
            _LOGIN_ATTEMPTS.pop(ip, None)
            return redirect(target)
        _record_login_failure(ip)
        # One message for both cases: saying which was wrong tells an attacker
        # whether the username exists.
        error = _("Wrong username or password.")
    return render_template("admin_login.html", error=error)


# Registered "/admin/advice" first so url_for() builds "/": the decorator
# nearest the function is added first, and url_for uses the first rule.
@app.route("/admin/advice")
@app.route("/")
def admin_advice():
    """The advice the site gave, frozen at kickoff, and how it settled.

    Nothing here is recomputed. Side, odds, edge and stake come from pl_advice
    as they stood when the match kicked off; only the actual possession is
    looked up, because that is a fact about the match rather than a judgement.
    Changing the model changes the Learning page, never this one.
    """
    import model as m
    rows = query("""
        SELECT a.*, t.name AS team, ht.abbr AS home_abbr, at_.abbr AS away_abbr,
               tm.possession AS actual, m.kickoff AS fixture_kickoff,
               -- Postponed: the fixture moved after the advice was given, or it
               -- is three days past kickoff with no result and still "PreMatch"
               -- - a match taken off the calendar without a new date (Levante v
               -- Athletic, 21 Oct 2026) never moves, it just never gets played.
               (m.kickoff <> a.kickoff
                OR (m.period = 'PreMatch' AND tm.possession IS NULL
                    AND m.kickoff < now() - INTERVAL '3 days')) AS postponed,
               ml.url AS href
        FROM pl_advice a
        JOIN pl_matches m ON m.match_id = a.match_id
        JOIN pl_teams t   ON t.team_id = a.team_id
        JOIN pl_teams ht  ON ht.team_id = m.home_team_id
        JOIN pl_teams at_ ON at_.team_id = m.away_team_id
        LEFT JOIN pl_team_match tm ON tm.match_id = a.match_id
                                  AND tm.team_id = a.team_id
        LEFT JOIN pl_match_link ml ON ml.match_id = a.match_id
                                  AND ml.bookmaker = a.bookmaker
        ORDER BY a.kickoff DESC
    """)
    settled, pending, postponed = [], [], []
    for r in rows:
        r = dict(r)
        for k in ("line", "odds", "edge", "pred", "p_over", "sigma", "actual"):
            r[k] = float(r[k]) if r[k] is not None else None
        if r["postponed"]:
            # The match moved after this advice was given, so the bet was void.
            # Not settled, not pending - just history, and only for the admin.
            postponed.append(r)
            continue
        r["key"] = f"{r['match_id']}|{r['bookmaker']}"
        if r["actual"] is None:
            pending.append(r)
            continue
        r["hit"] = (None if not r["side"] else
                    settles_over(r["actual"], r["line"]) if r["side"] == "OVER"
                    else not settles_over(r["actual"], r["line"]))
        settled.append(r)

    bets = [r for r in settled if r["backed"] and r["odds"]]
    for r in bets:
        r["pl"] = (r["odds"] - 1) if r["hit"] else -1.0
    won = sum(1 for r in bets if r["hit"])
    returned = sum(r["odds"] for r in bets if r["hit"])
    # Also at the advised stake: rating N is N tenths of the 10/10 stake, so a
    # 1/10 bet risks 0.1 units. This is what following the advice to the letter
    # would have made, rather than betting every recommendation the same.
    staked_r = sum((r["rating"] or 0) / 10 for r in bets)
    returned_r = sum((r["rating"] or 0) / 10 * r["odds"] for r in bets if r["hit"])
    totals = {
        "advised": len(settled), "bets": len(bets), "won": won,
        "pnl": returned - len(bets),
        "roi": (returned - len(bets)) / len(bets) if bets else None,
        "staked_r": staked_r, "pnl_r": returned_r - staked_r,
        "roi_r": (returned_r - staked_r) / staked_r if staked_r else None,
        "no_bet": sum(1 for r in settled if not r["backed"]),
    }
    call = m.verdict([(bool(r["hit"]), r["odds"]) for r in bets])
    # What the admin actually staked, beside what the site advised.
    mine = None
    if session.get("admin"):
        done = [r for r in bets if r["placed"]]
        mine = {"settled": len(done), "won": sum(1 for r in done if r["hit"]),
                "pnl": sum(r["pl"] for r in done),
                "open": sum(1 for r in pending if r["placed"])}
    # Only advised bets are listed. A "no bet" line is still counted in the
    # note under the table, but showing the rows told nobody anything.
    # The totals have always counted advised bets alone, so they do not change.
    settled = [r for r in settled if r["backed"]]
    pending = [r for r in pending if r["backed"]]
    if not session.get("admin"):
        postponed = []
    else:
        postponed = [r for r in postponed if r["backed"]]
    return render_template("admin_advice.html", settled=settled,
                           pending=pending, postponed=postponed, mine=mine,
                           totals=totals, verdict=call,
                           league_names=LEAGUE_NAMES, user=session.get("admin"))


# Bookmakers whose lines the aces project collects, as they are labelled here.
TENNIS_BOOKS = {"betano": "Betano", "chance": "Chance", "manual": "Manual"}
# Fallback when a CS2 tip has no match page of its own (book_url, from 20 Dec 2026).
CS2_BOOK_PAGES = {"fortuna": "https://www.ifortuna.cz/sazeni/esport-counter-strike",
                  "chance": "https://www.chance.cz/kurzy/esporty-188"}
TENNIS_BOOK_SITES = {"betano": "https://www.betano.cz", "chance": "https://www.chance.cz",
                     "sazka": "https://www.allwyn.cz",   # SazkaBet (bpoints)
                     "fortuna": "https://www.ifortuna.cz"}   # bpoints


def _match_href(source, path):
    """The match's page at its bookmaker, from the path the collector saved.
    Betano's opens on tab 1, which is the aces tab on its tennis matches."""
    site = TENNIS_BOOK_SITES.get(source)
    if not (site and path and path.startswith("/")):
        return None
    return site + path + ("?bt=1" if source == "betano" and "?" not in path else "")


@app.route("/tennis/lines")
@members_only
def tennis_lines():
    """Every ace and double-fault line the aces project priced (admin).

    The rows are aces.line, written by aces/odds.py (Betano), load_chance.py
    (Chance.cz) or price.py (typed by hand), and settled by its daily refresh.
    ?book=betano|chance shows one bookmaker; the totals follow the filter. As with the possession advice, nothing is
    recomputed here: the model's probability and the advised side are what
    they were when the line was priced.
    """
    import model as m
    book = request.args.get("book")
    book = book if book in TENNIS_BOOKS else None
    if not one("SELECT to_regclass('aces.line') AS t")["t"]:
        rows = []
    else:
        rows = query("""
            SELECT l.*, (l.p_over::float) AS p, (l.line::float) AS ln,
                   (l.over_odds::float) AS oo, (l.under_odds::float) AS uo,
                   (l.model_mean::float) AS mean, e.url AS event_url
              FROM aces.line l
              LEFT JOIN aces.event e ON e.source = l.source AND e.event_id = l.event_id
             ORDER BY l.date DESC, l.player_1, l.market, l.line""")
    settled, pending, void = [], [], []
    for r in rows:
        r = dict(r)
        r["book"] = r.get("source") if r.get("source") in TENNIS_BOOKS else "manual"
        r["href"] = _match_href(r.get("source"), r.get("event_url"))
        if book and r["book"] != book:
            continue
        stat, _sep, who = r["market"].partition(":")
        r["stat"] = stat                       # aces | df
        r["about"] = {"1": r["player_1"], "2": r["player_2"]}.get(who)
        # An unadvised line still shows the price and the model's edge on it,
        # the over side unless only an under was quoted.
        side = r["bet"] or ("over" if r["oo"] else "under" if r["uo"] else None)
        r["odds"] = r["oo"] if side == "over" else r["uo"] if side == "under" else None
        r["p_bet"] = (r["p"] if side == "over" else 1 - r["p"]) if side else None
        r["edge"] = r["p_bet"] * r["odds"] - 1 if r["odds"] else None
        # Betano quotes "N or more"; show it that way rather than as N - 0.5.
        r["line_label"] = (f"{r['ln'] + 0.5:.0f}+" if r.get("source") == "betano"
                           else f"{r['ln']:.1f}")
        if r["void"]:
            void.append(r)
        elif r["actual"] is None:
            pending.append(r)
        else:
            if r["bet"] == "over":
                r["hit"] = r["actual"] > r["ln"]
            elif r["bet"] == "under":
                r["hit"] = r["actual"] < r["ln"]
            settled.append(r)

    bets = [r for r in settled if r["bet"] and r["odds"]]
    returned = sum(r["odds"] for r in bets if r["hit"])
    totals = {"bets": len(bets), "won": sum(1 for r in bets if r["hit"]),
              "pnl": returned - len(bets),
              "roi": (returned - len(bets)) / len(bets) if bets else None,
              "no_bet": sum(1 for r in settled if not r["bet"])}
    call = m.verdict([(bool(r["hit"]), r["odds"]) for r in bets])
    if not session.get("admin"):
        # Visitors see advised bets only, as on the possession record.
        settled = [r for r in settled if r["bet"]]
        pending = [r for r in pending if r["bet"]]
        void = []
    # Upcoming: advised bets first, each group by kick-off.
    far = datetime.max.replace(tzinfo=timezone.utc)
    pending.sort(key=lambda r: (r["bet"] is None, r["kickoff"] or far, r["player_1"], r["market"]))
    return render_template("tennis_lines.html", settled=settled, pending=pending, void=void,
                           totals=totals, verdict=call, user=session.get("admin"),
                           book=book, books=TENNIS_BOOKS)


@app.route("/tennis")
def tennis():
    """The tennis advice record: its totals and the tips still open."""
    return _tennis_page("tips")


@app.route("/tennis/results")
def tennis_results():
    """The settled tennis tips, with a filter and the tally of what it shows."""
    return _tennis_page("results")


def _tennis_page(view):
    """The tennis advice record: what the site advised, as it stood when each
    match started - aces.advice, the twin of the possession record.

    Nothing is recomputed here. A tip is rewritten on each collection until
    its match starts and locked by the database from then on; a tip withdrawn
    before the start stays, marked, and only the admin sees it. Only the result
    is looked up, because that is a fact about the match."""
    import model as m
    if not one("SELECT to_regclass('aces.advice') AS t")["t"]:
        rows = []
    else:
        rows = query("""
            SELECT a.*, a.line::float AS ln, a.odds::float AS o, a.p_model::float AS p,
                   a.edge::float AS e, a.model_mean::float AS mean, ev.url AS event_url
              FROM aces.advice a
              LEFT JOIN aces.event ev ON ev.source = a.source AND ev.event_id = a.event_id
             ORDER BY a.kickoff DESC, a.player_1, a.market""")
    now = datetime.now(timezone.utc)
    upcoming, settled, void, withdrawn = [], [], [], []
    for r in rows:
        r = dict(r)
        stat, _sep, who = r["market"].partition(":")
        r["stat"] = stat
        r["about"] = {"1": r["player_1"], "2": r["player_2"]}.get(who)
        r["book"] = r["source"] if r["source"] in TENNIS_BOOKS else "manual"
        r["href"] = _match_href(r["source"], r["event_url"])
        r["key"] = "|".join([r["source"], r["event_id"], r["market"]])
        r["line_label"] = (f"{r['ln'] + 0.5:.0f}+" if r["source"] == "betano" and r["side"] == "over"
                           else f"{r['ln']:.1f}")
        if not r["backed"]:
            withdrawn.append(r)
        elif r["void"]:
            void.append(r)
        elif r["actual"] is not None:
            r["hit"] = r["actual"] > r["ln"] if r["side"] == "over" else r["actual"] < r["ln"]
            r["pl"] = r["o"] - 1 if r["hit"] else -1.0
            settled.append(r)
        else:
            r["started"] = r["kickoff"] <= now
            upcoming.append(r)
    upcoming.sort(key=lambda r: (r["kickoff"], r["player_1"], r["market"]))

    returned = sum(r["o"] for r in settled if r["hit"])
    # Also at the advised stake: a rating of N is N tenths of a unit. Tips
    # from before 5 Oct 2026 carry no rating and weigh nothing here.
    staked_r = sum((r["rating"] or 0) / 10 for r in settled)
    pnl_r = sum((r["rating"] or 0) / 10 * r["pl"] for r in settled)
    totals = {"bets": len(settled), "won": sum(1 for r in settled if r["hit"]),
              "pnl": returned - len(settled),
              "roi": (returned - len(settled)) / len(settled) if settled else None,
              "rated": sum(1 for r in settled if r["rating"]),
              "pnl_r": pnl_r, "roi_r": pnl_r / staked_r if staked_r else None}
    call = m.verdict([(bool(r["hit"]), r["o"]) for r in settled])
    mine = None
    if session.get("admin"):
        mine_done = [r for r in settled if r["placed"]]
        mine = {"settled": len(mine_done), "won": sum(1 for r in mine_done if r["hit"]),
                "pnl": sum(r["pl"] for r in mine_done),
                "open": sum(1 for r in upcoming if r["placed"]),
                "void": sum(1 for r in void if r["placed"])}
    else:
        withdrawn, void = [], []
    return render_template("tennis.html", view=view, upcoming=upcoming, settled=settled, void=void,
                           withdrawn=withdrawn, totals=totals, verdict=call, mine=mine,
                           user=session.get("admin"), books=TENNIS_BOOKS)


@app.route("/tennis/placed", methods=["POST"])
@members_only
def tennis_placed():
    """Tick or untick a tip on the tennis record as a bet the admin placed.

    JSON only, and refused when the Origin is another site: a cross-site form
    cannot send JSON, and the session cookie is SameSite=Lax, so another page
    cannot tick tips on the admin's behalf. The aces collectors leave a placed
    tip alone from then on, so it keeps the price that was taken."""
    origin = request.headers.get("Origin")
    if origin and origin.split("://", 1)[-1] != request.host:
        abort(403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "key" not in data:
        abort(400)
    try:
        source, event_id, market = str(data["key"]).split("|")
    except ValueError:
        abort(400)
    placed = bool(data.get("placed"))
    conn = db()
    with conn.cursor() as cur:
        cur.execute("""UPDATE aces.advice SET placed = %s, placed_at = CASE WHEN %s THEN now() END
                        WHERE source = %s AND event_id = %s AND market = %s""",
                    (placed, placed, source, event_id, market))
        n = cur.rowcount
    conn.commit()
    if n != 1:
        abort(404)
    return {"placed": placed}


@app.route("/advice/placed", methods=["POST"])
@login_required
def advice_placed():
    """Tick or untick an advised bet on the football record as one the admin
    placed. The twin of tennis_placed: JSON only, and refused when the Origin
    is another site. freeze_advice never writes this column, so a tick stays
    through every later run and through the kickoff lock."""
    origin = request.headers.get("Origin")
    if origin and origin.split("://", 1)[-1] != request.host:
        abort(403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "key" not in data:
        abort(400)
    try:
        match_id, bookmaker = str(data["key"]).split("|")
    except ValueError:
        abort(400)
    placed = bool(data.get("placed"))
    conn = db()
    with conn.cursor() as cur:
        cur.execute("""UPDATE pl_advice SET placed = %s,
                              placed_at = CASE WHEN %s THEN now() END
                        WHERE match_id = %s AND bookmaker = %s""",
                    (placed, placed, match_id, bookmaker))
        n = cur.rowcount
    conn.commit()
    if n != 1:
        abort(404)
    return {"placed": placed}


@app.route("/tennis/compare")
@members_only
def tennis_compare():
    """Every bookmaker's ace and DF prices beside the model's fair price.
    Admin only: model prices on every line are tips in all but name."""
    return render_template("tennis_compare.html", compare=_tennis_compare(), books=TENNIS_BOOKS)


@app.route("/tennis/status")
@members_only
def tennis_status():
    """Is the aces pipeline alive? When each bookmaker was last collected and
    how often, what is on offer and how much of it could be priced, and how
    fresh the tour data the ratings come from is."""
    if not one("SELECT to_regclass('aces.odds') AS t")["t"]:
        return render_template("tennis_status.html", books=TENNIS_BOOKS, collections=[],
                               tours=[], unmatched=[], lines={})
    collections = query("""
        SELECT e.source,
               max(o.fetched_at) AS last_fetch,
               count(DISTINCT o.fetched_at) FILTER (WHERE o.fetched_at > now() - interval '24 hours') AS runs_24h,
               count(DISTINCT e.event_id) FILTER (WHERE e.kickoff > now()) AS upcoming,
               count(DISTINCT e.event_id) FILTER (WHERE e.kickoff > now()
                     AND (e.player_1_id IS NULL OR e.player_2_id IS NULL)) AS unmatched,
               count(DISTINCT e.event_id) FILTER (WHERE e.kickoff > now() AND e.tour = 'WTA') AS wta,
               count(DISTINCT e.event_id) FILTER (WHERE e.kickoff > now() AND e.tour = 'ATP') AS atp
          FROM aces.event e LEFT JOIN aces.odds o USING (source, event_id)
         GROUP BY e.source ORDER BY e.source""")
    tours = query("""
        SELECT m.tour, count(*) AS matches, max(m.played_at) AS latest,
               count(*) FILTER (WHERE m.played_at > now() - interval '7 days') AS last_7d,
               count(*) FILTER (WHERE m.completed) AS completed
          FROM aces.match m GROUP BY m.tour ORDER BY m.tour""")
    unmatched = query("""
        SELECT e.source, e.tour, e.kickoff, e.league, e.name_1, e.name_2,
               e.player_1_id IS NULL AS miss_1, e.player_2_id IS NULL AS miss_2
          FROM aces.event e
         WHERE e.kickoff > now() AND (e.player_1_id IS NULL OR e.player_2_id IS NULL)
         ORDER BY e.kickoff""")
    lines = one("""
        SELECT count(*) FILTER (WHERE bet IS NOT NULL AND actual IS NULL AND void IS NOT TRUE
                                  AND kickoff > now()) AS open_bets,
               count(*) FILTER (WHERE bet IS NOT NULL AND actual IS NULL AND void IS NOT TRUE
                                  AND kickoff <= now()) AS awaiting_result,
               count(*) FILTER (WHERE bet IS NOT NULL AND actual IS NOT NULL) AS settled_bets,
               max(priced_at) AS last_priced
          FROM aces.line""")
    return render_template("tennis_status.html", books=TENNIS_BOOKS, collections=collections,
                           tours=tours, unmatched=unmatched, lines=lines)


def _tennis_compare():
    """Every upcoming match's ace and DF prices, bookmaker beside bookmaker.

    One row per market and threshold ("at least N", the over side of N - 0.5):
    the model's fair prices, then each bookmaker's latest over (and under,
    where it quotes one). A match is the same at every bookmaker through
    aces.event.match_key. Bookmakers list the players in different orders, so
    each one's player 1 and 2 are mapped onto the match key's order first -
    otherwise Betano's "aces:1" and Chance's "aces:1" could be two players.
    """
    if not one("SELECT to_regclass('aces.odds') AS t")["t"]:
        return []
    rows = query("""
        SELECT e.source, e.event_id, e.kickoff, e.league, e.tour, e.match_key,
               e.name_1, e.name_2, e.player_1_id, e.player_2_id,
               o.market, o.at_least, o.side, o.price::float AS price, o.p_model::float AS p_model
          FROM aces.event e
          JOIN aces.odds o USING (source, event_id)
         WHERE e.kickoff > now() AND e.match_key IS NOT NULL
           AND o.fetched_at = (SELECT max(fetched_at) FROM aces.odds x
                                WHERE (x.source, x.event_id) = (e.source, e.event_id))
         ORDER BY e.kickoff, e.match_key""")
    import unicodedata

    def words(name):
        s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
        return " ".join(sorted(re.sub(r"[^a-z ]", " ", s).split()))

    matches = {}
    for r in rows:
        _date, key_a, key_b = r["match_key"].split("|")
        m = matches.setdefault(r["match_key"], {
            "kickoff": r["kickoff"], "tour": r["tour"], "league": r["league"],
            "names": {}, "rows": {}, "books": set()})
        # Which of this bookmaker's players is the key's first?
        first_is_1 = (r["player_1_id"] == key_a) if r["player_1_id"] else (words(r["name_1"]) == key_a)
        names = (r["name_1"], r["name_2"]) if first_is_1 else (r["name_2"], r["name_1"])
        if r["source"] == "betano" or not m["names"]:
            m["names"] = {"A": names[0], "B": names[1]}
        stat, _, who = r["market"].partition(":")
        if who:
            who = "A" if (who == "1") == first_is_1 else "B"
        cell = m["rows"].setdefault((stat, who, r["at_least"]), {"p": None, "books": {}})
        if r["p_model"] is not None:
            cell["p"] = r["p_model"]
        cell["books"].setdefault(r["source"], {})[r["side"]] = r["price"]
        m["books"].add(r["source"])

    out = []
    for key, m in matches.items():
        lines, best = [], None
        for (stat, who, n), cell in sorted(m["rows"].items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
            p = cell["p"]
            line = {"stat": stat, "about": m["names"].get(who) if who else None, "n": n,
                    "label": f"{n - 0.5:.1f}", "p": p,
                    "fair_over": 1 / p if p else None, "fair_under": 1 / (1 - p) if p and p < 1 else None,
                    "books": cell["books"], "best": {}}
            for side in ("over", "under"):
                quotes = [(b, q[side]) for b, q in cell["books"].items() if q.get(side)]
                if not quotes:
                    continue
                b, price = max(quotes, key=lambda bq: bq[1])
                ev = (p * price - 1 if side == "over" else (1 - p) * price - 1) if p is not None else None
                # Only aces are trusted: on double faults the model ties each
                # player's own average (aces backtest), so a DF "edge" is shown
                # but never highlighted or offered as the match's best.
                line["best"][side] = {"book": b, "price": price, "ev": ev, "trusted": stat == "aces"}
                if ev is not None and stat == "aces" and (best is None or ev > best["ev"]):
                    best = {"ev": ev, "book": b, "side": side, "stat": stat,
                            "about": line["about"], "label": line["label"], "price": price}
            lines.append(line)
        out.append({"key": key, "kickoff": m["kickoff"], "tour": m["tour"], "league": m["league"],
                    "match": f"{m['names'].get('A')} v {m['names'].get('B')}",
                    "books": sorted(m["books"]), "lines": lines, "best": best,
                    "priced": any(l["p"] is not None for l in lines)})
    return out


# -- e-sport: CS2 round lines (the cs2 project, github.com/kennybaer11/cs2) ---

ESPORT_MARKETS = ("rounds", "handicap", "team_rounds", "overtime")


@app.route("/esport")
def esport():
    """The CS2 tips still open, under the record's totals - as on /tennis."""
    return _esport_page("tips")


@app.route("/esport/results")
def esport_results():
    """The settled CS2 tips, with a filter and the tally of what it shows."""
    return _esport_page("results")


def _esport_page(view):
    """The CS2 advice record, cs2.advice, the twin of the tennis one: written by
    the cs2 project's advice.py until a match starts and locked by the database
    from then on. Nothing is recomputed here; only the result is looked up."""
    import model as m
    if not one("SELECT to_regclass('cs2.advice') AS t")["t"]:
        rows = []
    else:
        rows = query("""
            SELECT a.*, a.line::float AS ln, a.odds::float AS o, a.p_model::float AS p,
                   a.edge::float AS e, ev.url AS event_url
              FROM cs2.advice a
              JOIN cs2.bk_event ev USING (bookmaker, event_id)
             ORDER BY a.kickoff DESC, a.team1, a.slot""")
    now = datetime.now(timezone.utc)
    upcoming, settled, void, withdrawn = [], [], [], []
    for r in rows:
        r = dict(r)
        # book: where the price is (cs2 advice.py takes Fortuna's when it pays more,
        # from 20 Dec 2026); bookmaker/event_id stay Betano's match.
        r["book"] = r.get("book") or r["bookmaker"]
        if r["book"] == r["bookmaker"]:
            r["href"] = (TENNIS_BOOK_SITES.get(r["bookmaker"], "") + r["event_url"]) if r["event_url"] else None
        else:
            r["href"] = r.get("book_url") or CS2_BOOK_PAGES.get(r["book"])
        r["key"] = "|".join([r["bookmaker"], r["event_id"], r["slot"]])
        r["match"] = f"{r['team1']} v {r['team2']}"
        r["who"] = {1: r["team1"], 2: r["team2"]}.get(r["team"])
        if not r["backed"]:
            withdrawn.append(r)
        elif r["result"] == "void":
            void.append(r)
        elif r["result"] in ("won", "lost"):
            r["hit"] = r["result"] == "won"
            r["pl"] = r["o"] - 1 if r["hit"] else -1.0
            settled.append(r)
        else:
            r["started"] = r["kickoff"] <= now
            upcoming.append(r)
    upcoming.sort(key=lambda r: (r["kickoff"], r["team1"], r["slot"]))
    returned = sum(r["o"] for r in settled if r["hit"])
    staked_r = sum((r["rating"] or 0) / 10 for r in settled)
    pnl_r = sum((r["rating"] or 0) / 10 * r["pl"] for r in settled)
    totals = {"bets": len(settled), "won": sum(1 for r in settled if r["hit"]),
              "pnl": returned - len(settled),
              "roi": (returned - len(settled)) / len(settled) if settled else None,
              "rated": sum(1 for r in settled if r["rating"]),
              "pnl_r": pnl_r, "roi_r": pnl_r / staked_r if staked_r else None}
    call = m.verdict([(bool(r["hit"]), r["o"]) for r in settled])
    mine = None
    if session.get("admin"):
        done = [r for r in settled if r["placed"]]
        mine = {"settled": len(done), "won": sum(1 for r in done if r["hit"]),
                "pnl": sum(r["pl"] for r in done),
                "open": sum(1 for r in upcoming if r["placed"]),
                "void": sum(1 for r in void if r["placed"])}
    else:
        withdrawn, void = [], []
    return render_template("esport.html", view=view, upcoming=upcoming, settled=settled,
                           void=void, withdrawn=withdrawn, totals=totals, verdict=call,
                           mine=mine, user=session.get("admin"), books={**TENNIS_BOOKS, "fortuna": "Fortuna"})


@app.route("/esport/placed", methods=["POST"])
@members_only
def esport_placed():
    """Tick or untick a CS2 tip as a bet the admin placed. The twin of
    tennis_placed: JSON only, refused from another site's Origin. advice.py
    leaves a placed tip alone from then on, so it keeps the price taken."""
    origin = request.headers.get("Origin")
    if origin and origin.split("://", 1)[-1] != request.host:
        abort(403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "key" not in data:
        abort(400)
    try:
        bookmaker, event_id, slot = str(data["key"]).split("|")
    except ValueError:
        abort(400)
    placed = bool(data.get("placed"))
    conn = db()
    with conn.cursor() as cur:
        cur.execute("""UPDATE cs2.advice SET placed = %s, placed_at = CASE WHEN %s THEN now() END
                        WHERE bookmaker = %s AND event_id = %s AND slot = %s""",
                    (placed, placed, bookmaker, event_id, slot))
        n = cur.rowcount
    conn.commit()
    if n != 1:
        abort(404)
    return {"placed": placed}


@app.route("/esport/lines")
@members_only
def esport_lines():
    """Every CS2 round line on offer with the model's price on it (admin).

    The rows are cs2.priced, written by the cs2 project's price.py from the
    lines its odds.py stores (cs2.odds). Nothing is recomputed here. The top
    table is each match's largest edges; below, every match in full."""
    matches = _esport_matches(with_lines=True)
    best = sorted((l for m in matches for l in m["lines"] if l["edge"] > 0),
                  key=lambda l: -l["edge"])[:25]
    settled, board = _esport_settled()
    return render_template("esport_lines.html", books=TENNIS_BOOKS, matches=matches, best=best,
                           settled=settled, board=board)


ESPORT_EDGE = 0.10          # the edge a would-be tip needs on the scoreboard


def _esport_settled():
    """Settled CS2 lines and the scoreboard that decides whether tips start.

    Two tests, as for possession (see the Model page's model-vs-bookmaker panel):
    the model's log-loss against Betano's own probability with its margin taken
    out, on every two-sided line; and a flat unit on each line the model rated
    +10% or better - one per map, market, team and side, the best-priced."""
    import math
    import model as m
    if not one("SELECT to_regclass('cs2.priced') AS t")["t"]:
        return [], None
    rows = query("""
        SELECT p.*, p.line::float AS ln, p.price::float AS o, p.other_price::float AS o2,
               p.p_model::float AS p, p.edge::float AS e, e.kickoff, e.team1, e.team2
          FROM cs2.priced p JOIN cs2.bk_event e USING (bookmaker, event_id)
         WHERE p.result IN ('won', 'lost') AND p.market = ANY(%s)
         ORDER BY e.kickoff DESC""", (list(ESPORT_MARKETS),))
    board = {mk: {"n": 0, "model": 0.0, "book": 0.0} for mk in ESPORT_MARKETS}
    tips = {}
    for r in rows:
        won = r["result"] == "won"
        # Each two-sided line once: from its over/yes/team-1 side.
        first = r["side"] in ("over", "yes") or (r["market"] == "handicap" and r["team"] == 1)
        if r["o2"] and first:
            q_book = (1 / r["o"]) / (1 / r["o"] + 1 / r["o2"])
            b = board[r["market"]]
            b["n"] += 1
            b["model"] -= math.log(max(r["p"] if won else 1 - r["p"], 1e-9))
            b["book"] -= math.log(max(q_book if won else 1 - q_book, 1e-9))
        k = (r["bookmaker"], r["event_id"], r["map_num"], r["market"], r["team"], r["side"])
        if r["e"] >= ESPORT_EDGE and (k not in tips or r["e"] > tips[k]["e"]):
            tips[k] = dict(r, hit=won)
    for b in board.values():
        b["model"] = b["model"] / b["n"] if b["n"] else None
        b["book"] = b["book"] / b["n"] if b["n"] else None
    bets = sorted(tips.values(), key=lambda r: r["kickoff"], reverse=True)
    pnl = sum(r["o"] - 1 if r["hit"] else -1 for r in bets)
    totals = {"bets": len(bets), "won": sum(r["hit"] for r in bets), "pnl": pnl,
              "roi": pnl / len(bets) if bets else None,
              "verdict": m.verdict([(r["hit"], r["o"]) for r in bets]) if bets else None}
    for r in bets:
        r["who"] = {1: r["team1"], 2: r["team2"]}.get(r["team"])
        r["match"] = f"{r['team1']} v {r['team2']}"
    return bets, {"markets": board, "totals": totals}


def _esport_matches(with_lines=False):
    """Bookmaker CS2 matches still to start, with the model's view of each."""
    if not one("SELECT to_regclass('cs2.priced') AS t")["t"]:
        return []
    events = query("""
        SELECT e.*, (SELECT max(p.m)::float FROM cs2.priced p
                      WHERE p.bookmaker = e.bookmaker AND p.event_id = e.event_id) AS m
          FROM cs2.bk_event e
         WHERE e.kickoff > now()
         ORDER BY e.kickoff, e.team1""")
    lines = {}
    if with_lines:
        for r in query("""
                SELECT p.*, p.line::float AS ln, p.price::float AS o, p.p_model::float AS p,
                       p.edge::float AS e
                  FROM cs2.priced p JOIN cs2.bk_event e USING (bookmaker, event_id)
                 WHERE e.kickoff > now() AND p.market = ANY(%s)
                 ORDER BY p.map_num, p.market, p.team, p.line""", (list(ESPORT_MARKETS),)):
            lines.setdefault((r["bookmaker"], r["event_id"]), []).append(r)
    out = []
    for e in events:
        e = dict(e)
        e["href"] = (TENNIS_BOOK_SITES.get(e["bookmaker"], "") + e["url"]) if e.get("url") else None
        e["match"] = f"{e['team1']} v {e['team2']}"
        e["lines"] = []
        # One row per map, market, team and side: the line the model likes best.
        best = {}
        for r in lines.get((e["bookmaker"], e["event_id"]), []):
            k = (r["map_num"], r["market"], r["team"], r["side"])
            if k not in best or r["e"] > best[k]["e"]:
                best[k] = r
        for r in best.values():
            e["lines"].append({"kickoff": e["kickoff"], "match": e["match"], "href": e["href"],
                               "book": e["bookmaker"], "map": r["map_num"],
                               "market": r["market"], "side": r["side"], "line": r["ln"],
                               "who": {1: e["team1"], 2: e["team2"]}.get(r["team"]),
                               "price": r["o"], "p": r["p"], "edge": r["e"]})
        e["lines"].sort(key=lambda l: (l["map"], ESPORT_MARKETS.index(l["market"]),
                                       l["who"] or "", l["side"], l["line"]))
        out.append(e)
    return out


# -- basketball: over/under points (the bpoints project, github.com/kennybaer11/bpoints)

BASKETBALL_MARKETS = ("total", "team_total")
BASKETBALL_BOOKS = {"betano": "Betano", "chance": "Chance", "sazka": "SazkaBet", "fortuna": "Fortuna"}
BASKETBALL_LEAGUES = {"nba": "NBA", "wnba": "WNBA", "ncaam": "NCAA", "ncaaw": "NCAA (W)",
                      "euroleague": "EuroLeague", "eurocup": "EuroCup", "nbl": "NBL",
                      "acb": "Liga Endesa", "lba": "Serie A"}


@app.route("/basketball")
def basketball():
    """The basketball tips still open, under the record's totals - as on /esport."""
    return _basketball_page("tips")


@app.route("/basketball/results")
def basketball_results():
    """The settled basketball tips, with a filter and the tally of what it shows."""
    return _basketball_page("results")


def _basketball_page(view):
    """The basketball advice record, bpoints.advice, the twin of the CS2 one:
    written by the bpoints project's advice.py until a game starts and locked
    by the database from then on. Nothing is recomputed here."""
    import model as m
    if not one("SELECT to_regclass('bpoints.advice') AS t")["t"]:
        rows = []
    else:
        rows = query("""
            SELECT a.*, a.line::float AS ln, a.odds::float AS o, a.p_model::float AS p,
                   a.edge::float AS e, ev.url AS event_url, ev.our_league
              FROM bpoints.advice a
              JOIN bpoints.bk_event ev USING (bookmaker, event_id)
             ORDER BY a.kickoff DESC, a.team1, a.slot""")
    now = datetime.now(timezone.utc)
    upcoming, settled, void, withdrawn = [], [], [], []
    for r in rows:
        r = dict(r)
        # The record counts the tip as Telegram first sent it (what is usually
        # bet), settled on its own line, even when the tip moved or was withdrawn
        # afterwards. Open tips, and any from before the first_* columns, are as now.
        if r.get("first_odds") is not None and r.get("first_result") in ("won", "lost", "void"):
            same = (r["first_market"], r["first_period"], r["first_team"], r["first_side"],
                    float(r["first_line"])) == (r["market"], r["period"], r["team"], r["side"],
                                                float(r["line"]))
            r.update(market=r["first_market"], period=r["first_period"], team=r["first_team"],
                     side=r["first_side"], ln=float(r["first_line"]), o=float(r["first_odds"]),
                     rating=r["first_rating"], result=r["first_result"], backed=True,
                     actual=r["first_actual"])
            # The model's chance and edge belong to the final tip: kept only when
            # it is the same bet, the edge at the odds first sent.
            r["e"] = r["p"] * r["o"] - 1 if same else None
            r["p"] = r["p"] if same else None
        r["book"] = r["bookmaker"]
        r["href"] = (TENNIS_BOOK_SITES.get(r["bookmaker"], "") + r["event_url"]) if r["event_url"] else None
        r["key"] = "|".join([r["bookmaker"], r["event_id"], r["slot"]])
        r["match"] = f"{r['team1']} v {r['team2']}"
        r["who"] = {1: r["team1"], 2: r["team2"]}.get(r["team"]) if r["market"] == "team_total" else None
        r["lg"] = BASKETBALL_LEAGUES.get(r["our_league"], r["league"])
        if not r["backed"]:
            withdrawn.append(r)
        elif r["result"] == "void":
            void.append(r)
        elif r["result"] in ("won", "lost"):
            r["hit"] = r["result"] == "won"
            r["pl"] = r["o"] - 1 if r["hit"] else -1.0
            settled.append(r)
        else:
            r["started"] = r["kickoff"] <= now
            upcoming.append(r)
    upcoming.sort(key=lambda r: (r["kickoff"], r["team1"], r["slot"]))
    returned = sum(r["o"] for r in settled if r["hit"])
    staked_r = sum((r["rating"] or 0) / 10 for r in settled)
    pnl_r = sum((r["rating"] or 0) / 10 * r["pl"] for r in settled)
    totals = {"bets": len(settled), "won": sum(1 for r in settled if r["hit"]),
              "pnl": returned - len(settled),
              "roi": (returned - len(settled)) / len(settled) if settled else None,
              "rated": sum(1 for r in settled if r["rating"]),
              "pnl_r": pnl_r, "roi_r": pnl_r / staked_r if staked_r else None}
    call = m.verdict([(bool(r["hit"]), r["o"]) for r in settled])
    mine = None
    if session.get("admin"):
        done = [r for r in settled if r["placed"]]
        mine = {"settled": len(done), "won": sum(1 for r in done if r["hit"]),
                "pnl": sum(r["pl"] for r in done),
                "open": sum(1 for r in upcoming if r["placed"]),
                "void": sum(1 for r in void if r["placed"])}
    else:
        withdrawn, void = [], []
    leagues = sorted({r["our_league"] for r in settled if r["our_league"]},
                     key=lambda k: list(BASKETBALL_LEAGUES).index(k) if k in BASKETBALL_LEAGUES else 99)
    bks = sorted({r["bookmaker"] for r in settled},
                 key=lambda k: list(BASKETBALL_BOOKS).index(k) if k in BASKETBALL_BOOKS else 99)
    return render_template("basketball.html", view=view, upcoming=upcoming, settled=settled,
                           void=void, withdrawn=withdrawn, totals=totals, verdict=call,
                           mine=mine, user=session.get("admin"),
                           books={**TENNIS_BOOKS, **BASKETBALL_BOOKS},
                           leagues=[(k, BASKETBALL_LEAGUES.get(k, k)) for k in leagues],
                           bookmakers=[(k, BASKETBALL_BOOKS.get(k, k)) for k in bks])


@app.route("/basketball/placed", methods=["POST"])
@members_only
def basketball_placed():
    """Tick or untick a basketball tip as a bet the admin placed. The twin of
    esport_placed: JSON only, refused from another site's Origin."""
    origin = request.headers.get("Origin")
    if origin and origin.split("://", 1)[-1] != request.host:
        abort(403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "key" not in data:
        abort(400)
    try:
        bookmaker, event_id, slot = str(data["key"]).split("|")
    except ValueError:
        abort(400)
    placed = bool(data.get("placed"))
    conn = db()
    with conn.cursor() as cur:
        cur.execute("""UPDATE bpoints.advice SET placed = %s, placed_at = CASE WHEN %s THEN now() END
                        WHERE bookmaker = %s AND event_id = %s AND slot = %s""",
                    (placed, placed, bookmaker, event_id, slot))
        n = cur.rowcount
    conn.commit()
    if n != 1:
        abort(404)
    return {"placed": placed}


@app.route("/basketball/lines")
@members_only
def basketball_lines():
    """Every basketball points line on offer with the model's price on it (admin).

    The rows are bpoints.priced, written by the bpoints project's price.py.
    Nothing is recomputed here. The top table is the largest edges; below,
    the scoreboard on settled lines, then every game in full."""
    games = _basketball_games()
    best = sorted((l for g in games for l in g["lines"] if l["edge"] > 0),
                  key=lambda l: -l["edge"])[:30]
    settled, board = _basketball_settled()
    return render_template("basketball_lines.html", books=TENNIS_BOOKS, games=games, best=best,
                           settled=settled, board=board, edge=BASKETBALL_EDGE)


BASKETBALL_EDGE = 0.06       # the edge a would-be tip needs on the scoreboard


def _basketball_settled():
    """Settled basketball lines and the scoreboard: per league, centre and
    period, the model's log-loss against Betano's own probability with its
    margin taken out, on every two-sided line; and a flat unit on each line
    the model rated +6% or better - one per game, market, period, team and
    side, the best-priced."""
    import math
    import model as m
    if not one("SELECT to_regclass('bpoints.priced') AS t")["t"]:
        return [], None
    rows = query("""
        SELECT p.*, p.line::float AS ln, p.price::float AS o, p.other_price::float AS o2,
               p.p_model::float AS p, p.edge::float AS e, e.kickoff, e.team1, e.team2, e.our_league
          FROM bpoints.priced p JOIN bpoints.bk_event e USING (bookmaker, event_id)
         WHERE p.result IN ('won', 'lost')
         ORDER BY e.kickoff DESC""")
    board, tips = {}, {}
    for r in rows:
        won = r["result"] == "won"
        bk = (BASKETBALL_LEAGUES.get(r["our_league"], r["our_league"]),
              "1st half" if r["period"] == "h1" else "full game", r["centre_from"] or "-")
        b = board.setdefault(bk, {"n": 0, "model": 0.0, "book": 0.0})
        if r["o2"] and r["side"] == "over":
            q_book = (1 / r["o"]) / (1 / r["o"] + 1 / r["o2"])
            b["n"] += 1
            b["model"] -= math.log(max(r["p"] if won else 1 - r["p"], 1e-9))
            b["book"] -= math.log(max(q_book if won else 1 - q_book, 1e-9))
        k = (r["bookmaker"], r["event_id"], r["market"], r["period"], r["team"], r["side"])
        if r["e"] >= BASKETBALL_EDGE and (k not in tips or r["e"] > tips[k]["e"]):
            tips[k] = dict(r, hit=won)
    for b in board.values():
        b["model"] = b["model"] / b["n"] if b["n"] else None
        b["book"] = b["book"] / b["n"] if b["n"] else None
    bets = sorted(tips.values(), key=lambda r: r["kickoff"], reverse=True)
    pnl = sum(r["o"] - 1 if r["hit"] else -1 for r in bets)
    totals = {"bets": len(bets), "won": sum(r["hit"] for r in bets), "pnl": pnl,
              "roi": pnl / len(bets) if bets else None,
              "verdict": m.verdict([(r["hit"], r["o"]) for r in bets]) if bets else None}
    for r in bets:
        r["who"] = {1: r["team1"], 2: r["team2"]}.get(r["team"]) if r["market"] == "team_total" else None
        r["match"] = f"{r['team1']} v {r['team2']}"
    return bets, {"rows": sorted(board.items()), "totals": totals}


def _basketball_games():
    """Betano basketball games still to start, with the model's price on each line."""
    if not one("SELECT to_regclass('bpoints.priced') AS t")["t"]:
        return []
    events = query("""
        SELECT e.* FROM bpoints.bk_event e
         WHERE e.kickoff > now() AND e.our_league IS NOT NULL
         ORDER BY e.kickoff, e.team1""")
    lines = {}
    for r in query("""
            SELECT p.*, p.line::float AS ln, p.price::float AS o, p.p_model::float AS p,
                   p.edge::float AS e, p.mu::float AS mu_f, p.mu_book::float AS mu_b,
                   p.mu_ref::float AS mu_r, p.sd::float AS sd_f
              FROM bpoints.priced p JOIN bpoints.bk_event e USING (bookmaker, event_id)
             WHERE e.kickoff > now()
             ORDER BY p.period, p.market, p.team, p.line"""):
        lines.setdefault((r["bookmaker"], r["event_id"]), []).append(r)
    out = []
    for e in events:
        e = dict(e)
        e["href"] = (TENNIS_BOOK_SITES.get(e["bookmaker"], "") + e["url"]) if e.get("url") else None
        e["match"] = f"{e['team1']} v {e['team2']}"
        e["lg"] = BASKETBALL_LEAGUES.get(e["our_league"], e["league"])
        e["lines"], e["centres"] = [], []
        best, centres = {}, {}
        for r in lines.get((e["bookmaker"], e["event_id"]), []):
            k = (r["period"], r["market"], r["team"], r["side"])
            if k not in best or r["e"] > best[k]["e"]:
                best[k] = r
            centres[(r["period"], r["market"], r["team"])] = r
        for (period, market, team), r in sorted(centres.items(), key=lambda x: (x[0][0] != "ft", x[0][1], x[0][2])):
            e["centres"].append({"period": period, "market": market,
                                 "who": {1: e["team1"], 2: e["team2"]}.get(team) if market == "team_total" else None,
                                 "mu": r["mu_f"], "book": r["mu_b"], "ref": r["mu_r"], "sd": r["sd_f"],
                                 "src": r["centre_from"]})
        for r in best.values():
            e["lines"].append({"kickoff": e["kickoff"], "match": e["match"], "href": e["href"],
                               "book": e["bookmaker"], "lg": e["lg"], "period": r["period"],
                               "market": r["market"], "side": r["side"], "line": r["ln"],
                               "who": {1: e["team1"], 2: e["team2"]}.get(r["team"]) if r["market"] == "team_total" else None,
                               "price": r["o"], "p": r["p"], "edge": r["e"], "src": r["centre_from"]})
        e["lines"].sort(key=lambda l: (l["period"] != "ft", BASKETBALL_MARKETS.index(l["market"]),
                                       l["who"] or "", l["side"], l["line"]))
        out.append(e)
    return out


@app.route("/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("admin_advice"))


@app.route("/admin", methods=["GET", "POST"])
@login_required
def admin():
    """Upload a spreadsheet of lines, review what it means, then commit it.

    The preview is not decoration. A mis-read column reverses which side a bet
    is recorded on, and that corrupts the record the model is judged by - so
    nothing is written until the parsed rows have been shown as plain English.
    """
    import import_odds as io_mod
    import odds_sheet

    preview = problems = None
    written = None
    error = None

    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "commit":
                # Re-parse the stashed upload rather than trusting a round trip
                # through the form: fewer places for the values to change.
                token = session.get("upload_token")
                name = session.get("upload_name", "")
                path = _staged_path(token) if token else None
                if not path or not path.exists():
                    raise ValueError(_("Nothing staged - upload the file again."))
                parsed = odds_sheet.parse_bytes(path.read_bytes(), name)
                ready, problems = io_mod.resolve_rows(db_handle(), parsed)
                for r in ready:
                    r.pop("_label", None)
                    r.pop("_flipped", None)
                written = db_handle().upsert_lines(ready)
                path.unlink(missing_ok=True)
                session.pop("upload_token", None)
                session.pop("upload_name", None)
            else:
                pasted = (request.form.get("pasted") or "").strip()
                upload = request.files.get("sheet")
                if pasted:
                    # Pasting from a spreadsheet or the bookmaker's table gives
                    # tab-separated text, which is exactly what the file
                    # importer already reads - so it goes through the same
                    # parser rather than a second one that could disagree.
                    raw = pasted.encode("utf-8")
                    name = "pasted.tsv"
                elif upload and upload.filename:
                    raw = upload.read()
                    name = upload.filename
                else:
                    raise ValueError(_("Paste some rows or choose a file."))
                # A paste with no header row is the common case: people copy
                # the data rows and leave the titles behind, and the compact
                # form has no header at all. parse_bytes RAISES on a missing
                # header rather than returning nothing, so the fallback has to
                # catch - testing `if not parsed` never ran, and every compact
                # paste died with a message about spreadsheet headers.
                header_problem = None
                try:
                    parsed = odds_sheet.parse_bytes(raw, name)
                except ValueError as exc:
                    parsed, header_problem = [], exc
                if not parsed:
                    parsed = import_odds_parse_text(raw.decode("utf-8", "replace"))
                if not parsed:
                    raise ValueError(
                        _("No rows understood. Include a header row naming the "
                          "columns, or paste lines in the compact form: "
                          "date  club  club  team  line  O<over>  U<under>")
                        + (f"  ({header_problem})" if header_problem else ""))
                preview, problems = io_mod.resolve_rows(db_handle(), parsed)
                # The file is staged on disk, not in the session. Flask keeps
                # session data in a cookie, and browsers silently drop cookies
                # over about 4KB - a real spreadsheet is bigger than that, so
                # stashing it there fails only in a real browser, never in a
                # test.
                token = secrets.token_urlsafe(16)
                _staged_path(token).write_bytes(raw)
                session["upload_token"] = token
                # `name`, not upload.filename: on a paste there may be no file
                # part at all, and None has no .filename.
                session["upload_name"] = name
        except Exception as exc:          # surfaced to the page, not swallowed
            error = str(exc)

    recent = query("""
        SELECT l.line, l.over_odds, l.under_odds, l.captured_at, l.bookmaker,
               t.name AS team, ht.abbr AS home_abbr, at_.abbr AS away_abbr,
               m.kickoff
        FROM pl_possession_line l
        JOIN pl_teams t   ON t.team_id = l.team_id
        JOIN pl_matches m ON m.match_id = l.match_id
        JOIN pl_teams ht  ON ht.team_id = m.home_team_id
        JOIN pl_teams at_ ON at_.team_id = m.away_team_id
        ORDER BY l.captured_at DESC NULLS LAST, m.kickoff DESC
        LIMIT 25
    """)
    return render_template("admin.html", preview=preview, problems=problems,
                           written=written, error=error, recent=recent,
                           user=session.get("admin"))


def import_odds_parse_text(text):
    """Parse pasted lines with the text importer, via a temporary file.

    import_odds.parse reads a path rather than a string; rather than duplicate
    its two format branches here - where the copy would drift - the paste is
    written out and handed to the same function the command line uses.
    """
    import import_odds as io_mod
    tmp = Path(tempfile.gettempdir()) / f"pl-odds-paste-{secrets.token_hex(8)}.txt"
    try:
        tmp.write_text(text, encoding="utf-8")
        return io_mod.parse(str(tmp))
    finally:
        tmp.unlink(missing_ok=True)


# -- volleyball: correct scores and set handicaps (the vb tracker on the admin's
# PC, C:\Users\kenny\vb\tracker). Twice a day it reads OddsPortal's Czech
# bookmaker prices, logs a tip when a price beats the historical fair odds by 8%,
# settles past tips with the closing price, and push_db.py mirrors it all into
# vb.tip. Paper trading: nothing here is recomputed or bet.

# The strict rule, fixed on 20 Dec 2026 after the first 50 settled tips: the price
# stands at least 10% above every other Czech bookmaker AND the model's edge is at
# least 12%. It was chosen by looking at those tips, so only tips logged after
# VB_STRICT_FROM count as its test; the older ones show the label for reference.
VB_STRICT_GAP, VB_STRICT_EDGE = 0.10, 0.12
VB_STRICT_FROM = datetime(2026, 12, 20, 17, 0, tzinfo=timezone.utc)
VB_SISTER_BOOKS = {"Chance.cz": {"Chance.cz", "Tipsport.cz"},
                   "Tipsport.cz": {"Chance.cz", "Tipsport.cz"}}

VOLLEYBALL_BOOKS = {"iFortuna.cz": "Fortuna", "Tipsport.cz": "Tipsport",
                    "Chance.cz": "Chance", "Betano.cz": "Betano",
                    "Sazka": "SazkaBet"}


@app.route("/volleyball")
def volleyball():
    """The volleyball tips still open, under the record's totals."""
    return _volleyball_page("tips")


@app.route("/volleyball/results")
def volleyball_results():
    """The settled volleyball tips."""
    return _volleyball_page("results")


def _volleyball_bet(r):
    """The tip in plain words: who wins by what. CS selections and AH lines are
    stored from the home side's view, as OddsPortal lists them."""
    home, _sep, away = r["match"].partition(" - ")
    if r["market"] == "CS":
        h, a = (int(x) for x in r["sel"].split(":"))
        return f"{home} {h}:{a}" if h > a else f"{away} {a}:{h}"
    side, line = r["sel"].split(" ")
    team = home if side == "home" else away
    return f"{team} {float(line):+.1f}"


def _volleyball_side(r):
    """'fav' when the tip backs the match-winner favourite, 'dog' when it backs the
    underdog, '' when the match price is missing (p_home: home's fair chance)."""
    if r.get("p_home") is None:
        return ""
    if r["market"] == "CS":
        h, a = (int(x) for x in r["sel"].split(":"))
        home = h > a
    else:
        home = r["sel"].startswith("home")
    return "fav" if home == (float(r["p_home"]) >= 0.5) else "dog"


def _volleyball_gap(r):
    """How far the tip's price stands above the best OTHER Czech bookmaker on the
    same bet (0.12 = 12% higher); None when no other bookmaker's price was read.
    Chance and Tipsport are one company and always quote alike, so each is left
    out when the other has the tip: a line only they price counts as "no other
    bookmaker", not as 0% gap (fixed 21 Dec 2026)."""
    own = VB_SISTER_BOOKS.get(r["book"], {r["book"]})
    others = [float(p) for b, p in (r.get("all_books") or []) if b not in own and p]
    if not r["book"] or not others:
        return None
    return r["o"] / max(others) - 1


def _volleyball_page(view):
    import model as m
    if not one("SELECT to_regclass('vb.tip') AS t")["t"]:
        rows = []
    else:
        rows = query("""
            SELECT t.*, t.price::float AS o, t.fair::float AS f, t.p::float AS pr, t.ev::float AS e,
                   t.pnl::float AS pl, t.close_same::float AS cs, t.clv_same::float AS clv
              FROM vb.tip t ORDER BY t.kickoff DESC, t.match, t.key""")
    now = datetime.now(timezone.utc)
    upcoming, settled, void = [], [], []
    for r in rows:
        r = dict(r)
        r["bet"] = _volleyball_bet(r)
        r["mkt"] = "cs" if r["market"] == "CS" else "ah"
        r["bk"] = VOLLEYBALL_BOOKS.get(r["book"], r["book"])
        r["href"] = ("https://www.oddsportal.com" + r["url"]) if r["url"] else None
        r["side"] = _volleyball_side(r)
        r["gap"] = _volleyball_gap(r)
        r["gb"] = "one" if r["gap"] is None else ("out" if r["gap"] >= 0.10 else "in")
        strict = (r["gap"] is not None and r["gap"] >= VB_STRICT_GAP
                  and (r["e"] or 0) >= VB_STRICT_EDGE)
        r["st"] = ("new" if r["created"] >= VB_STRICT_FROM else "old") if strict else "no"
        if r["status"] == "void":
            void.append(r)
        elif r["status"] == "settled":
            settled.append(r)
        else:
            r["started"] = r["kickoff"] <= now
            upcoming.append(r)
    upcoming.sort(key=lambda r: (r["kickoff"], r["match"], r["key"]))
    # The main tip of a match: the one with the largest edge (then the higher price).
    # Several tips on one match are one view of it, so the record can be read one bet
    # per match by keeping only these.
    best = {}
    for r in upcoming + settled:
        k = (r["e"] or 0, r["o"])
        if r["event_id"] not in best or k > best[r["event_id"]][0]:
            best[r["event_id"]] = (k, r["key"])
    per = {}
    for r in upcoming + settled:
        per[r["event_id"]] = per.get(r["event_id"], 0) + 1
    for r in upcoming + settled:
        r["main"] = best[r["event_id"]][1] == r["key"]
        r["many"] = per[r["event_id"]] > 1
    n = len(settled)
    pnl = sum(r["pl"] for r in settled)
    clvs = [r["clv"] for r in settled if r["clv"] is not None]
    totals = {"bets": n, "won": sum(1 for r in settled if r["won"]), "pnl": pnl,
              "roi": pnl / n if n else None, "open": len(upcoming),
              "clv": sum(clvs) / len(clvs) if clvs else None, "clv_n": len(clvs),
              "beat": sum(1 for c in clvs if c > 0) / len(clvs) if clvs else None}
    call = m.verdict([(bool(r["won"]), r["o"]) for r in settled])
    leagues = sorted({r["league"] for r in settled if r["league"]})
    bookmakers = sorted({r["bk"] for r in settled if r["bk"]})
    return render_template("volleyball.html", view=view, upcoming=upcoming, settled=settled,
                           void=void, totals=totals, verdict=call, leagues=leagues,
                           bookmakers=bookmakers)


# -- hockey: NHL player points after line changes (the hokej project on the admin's
# PC, github.com/kennybaer11/hokej). Its watcher follows reported lines all day; when
# a player's role moves, it compares the model with Czech bookmakers' prices, logs a
# paper pick and settles it after the game with the same bookmaker's closing price.
# nhlmodel/publish.py mirrors it into hockey.tip. Paper trading: nothing is bet here.

HOCKEY_BOOKS = {"sazka": "SazkaBet", "fortuna": "Fortuna", "betano": "Betano", "chance": "Chance"}


@app.route("/hockey")
def hockey():
    """The hockey paper picks still open, under the record's totals."""
    return _hockey_page("tips")


@app.route("/hockey/results")
def hockey_results():
    """The settled hockey paper picks."""
    return _hockey_page("results")


def _hockey_page(view):
    import model as m
    if not one("SELECT to_regclass('hockey.tip') AS t")["t"]:
        rows = []
    else:
        rows = query("""
            SELECT t.*, t.price::float AS o, t.p_model::float AS pr, t.ev::float AS e, t.line::float AS ln,
                   t.pnl::float AS pl, t.close_price::float AS cp, t.clv::float AS c
              FROM hockey.tip t ORDER BY t.kickoff DESC, t.team, t.player""")
    now = datetime.now(timezone.utc)
    upcoming, settled, void = [], [], []
    for r in rows:
        r = dict(r)
        r["mkt"] = (("1plus" if r["ln"] < 1 else "2plus" if r["ln"] < 2 else "3plus") if r["side"] == "over"
                    else "none" if r["ln"] < 1 else "max1" if r["ln"] < 2 else "max2")
        r["bk"] = HOCKEY_BOOKS.get(r["book"], r["book"])
        r["fair"] = 1 / r["pr"] if r["pr"] else None
        if r["status"] == "void":
            void.append(r)
        elif r["status"] == "settled":
            settled.append(r)
        else:
            r["started"] = r["kickoff"] <= now
            upcoming.append(r)
    upcoming.sort(key=lambda r: (r["kickoff"], r["team"], r["player"]))
    n = len(settled)
    pnl = sum(r["pl"] for r in settled)
    clvs = [r["c"] for r in settled if r["c"] is not None]
    totals = {"bets": n, "won": sum(1 for r in settled if r["won"]), "pnl": pnl,
              "roi": pnl / n if n else None, "open": len(upcoming),
              "clv": sum(clvs) / len(clvs) if clvs else None, "clv_n": len(clvs),
              "beat": sum(1 for c in clvs if c > 0) / len(clvs) if clvs else None}
    call = m.verdict([(bool(r["won"]), r["o"]) for r in settled])
    mine = None
    if session.get("admin"):
        done = [r for r in settled if r["placed"]]
        mine = {"settled": len(done), "won": sum(1 for r in done if r["won"]),
                "pnl": sum(r["pl"] for r in done),
                "open": sum(1 for r in upcoming if r["placed"]),
                "void": sum(1 for r in void if r["placed"])}
    return render_template("hockey.html", view=view, upcoming=upcoming, settled=settled,
                           void=void, totals=totals, verdict=call, mine=mine, user=session.get("admin"))


# Goalie pulls at three down, European leagues, NHL and AHL: nhlmodel/pulls.py replaces both tables
# once a day (hockey.pull = one row per situation, hockey.pull_team = the coach now and the chance).
HOCKEY_LEAGUES = {"fi": ("Liiga", "Finland"), "me": ("Mestis", "Finland"), "de": ("DEL", "Germany"), "d2": ("DEL2", "Germany"), "ch": ("National League", "Switzerland"),
                  "at": ("ICE Hockey League", "Austria"), "se": ("SHL", "Sweden"),
                  "sa": ("HockeyAllsvenskan", "Sweden"),
                  "uk": ("Elite League", "United Kingdom"), "fr": ("Ligue Magnus", "France"),
                  "dk": ("Metal Ligaen", "Denmark"), "cz": ("Extraliga", "Czechia"),
                  "nh": ("NHL", "North America"), "ah": ("AHL", "North America"),
                  "sp": ("Spengler Cup", "Switzerland")}  # only its games; the teams keep the figures of their league


def _pull_teams(items):
    """(league, team) -> item; a team at the Spengler Cup is found under its own league's figures."""
    return {**{("sp", t["team"]): t for t in items}, **{(t["league"], t["team"]): t for t in items}}


def _hockey_today():
    return datetime.now(ZoneInfo("Europe/Prague")).date()


def _pull_day(g, now=None):
    """The day a game is listed under. In North America they play after midnight in Prague: such a night belongs to the
    evening before, and stays "today" until the morning."""
    now = now or datetime.now(ZoneInfo("Europe/Prague")).replace(tzinfo=None)
    if g["league"] not in ("nh", "ah"):
        return g["start"].date()
    night = timedelta(hours=8)
    return now.date() + ((g["start"] - night).date() - (now - night).date())


def _goal_after_pull(rows):
    """The goalie is out with about 5, 4, 3 minutes left (half a minute either way): does anybody score?"""
    out = []
    for m in (5, 4, 3):
        x = [r for r in rows if r["pulled"] and 60 * m - 30 <= 3600 - r["at"] < 60 * m + 30]
        out.append({"min": m, "n": len(x), "goal": sum(r["first"] is not None for r in x),
                    "own": sum(r["gf"] > 0 for r in x), "opp": sum(r["ga"] > 0 for r in x)})
    return out


def _pull_live(teams, out):
    """The games being played now (hockey.pull_live, one row that nhlmodel/pulllive.py rewrites every 20 seconds), with
    the chances for a team that is three down in the third period. None when the reader is not running."""
    if not one("SELECT to_regclass('hockey.pull_live') AS a")["a"]:
        return None
    row = one("SELECT at, games FROM hockey.pull_live")
    if not row or (datetime.now(timezone.utc) - row["at"]).total_seconds() > 300:
        return None
    by_team = _pull_teams(teams)
    goal = {o["min"]: o["goal"] / o["n"] for o in out if o["goal"]}
    games = []
    for g in row["games"]:
        g = dict(g, start=datetime.fromisoformat(g["start"]), left=max(0, 3600 - g["clock"]), pull=None, goal=None)
        behind = "h" if g["h"] < g["a"] else "a" if g["a"] < g["h"] else None
        g["behind"] = behind
        g["alert"] = abs(g["h"] - g["a"]) == 3 and g["phase"] == "play" and g["clock"] >= 2400
        if g["alert"]:
            # the figures exist for 5, 4 and 3 minutes left; earlier the general chance holds, later there is none
            m = min(5, max(3, int(g["left"] / 60 + 0.5))) if 150 <= g["left"] < 330 else None
            t = by_team.get((g["league"], g["home" if behind == "h" else "away"]))
            if t and not g["net"]:
                p = t.get(f"pull{m}") if m else t["p"] if g["left"] >= 330 else None
                g["pull"] = None if p is None else float(p)
            g["goal"] = goal.get(m)
        # his pulls while they were behind; the running one is shown on its own
        g["pulled"] = [a for a, b in g["pulls"][behind] if a != g["net_at"]] if behind else []
        games.append(g)
    games.sort(key=lambda g: (not g["net"], not g["alert"], g["phase"] == "end", -g["clock"], g["start"]))
    return {"at": row["at"].astimezone(ZoneInfo("Europe/Prague")), "games": games}


@app.route("/hockey/pulls/live")
def hockey_pulls_live():
    """Only the live box; the page asks for it again and again."""
    ready = one("SELECT to_regclass('hockey.pull') AS a, to_regclass('hockey.pull_team') AS b")
    live = None
    if ready["a"] and ready["b"]:
        live = _pull_live([dict(r) for r in query("SELECT *, chance::float AS p FROM hockey.pull_team")],
                          _goal_after_pull(query("SELECT * FROM hockey.pull WHERE pulled AND NOT late")))
    r = make_response(render_template("_pull_live.html", live=live, names=HOCKEY_LEAGUES))
    r.headers["Cache-Control"] = "no-store"
    return r


# one table per address: together they were 16,000 elements, too heavy for a phone
PULL_VIEWS = (("today", "Today"), ("teams", "Teams"), ("chances", "Chance next time"), ("coaches", "Coaches"),
              ("log", "Every situation"), ("leagues", "Leagues"))


@app.route("/hockey/pulls", defaults={"view": "today"})
@app.route("/hockey/pulls/<any(teams,chances,coaches,log,leagues):view>")
def hockey_pulls(view):
    """Which teams empty the net when they trail by three, when, and what happened next."""
    ready = one("""SELECT to_regclass('hockey.pull') AS a, to_regclass('hockey.pull_team') AS b,
                          to_regclass('hockey.pull_game') AS game, to_regclass('hockey.pull_clock') AS clock,
                          to_regclass('hockey.pull_coach') AS coach, to_regclass('hockey.pull_proven') AS proven""")
    rows = teams = []
    if ready["a"] and ready["b"]:
        rows = [dict(r) for r in query("SELECT * FROM hockey.pull ORDER BY day DESC, league, team")]
        teams = [dict(r) for r in query("""SELECT *, chance::float AS p FROM hockey.pull_team
                                            ORDER BY chance DESC, n DESC, team""")]
    clean = [r for r in rows if not r["late"]]
    # "new": he took over after the team's last pull, so that pull was another coach's decision
    last_pull = {}
    for r in clean:  # newest first
        if r["pulled"]:
            last_pull.setdefault((r["league"], r["team"]), r)
    for t in teams:
        r = last_pull.get((t["league"], t["team"]))
        t["new"] = r if r and t["since"] and r["day"] < t["since"] else None

    def total(x):
        p = [r for r in x if r["pulled"]]
        ats = sorted(r["at"] for r in p)
        return {"n": len(x), "k": len(p), "rate": len(p) / len(x) if x else None,
                **{h: sum(r["how"] == h for r in p) for h in ("pp", "ev", "sh")},
                "at": ats[len(ats) // 2] if ats else None, "first_at": ats[0] if ats else None,
                "scored": sum(r["first"] == "for" for r in p), "conceded": sum(r["first"] == "against" for r in p),
                "nothing": sum(r["first"] is None for r in p)}

    games = {t["league"]: t["games"] for t in teams}
    leagues = [{"code": c, "name": n, "country": country, "games": games.get(c, 0),
                **total([r for r in clean if r["league"] == c])}
               for c, (n, country) in HOCKEY_LEAGUES.items() if any(r["league"] == c for r in clean)]
    # every current team, whoever coached it (this season; in autumn hokej adds the last one)
    stats = []
    for t in teams:
        mine = [r for r in clean if (r["league"], r["team"]) == (t["league"], t["team"])]
        now = [r for r in mine if r["season"] == max(x["season"] for x in rows)]
        stats.append({"team": t["team"], "league": t["league"], **total(mine),
                      "n_now": len(now), "k_now": sum(r["pulled"] for r in now),
                      "last": mine[:5][::-1]})  # the rows come newest first; drawn oldest to newest
    stats.sort(key=lambda t: (-t["k"], t["n"], t["team"]))
    # who plays today and tomorrow in Prague; the teams that pull most come first
    today, next_day, playing = _hockey_today(), None, []
    days = [today, today + timedelta(1)]
    if view == "today" and ready["game"]:
        coming = [dict(g) for g in query("""SELECT league, home, away, start AT TIME ZONE 'Europe/Prague' AS start
                                             FROM hockey.pull_game ORDER BY start""")]
        for g in coming:
            g["day"] = _pull_day(g)
        next_day = min((g["day"] for g in coming if g["day"] >= today), default=None)
        by_team, records = _pull_teams(teams), _pull_teams(stats)
        for g in coming:
            if g["day"] in days:
                for team, opp, home in ((g["home"], g["away"], True), (g["away"], g["home"], False)):
                    k = (g["league"], team)
                    if k in by_team:
                        playing.append({"start": g["start"], "day": g["day"], "opp": opp, "home": home,
                                        "now": by_team[k], **records[k], "league": g["league"]})
        playing.sort(key=lambda t: (-1 if t["rate"] is None else t["rate"], t["now"]["p"], t["n"]), reverse=True)
    out = _goal_after_pull(clean) if view == "today" else []
    # three down with 5, 4, 3 minutes left: how often they pulled and somebody scored after that
    clock = {}
    if view == "leagues" and ready["clock"]:
        for r in query("SELECT * FROM hockey.pull_clock"):
            clock.setdefault(r["league"], {})[r["minutes"]] = dict(r)
    # Slovakia: only pulls proven by a goal into the empty net, a minimum, so apart from all the rates
    proven, proven_info = [], None
    if view == "leagues" and ready["proven"]:
        proven_info = one("SELECT * FROM hockey.pull_proven_info")
        by = {}
        for r in query("SELECT * FROM hockey.pull_proven ORDER BY day DESC, team"):
            t = by.setdefault(r["team"], {"team": r["team"], "n": 0, "k": 0, "unclear": 0, "pulls": []})
            t["n"] += 1
            t["k"] += r["proven"]
            t["unclear"] += r["unclear"]
            if r["proven"]:
                t["pulls"].append(dict(r))
        proven = sorted(by.values(), key=lambda t: (-t["k"], -t["unclear"], t["n"], t["team"]))
    # every coach's own record, at whatever club: what to expect when he arrives somewhere
    coaches, this = {}, max((r["season"] for r in rows), default=0)
    if view in ("chances", "coaches") and ready["coach"]:
        def person(name):
            return coaches.setdefault(name, {"coach": name, "clubs": [], "games": 0, "n": 0, "k": 0, "pp": 0, "ats": [],
                                             "scored": 0, "conceded": 0, "now": None, "this": [0, 0], "before": [0, 0]})
        for r in query("SELECT * FROM hockey.pull_coach ORDER BY season DESC, last_day DESC"):
            c = person(r["coach"])
            c["clubs"].append(dict(r))
            for k in ("games", "n", "k", "pp", "scored", "conceded"):
                c[k] += r[k]
            c["ats"] = sorted(c["ats"] + r["ats"])
            part = c["this" if r["season"] == this else "before"]
            part[0] += r["k"]
            part[1] += r["n"]
        for t in teams:
            if t["coach"]:
                c = person(t["coach"])
                c["now"], t["person"] = t, c
        for c in coaches.values():
            c["at"] = c["ats"][len(c["ats"]) // 2] if c["ats"] else None
            c["moved"] = bool(c["now"]) and any((x["league"], x["team"]) != (c["now"]["league"], c["now"]["team"])
                                                for x in c["clubs"])
    coaches = sorted(coaches.values(), key=lambda c: (-c["k"], c["n"], c["coach"]))
    return render_template("hockey_pulls.html", rows=clean, clock=clock, coaches=coaches, out=out, proven=proven, proven_info=proven_info, live=_pull_live(teams, out) if view == "today" else None, view=view,
                           views=PULL_VIEWS, team=request.args.get("team", ""), playing=playing, days=days, next_day=next_day,
                           show_day=days[1] if next_day == days[1] else today, teams=teams, stats=stats, leagues=leagues, totals=total(clean),
                           names=HOCKEY_LEAGUES, late=len(rows) - len(clean),
                           data_start=f"{max((r["season"] for r in rows), default=1) - 1}-10-01",
                           seasons=sorted({r["season"] for r in rows}),
                           updated=max((t["updated"] for t in teams), default=None))


@app.template_filter("mmss")
def _mmss(value):
    """Seconds of play as 57:12."""
    return "-" if value is None else "%d:%02d" % divmod(int(value), 60)


@app.route("/hockey/placed", methods=["POST"])
@members_only
def hockey_placed():
    """Tick or untick a hockey paper pick as a bet the admin placed. The twin of
    basketball_placed: JSON only, refused from another site's Origin. The hokej
    publisher never writes `placed`, so a tick survives its upserts."""
    origin = request.headers.get("Origin")
    if origin and origin.split("://", 1)[-1] != request.host:
        abort(403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "key" not in data:
        abort(400)
    placed = bool(data.get("placed"))
    conn = db()
    with conn.cursor() as cur:
        cur.execute("""UPDATE hockey.tip SET placed = %s, placed_at = CASE WHEN %s THEN now() END
                        WHERE key = %s""", (placed, placed, str(data["key"])))
        n = cur.rowcount
    conn.commit()
    if n != 1:
        abort(404)
    return {"placed": placed}


# -- trade: stock and crypto setups and the trade journal (the trade project,
# github.com/kennybaer11/trade). Its publish.py writes trade.scan every hour;
# the journal is trade.journal, written here and by its journal.py. Admin only:
# every page and form is members_only, so on the server it needs the login.

TRADE_INTERVALS = {"1d": "Daily"}  # trades held days to weeks; hourly was dropped
TRADE_SETUPS = ("pullback", "breakout", "breakdown", "ema-cross", "macd-cross",
                "squeeze", "oversold-bounce", "golden-cross", "other")
TRADE_VENUES = {"kraken": "Kraken Pro", "other": "Other"}


def _trade_ready():
    return bool(one("SELECT to_regclass('trade.journal') AS t")["t"])


def _trade_name(ticker):
    """BTC-USD -> BTC, SUI20947-USD -> SUI, EURUSD=X -> EUR/USD; stocks unchanged."""
    if ticker.endswith("=X"):
        return f"{ticker[:3]}/{ticker[3:6]}"
    return ticker[:-4].rstrip("0123456789") if ticker.endswith("-USD") else ticker


def _trade_kind(ticker):
    return "fx" if ticker.endswith("=X") else "crypto" if ticker.endswith("-USD") else "stock"


def _trade_eur(r):
    """Scans store Yahoo's USD prices with the EUR per USD rate of the moment;
    show euros, the Kraken account's currency. r["eur"] says whether it worked
    (a scan from before the rate was recorded stays in dollars). r["usd"] keeps
    the dollar prices, shown alongside."""
    r = dict(r)
    fx = r.get("eur_per_usd")
    r["usd"] = None
    if _trade_kind(r["ticker"]) == "fx":
        r["eur"] = True  # a currency pair is shown as its exchange rate
        return r
    if fx:
        r["usd"] = {k: r.get(k) for k in ("price", "stop", "target")}
        for k in ("price", "stop", "target"):
            if r.get(k) is not None:
                r[k] = r[k] * fx
    r["eur"] = bool(fx)
    return r


def _trade_prices():
    """The freshest scanned price of each ticker, in euros, from whichever bar size ran last."""
    rows = query("""SELECT DISTINCT ON (ticker) * FROM trade.scan
                     WHERE price IS NOT NULL ORDER BY ticker, scanned_at DESC""")
    return {r["ticker"]: _trade_eur(r) for r in rows}


def _trade_result(t, price):
    """P&L and R of a trade closed - or marked - at price, after its fees."""
    d = -1 if t["side"] == "short" else 1
    gross = (price - t["entry"]) * d
    risk = abs(t["entry"] - t["stop"])
    pnl = gross * t["size"] - (t["fees"] or 0)
    r = (gross - (t["fees"] or 0) / t["size"]) / risk if risk else 0.0
    return pnl, r


def _trade_stats(closed):
    n = len(closed)
    pnls = [t["pnl"] for t in closed]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    eq = peak = dd = 0.0
    for p in pnls:
        eq += p
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {"trades": n, "won": len(wins), "win_rate": len(wins) / n if n else None,
            "pnl": sum(pnls), "avg_r": sum(t["r_multiple"] for t in closed) / n if n else None,
            "profit_factor": (sum(wins) / -sum(losses)) if losses and sum(losses) else None,
            "max_dd": dd}


@app.route("/trade")
@members_only
def trade():
    """The latest scan: every ticker on the watchlist, its trend, momentum and
    the setups it shows, best long first."""
    tf = request.args.get("tf") if request.args.get("tf") in TRADE_INTERVALS else "1d"
    rows, open_trades, scanned = [], [], None
    ready = _trade_ready()
    if ready:
        rows = [_trade_eur(r) for r in query("""SELECT * FROM trade.scan WHERE interval = %s
                                                ORDER BY error IS NOT NULL, score DESC, ticker""", (tf,))]
        for r in rows:
            r["name"] = _trade_name(r["ticker"])
            r["kind"] = _trade_kind(r["ticker"])
        scanned = max((r["scanned_at"] for r in rows), default=None)
        open_trades = _trade_open()
    priced = [r for r in rows if r["price"] is not None and r["kind"] != "fx"]
    eur = bool(priced) and all(r["eur"] for r in priced)
    fx = priced[0]["eur_per_usd"] if eur else None
    return render_template("trade.html", tf=tf, intervals=TRADE_INTERVALS, rows=rows,
                           open_trades=open_trades, scanned=scanned, ready=ready, eur=eur, fx=fx)


def _trade_open():
    prices = _trade_prices()
    out = []
    for t in query("SELECT * FROM trade.journal WHERE status = 'open' ORDER BY open_date, id"):
        t = dict(t)
        t["name"] = _trade_name(t["ticker"])
        px = prices.get(t["ticker"])
        t["now"] = px["price"] if px else None
        t["now_usd"] = px["usd"]["price"] if px and px["usd"] else None
        t["now_at"] = px["scanned_at"] if px else None
        if t["now"] is not None:
            t["pnl_now"], t["r_now"] = _trade_result(t, t["now"])
            long_ = t["side"] == "long"
            t["hit_stop"] = t["now"] <= t["stop"] if long_ else t["now"] >= t["stop"]
            t["hit_target"] = t["target"] is not None and (t["now"] >= t["target"] if long_ else t["now"] <= t["target"])
        out.append(t)
    return out


@app.route("/trade/journal")
@members_only
def trade_journal():
    """The trades taken: open ones marked to the latest scan, closed ones with
    their R, and the record by setup. A form opens a new one, pre-filled when
    arriving from a signal on /trade."""
    if not _trade_ready():
        return render_template("trade_journal.html", ready=False)
    closed = [dict(t) for t in query("""SELECT * FROM trade.journal WHERE status = 'closed'
                                         ORDER BY close_date DESC, id DESC""")]
    for t in closed:
        t["name"] = _trade_name(t["ticker"])
    chrono = list(reversed(closed))
    by_setup = {}
    for t in chrono:
        by_setup.setdefault(t["setup"], []).append(t)
    setups = sorted(((k, _trade_stats(v)) for k, v in by_setup.items()), key=lambda kv: -kv[1]["pnl"])
    equity, eq = [], 0.0
    for t in chrono:
        eq += t["pnl"]
        equity.append(eq)
    # Pre-fill from a signal: /trade/journal?ticker=SOL-USD&tf=1h
    pre = {"ticker": (request.args.get("ticker") or "").upper()[:20], "tf": request.args.get("tf", "1d")}
    if pre["ticker"]:
        s = one("SELECT * FROM trade.scan WHERE ticker = %s AND interval = %s", (pre["ticker"], pre["tf"]))
        if s and s["price"]:
            s = _trade_eur(s)
            pre.update(entry=s["price"], stop=s["stop"], target=s["target"],
                       side="short" if s["bias"] == "Short / avoid" else "long")
    return render_template("trade_journal.html", ready=True, open_trades=_trade_open(), closed=closed,
                           stats=_trade_stats(chrono), setups=setups, equity=equity, pre=pre,
                           setup_names=TRADE_SETUPS, venues=TRADE_VENUES, intervals=TRADE_INTERVALS,
                           err=request.args.get("err"), today=datetime.now(timezone.utc).date())


def _trade_form_guard():
    """Forms post from this site only: the session cookie is SameSite=Lax, and
    an Origin from elsewhere is refused outright."""
    origin = request.headers.get("Origin")
    if origin and origin.split("://", 1)[-1] != request.host:
        abort(403)


def _trade_back(err=None):
    return redirect(url_for("trade_journal", err=err) if err else url_for("trade_journal"))


def _form_float(name, required=True):
    raw = (request.form.get(name) or "").strip().replace(",", ".")
    if not raw:
        if required:
            raise ValueError(name)
        return None
    try:
        v = float(raw)
    except ValueError:
        raise ValueError(name)
    if not v == v or v < 0:   # NaN or negative
        raise ValueError(name)
    return v


def _form_date(name):
    raw = (request.form.get(name) or "").strip()
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date() if raw else datetime.now(timezone.utc).date()
    except ValueError:
        raise ValueError(name)


@app.route("/trade/open", methods=["POST"])
@members_only
def trade_open():
    _trade_form_guard()
    f = request.form
    try:
        entry, stop = _form_float("entry"), _form_float("stop")
        target, size = _form_float("target", required=False), _form_float("size")
        fees = _form_float("fees", required=False) or 0.0
        opened = _form_date("open_date")
    except ValueError as e:
        return _trade_back(_("Check the field: %(f)s") % {"f": e})
    ticker = re.sub(r"[^A-Z0-9.\-]", "", (f.get("ticker") or "").upper())[:20]
    side = "short" if f.get("side") == "short" else "long"
    if not ticker or not entry or not size or not stop:
        return _trade_back(_("Ticker, entry, stop and size are required."))
    if (side == "long" and stop >= entry) or (side == "short" and stop <= entry):
        return _trade_back(_("The stop is on the wrong side of the entry."))
    setup = f.get("setup") if f.get("setup") in TRADE_SETUPS else "other"
    tf = f.get("timeframe") if f.get("timeframe") in TRADE_INTERVALS else "1d"
    venue = f.get("venue") if f.get("venue") in TRADE_VENUES else "other"
    conn = db()
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO trade.journal (ticker, side, setup, timeframe, venue, open_date,
                                                  entry, stop, target, size, fees, notes)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (ticker, side, setup, tf, venue, opened, entry, stop, target, size, fees,
                     (f.get("notes") or "")[:500]))
    conn.commit()
    return _trade_back()


@app.route("/trade/close/<int:trade_id>", methods=["POST"])
@members_only
def trade_close(trade_id):
    _trade_form_guard()
    try:
        exit_price = _form_float("exit")
        fees = _form_float("fees", required=False) or 0.0
        closed_on = _form_date("close_date")
    except ValueError as e:
        return _trade_back(_("Check the field: %(f)s") % {"f": e})
    t = one("SELECT * FROM trade.journal WHERE id = %s AND status = 'open'", (trade_id,))
    if not t or not exit_price:
        return _trade_back(_("No open trade with that number."))
    t = dict(t)
    t["fees"] = (t["fees"] or 0) + fees
    pnl, r = _trade_result(t, exit_price)
    note = (request.form.get("notes") or "").strip()[:500]
    conn = db()
    with conn.cursor() as cur:
        cur.execute("""UPDATE trade.journal SET status = 'closed', exit = %s, close_date = %s, fees = %s,
                              pnl = %s, r_multiple = %s, updated_at = now(),
                              notes = CASE WHEN %s = '' THEN notes WHEN notes = '' THEN %s ELSE notes || ' | ' || %s END
                        WHERE id = %s AND status = 'open'""",
                    (exit_price, closed_on, t["fees"], round(pnl, 2), round(r, 2), note, note, note, trade_id))
    conn.commit()
    return _trade_back()


@app.route("/trade/delete/<int:trade_id>", methods=["POST"])
@members_only
def trade_delete(trade_id):
    """Remove a trade entered by mistake."""
    _trade_form_guard()
    conn = db()
    with conn.cursor() as cur:
        cur.execute("DELETE FROM trade.journal WHERE id = %s", (trade_id,))
    conn.commit()
    return _trade_back()


def _staged_path(token):
    """Where an uploaded sheet waits between preview and commit.

    The token is generated here, never taken from the request, so a crafted
    value cannot point this at another file.
    """
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(token))[:40]
    staging = Path(tempfile.gettempdir()) / "pl-odds-staging"
    staging.mkdir(exist_ok=True)
    return staging / f"{safe}.upload"


def db_handle():
    """A Database wrapper around this request's connection, for the upserts."""
    import db as db_mod
    handle = db_mod.Database.__new__(db_mod.Database)
    handle.conn = db()
    handle.dsn = os.getenv("DATABASE_URL")
    return handle


# On the server (DEPLOYED is set only in the web service's unit, not for the
# cron jobs that also import this module) load every league's data as soon as
# a worker starts.
if DEPLOYED:
    warm_caches()


if __name__ == "__main__":
    app.run(debug=True, port=5000)
