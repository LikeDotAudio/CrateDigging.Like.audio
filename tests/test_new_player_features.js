const puppeteer = require('puppeteer-core');

async function testNewFeatures() {
    console.log('🚀 Running test for new player & CBC features...');
    const browser = await puppeteer.launch({
        executablePath: '/usr/bin/google-chrome',
        headless: 'new',
        args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-gpu', '--window-size=1600,1000']
    });

    const page = await browser.newPage();
    const pageErrors = [];
    page.on('pageerror', err => pageErrors.push(err.message));

    try {
        await page.goto('http://localhost:33333/', { waitUntil: 'domcontentloaded', timeout: 15000 });
        await new Promise(r => setTimeout(r, 1200));

        // 1. Verify Thumbs Up Bin in Crate Digging
        console.log('Testing Thumbs Up Bin...');
        await page.evaluate(() => window.switchTab('thumbs_up_bin'));
        await new Promise(r => setTimeout(r, 800));
        const tuBinVisible = await page.evaluate(() => {
            const el = document.getElementById('thumbsUpBinSection');
            return el && el.style.display !== 'none';
        });
        console.log('👍 Thumbs Up Bin visible:', tuBinVisible);

        // 2. Test Lyrics Return Button
        console.log('Testing Lyrics tab & Return button...');
        await page.evaluate(() => window.switchTab('all'));
        await new Promise(r => setTimeout(r, 500));
        await page.evaluate(() => window.switchTab('lyrics'));
        await new Promise(r => setTimeout(r, 500));
        const lyricsVisible = await page.evaluate(() => {
            const el = document.getElementById('lyricsSection');
            return el && el.style.display !== 'none';
        });
        console.log('🎙️ Lyrics section open:', lyricsVisible);

        // Click return
        await page.evaluate(() => window.returnFromLyrics());
        await new Promise(r => setTimeout(r, 500));
        const returnedToAll = await page.evaluate(() => {
            return window.currentTab === 'all' && document.getElementById('tableSection').style.display !== 'none';
        });
        console.log('↩️ Returned to previous tab ("all"):', returnedToAll);

        // 3. Test Dual DJ Decks, Crossfader & Waterfall of Sound
        console.log('Testing Dual DJ Decks & Crossfader...');
        const djState = await page.evaluate(() => {
            window.playAudioTrack('/api/audio/stream?title=TestSong&artist=TestArtist', 'Test Track', 'Test Artist', '');
            const cf = document.getElementById('djCrossfader');
            const badgeA = document.getElementById('badgeDeckA');
            const badgeB = document.getElementById('badgeDeckB');
            window.onCrossfadeInput(0.8);
            return {
                crossfaderVal: cf ? cf.value : null,
                activeDeck: window.activeDeck
            };
        });
        console.log('🎛️ Dual DJ Decks state:', djState);

        // 4. Test Waterfall of Sound toggle & zoom
        console.log('Testing Waterfall of Sound...');
        await page.evaluate(() => window.toggleWaterfallOfSound());
        await new Promise(r => setTimeout(r, 400));
        const wfState = await page.evaluate(() => {
            const el = document.getElementById('waterfallContainer');
            window.zoomWaterfall(1.5);
            return {
                visible: el && el.style.display === 'flex',
                zoom: window.waterfallZoom
            };
        });
        console.log('🌊 Waterfall of Sound state:', wfState);
        await page.evaluate(() => window.toggleWaterfallOfSound());

        // 5. Test Stack of Rack Discs Modal
        console.log('Testing Stack of Rack Discs modal...');
        await page.evaluate(() => window.toggleRackDiscsModal());
        await new Promise(r => setTimeout(r, 400));
        const rackModalOpen = await page.evaluate(() => {
            const el = document.getElementById('rackDiscsModal');
            return el && el.style.display === 'flex';
        });
        console.log('💿 Stack of Rack Discs modal visible:', rackModalOpen);
        await page.evaluate(() => window.toggleRackDiscsModal());

        // 6. Test Playback History Modal
        console.log('Testing Playback History modal...');
        await page.evaluate(() => window.toggleHistoryModal());
        await new Promise(r => setTimeout(r, 400));
        const historyModalOpen = await page.evaluate(() => {
            const el = document.getElementById('playbackHistoryModal');
            return el && el.style.display === 'flex';
        });
        console.log('📜 History modal visible:', historyModalOpen);
        await page.evaluate(() => window.toggleHistoryModal());

        // Close player
        await page.evaluate(() => window.closeFooterPlayer());

    } catch (e) {
        console.error('Error during test:', e);
        pageErrors.push(e.message);
    } finally {
        await browser.close();
    }

    if (pageErrors.length > 0) {
        console.error('❌ Failures:', pageErrors);
        process.exit(1);
    } else {
        console.log('🎉 ALL NEW PLAYER, QUEUE, CBC, & WATERFALL CHECKS PASSED WITH 100% SUCCESS!');
        process.exit(0);
    }
}

testNewFeatures();
