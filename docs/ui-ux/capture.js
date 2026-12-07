// Screenshot setiap layar WE Photobooth untuk docs/ui-ux-we-photobooth.pdf.
// Butuh server LAN yang jalan di https://localhost dan Google Chrome. Jalankan: npm i && npm run pdf
// AI, pesanan, Midtrans, dan kamera ditiru: tidak ada biaya OpenAI, tagihan, atau data baru di database,
// dan kata sandi kamera asli tidak ikut terpotret. Dasbor operator dan kartu pembayaran memakai data asli
// (server key sudah disamarkan oleh server).
const { chromium } = require('playwright-core');
const fs = require('fs');
const path = require('path');
const BASE = process.env.BASE || 'https://localhost';
const OUT = path.join(__dirname, 'shots');
const ANTREAN = path.join(__dirname, '../../design/img/antrean.jpg');
const AREA = 'saung';
fs.mkdirSync(OUT, { recursive: true });

const json = (route, body, status = 200) =>
  route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
const order = { code: 'DEMO2345', status: 'paid', total: 25000, areas: [AREA], pay_method: 'midtrans', pay_state: 'settlement',
  photos: [{ area: AREA, url: `comp/${AREA}.jpg` }] };

async function mockKiosk(page) {
  await page.route('**/api/health', r => json(r, { ok: true, ai: false }));
  await page.route('**/api/blend**', r => r.abort());
  await page.route(/\/api\/camera(\?.*)?$/, r => json(r, { source: 'kiosk', state: 'ok', interval: 10 }));
  await page.route('**/api/captures**', r => json(r, { items: [] }));
  await page.route(/\/api\/orders(\/.*)?$/, r => {
    const u = r.request().url(), post = r.request().method() === 'POST';
    if (post && u.endsWith('/charge')) // QRIS sandbox tiruan; QR-nya bukan tagihan sungguhan
      return json(r, { provider: 'midtrans', env: 'sandbox', qr_string: '00020101021226620014COM.GO-JEK.WWW0118DEMO2345SANDBOX5204581253033605802ID5912WE PHOTOBOOTH6007BANDUNG6304ABCD', total: 25000, expires_in: 900 });
    if (u.endsWith('/status')) return json(r, { code: 'DEMO2345', status: 'paid', pay_state: 'settlement', total: 25000 });
    if (post && u.endsWith('/photos')) return json(r, order);
    if (post) return json(r, { ...order, status: 'pending', areas: [], photos: [] });
    if (u.endsWith('/DEMO2345')) return json(r, order);
    return json(r, { error: 'tidak ditemukan' }, 404);
  });
  await page.route('**/comp/*.jpg', r => r.fulfill({ path: `${OUT}/comp-${r.request().url().split('/').pop()}` }));
}

// halaman pengaturan: kamera RTSP contoh yang tersambung, tanpa kata sandi asli
async function mockCamera(page) {
  await page.route('**/api/camera/settings', r => json(r, { agent_ready: true, settings: {
    source: 'rtsp', rtsp_url: 'rtsp://admin:contoh@192.168.1.62:554/Streaming/Channels/101',
    transport: 'tcp', interval: 10, mirror: true, keep: 60 } }));
  await page.route(/\/api\/camera(\?.*)?$/, r => json(r, { state: 'ok', agent_alive: true, frame_age: 4, source: 'rtsp', interval: 10 }));
  await page.route('**/api/captures', r => json(r, { items: [{ id: 'demo', t: Date.now() / 1000 }] }));
  await page.route('**/api/captures/demo.jpg', r => r.fulfill({ path: ANTREAN }));
}

const wait = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  const open = async (w, h, extra = {}) => {
    const c = await browser.newContext({ viewport: { width: w, height: h }, ignoreHTTPSErrors: true, deviceScaleFactor: 2, ...extra });
    return c.newPage();
  };
  const shot = (p, name, full = false) => p.screenshot({ path: `${OUT}/${name}.jpg`, type: "jpeg", quality: 82, fullPage: full });

  // kiosk: lanskap, potret, ponsel. Urutan alur: bayar -> lunas -> cari foto -> area -> cetak
  for (const [tag, w, h, q] of [['l', 1280, 800, 'mode=landscape'], ['p', 800, 1280, 'mode=portrait'], ['m', 430, 900, '']]) {
    const p = await open(w, h, tag === 'm' ? { isMobile: true, hasTouch: true } : {});
    await mockKiosk(p);
    await p.goto(`${BASE}/?${q}`, { waitUntil: 'networkidle' });
    await wait(4000); await shot(p, `${tag}-depan`);
    await p.click('#spotYes'); await wait(1500); await shot(p, `${tag}-bayar`);
    await p.click('#payBtn'); await wait(1500); await shot(p, `${tag}-qris`);
    await wait(3500); await shot(p, `${tag}-lunas`);
    await wait(4000); await shot(p, `${tag}-cari`);
    await p.evaluate(() => pickCap(S.caps[0])); await wait(4000);
    await p.evaluate(a => { S.view = a; S.pick = [a]; rArea(); }, AREA); await wait(1500);
    await shot(p, `${tag}-area`);
    if (tag === 'l') { // foto gabungan dipakai ulang di halaman softcopy
      const b64 = await p.evaluate(async a => {
        const b = await (await fetch(await compose(S.cap, areaOf(a)))).blob();
        return new Promise(r => { const f = new FileReader(); f.onload = () => r(f.result.split(',')[1]); f.readAsDataURL(b); });
      }, AREA);
      fs.writeFileSync(`${OUT}/comp-${AREA}.jpg`, Buffer.from(b64, 'base64'));
    }
    await p.evaluate(() => go('cetak')); await wait(6000); await shot(p, `${tag}-cetak`);
    if (tag === 'l') {
      await p.evaluate(a => zoom(a), AREA); await wait(1500); await shot(p, `${tag}-zoom`);
      await p.evaluate(() => lbShow(false)); await wait(14000); await shot(p, `${tag}-selesai`);
    }
    await p.evaluate(() => go('scan')); await wait(1200); await shot(p, `${tag}-scan`);
    await p.context().close();
  }

  // halaman softcopy di ponsel tamu
  {
    const p = await open(430, 900, { isMobile: true, hasTouch: true });
    await mockKiosk(p);
    await p.goto(`${BASE}/hasil.html?o=DEMO2345`, { waitUntil: 'networkidle' }); await wait(1500);
    await shot(p, 'hasil', true);
    await p.context().close();
  }

  // halaman petugas: PIN lalu isi
  for (const page of ['pengaturan', 'operator']) {
    const p = await open(1280, 800);
    if (page === 'pengaturan') await mockCamera(p);
    await p.goto(`${BASE}/${page}.html`, { waitUntil: 'networkidle' }); await wait(800);
    await shot(p, `${page}-pin`);
    await p.fill('#pin', process.env.ADMIN_PIN || '1234'); await p.press('#pin', 'Enter'); await wait(3500);
    if (page === 'operator') { await shot(p, page, true); await p.context().close(); continue; }
    // client key dan merchant ID asli tidak ikut dokumen; halaman panjang dipotong per bagian
    await p.evaluate(() => { document.querySelector('#ckey').value = 'SB-Mid-client-xxxxxxxx'; document.querySelector('#mid').value = 'G000000000'; document.querySelector('#skeyHint').textContent = 'Tersimpan: SB-Mid-••••xxxx. Kosongkan kolom untuk tetap memakai kunci ini.'; });
    const yPay = await p.evaluate(() => [...document.querySelectorAll('h2,h1')].find(e => e.textContent.trim() === 'Penyedia').getBoundingClientRect().top + scrollY);
    const yLog = await p.evaluate(() => [...document.querySelectorAll('h2')].find(e => e.textContent.startsWith('Jejak')).getBoundingClientRect().top + scrollY);
    await p.screenshot({ path: `${OUT}/pengaturan-kamera.jpg`, type: "jpeg", quality: 82, fullPage: true, clip: { x: 0, y: 0, width: 1280, height: yPay - 140 } });
    await p.screenshot({ path: `${OUT}/pengaturan-bayar.jpg`, type: "jpeg", quality: 82, fullPage: true, clip: { x: 0, y: yPay - 150, width: 1280, height: yLog - yPay + 100 } });
    await p.context().close();
  }
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
