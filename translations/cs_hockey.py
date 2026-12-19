"""Czech for the hockey pages (hockey.html)."""
_HOW = ("A watcher follows the line combinations NHL teams report on game days. A model built from every shift of "
        "the last two seasons projects each player's chance of a point from their ice time, linemates and "
        "power-play unit. When a team changes its lines, the watcher compares the new projection with the prices "
        "at Fortuna (read automatically) and SazkaBet, Chance or Betano (copied by hand). A tip is a price at least 3%% "
        "above the model's fair odds, on the side the change favours: a promoted player to score, a demoted one "
        "not to. Overtime counts; a player who does not play is void.")
_HOW_CS = ("Watcher sleduje sestavy formací, které týmy NHL hlásí v den zápasu. Model postavený na každém střídání "
           "posledních dvou sezon odhaduje šanci každého hráče na kanadský bod podle jeho času na ledě, spoluhráčů "
           "ve formaci a přesilovkové formace. Když tým změní formace, watcher porovná nový odhad s kurzy Fortuny "
           "(načítané automaticky) a SazkaBetu, Chance nebo Betana (kopírované ručně). Tip je kurz aspoň o 3 %% nad "
           "férovým kurzem modelu, na stranu, které změna pomáhá: povýšený hráč na bod, odsunutý bez bodu. "
           "Prodloužení se počítá; hráč, který nenastoupí, je vrácen.")

CS = {
    "Hockey": "Hokej",
    "Hockey tips": "Tipy na hokej",
    "Hockey results": "Výsledky tipů na hokej",
    "1+ point": "1+ kanadský bod",
    "2+ points": "2+ kanadské body",
    "3+ points": "3+ kanadské body",
    "no point": "bez bodu",
    "at most 1 point": "max 1 kanadský bod",
    "at most 2 points": "max 2 kanadské body",
    "Overs (to score)": "Na bod (over)",
    "Unders (not to score)": "Bez bodu / max (under)",
    "All teams": "Všechny týmy",
    "All odds": "Všechny kurzy",
    "Odds under 1.80": "Kurz pod 1,80",
    "Odds 1.80 to 2.50": "Kurz 1,80 až 2,50",
    "Odds over 2.50": "Kurz nad 2,50",
    "All edges": "Všechny výhody",
    "Edge under 5%%": "Výhoda pod 5 %%",
    "Edge 5%% or more": "Výhoda 5 %% a víc",
    "vs": "vs",
    "Line change": "Změna formací",
    "The model's chance of the bet, as odds": "Šance sázky podle modelu, jako kurz",
    "logged when a team's lines change, settled after the game":
        "zapisuje se při změně formací týmu, vyhodnocuje po zápase",
    "No open tip. New ones appear when a team changes its lines before a game.":
        "Žádný otevřený tip. Nové přibudou, když tým před zápasem změní formace.",
    "the player did not play; not counted": "hráč nenastoupil; nezapočítává se",
    "%(wins)s of %(n)s won against a breakeven of %(be)s, %(z)s standard errors from it. Profit needs several hundred settled tips to mean much; the closing-line value tile says sooner whether the prices were genuinely good.":
        "Vyhráno %(wins)s z %(n)s proti hranici návratnosti %(be)s, %(z)s směrodatné chyby od ní. Zisk "
        "začne něco znamenat až po několika stech vyhodnocených tipů; dlaždice CLV dřív ukáže, jestli "
        "byly kurzy opravdu dobré.",
    "The hockey tips started on 15 Dec 2026 and are not bets. They test one idea: when an NHL team changes its lines, bookmakers are slow to reprice the players' points. Read the closing-line value first: it needs about 50-100 tips, profit needs several hundred.":
        "Tipy na hokej začaly 15. 12. 2026 a nejsou to sázky. Ověřují jednu myšlenku: když tým NHL změní "
        "formace, sázkové kanceláře pomalu přeceňují kanadské body hráčů. Nejdřív sledujte CLV: potřebuje "
        "asi 50–100 tipů, zisk několik set.",
    # Jinja passes a {% trans %} text with % doubled when it is formatted; both forms are listed.
    _HOW: _HOW_CS,
    _HOW.replace("%%", "%"): _HOW_CS.replace("%%", "%"),
    "<strong>Closing-line value (CLV)</strong> compares the tip's price with the same bookmaker's price just before the game. If the bookmakers really are slow to react to line changes, the tips will beat the close long before the profit can show it.":
        "<strong>Closing-line value (CLV)</strong> porovnává kurz tipu s kurzem stejné kanceláře těsně před "
        "zápasem. Pokud kanceláře opravdu reagují na změny formací pomalu, tipy budou lepší než závěrečný "
        "kurz dlouho předtím, než to ukáže zisk.",
    "Open the match at the bookmaker": "Otevřít zápas u sázkové kanceláře",
}
