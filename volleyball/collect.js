// Volleyball tip collector. Run inside an https://www.oddsportal.com page (built-in browser).
// Starts in the background; poll window.__vb.done, then read JSON.stringify(window.__vb.tips).
(function () {
  const S = (window.__vb = { done: false, log: [], tips: [], matches: [], scanned: 0, withMarkets: 0, err: null });
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const EV_MIN = 0.08, MAX_PRICE = 10, MIN_BOOKS = 2;

  // Historical set-score frequencies (favourite's view) by fair favourite win prob.
  // Source: OddsPortal 2022-2026, 13,414 indoor / 4,078 beach matches.
  const TI = { x: [.55, .65, .751, .851, .921], k: ['3:0', '3:1', '3:2', '2:3', '1:3', '0:3'],
    v: [[.167, .209, .153, .156, .167, .147], [.260, .230, .160, .120, .132, .097], [.347, .282, .148, .087, .081, .055],
        [.496, .282, .110, .053, .036, .024], [.696, .223, .054, .016, .010, .002]], pmax: 0.93 };
  const TB = { x: [.551, .647, .747, .843], k: ['2:0', '2:1', '1:2', '0:2'],
    v: [[.348, .212, .194, .246], [.403, .239, .181, .178], [.532, .216, .115, .137], [.715, .177, .066, .042]], pmax: 0.86 };
  const interp = (T, p) => {
    const x = T.x; let row;
    if (p <= x[0]) row = T.v[0]; else if (p >= x[x.length - 1]) row = T.v[x.length - 1];
    else { let i = 0; while (p > x[i + 1]) i++; const w = (p - x[i]) / (x[i + 1] - x[i]); row = T.v[i].map((a, j) => a * (1 - w) + T.v[i + 1][j] * w); }
    const s = row.reduce((a, b) => a + b, 0); return Object.fromEntries(T.k.map((k, j) => [k, row[j] / s]));
  };

  let f = document.getElementById('__vbf');
  if (!f) { f = document.createElement('iframe'); f.id = '__vbf'; f.style.cssText = 'width:100vw;height:100vh;position:fixed;left:0;top:0;z-index:2147483647;background:#fff;border:0'; document.body.appendChild(f); }
  const load = async (url) => { f.src = url; await new Promise((r) => { f.onload = r; setTimeout(r, 20000); }); await sleep(2500); };
  const main = () => f.contentDocument.querySelector('main')?.innerText || '';
  const sec = () => { const t = main(); const i = t.indexOf('All Bonuses'); if (i < 0) return ''; const j = t.indexOf('My coupon', i); return t.slice(i, j > 0 ? j : i + 6000); };
  const waitFor = async (fn, n = 15) => { for (let k = 0; k < n; k++) { await sleep(400); const r = fn(); if (r) return r; } return null; };
  const BOOK = '\\n([A-Za-z0-9.\\- ]+\\.[a-z]{2,3})\\n+CLAIM BONUS\\n';

  async function perBook(id, mkt, label, col) {
    f.contentWindow.location.hash = '#' + id; await sleep(800);
    f.contentWindow.location.hash = '#' + id + ':' + mkt + ';2'; await sleep(2500);
    const el = [...f.contentDocument.querySelectorAll('main *')].find((e) => e.children.length === 0 && e.textContent.trim() === label);
    if (!el) return [];
    el.click(); await sleep(2500);
    const t = sec();
    if (mkt === 'CS') return [...t.matchAll(new RegExp(BOOK + '\\t\\n+([\\d.]+)', 'g'))].map((x) => [x[1], +x[2]]);
    return [...t.matchAll(new RegExp(BOOK + '\\t([+-]?[\\d.]+)\\t\\n+([\\d.]+)\\n+\\t\\n+([\\d.]+)', 'g'))].map((x) => [x[1], +(col === 1 ? x[3] : x[4])]);
  }

  async function run() {
    const matches = [];
    for (const day of ['/volleyball/', '/volleyball/tomorrow/', '/beach-volleyball/', '/beach-volleyball/tomorrow/']) {
      await load(day);
      for (let i = 0; i < 10; i++) { f.contentWindow.scrollTo(0, i * 1500); await sleep(300); }
      f.contentDocument.querySelectorAll('a[href*="/h2h/"][href*="#"]').forEach((a) => {
        const h = a.getAttribute('href');
        if (!matches.find((m) => m.h === h)) matches.push({ h, beach: day.includes('beach') });
      });
    }
    S.log.push('matches listed: ' + matches.length);
    for (const m of matches) {
      try {
        const id = m.h.split('#')[1];
        await load(m.h);
        const t0 = (await waitFor(() => { const t = main(); return /CLAIM BONUS|Final.result|no odds available/i.test(t) ? t : null; })) || main();
        if (/Final.result|no odds available/i.test(t0)) continue;
        const km = t0.match(/(\d{1,2} \w{3} \d{4}),\s*\n+\s*(\d\d:\d\d)/);
        const kick = km ? new Date(km[1] + ' ' + km[2]) : null;
        if (!kick || isNaN(kick) || kick.getTime() < Date.now() + 10 * 60000) continue; // started or starting
        // Header: [breadcrumb "Home > Volleyball > Germany > 1. Bundesliga >" "Home - Away",]
        // "Home", "-", "Away". The breadcrumb shows in some layouts (headless) and not others,
        // so find the teams by the lone "-" and take the league from the line above them.
        const head = t0.split('\n').map((x) => x.trim()).filter(Boolean);
        const j = head.findIndex((x, i) => i > 0 && head[i + 1] === '-' && head[i + 2]);
        if (j < 0) continue;
        const home = head[j], away = head[j + 2];
        // The breadcrumb may spell a team with other capitals ("Gioia Del Colle").
        const crumb = (home + ' - ' + away).toLowerCase();
        let k = j - 1;
        while (k >= 0 && (head[k] === '>' || head[k].toLowerCase() === crumb)) k--;
        const league = k >= 0 ? head[k] : '';
        const match = home + ' - ' + away;
        S.scanned++;
        const books = [...sec().matchAll(new RegExp(BOOK + '\\t\\n+([\\d.]+)\\n+\\t\\n+([\\d.]+)', 'g'))].map((x) => [x[1], +x[2], +x[3]]);
        if (books.length < MIN_BOOKS) continue;
        // Every priced indoor match, for bookmakers OddsPortal does not show (job.py adds
        // SazkaBet's set handicaps): the fair chance of each handicap, home view.
        let rec;
        {
          const s0 = books.reduce((s, b) => s + 1 / b[1], 0), a0 = books.reduce((s, b) => s + 1 / b[2], 0);
          const pH0 = s0 / (s0 + a0), fav0 = pH0 >= 0.5, pf0 = fav0 ? pH0 : 1 - pH0;
          rec = { id, url: m.h, kickoff: kick.toISOString(), league, match, beach: m.beach, pH: +pH0.toFixed(3), mlBooks: books, ah: null };
          if (!m.beach && pf0 <= TI.pmax) {
            const D0 = interp(TI, pf0), P0 = {};
            for (const [k, v] of Object.entries(D0)) { const [a, b] = k.split(':'); P0[fav0 ? k : b + ':' + a] = v; }
            const g0 = (k) => P0[k] || 0;
            const hw2 = g0('3:0'), aw2 = g0('0:3'), hw1 = g0('3:0') + g0('3:1'), aw1 = g0('0:3') + g0('1:3');
            rec.ah = { 'home -2.5': hw2, 'home -1.5': hw1, 'home +1.5': 1 - aw1, 'home +2.5': 1 - aw2,
                       'away -2.5': aw2, 'away -1.5': aw1, 'away +1.5': 1 - hw1, 'away +2.5': 1 - hw2 };
          }
          S.matches.push(rec);
        }
        f.contentWindow.location.hash = '#' + id + ':CS;2';
        const cs = {}; await waitFor(() => { const mm = [...sec().matchAll(/\n(\d:\d)\n\d+\n\t\n\n([\d.]+)/g)]; mm.forEach((x) => (cs[x[1]] = +x[2])); return mm.length; }, 10);
        f.contentWindow.location.hash = '#' + id + ':AH;2';
        const ah = {}; await waitFor(() => { const mm = [...sec().matchAll(/Asian Handicap ([+-]?[\d.]+) Sets\n\d+\n\t\n\n([\d.]+)\n\n\t\n\n([\d.]+)/g)]; mm.forEach((x) => (ah[x[1]] = [+x[2], +x[3]])); return mm.length; }, 10);
        // The best price per score and per set line, tip or not: job.py keeps them in vb.set_price.
        rec.csPrices = cs; rec.ahPrices = ah;
        if (!Object.keys(cs).length && !Object.keys(ah).length) continue;
        S.withMarkets++;
        const beach = m.beach || Object.keys(cs).some((k) => k === '2:0' || k === '0:2');
        rec.beach = beach;
        const T = beach ? TB : TI;
        const sh = books.reduce((s, b) => s + 1 / b[1], 0) / books.length, sa = books.reduce((s, b) => s + 1 / b[2], 0) / books.length;
        const pH = sh / (sh + sa), favH = pH >= 0.5, pf = favH ? pH : 1 - pH;
        if (pf > T.pmax) continue;
        const D = interp(T, pf), P = {};
        for (const [k, v] of Object.entries(D)) { const [a, b] = k.split(':'); P[favH ? k : b + ':' + a] = v; }
        const g = (k) => P[k] || 0;
        const hw2 = beach ? g('2:0') : g('3:0'), aw2 = beach ? g('0:2') : g('0:3');
        const hw1 = beach ? g('2:0') : g('3:0') + g('3:1'), aw1 = beach ? g('0:2') : g('0:3') + g('1:3');
        const cands = [];
        for (const [k, o] of Object.entries(cs)) if (P[k] != null) cands.push({ market: 'CS', sel: k, label: k, col: 0, price: o, p: P[k] });
        for (const [l, [oh, oa]] of Object.entries(ah)) {
          const L = +l; let ph;
          if (L === -2.5) ph = hw2; else if (L === -1.5) ph = beach ? hw2 : hw1; else if (L === 1.5) ph = beach ? 1 - aw2 : 1 - aw1; else if (L === 2.5) ph = 1 - aw2; else continue;
          const lab = 'Asian Handicap ' + l + ' Sets';
          cands.push({ market: 'AH', sel: 'home ' + (L > 0 ? '+' : '') + L, label: lab, col: 1, price: oh, p: ph });
          cands.push({ market: 'AH', sel: 'away ' + (L > 0 ? '-' : '+') + Math.abs(L), label: lab, col: 2, price: oa, p: 1 - ph });
        }
        // Same outcome offered twice (e.g. CS 3:0 == home -2.5 sets): keep only the better price.
        const same = (c) => {
          if (c.market === 'CS') { const [x, y] = c.sel.split(':').map(Number); const w = beach ? 2 : 3; return x === w && y === 0 ? 'H0' : x === 0 && y === w ? 'A0' : c.sel; }
          if (c.sel === (beach ? 'home -1.5' : 'home -2.5')) return 'H0';
          if (c.sel === (beach ? 'away -1.5' : 'away -2.5')) return 'A0';
          return c.sel;
        };
        const bestOf = {};
        for (const c of cands) { const k = same(c); if (!bestOf[k] || c.price > bestOf[k].price) bestOf[k] = c; }
        for (const c of Object.values(bestOf)) {
          const ev = c.price * c.p - 1;
          if (ev < EV_MIN || c.price > MAX_PRICE || c.p <= 0) continue;
          const pb = await perBook(id, c.market, c.label, c.col);
          const best = pb.filter((x) => x[1] === c.price).map((x) => x[0]);
          S.tips.push({
            key: id + '|' + c.market + '|' + c.sel, id, url: m.h, created: new Date().toISOString(), kickoff: kick.toISOString(),
            league, match, beach, pH: +pH.toFixed(3), market: c.market, sel: c.sel, label: c.label, col: c.col,
            price: c.price, book: best[0] || '', fair: +(1 / c.p).toFixed(2), p: +c.p.toFixed(3), ev: +ev.toFixed(3),
            allBooks: pb, mlBooks: books,
          });
        }
      } catch (e) { S.log.push('ERR ' + m.h + ' ' + e); }
    }
  }
  run().then(() => { S.done = true; }).catch((e) => { S.err = String(e); S.done = true; });
  return 'started';
})();
