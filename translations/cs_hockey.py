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
    # goalie pulls (hockey_pulls.html)
    "Goalie pulls": "Odvolání gólmana",
    "Goalie pulls at three goals down": "Odvolání gólmana při ztrátě tří gólů",
    "Today": "Dnes",
    "Last 5": "Posl. 5", "pulled on a power play": "odvolali v přesilovce", "newest on the right": "nejnovější vpravo",
    "Pulls from": "Odvolá od", "Minutes left": "Zbývá minut", "Pulled and then a goal": "Odvolali a pak padl gól",
    "Any goal, pulled or not": "Gól s odvoláním i bez",
    "The goalie is out: will there be a goal?": "Gólman je venku: padne gól?", "by either team, all teams together": "na kteroukoli stranu, všechny týmy dohromady",
    "Pulled with": "Odvolání", "about %(m)s min left": "asi %(m)s min před koncem", "Chance of a goal": "Šance na gól", "Fair odds": "Férový kurz", "He took over after the team last pulled the goalie": "Převzal tým až po posledním odvolání gólmana", "1 / chance, without a bookmaker margin": "1 / šance, bez marže sázkovky", "Goal / pulls": "Gól / odvolání",
    "Trailing team scored": "Skóroval prohrávající", "Leading team scored": "Skóroval vedoucí",
    "Three down with 5, 4 and 3 minutes left": "Ztráta tří gólů 5, 4 a 3 minuty před koncem",
    "do they pull, and does either team score after that?": "odvolají a padne pak gól na kteroukoli stranu?",
    "Any goal from that minute on, pulled or not": "Jakýkoli gól od té minuty, s odvoláním i bez",
    "If they trail by three with this much time left: they pull the goalie before the end":
        "Když v tu chvíli prohrávají o tři: šance, že do konce gólmana odvolají",
    "Pulls from 5, 4, 3 min is the chance that a team three down with that many minutes left pulls the goalie at some point from then on: its coach's record of last season and this one, drawn towards the league. Whether a goal follows is in the first table. Pulled with about 5 minutes left means 4:30 to 5:30.":
        "Odvolá od 5, 4, 3 min je šance, že tým, který v tu chvíli prohrává o tři góly, do konce gólmana odvolá: bilance trenéra za minulou i tuto sezonu přitažená k lize. Jestli pak padne gól, ukazuje první tabulka. Asi 5 minut před koncem znamená 4:30 až 5:30.",
    "Every coach": "Každý trenér",
    "his own record at all his clubs, what to expect when he takes over a team": "jeho vlastní bilance ve všech klubech, co čekat, když převezme tým",
    "Coaching now": "Právě trénují",
    "Any club history": "Jakákoli minulost",
    "Was at another club": "Byl i v jiném klubu",
    "Club": "Klub",
    "Club now": "Klub teď",
    "Earlier": "Dříve",
    "Coach earlier": "Trenér dříve",
    "Pulled / situations of this coach in earlier seasons, at any club in these leagues": "Odvolal / situace tohoto trenéra v dřívějších sezonách, v kterémkoli klubu těchto lig",
    "Where": "Kde",
    "no games in these leagues yet": "v těchto ligách zatím žádný zápas",
    "coaches": "trenérů",
    "Every coach shows all seasons we have, from 2025/26 on, in these leagues only. The chances above use the coach's last season and this one; everything else counts only this season. Until the end of October last season is added everywhere, because there are too few games yet.": "Každý trenér ukazuje všechny sezony, které máme, od 2025/26, a jen těchto lig. Šance výše berou trenérovu minulou i tuto sezonu, všechno ostatní jen tuto. Do konce října se minulá sezona přidává všude, protože zápasů je zatím málo.",
    "The goalie also leaves for a moment when the opponent is about to get a penalty": "Gólman odjíždí na chvíli i ve chvíli, kdy má soupeř dostat trest",
    "Coaches": "Trenéři", "Leagues": "Ligy",
    # the live box (_pull_live.html)
    "Playing now": "Právě se hraje", "refreshes by itself, last read": "obnovuje se samo, naposledy načteno", "Minute": "Minuta",
    "Game": "Zápas", "Score": "Skóre", "Goalie": "Gólman", "They pull": "Odvolají",
    "The team trails by three: chance that it pulls the goalie before the end": "Tým prohrává o tři: šance, že do konce odvolá gólmana",
    "Chance of a goal once pulled": "Šance na gól po odvolání",
    "With the goalie out and this much time left: a goal by either team": "Když je gólman venku a zbývá tolik času: gól na kteroukoli stranu",
    "ended": "konec", "shoot-out": "nájezdy", "after period %(n)s": "po %(n)s. třetině", "before overtime": "před prodloužením", "overtime": "prodloužení",
    "goalie out": "gólman venku", "since": "od", "three down": "ztráta tří gólů", "under 2:30 left": "zbývá méně než 2:30",
    "A row lights up when a team trails by three in the third period, and turns green while its goalie is out. With a question mark it may still be only a delayed penalty. ~ is an estimated minute: the DEL, Britain and the Spengler Cup report only the time of each event. In Czechia a pull is only known from the commentary, which misses about one in three. The Spengler Cup does not report goalies at all. The bookmaker may know sooner than this page.":
        "Řádek se zvýrazní, když tým ve třetí třetině prohrává o tři góly, a zezelená, dokud je gólman venku. S otazníkem to zatím může být jen odložený trest. ~ je odhad minuty: DEL, Británie a Spengler Cup hlásí jen čas jednotlivých událostí. V Česku se odvolání pozná jen z komentáře, který zhruba každé třetí nezmíní. Spengler Cup gólmany nehlásí vůbec. Sázkovka to může vědět dřív než tato stránka.",
    "Tomorrow": "Zítra", "Who plays": "Kdo hraje", "No games.": "Nehraje se.", "Next games": "Další zápasy",
    "Prague time, highest pull rate first": "pražský čas, nejvyšší podíl odvolání první",
    "Time": "Čas",
    "By team": "Podle týmu",
    "last season and this one": "minulá a tato sezona", "click a team to see its games": "kliknutím na tým zobrazíte jeho zápasy",
    "This season": "Tato sezona",
    "Pulled / situations this season": "Odvolali / situace v této sezoně",
    "power play": "přesilovka", "shorthanded": "oslabení", "even strength": "pět na pět",
    "No data yet.": "Zatím žádná data.",
    "Pulled the goalie": "Odvolali gólmana",
    "situations": "situací",
    "of them on a power play": "z toho v přesilovce",
    "Typical time of the pull": "Obvyklý čas odvolání",
    "earliest": "nejdřív",
    "Scored next": "Další gól dali", "Conceded next": "Další gól dostali",
    "scored next": "další gól dali", "conceded next": "další gól dostali",
    "Slovakia: proven pulls only": "Slovensko: jen prokázaná odvolání", "a minimum, not a rate": "minimum, ne podíl",
    "Slovak reports do not say when a goalie leaves. A pull is seen here only when it ended with a goal into the empty net, so 0 does not mean the team never pulls. In the leagues above the same method sees %(seen)s of %(k)s pulls. Slovakia is not part of any other number on these pages.":
        "Slovenské zápisy neuvádějí, kdy gólman odjel. Odvolání je tu vidět, jen když skončilo gólem do prázdné branky, takže 0 neznamená, že tým gólmana nikdy neodvolává. V ligách výše tenhle postup zachytí %(seen)s z %(k)s odvolání. Slovensko se do žádných jiných čísel na těchto stránkách nepočítá.",
    "Proven pulls": "Prokázaná odvolání", "Unclear": "Nejasné", "Goal into the empty net": "Gól do prázdné branky",
    "Somebody scored into the empty net, but perhaps not at three down": "Do prázdné branky padl gól, ale možná ne při ztrátě tří gólů",
    "%(games)s games this season; %(skipped)s more are left out because the source has no goalie figures for them, most of them from 11 to 22 November.":
        "%(games)s zápasů této sezony; dalších %(skipped)s je vynechaných, protože u nich zdroj nemá údaje o gólmanech, většina z 11. až 22. listopadu.",
    "By league": "Podle ligy", "League": "Liga", "Games": "Zápasy", "Situations": "Situace",
    "Trailed by exactly three after 50:00": "Po 50:00 prohrávali přesně o tři",
    "Pulled": "Odvolali", "pulled": "odvolali", "Rate": "Podíl", "On power play": "V přesilovce",
    "Even strength": "Pět na pět", "Typical time": "Obvyklý čas", "Earliest": "Nejdřív",
    "No more goals": "Bez dalšího gólu", "no more goals": "bez dalšího gólu",
    "Finland": "Finsko", "Germany": "Německo", "Switzerland": "Švýcarsko", "Austria": "Rakousko",
    "Sweden": "Švédsko", "Denmark": "Dánsko", "Czechia": "Česko", "United Kingdom": "Velká Británie", "France": "Francie", "North America": "Severní Amerika", "after midnight": "po půlnoci",
    "Teams and coaches": "Týmy a trenéři", "will they pull next time?": "odvolají příště?",
    "All leagues": "Všechny ligy", "All coaches": "Všichni trenéři",
    "New coach since the last pull": "Nový trenér od posledního odvolání",
    "Chance next time": "Šance příště",
    "The coach's record of last season and this one at all his clubs, drawn towards the league average because the samples are small":
        "Bilance trenéra za minulou i tuto sezonu ve všech klubech, přitažená k průměru ligy, protože případů je málo",
    "Coach": "Trenér", "Since": "Od",
    "Coach pulled": "Trenér odvolal", "Team pulled": "Tým odvolal", "Coach before": "Předchozí trenér",
    "Pulled / situations under this coach, at any club in these leagues":
        "Odvolání / situace pod tímto trenérem, v kterémkoli klubu těchto lig",
    "Pulled / situations of the team, all coaches": "Odvolání / situace týmu, všichni trenéři",
    "Empty-net goals": "Góly při prázdné brance",
    "Goals with the net empty, for and against": "Góly při prázdné brance, vstřelené a obdržené",
    "new": "nový", "teams": "týmů",
    "Every situation": "Všechny situace", "newest first": "od nejnovější",
    "Pulled or not": "Odvolali i neodvolali", "Not pulled": "Neodvolali", "not pulled": "neodvolali",
    "Strength": "Počet hráčů", "Any strength": "Jakýkoli počet hráčů",
    "Both seasons": "Obě sezóny",
    "Opponent": "Soupeř", "After 60 min": "Po 60 min", "%(year)s or earlier": "%(year)s nebo dřív", "Pulled at": "Odvolání",
    "What happened next": "Co bylo dál", "scored": "dali", "conceded": "dostali",
    "home": "doma", "away": "venku",
    "How it is counted.": "Jak se počítá.",
    "A situation is a team trailing by exactly three goals for at least a minute after 50:00, or pulling its goalie at three down earlier in the third period. When the third goal came after 57:00, it counts only if they pulled. The %(late)s cases where the third goal itself went into the empty net are left out, and so are goalies who left only for a delayed penalty. The chance for next time is the current coach's own record of last season and this one, drawn towards the league average because he usually has only a few such games. A new coach starts near that average.":
        "Situace je tým, který po 50:00 aspoň minutu prohrává přesně o tři góly, nebo při ztrátě tří gólů "
        "odvolá gólmana už dřív ve třetí třetině. Když třetí gól padl až po 57:00, počítá se jen tehdy, když gólmana odvolal. Nepočítá se %(late)s případů, kdy třetí gól padl až do "
        "prázdné branky, ani gólman, který odjel jen při odloženém vyloučení. Šance příště je vlastní bilance "
        "současného trenéra za minulou i tuto sezonu přitažená k průměru ligy, protože takových zápasů má obvykle jen pár. Nový trenér "
        "začíná blízko průměru.",
    "Times come from the official game reports. In Czechia, the German DEL2 and the AHL the report gives only the goalie's minutes, so the time is worked out from them and the goals; ~ marks an estimate. The Danish report leaves out roughly one pull in six, so the real Danish rate is a little higher. Tried on leagues whose real times are known, the DEL2 way finds 96 of 100 such pulls and the AHL way 91; 4 of 100 they report are wrong. The coaches in Finland, the DEL, the NHL and the AHL come from Wikipedia and the clubs' pages, elsewhere from the game report.":
        "Časy jsou z oficiálních zápisů. V Česku, v německé DEL2 a v AHL zápis uvádí jen odchytané minuty, čas je proto dopočítaný z "
        "nich a z gólů; ~ značí odhad. V dánském zápisu chybí zhruba každé šesté odvolání, skutečný dánský "
        "podíl je tedy o něco vyšší. Podle zkoušky na ligách se známými časy najde postup pro DEL2 96 ze 100 "
        "takových odvolání a postup pro AHL 91; 4 ze 100 nahlášených jsou omylem. Trenéři ve Finsku, DEL, NHL a AHL jsou z Wikipedie a stránek klubů, jinde ze "
        "zápisu o utkání.",
    "Updated": "Aktualizováno",
}
