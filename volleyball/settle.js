// Volleyball tip settler. Run inside an https://www.oddsportal.com page (built-in browser).
// Before running, set: window.__vbPending = [ {key,id,url,market,sel,label,col,book,price}, ... ]  (output of pending.ps1)
// Starts in the background; poll window.__vbS.done, then read JSON.stringify(window.__vbS.out).
(function () {
  const S = (window.__vbS = { done: false, out: [], log: [], err: null });
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let f = document.getElementById('__vbf');
  if (!f) { f = document.createElement('iframe'); f.id = '__vbf'; f.style.cssText = 'width:100vw;height:100vh;position:fixed;left:0;top:0;z-index:2147483647;background:#fff;border:0'; document.body.appendChild(f); }
  const load = async (url) => { f.src = url; await new Promise((r) => { f.onload = r; setTimeout(r, 20000); }); await sleep(2500); };
  const main = () => f.contentDocument.querySelector('main')?.innerText || '';
  const sec = () => { const t = main(); const i = t.indexOf('All Bonuses'); if (i < 0) return ''; const j = t.indexOf('My coupon', i); return t.slice(i, j > 0 ? j : i + 6000); };
  const BOOK = '\\n([A-Za-z0-9.\\- ]+\\.[a-z]{2,3})\\n+CLAIM BONUS\\n';

  async function closing(p) {
    f.contentWindow.location.hash = '#' + p.id; await sleep(800);
    f.contentWindow.location.hash = '#' + p.id + ':' + p.market + ';2'; await sleep(2500);
    const el = [...f.contentDocument.querySelectorAll('main *')].find((e) => e.children.length === 0 && e.textContent.trim() === p.label);
    if (!el) return [];
    el.click(); await sleep(2500);
    const t = sec();
    if (p.market === 'CS') return [...t.matchAll(new RegExp(BOOK + '\\t\\n+([\\d.]+)', 'g'))].map((x) => [x[1], +x[2]]);
    return [...t.matchAll(new RegExp(BOOK + '\\t([+-]?[\\d.]+)\\t\\n+([\\d.]+)\\n+\\t\\n+([\\d.]+)', 'g'))].map((x) => [x[1], +(p.col === 1 ? x[3] : x[4])]);
  }

  function won(p, h, a) {
    if (p.market === 'CS') { const [x, y] = p.sel.split(':').map(Number); return x === h && y === a; }
    const m = p.sel.match(/^(home|away) ([+-][\d.]+)$/); const L = +m[2];
    return m[1] === 'home' ? h + L > a : a + L > h;
  }

  async function run() {
    const byMatch = {};
    for (const p of window.__vbPending || []) (byMatch[p.url] = byMatch[p.url] || []).push(p);
    for (const [url, list] of Object.entries(byMatch)) {
      try {
        await load(url);
        let t = '';
        for (let k = 0; k < 20; k++) { await sleep(400); t = main(); if (/Final.result[^\d]{0,6}\d+:\d+/.test(t) || (k >= 10 && /CLAIM BONUS/.test(t))) break; }
        const r = t.match(/Final.result[^\d]{0,6}(\d+):(\d+)/);
        const canc = /Cancel|Postp|Abandon|Walkover|Awarded/i.test(t.slice(0, 600));
        if (!r) { for (const p of list) S.out.push({ key: p.key, status: canc ? 'void' : 'not_finished' }); continue; }
        const h = +r[1], a = +r[2];
        for (const p of list) {
          let cl = [];
          try { cl = await closing(p); } catch (e) { S.log.push('closing ERR ' + p.key + ' ' + e); }
          const same = (cl.find((x) => x[0] === p.book) || [])[1] || null;
          const best = cl.length ? Math.max(...cl.map((x) => x[1])) : null;
          const w = won(p, h, a);
          S.out.push({
            key: p.key, status: 'settled', settled: new Date().toISOString(), score: h + ':' + a, won: w,
            pnl: +(w ? p.price - 1 : -1).toFixed(3), closeSame: same, closeBest: best,
            clvSame: same ? +(p.price / same - 1).toFixed(3) : null, clvBest: best ? +(p.price / best - 1).toFixed(3) : null, closeBooks: cl,
          });
        }
      } catch (e) { S.log.push('ERR ' + url + ' ' + e); }
    }
  }
  run().then(() => { S.done = true; }).catch((e) => { S.err = String(e); S.done = true; });
  return 'started';
})();
