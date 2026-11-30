// Data Model tab: renders /api/data_model (live schemas) as readable cards.
async function loadDataModel() {
    const body = document.getElementById('dmBody');
    let d;
    try { d = await (await fetch('/api/data_model')).json(); }
    catch (e) { body.innerHTML = '<div style="color:#f87171;padding:1rem;">Could not read the data model.</div>'; return; }
    const esc = escapeHtml, num = n => (n == null ? '—' : Number(n).toLocaleString());
    const card = (id, title, inner) => `<section id="${id}" class="dm-card"><h3>${title}</h3>${inner}</section>`;
    const shape = obj => `<pre class="dm-pre">${esc(JSON.stringify(obj, null, 2))}</pre>`;
    const cols = cs => `<table class="data-table dm-cols"><thead><tr><th>Column</th><th>Type</th></tr></thead><tbody>${
        cs.map(c => `<tr><td><code>${esc(c.name)}</code>${c.pk ? ' <span class="status-tag pill-off">key</span>' : ''}</td><td style="color:var(--text-muted);">${esc(c.type || '')}</td></tr>`).join('')}</tbody></table>`;
    const sections = [];

    sections.push(['dm-entities', '🧩 Entities', card('dm-entities', '🧩 Entities — songs, artists, albums, playlists, records', `
        <table class="data-table"><thead><tr><th>Entity</th><th>Identity</th><th>Stored in</th><th>Fields</th><th>Notes</th></tr></thead><tbody>${
        d.entities.map(e => `<tr><td><strong>${esc(e.name)}</strong></td><td>${esc(e.key)}</td><td>${esc(e.source)}</td><td style="font-size:0.75rem;">${esc(e.fields)}</td><td style="font-size:0.75rem;color:var(--text-secondary);">${esc(e.notes)}</td></tr>`).join('')}
        </tbody></table>`)]);

    const m = d.master_csv;
    sections.push(['dm-songs', '🎵 Songs table', card('dm-songs', `🎵 Songs — the library table (${num(m.rows)} rows)`, `
        <div class="dm-path">${esc(m.link)} → ${esc(m.path)}</div>
        <table class="data-table"><thead><tr><th>Column</th><th>Example</th></tr></thead><tbody>${
        m.columns.map(c => `<tr><td><code>${esc(c)}</code></td><td style="color:var(--text-secondary);font-size:0.75rem;">${esc(String(m.sample[c] ?? '')).slice(0, 140)}</td></tr>`).join('')}</tbody></table>`)]);

    const s = d.storage;
    sections.push(['dm-storage', '🗂 Storage layout', card('dm-storage', '🗂 How files are stored', `
        <div class="dm-grid">
            <div><div class="dm-k">Layout (both sides)</div><code>${esc(s.layout)}</code></div>
            <div><div class="dm-k">Local</div><code>${esc(s.local_root)}</code></div>
            <div><div class="dm-k">Google Drive</div><code>${esc(s.drive_root)}</code></div>
            <div><div class="dm-k">Archive</div>${esc(s.archive)}</div>
            <div><div class="dm-k">Per song</div><code>${esc(s.per_song_files)}</code></div>
            <div><div class="dm-k">Per album</div><code>${esc(s.per_album_files)}</code></div>
        </div>
        <pre class="dm-pre">LIBRARY/
├── The Beatles/
│   └── 1968 - The White Album/
│       ├── 01 Back In The U.S.S.R.m4a
│       ├── 01 Back In The U.S.S.R.m4a.json          ← metadata sidecar
│       ├── 01 Back In The U.S.S.R.m4a.lyrics.json   ← lyrics sidecar
│       ├── 01 Back In The U.S.S.R.m4a.COVER.jpg     ← song cover
│       ├── 2-01 Birthday.m4a                        ← disc 2
│       ├── album.json                               ← album sidecar
│       └── The Beatles.1968 - The White Album.Album.Cover.jpg
├── Techno Blazer/Singles/…                          ← no album
└── _replaced/&lt;date&gt;/…                               ← worse / identical copies (kept, not deleted)</pre>
        <div class="dm-k" style="margin-top:0.5rem;">Decorations on disk now</div>
        <div class="dm-grid">${Object.entries(s.counts).map(([k, v]) => `<div><div class="dm-k">${esc(k.replace(/_/g, ' '))}</div><b>${num(v)}</b></div>`).join('')}</div>
        <div class="dm-k" style="margin-top:0.5rem;">Other folders</div>
        <table class="data-table"><tbody>${Object.entries(s.other_roots).map(([k, v]) => `<tr><td>${esc(k)}</td><td><code>${esc(v)}</code></td></tr>`).join('')}</tbody></table>`)]);

    sections.push(['dm-sidecars', '🏷 Sidecars', card('dm-sidecars', '🏷 Sidecars — how each file is decorated', d.sidecars.map(sc => `
        <div class="dm-sub"><b><code>${esc(sc.file)}</code></b> — ${esc(sc.what)}
            ${sc.sample_path ? `<div class="dm-path">example: ${esc(sc.sample_path)}</div>${shape(sc.shape)}` : '<div class="dm-path">no example on disk yet</div>'}</div>`).join(''))]);

    sections.push(['dm-playlists', '📜 Playlists', card('dm-playlists', '📜 Playlist schemas', d.playlists.map(p => `
        <div class="dm-sub"><b>${esc(p.name)}</b>${p.count != null ? ` · ${num(p.count)}` : ''}<div class="dm-path">${esc(p.where)}</div>
            ${p.shape ? shape(p.shape) : ''}${p.m3u_head ? `<div class="dm-k">M3U head</div><pre class="dm-pre">${esc(p.m3u_head)}</pre>` : ''}</div>`).join(''))]);

    if (d.sources) sections.push(['dm-sources', '🛰 Sources & agents', card('dm-sources', '🛰 Sources — chart agents and APIs', `
        <table class="data-table"><thead><tr><th>Kind</th><th>Name</th><th>Where</th><th>Chart id</th><th>Latest</th><th>Entries</th></tr></thead><tbody>${
        d.sources.map(x => `<tr><td>${x.kind === 'api' ? '🔌 API' : x.kind === 'awards agent' ? '🏆 awards agent' : '🤖 chart agent'}</td><td><strong>${esc(x.name || '')}</strong>${x.region ? ` <span style="color:var(--text-muted);">· ${esc(x.region)}</span>` : ''}</td>
            <td style="font-size:0.75rem;"><code>${esc(x.where || '')}</code></td><td><code>${esc(x.id || '')}</code></td><td>${esc(x.date || '')}</td>
            <td>${x.kind === 'api' ? '' : (x.entries ? num(x.entries) : '<span style="color:#f87171;">none yet</span>')}</td></tr>`).join('')}</tbody></table>`)]);
    if (d.hosted) sections.push(['dm-hosted', '🌐 Hosted', card('dm-hosted', '🌐 Published site & hosted database', `
        <div class="dm-grid">${Object.entries(d.hosted).map(([k, v]) => `<div><div class="dm-k">${esc(k)}</div>${esc(v)}</div>`).join('')}</div>`)]);

    Object.entries(d.databases).forEach(([dbname, tables], i) => {
        const id = `dm-db-${i}`;
        sections.push([id, `🗄 ${dbname}`, card(id, `🗄 ${esc(dbname)} (${tables.length} tables)`, tables.map(t => `
            <details class="dm-table"><summary><code>${esc(t.table)}</code> <span class="dm-n">${num(t.rows)} rows · ${t.columns.length} columns</span>
                ${t.note ? `<span class="dm-note">${esc(t.note)}</span>` : ''}</summary>${cols(t.columns)}</details>`).join(''))]);
    });

    body.innerHTML = sections.map(x => x[2]).join('');
    const toc = document.getElementById('dmToc');
    if (toc) toc.innerHTML = sections.map(([id, label]) => `<a class="pill-link dm-toc" onclick="document.getElementById('${id}').scrollIntoView({behavior:'smooth'})">${label}</a>`).join('');
}
