"""Czech for the hockey pages (hockey.html)."""
_HOW = ("A watcher follows the line combinations NHL teams report on game days. A model built from every "
        "shift of the last two seasons measures how much a player's chance of a point moves with his line and"
        " power-play unit. The fair price starts from the bookmakers' own price before the line news and "
        "moves it by that change only. A tip is a price at least 5 percent above that fair price on a player the "
        "change promoted, at Fortuna or Betano (read automatically) or SazkaBet and Chance (read by hand) "
        "once the team's lines for the night are out. Overtime counts; a player who does not play is void. "
        "Tips against a player (no point) are paused since 20 Dec 2026, except for a player moved down two "
        "lines or off the first power play. At most two tips per team per game, the two with the biggest edge. "
        "An edge above 12 percent is a tip only if a second bookmaker also shows at least 5 percent.")
_HOW_CS = ("Watcher sleduje sestavy formací, které týmy NHL hlásí v den zápasu. Model postavený na každém "
        "střídání posledních dvou sezon měří, jak se šance hráče na kanadský bod mění s jeho formací a "
        "přesilovkovou formací. Férový kurz vychází z vlastního kurzu sázkových kanceláří před zprávou o "
        "formacích a posouvá ho jen o tuto změnu. Tip je kurz aspoň o 5 procent nad férovým kurzem u hráče, "
        "kterému změna pomohla, u Fortuny nebo Betana (načítané automaticky) nebo SazkaBetu a Chance "
        "(načítané ručně), až když jsou formace týmu na daný večer venku. Prodloužení se počítá; hráč, který "
        "nenastoupí, je vrácen. Tipy proti hráči (bez bodu) jsou od 20. 12. 2026 pozastavené, kromě hráče "
        "posunutého o dvě formace níž nebo z první přesilovky. Nejvýš dva tipy na tým a zápas, ty dva s "
        "největší výhodou. Výhoda nad 12 procent je tip, jen když aspoň 5 procent ukazuje i druhá sázková "
        "kancelář.")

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
    "the player did not play, or withdrawn when the rules changed; not counted":
        "hráč nenastoupil nebo byl tip stažen při změně pravidel; nezapočítává se",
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
