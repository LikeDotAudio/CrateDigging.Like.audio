/* Genre emojis — one map for the whole app.
   App.genreIcon(name)  → emoji for any genre string (crate names like "Soul/R&B", Apple / MusicBrainz genres like
                          "Hip-Hop/Rap", "Singer/Songwriter", "K-Pop"); 🎵 when nothing matches.
   App.genreLabel(name) → "emoji name", escaped, ready for a table cell.
   Order matters: the first rule whose pattern matches wins (so "K-Pop" is 🇰🇷 before "Pop" is 🌟). */
(function () {
    const App = window.App = window.App || {};
    const RULES = [
        [/spoken|podcast|comedy|audiobook|talk/i, '🎙️'],
        [/soundtrack|score|film|tv|musical|anime/i, '🎬'],
        [/classical|opera|orchestr|baroque/i, '🎻'],
        [/ambient|new age|meditat|relax/i, '🌊'],
        [/hip.?hop|rap|trap|drill/i, '🎤'],
        [/jazz|swing|bebop/i, '🎷'],
        [/soul|r&b|rnb|funk|motown|disco/i, '🪩'],
        [/blues/i, '🎺'],
        [/folk|singer.?songwriter|acoustic/i, '🌲'],
        [/country|americana|bluegrass/i, '🤠'],
        [/k-?pop|korean/i, '🇰🇷'],
        [/j-?pop|japan/i, '🇯🇵'],
        [/latin|reggaeton|salsa|bachata|urbano|cumbia|mexican/i, '💃'],
        [/afro|amapiano/i, '🌍'],
        [/reggae|ska|dancehall|dub\b/i, '🌴'],
        [/world|international|bollywood|indian/i, '🌍'],
        [/electro|dance|house|techno|edm|trance|dubstep|drum/i, '🎛️'],
        [/metal|hardcore/i, '⚡'],
        [/punk|emo|grunge/i, '🧷'],
        [/alternative|indie/i, '🎧'],
        [/rock/i, '🎸'],
        [/christian|gospel|worship/i, '🙏'],
        [/child|kids/i, '🧸'],
        [/holiday|christmas/i, '🎄'],
        [/pop/i, '🌟'],
    ];
    function genreIcon(name) {
        const n = String(name || '');
        for (const [re, icon] of RULES) if (re.test(n)) return icon;
        return '🎵';
    }
    const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    App.genreIcon = genreIcon;
    App.genreLabel = name => name ? `${genreIcon(name)} ${esc(name)}` : '';
})();
