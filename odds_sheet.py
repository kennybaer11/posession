"""Read possession lines out of a spreadsheet.

Accepts .xlsx / .xlsm (openpyxl) and .csv / .tsv / .txt, and produces the same
row shape `import_odds.parse` does, so everything downstream is shared.

Columns are found BY HEADER, not by position. A spreadsheet gets reordered,
gets a column inserted, gets exported in Czech - and a positional reader
silently reads the wrong field, which for odds means recording the opposite
bet. Matching on the header name fails loudly instead, and accepts both
languages because that is what the source site produces.
"""

import csv
import io
import re
from datetime import date, datetime

# header text (lowercased, stripped) -> field. Czech first, since that is what
# chance.cz exports; English alternatives for a hand-built sheet.
HEADERS = {
    "date": ("day", "date", "den", "datum", "datum zápasu"),
    "match": ("match", "zápas", "zapas", "utkání", "utkani"),
    "bet": ("bet", "sázka", "sazka", "trh", "market"),
    # Whose possession the line is about.
    "team": ("team", "tým", "tym", "whose", "side"),
    # The two clubs, when they are in separate columns rather than one "Match"
    # cell. A sheet may label them home/away, or simply repeat "club" twice -
    # which is what the text format documents, so it is what people build.
    "club": ("club", "klub", "home", "away", "domácí", "domaci", "hosté", "hoste"),
    "line": ("line", "hranice", "limit", "čára", "cara"),
    "under": ("under", "méně", "mene", "under odd", "kurz méně", "kurz mene"),
    "over": ("over", "více", "vice", "over odd", "kurz více", "kurz vice"),
}


def _norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _num(value):
    """Accept 1,94 and 1.94, and pull a number out of '54,5 a více'."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = re.search(r"\d+(?:[.,]\d+)?", str(value))
    return float(m.group(0).replace(",", ".")) if m else None


def _date(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    text = str(value or "").strip()
    m = re.match(r"(\d{1,2})[./](\d{1,2})[./](\d{4})", text)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    return m.group(0) if m else text


def _map_headers(row):
    """Which columns might hold which field. Returns {field: [indices]}.

    Lists, not single indices, because chance.cz gives each side TWO columns:
    "Mene" holds the line as prose ("Mene nez 55,5") and "Under odd" holds the
    price. Both legitimately answer to "under", so the header cannot settle it
    alone - taking the first match silently loses every price. Which is which
    is decided from the data in _pick_price.
    """
    found = {}
    for i, cell in enumerate(row):
        name = _norm(cell)
        if not name:
            continue
        for field, aliases in HEADERS.items():
            if any(name == a or name.startswith(a) for a in aliases):
                found.setdefault(field, []).append(i)
                break
    return found


_TAGGED = re.compile(r"(?i)^\s*([ou])[:=]?\s*(\d+(?:[.,]\d+)?)\s*$")


def _is_bare_number(value):
    """Is this cell a price rather than prose?

    A price is a number, optionally tagged O1.84 / U1.94 the way the text
    format allows. A line arrives wrapped in words ("Mene nez 54,5").
    """
    if isinstance(value, (int, float)):
        return True
    if value is None:
        return False
    text = str(value).strip()
    return bool(re.fullmatch(r"\d+(?:[.,]\d+)?", text) or _TAGGED.match(text))


def _tagged_price(value):
    """(side, price) for a tagged cell, else (None, price-or-None)."""
    if isinstance(value, (int, float)):
        return None, float(value)
    m = _TAGGED.match(str(value or ""))
    if m:
        return m.group(1).lower(), float(m.group(2).replace(",", "."))
    text = str(value or "").strip()
    if re.fullmatch(r"\d+(?:[.,]\d+)?", text):
        return None, float(text.replace(",", "."))
    return None, None


def _pick_price(grid, header_at, candidates):
    """Of several candidate columns for one side, which holds the odds.

    Decided by looking at the values rather than the header: the price column
    is bare numbers, the line column is text with a number buried in it. A
    header-only guess picks wrong on chance.cz's own export, and picking wrong
    means no price at all rather than an obvious error.
    """
    for i in candidates:
        values = [row[i] for row in grid[header_at + 1:header_at + 8]
                  if i < len(row) and row[i] not in (None, "")]
        if values and all(_is_bare_number(v) for v in values):
            return i
    return None


def _pick_line_source(grid, header_at, candidates, price_index):
    """The column carrying the line - whichever candidate is not the price."""
    for i in candidates:
        if i != price_index:
            return i
    return None


def _split_match(text):
    """'Arsenal - Chelsea' -> ('Arsenal', 'Chelsea')."""
    for sep in (" - ", " – ", " vs ", " v "):
        if sep in text:
            a, b = text.split(sep, 1)
            return a.strip(), b.strip()
    return None, None


def _team_from_bet(text, fallback):
    """Pull the club out of 'Procento drzeni mice Arsenal v zapasu'."""
    if not text:
        return fallback
    s = re.sub(r"(?i)^.*?(?:m[ií][cč]e|possession)\s+", "", str(text))
    s = re.sub(r"(?i)\s+v\s+z[aá]pas.*$", "", s).strip()
    return s or fallback


def _rows_from_grid(grid):
    """Turn a list-of-lists into parsed line dicts."""
    header_at, columns = None, {}
    for i, row in enumerate(grid[:10]):
        found = _map_headers(row)
        # A usable header row identifies a date plus some way of naming the
        # fixture - either one "Match" cell or two club columns.
        if "date" in found and (found.get("match") or len(found.get("club", [])) >= 2):
            header_at, columns = i, found
            break
    if header_at is None:
        raise ValueError(
            "No usable header row found in the first 10 rows. The sheet needs "
            "a date column plus either a 'Match' column holding "
            "'Arsenal - Chelsea', or two club columns (home and away).")

    under_cols = columns.get("under", [])
    over_cols = columns.get("over", [])
    under_price = _pick_price(grid, header_at, under_cols)
    over_price = _pick_price(grid, header_at, over_cols)
    under_text = _pick_line_source(grid, header_at, under_cols, under_price)
    over_text = _pick_line_source(grid, header_at, over_cols, over_price)
    line_col = (columns.get("line") or [None])[0]
    match_col = (columns.get("match") or [None])[0]
    club_cols = columns.get("club", [])
    team_col = (columns.get("team") or [None])[0]
    bet_col = (columns.get("bet") or [None])[0]

    def at(row, i):
        return row[i] if i is not None and i < len(row) else None

    out = []
    for n, row in enumerate(grid[header_at + 1:], start=header_at + 2):
        raw_date = at(row, (columns.get("date") or [None])[0])
        if raw_date in (None, ""):
            continue

        home = away = None
        if match_col is not None and at(row, match_col):
            home, away = _split_match(str(at(row, match_col)))
        elif len(club_cols) >= 2:
            home, away = at(row, club_cols[0]), at(row, club_cols[1])
        if not (home and away):
            continue

        team = at(row, team_col) if team_col is not None else None
        if not team:
            team = _team_from_bet(at(row, bet_col), home)

        line = _num(at(row, line_col))
        if line is None:
            line = _num(at(row, under_text))
        if line is None:
            line = _num(at(row, over_text))
        if line is None:
            continue

        # Read the prices, letting an O/U tag override which column they sat
        # in. A tagged cell says what it is, and that beats its position.
        over = under = None
        for idx in (over_price, under_price, over_text, under_text):
            if idx is None:
                continue
            side, price = _tagged_price(at(row, idx))
            if price is None:
                continue
            if side == "o":
                over = price
            elif side == "u":
                under = price
            elif idx == over_price:
                over = price
            elif idx == under_price:
                under = price

        out.append({
            "n": n,
            "date": _date(raw_date),
            "home": str(home).strip().replace(" ", ""),
            "away": str(away).strip().replace(" ", ""),
            "team": str(team).strip().replace(" ", ""),
            "line": line,
            "over": over,
            "under": under,
        })
    return out


# "Mene nez 54.5" then "1.84" arrive concatenated as "Mene nez 54.51.84",
# because innerText on the parent drops the boundary between the label and the
# price. They are separable because an odd always ends in exactly two
# decimals: anchoring on that leaves "54.5" as the line, and "511.85" splits
# to 51 / 1.85 rather than the 511 / .85 a greedy read would take.
# The label sits BEFORE the number on one side ("Mene nez 54.5") and
# BETWEEN the two on the other ("54.5 a vice" then the odd), so anything
# may separate them. The odd is pinned to the end at two decimals, which
# forces the split: "511.85" backtracks to 51 / 1.85 rather than 511 / .85.
_PRICE_RE = re.compile(
    r"(?P<line>\d+(?:[.,]\d+)?)\D*?(?P<odd>\d+[.,]\d{2})\s*$")
_TEAM_RE = re.compile(r"(?i)m[ií][cč]e\s+(?P<team>.+?)\s+v\s+z[aá]pas")
# The two sides in the market's full text. A possession line is two digits with
# at most one decimal (65.5, 55) and an odd one digit with two decimals (1.84),
# which is what separates "65.51.84" into 65.5 / 1.84 and "551.85" into 55 / 1.85.
_UNDER_TEXT_RE = re.compile(
    r"(?i)m[ée]n[ěe]\s*ne[žz]\s*(?P<line>\d{2}(?:[.,]\d)?)\s*(?P<odd>\d[.,]\d{2})")
_OVER_TEXT_RE = re.compile(
    r"(?i)(?P<line>\d{2}(?:[.,]\d)?)\s*a\s*v[ií]ce\s*(?P<odd>\d[.,]\d{2})")


def _start_url(row):
    """webscraper.io names this key differently depending on where you read it.

    The browser preview shows "web-scraper-start-url"; the API returns
    "web_scraper_start_url". Checking only one silently matched nothing.
    """
    for key in ("web-scraper-start-url", "web_scraper_start_url",
                "web-scraper-start-url-href", "url"):
        if row.get(key):
            return str(row[key])
    return ""


def _fold_market_text(rows):
    """Collapse the market_text sitemap layout into one row per match.

    That layout makes team and price selectors both `multiple`, so one match
    becomes four rows - two naming a club, two carrying a price, each with the
    others blank. The price rows are the useful ones: each states its own side
    ("Mene nez ..." under, "... a vice" over), so the sides cannot be
    transposed the way a positional read could transpose them.
    """
    if not any(r.get("prices") or r.get("market_text") for r in rows):
        return rows

    folded = {}
    for r in rows:
        price_text = " ".join(str(r.get("prices") or "").split())
        market = " ".join(str(r.get("market_text") or "").split())
        url = _start_url(r)
        if price_text and (m := _PRICE_RE.search(price_text)):
            entry = folded.setdefault(url, {"web-scraper-start-url": url,
                                            "url": url, "home": None, "away": None})
            line, odd = m.group("line"), m.group("odd")
            if re.search(r"(?i)m[ée]n[ěe]", price_text):
                entry["mene"], entry["meneodd"] = line, odd
            else:
                entry["vice"], entry["viceodd"] = line, odd
        # Both sides are also in the market's full text, "Méně než 65.51.84
        # 65.5 a více1.84". Since about 10 Dec 2026 the price selector returns
        # only the first (under) price, so every line came in one-sided and the
        # model could only ever back the under; read what is missing from here.
        if market:
            under = _UNDER_TEXT_RE.search(market)
            over = _OVER_TEXT_RE.search(market)
            if under or over:
                entry = folded.setdefault(url, {"web-scraper-start-url": url,
                                                "url": url, "home": None, "away": None})
                if under and not entry.get("mene"):
                    entry["mene"], entry["meneodd"] = under.group("line"), under.group("odd")
                if over and not entry.get("vice"):
                    entry["vice"], entry["viceodd"] = over.group("line"), over.group("odd")

        entry = folded.get(url)
        team = _TEAM_RE.search(market)
        if entry is not None and team and "text" not in entry:
            entry["text"] = f"mice {team.group('team')} v zapasu"

    return [v for v in folded.values() if v.get("mene") or v.get("vice")] or rows


def parse_webscraper(rows):
    """Rows from a webscraper.io scraping job.

    The shape its Tipsport/Chance sitemap produces, one record per match:

        {"web-scraper-start-url": ".../fotbal-sunderland-arsenal/8285756/...",
         "mene": "Mene nez 56.5", "meneodd": "1.84",
         "vice":  "56.5 a vice",  "viceodd": "1.84",
         "text":  "Procento drzeni mice Arsenal v zapasu",
         "home": "Sunderland", "away": "Arsenal",
         "datum": "Zitra | 11:00"}

    `datum` is deliberately discarded. The site prints kickoff times in the
    BROWSER's timezone, and webscraper.io's cloud runs nine hours behind
    Prague - every time in the sample was off by exactly that, and "Zitra"
    means tomorrow where the scraper sits, not where the match is. Near
    midnight that shifts the date, which would file odds against the wrong
    fixture without anything looking wrong. The club pair identifies the match
    well enough on its own.
    """
    rows = _fold_market_text(rows)
    out = []
    for n, r in enumerate(rows, 1):
        home, away = r.get("home"), r.get("away")
        url = r.get("url") or _start_url(r)
        if not (home and away) and not url:
            continue
        team = _team_from_bet(r.get("text"), home or "")
        line = _num(r.get("mene")) or _num(r.get("vice"))
        if line is None:
            continue
        out.append({
            "n": n,
            "date": None,              # see above
            "url": url,
            "home": str(home).strip().replace(" ", "") if home else None,
            "away": str(away).strip().replace(" ", "") if away else None,
            "team": str(team).strip().replace(" ", ""),
            "line": line,
            "over": _num(r.get("viceodd")),
            "under": _num(r.get("meneodd")),
        })
    return out


def parse_bytes(data, filename=""):
    """Parse an uploaded file. Returns the same rows import_odds.parse does."""
    name = (filename or "").lower()

    if name.endswith((".xlsx", ".xlsm", ".xltx")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        grid = [[c for c in row] for row in wb.active.iter_rows(values_only=True)]
        return _rows_from_grid(grid)

    if name.endswith(".xls"):
        raise ValueError(
            "Old .xls files are not supported - open it in Excel and save as "
            ".xlsx, or export as CSV.")

    text = data.decode("utf-8-sig", errors="replace")

    # webscraper.io exports JSON Lines - one object per line, not an array.
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")):
        import json as _json
        rows = []
        try:
            parsed = _json.loads(text)
            rows = parsed if isinstance(parsed, list) else [parsed]
        except ValueError:
            for line in text.splitlines():
                line = line.strip()
                if line.startswith("{"):
                    try:
                        rows.append(_json.loads(line))
                    except ValueError:
                        pass
        if rows and any("web-scraper-order" in r or "meneodd" in r for r in rows):
            return parse_webscraper(rows)

    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in sample else csv.excel
    grid = [row for row in csv.reader(io.StringIO(text), dialect)]
    return _rows_from_grid(grid)
