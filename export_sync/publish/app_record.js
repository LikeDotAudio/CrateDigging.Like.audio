// visit every menu item of the read-only app, record each GET /api/* answer and every static file it loads
const puppeteer = require('/home/anthony/Music/CrateDigging.Like.audio/node_modules/puppeteer-core');
const fs = require('fs');
const TABS = process.argv[3].split(',');
(async () => {
  const b = await puppeteer.launch({ executablePath: '/opt/google/chrome/chrome', headless: 'new', args: ['--no-sandbox', '--user-data-dir=' + process.argv[2]] });
  const p = await b.newPage(); await p.setViewport({ width: 1500, height: 950 });
  const api = {}, files = new Set(), perTab = {};
  let tab = 'boot';
  p.on('response', async r => {
    const u = new URL(r.url()); if (u.port !== '33444') return;
    if (r.request().method() !== 'GET') return;
    if (u.pathname.startsWith('/api/')) {
      try { const type = r.headers()['content-type'] || '', text = /json|text|javascript|xml|svg/.test(type);
        const buf = await r.buffer(), body = text ? buf.toString('utf8') : buf.toString('base64'), k = u.pathname + u.search;
        if (!api[k]) api[k] = { status: r.status(), type, size: buf.length, tab, body, binary: !text };
        (perTab[tab] = perTab[tab] || []).push(k); } catch (e) {}
    } else files.add(u.pathname);
  });
  await p.goto('http://localhost:33444/', { waitUntil: 'networkidle2', timeout: 90000 });
  await new Promise(r => setTimeout(r, 4000));
  for (const t of TABS) {
    tab = t;
    await p.evaluate(t => { try { switchTab(t); } catch (e) {} }, t);
    await new Promise(r => setTimeout(r, 7000));
  }
  fs.writeFileSync(process.argv[4], JSON.stringify({ api, files: [...files], perTab }));
  const sizes = Object.entries(api).reduce((a, [k, v]) => (a + v.size), 0);
  console.log(Object.keys(api).length, 'api answers,', (sizes / 1e6).toFixed(1), 'MB;', files.size, 'files');
  for (const t of ['boot', ...TABS]) console.log(t.padEnd(18), (perTab[t] || []).length, [...new Set((perTab[t] || []).map(k => k.split('?')[0]))].slice(0, 6).join(' '));
  await b.close();
})();
