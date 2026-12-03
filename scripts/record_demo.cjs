'use strict';
// DEMO-04/05: record an English walkthrough of the real dispatcher UI with Playwright.
// Recording-only helper: no mocks, no fixtures, no app changes; cursor and captions are overlays.
// Usage (Playwright installed outside Git, e.g. in .work/demo-04/rec):
//   NODE_PATH=.work/demo-04/rec/node_modules node scripts/record_demo.cjs --rehearse
//   NODE_PATH=.work/demo-04/rec/node_modules node scripts/record_demo.cjs --out .work/demo-04/video
// Env: DEMO_URL (default https://itai.fblrkus.ru/).
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const URL = process.env.DEMO_URL || 'https://itai.fblrkus.ru/';
const REHEARSE = process.argv.includes('--rehearse');
const outIdx = process.argv.indexOf('--out');
const OUT = path.resolve(outIdx > 0 ? process.argv[outIdx + 1] : '.work/demo-04/video');
const PACE = REHEARSE ? 0.15 : 1; // rehearsal runs every step and assertion, just faster
const VIEW = { width: 1600, height: 900 }; // rendered at 1600x900, video downscaled to 1280x720
const log = [];
const note = (k, v) => { log.push({ t: new Date().toISOString(), k, v }); console.log(k, JSON.stringify(v)); };

async function overlays(page) {
  await page.evaluate(() => {
    if (document.getElementById('demo-cursor')) return;
    const c = document.createElement('div');
    c.id = 'demo-cursor';
    c.innerHTML = '<svg width="28" height="28" viewBox="0 0 24 24"><path d="M5 3L19 12L12 13L9 20L5 3Z" fill="white" stroke="black" stroke-width="1.5" stroke-linejoin="round"/></svg>';
    c.style.cssText = 'position:fixed;z-index:999999;pointer-events:none;left:-40px;top:-40px;filter:drop-shadow(1px 1px 2px rgba(0,0,0,.4))';
    document.body.appendChild(c);
    document.addEventListener('mousemove', (e) => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; });
    const b = document.createElement('div');
    b.id = 'demo-subtitle';
    b.style.cssText = 'position:fixed;left:50%;bottom:18px;transform:translateX(-50%);max-width:1300px;z-index:999998;pointer-events:none;padding:10px 22px;border-radius:10px;background:rgba(20,24,22,.86);color:#fff;font:500 22px/1.35 -apple-system,"Segoe UI",sans-serif;text-align:center;opacity:0;transition:opacity .3s';
    document.body.appendChild(b);
  });
}

const wait = (page, ms) => page.waitForTimeout(Math.round(ms * PACE));

async function say(page, text, ms = 3000) {
  await page.evaluate((t) => {
    const b = document.getElementById('demo-subtitle');
    b.textContent = t || '';
    b.style.opacity = t ? '1' : '0';
  }, text);
  note('caption', text);
  if (text) await wait(page, ms);
}

// Fails loudly: a missing element aborts rehearsal/recording instead of being skipped.
async function visible(loc, label) {
  try { await loc.waitFor({ state: 'visible', timeout: 15000 }); }
  catch (e) { throw new Error(`STEP FAIL: "${label}" not visible (${e.message.split('\n')[0]})`); }
  note('ok', label);
  return loc;
}

async function hover(page, loc, label, ms = 600) {
  await visible(loc, label);
  await loc.scrollIntoViewIfNeeded();
  const b = await loc.boundingBox();
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 18 });
  await wait(page, ms);
}

async function click(page, loc, label, after = 1200) {
  await hover(page, loc, label, 400);
  await loc.click();
  await wait(page, after);
}

async function select(page, loc, value, label) {
  await hover(page, loc, label, 500);
  await loc.selectOption(value);
  await wait(page, 1000);
}

async function scrollTo(page, loc, label, block = 'start') {
  await visible(loc, label);
  await loc.evaluate((el, block) => el.scrollIntoView({ behavior: 'smooth', block }), block);
  await page.waitForTimeout(1200);
}

const text = (page, sel) => page.locator(sel).first().innerText();
async function metrics(page) {
  return (await text(page, 'section[aria-label="Summary metrics for the selected strategy"]')).replace(/\s+/g, ' ');
}

async function idle(page, label, timeout = 240000) {
  const t0 = Date.now();
  await page.waitForTimeout(500);
  await page.locator('.dv-busy').waitFor({ state: 'detached', timeout });
  note('compute', { label, seconds: (Date.now() - t0) / 1000 });
}

async function minuteTo(page, target) {
  const slider = page.getByRole('slider', { name: 'Simulation minute' });
  await hover(page, slider, 'timeline slider', 300);
  await slider.focus();
  for (let i = 0; i < 400; i++) {
    const v = +(await slider.inputValue());
    if (v === target) return;
    await page.keyboard.press(v < target ? 'ArrowRight' : 'ArrowLeft');
    await page.waitForTimeout(REHEARSE ? 5 : 40);
  }
  throw new Error(`STEP FAIL: timeline did not reach minute ${target}`);
}

async function checkMotion(page) {
  const samples = await page.evaluate(async () => {
    const poses = new Set();
    const heights = new Set();
    const end = performance.now() + 1000;
    while (performance.now() < end) {
      poses.add([...document.querySelectorAll('.dv-truck')].map((el) => el.getAttribute('transform')).join('|'));
      heights.add(document.querySelector('.dv-vans').getBoundingClientRect().height);
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
    return { uniquePoses: poses.size, heights: [...heights] };
  });
  note('smooth-motion', samples);
  if (samples.uniquePoses < 10 || samples.heights.length !== 1 || samples.heights[0] !== 70)
    throw new Error('CHECK FAIL: smooth van motion or stable status strip');
}

async function flow(page) {
  const expect = (cond, msg) => { if (!cond) throw new Error(`CHECK FAIL: ${msg}`); note('check', msg); };
  await page.goto(URL, { waitUntil: 'networkidle', timeout: 180000 });
  await overlays(page);
  await idle(page, 'initial three strategies');
  await visible(page.getByText('Applied configuration:'), 'applied configuration');
  await page.mouse.move(800, 300);

  // 1. Context
  await say(page, 'Rebalance: a dispatcher for shared e-scooters in Minneapolis', 3500);
  await hover(page, page.getByText('Synthetic simulation using Minneapolis 2024 data'), 'synthetic badge');
  await say(page, 'Synthetic simulation built on 2024 open trip data, not real operator results', 4000);
  await hover(page, page.getByText('Applied configuration:'), 'applied configuration');
  await say(page, 'One scenario: Mon June 10, 2024, 10:00–17:00, 175 scooters, 3 vans × 10, all start empty', 5000);

  // 2. Same-scenario comparison
  const m0 = await metrics(page);
  note('metrics-sa-default', m0);
  expect(/Complete/.test(m0) && /\b189\b/.test(m0) && /148\.2/.test(m0), 'default SA: complete, makespan 189 min, 148.2 km');
  const tabs = page.getByRole('group', { name: 'Strategy shown on the map' });
  await say(page, 'Three strategies run in the same environment with the same seeds', 2500);
  await click(page, tabs.getByRole('button', { name: 'No redistribution' }), 'tab none', 800);
  await hover(page, page.getByText('Remaining imbalance').first(), 'imbalance metric');
  await say(page, 'No redistribution: 33 scooters of imbalance remain', 3500);
  note('metrics-none', await metrics(page));
  await click(page, tabs.getByRole('button', { name: 'Greedy' }), 'tab greedy', 800);
  const mg = await metrics(page);
  note('metrics-greedy', mg);
  await say(page, 'Greedy baseline: best scooters-per-km transfers first, then feasibility checks', 4000);
  await say(page, `Greedy here: makespan ${(mg.match(/Makespan (\d+)/) || [])[1]} min, ${(mg.match(/([\d.]+) km/) || [])[1]} km in total`, 3500);
  await click(page, tabs.getByRole('button', { name: /Simulated annealing/ }), 'tab sa', 800);
  await hover(page, page.getByText('Makespan').first(), 'makespan metric');
  await say(page, 'Simulated annealing: imbalance 0, makespan 189 min, 148.2 km in total', 4500);
  await say(page, 'Makespan = when the last van finishes. A heuristic, not a proven optimum', 4000);

  // 3. Map, routes and route sheets
  await scrollTo(page, page.getByRole('heading', { name: 'Map and van routes' }), 'map heading');
  await page.mouse.move(640, 520, { steps: 20 });
  await say(page, 'Each van route follows directed street edges; Dijkstra picks fastest paths', 4000);
  await scrollTo(page, page.getByRole('heading', { name: 'Route sheets' }), 'route sheets', 'start');
  const vans = page.getByRole('tablist', { name: 'Van' });
  await say(page, 'Route sheets: pickups, drop-offs and street routes for each van', 3000);
  await click(page, vans.getByRole('tab', { name: 'Van 2' }), 'route sheet van 2', 1500);
  await click(page, vans.getByRole('tab', { name: 'Van 1' }), 'route sheet van 1', 1500);

  // 4. Playback
  await click(page, page.getByRole('tab', { name: 'Roads' }), 'roads tab for full-map playback', 500);
  await scrollTo(page, page.getByRole('heading', { name: 'Map and van routes' }), 'map heading');
  await minuteTo(page, 5);
  await select(page, page.getByLabel('Playback speed'), '1', 'playback speed');
  await scrollTo(page, page.getByRole('heading', { name: 'Map and van routes' }), 'map heading');
  await say(page, 'Smooth van movement along timed street edges', 2000);
  await click(page, page.getByRole('button', { name: 'Play' }), 'play', 0);
  await checkMotion(page);
  await say(page, '1 simulated minute per second · van number and cargo above each van', 5500);
  await click(page, page.getByRole('button', { name: 'Pause' }), 'pause', 500);
  await minuteTo(page, 30);
  await wait(page, 1200);

  // 5. Road closure and replanning
  await click(page, page.getByRole('tab', { name: 'Roads' }), 'roads tab', 1000);
  await say(page, 'At 10:30 we close road 17049, ahead of Van 1, for 120 minutes', 3500);
  const search = page.getByPlaceholder('Road ID');
  await hover(page, search, 'road search', 300);
  await search.click();
  await search.pressSequentially('17049', { delay: REHEARSE ? 5 : 90 });
  await wait(page, 600);
  await click(page, page.getByRole('button', { name: 'Van 1 · 17049' }), 'road 17049', 800);
  expect((await page.locator('#dv-dur').inputValue()) === '120', 'closure duration 120 min');
  await click(page, page.getByRole('button', { name: 'Close road now' }), 'close road', 0);
  await say(page, 'The server recalculates; the past is kept, the timeline stays at minute 30', 1500);
  await idle(page, 'closure recompute');
  await wait(page, 1500);
  const m1 = await metrics(page);
  note('metrics-sa-closure', m1);
  const logText = (await text(page, 'ol[aria-label="Event log"]')).replace(/\s+/g, ' ');
  note('event-log', logText);
  const replans = +(m1.match(/replans: (\d+)/) || [])[1];
  expect(replans >= 1, `closure caused ${replans} replan(s)`);
  expect(/17049/.test(logText), 'event log mentions road 17049');
  await scrollTo(page, page.getByRole('heading', { name: 'Event log' }), 'event log', 'center');
  await page.mouse.move(1400, 620, { steps: 15 });
  await say(page, `Event log: closure, Van 1 replans its next leg, reopening later (replans: ${replans})`, 5000);
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
  await page.waitForTimeout(1200);
  await hover(page, page.getByText('Total distance of all vans').first(), 'distance metric');
  const km = (m1.match(/([\d.]+) km/) || [])[1];
  const mk = (m1.match(/Makespan (\d+)/) || [])[1];
  await say(page, `After replanning: makespan ${mk} min, ${km} km, imbalance still 0`, 4000);
  await scrollTo(page, page.getByRole('heading', { name: 'Map and van routes' }), 'map heading');
  // Zoom the real map (mouse wheel) onto the closed edge so the red segment is readable.
  const closed = page.locator('path.dv-closed').first();
  await visible(closed, 'closed road on map');
  for (let i = 0; i < 13; i++) {
    const b = await closed.boundingBox();
    await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 6 });
    await page.mouse.wheel(0, -200);
    await page.waitForTimeout(REHEARSE ? 30 : 250);
  }
  await page.mouse.move(700, 460, { steps: 15 });
  await select(page, page.getByLabel('Playback speed'), '1', 'playback speed after closure');
  await click(page, page.getByRole('button', { name: 'Play' }), 'play after closure', 0);
  await say(page, 'Van 1 continues on its recalculated route; nothing teleports', 2600);
  await click(page, page.getByRole('button', { name: 'Pause' }), 'pause', 300);
  const cb = await closed.boundingBox();
  await page.mouse.move(cb.x + cb.width / 2 + 90, cb.y + cb.height / 2 + 70, { steps: 15 }); // point near, not over, the red edge
  await say(page, 'Road 17049 (red) stays closed until minute 150, then reopens', 4000);
  await click(page, page.getByRole('button', { name: 'Fit map' }), 'fit map', 800);

  // 6. Comparison table
  await scrollTo(page, page.getByRole('heading', { name: 'Strategy comparison' }), 'comparison', 'center');
  await page.mouse.move(700, 450, { steps: 15 });
  await say(page, 'Comparison table: makespan, imbalance, distance, replans; compute time measured separately', 5000);

  // 7. Morning limitation
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
  await page.waitForTimeout(1000);
  await click(page, page.getByRole('tab', { name: 'Experiment' }), 'experiment tab', 800);
  await select(page, page.locator('#dv-period'), 'morning', 'time slot morning');
  await say(page, 'Limitation: the 07:00–10:00 morning slot under peak traffic', 2500);
  await click(page, page.getByRole('button', { name: 'Apply and recalculate' }), 'apply morning', 0);
  await idle(page, 'morning three strategies');
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
  await page.waitForTimeout(1000);
  const m2 = await metrics(page);
  note('metrics-sa-morning', m2);
  await hover(page, page.getByText(/Complete|Incomplete/).first(), 'task status morning');
  await say(page, /Incomplete/.test(m2)
    ? `Morning: not finished within 180 min; ${(m2.match(/imbalance (\d+)/) || [])[1]} scooters of imbalance remain (SA)`
    : 'Morning: this run completes, but most morning benchmark runs do not', 5000);

  // 8. Operations with batteries and depot
  await scrollTo(page, page.getByRole('heading', { name: 'Map and van routes' }), 'map heading');
  await click(page, page.getByRole('button', { name: 'Operations' }), 'operations mode', 1000);
  await say(page, 'Operations mode: customer trips, batteries and one modeled depot', 3000);
  const bat = page.getByLabel('Enable batteries and depot');
  await hover(page, bat, 'batteries checkbox', 300);
  if (!(await bat.isChecked())) await bat.check();
  await wait(page, 800);
  await hover(page, page.locator('#dv-places'), 'charging places', 800);
  await say(page, 'Synthetic North Loop depot: 20 charging places, 240 min full charge', 3500);
  await click(page, page.getByRole('button', { name: 'Apply and recalculate' }), 'apply operations', 0);
  await idle(page, 'operations three strategies');
  await click(page, page.getByRole('tab', { name: 'Roads' }), 'roads tab for customer trips', 500);
  await minuteTo(page, 1);
  const rideLayer = page.locator('.dv-rides-toggle input');
  expect(await rideLayer.isChecked(), 'customer-trip layer enabled');
  await visible(page.locator('.dv-customer-trip').first(), 'active schematic customer ride');
  await select(page, page.getByLabel('Playback speed'), '1', 'customer trip playback speed');
  await scrollTo(page, page.getByRole('heading', { name: 'Map and van routes' }), 'customer trip map');
  await click(page, page.getByRole('button', { name: 'Play' }), 'play customer trips', 0);
  await say(page, 'Customer rides: schematic zone connections, not GPS tracks', 5500);
  await click(page, page.getByRole('button', { name: 'Pause' }), 'pause customer trips', 500);
  await select(page, page.getByLabel('Playback speed'), '60', 'playback speed ops');
  await click(page, page.getByRole('button', { name: 'Play' }), 'play ops', 0);
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
  await say(page, 'Served requests, operating profit and the penalised objective are separate numbers', 4500);
  await page.waitForTimeout(REHEARSE ? 1000 : 3000);
  const m3 = await metrics(page);
  note('metrics-sa-operations', m3);
  await hover(page, page.getByText('SOC and depot (now)'), 'SOC metric');
  await say(page, 'Mean charge and depot stock change over time; routine charging is rare here', 4000);
  await hover(page, page.getByText('Operating profit'), 'profit metric');
  await say(page, 'Better service is not automatically more profit; units are model units, not dollars', 4500);
  const pause = page.getByRole('button', { name: 'Pause' });
  if (await pause.isVisible()) await click(page, pause, 'pause ops', 500);

  // 9. Assumptions and close
  await click(page, page.getByRole('button', { name: 'Model assumptions' }), 'model assumptions', 1500);
  await say(page, 'Every assumption and data source is listed in the app', 3500);
  await click(page, page.getByRole('button', { name: 'Close', exact: true }), 'close modal', 800);
  await say(page, 'Rebalance · itai.fblrkus.ru · github.com/FblRKUS/itai-hackathon', 4500);
  for (let i = 0; i < 8; i++) { await page.mouse.move(900 + i * 6, 80 + (i % 2) * 6, { steps: 4 }); await wait(page, 250); }
  await say(page, '');
  await wait(page, 1500);
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({
    viewport: VIEW,
    ...(REHEARSE ? {} : { recordVideo: { dir: OUT, size: { width: 1280, height: 720 } } }),
  });
  const page = await context.newPage();
  const errors = [];
  page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
  page.on('pageerror', (e) => errors.push(String(e)));
  let ok = false;
  const started = new Date().toISOString();
  try {
    await flow(page);
    ok = true;
  } catch (e) {
    console.error(e.message);
    await page.screenshot({ path: path.join(OUT, 'failure.png') });
  } finally {
    const video = page.video();
    await context.close();
    if (video) {
      const dest = path.join(OUT, 'raw.webm');
      fs.copyFileSync(await video.path(), dest);
      note('video', dest);
    }
    await browser.close();
    fs.writeFileSync(path.join(OUT, REHEARSE ? 'rehearsal-log.json' : 'recording-log.json'),
      JSON.stringify({ url: URL, started, finished: new Date().toISOString(), ok, consoleErrors: errors, log }, null, 2));
    console.log(ok ? (REHEARSE ? 'REHEARSAL PASSED' : 'RECORDING DONE') : 'FAILED', 'console errors:', errors.length);
    process.exit(ok ? 0 : 1);
  }
})();
