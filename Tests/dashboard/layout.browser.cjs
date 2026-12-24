// Isolated browser layout checks. Run with node; CHROME_BIN can select another Chromium binary.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'hla-layout-'));
const chrome = process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';

async function checkLayout() {
  const assert = (ok, text) => { if (!ok) throw Error(text); };
  const panel = document.querySelector('home-live-activities');
  panel.refresh = () => {};
  panel.loadEntities = () => {};
  panel.initialize();
  panel.data = { activities: [], devices: [], layout: { max_blocks: 8,
    max_items: { rows: 6, tiles: 4, buttons: 3, columns: 3 },
    text_styles: ['body', 'caption', 'headline', 'title'], column_types: ['header', 'text', 'progress', 'timer', 'rows'] } };
  const definition = { id: 'vacuum', name: 'Vacuum', enabled: false, devices: 'all', active: false,
    blocks: [{ type: 'header', title: 'Vacuum' }] };
  const vacuum = { accent: 'blue', blocks: [
    { type: 'header', symbol: 'house.fill', title: 'Roborock Saros 10R', subtitle: 'Cycle in progress', status: 'Running' },
    { type: 'progress', value: .68, label: 'Cleaning progress' },
    { type: 'rows', items: [{ label: 'Battery', value: '86%' }, { label: 'Cleaned area', value: '48 m²' },
      { label: 'Cleaning time', value: '24 min' }, { label: 'Current room', value: 'Kitchen' }] },
    { type: 'text', text: '32 min left', style: 'caption', color: 'red' },
    { type: 'buttons', items: [{ id: 'pause', label: 'Pause' }, { id: 'resume', label: 'Resume', style: 'prominent' },
      { id: 'return', label: 'Return to dock' }] },
  ] };
  const test = { blocks: [
    { type: 'header', symbol: 'house.fill', title: 'Test Live Activity', subtitle: 'Ends on its own in two minutes', status: 'Test' },
    { type: 'text', text: 'Sent from the Live Activities dashboard' },
    { type: 'progress', value: .5, text: '50%' }, { type: 'timer', end: new Date(Date.now() + 120000).toISOString() },
    { type: 'rows', items: [{ symbol: 'iphone', label: 'Sent by', value: 'Dashboard' }] },
    { type: 'buttons', items: [{ id: 'test', label: 'Press me' }] },
  ] };
  panel.request = async () => ({ active: true, content: vacuum, warnings: [], variables: { events: [] } });
  panel.renderEditor({ name: 'Vacuum', enabled: false, source: 'dashboard', definition, status: { state: 'idle', devices: {} } });
  await panel.preview();
  const get = id => panel.shadowRoot.getElementById(id);
  const before = JSON.stringify(vacuum);
  const checks = [];
  for (const width of ['320', '371', '408']) for (const surface of ['lock', 'expanded']) for (const text of ['normal', 'large']) {
    get('preview-width').value = width;
    get('preview-surface').value = surface;
    get('preview-text').value = text;
    const fit = panel.fitPreview();
    const card = panel.shadowRoot.querySelector('.live-card');
    const zoom = Number(panel.shadowRoot.querySelector('.phone').style.zoom);
    assert(card.getBoundingClientRect().height <= 160 * zoom + 1, 'System height budget');
    assert(panel.shadowRoot.querySelectorAll('.pv-content:not([hidden])').length === 1, 'Only selected density is visible');
    assert(fit.overflow || fit.height <= 160.5, 'Fit or explicit overflow');
    assert(get('preview-fit').textContent.includes(fit.overflow ? 'Too much content' : 'layout'), 'Fit result visible');
    checks.push({ width, surface, text, ...fit });
  }
  // The Apple Watch and CarPlay card: title, status and progress, without buttons, in the smallest watch size.
  get('preview-surface').value = 'small';
  const smallFit = panel.fitPreview();
  const smallCard = panel.shadowRoot.querySelector('.small-card');
  assert(!smallFit.overflow && smallFit.height <= 70 && smallCard.getBoundingClientRect().width === 152, `Watch card fits ${JSON.stringify(smallFit)}`);
  assert(smallCard.textContent.includes('Roborock') && smallCard.textContent.includes('Running') && smallCard.textContent.includes('68%'), 'Watch card content');
  assert(!smallCard.textContent.includes('Pause') && panel.shadowRoot.querySelector('.live-card').getBoundingClientRect().height === 0, 'Watch card replaces the phone card');
  assert(get('preview-width').disabled, 'Card width does not apply to the watch');
  get('preview-surface').value = 'lock';
  panel.fitPreview();
  assert(!get('preview-width').disabled && smallCard.getBoundingClientRect().height === 0, 'Phone card returns');
  assert(JSON.stringify(vacuum) === before, 'Server content is immutable');
  assert(JSON.parse(get('payload').textContent).blocks[2].items.length === 4, 'Server data is retained');
  panel.renderPreview({ content: { blocks: Array.from({ length: 8 }, () => ({ type: 'text', style: 'title',
    text: 'This much long text cannot fit into a small Live Activity card' })) } });
  assert(panel.fitPreview().overflow, 'Oversized layout reports overflow');
  assert(!get('preview-guidance').hidden && get('preview-guidance').textContent.includes('Largest visible blocks'), 'Overflow identifies largest blocks');
  assert(get('preview-guidance').textContent.includes('Caption style') && get('preview-guidance').textContent.includes('Preview block'), 'Guidance suggests concrete edits with honest provenance');
  assert(get('preview-guidance').querySelectorAll('li').length === 3, 'Guidance ranks the three largest blocks');
  get('preview-text').value = 'normal';
  for (const surface of ['lock', 'expanded']) {
    get('preview-surface').value = surface;
    panel.renderPreview({ content: test });
    assert(!panel.fitPreview().overflow, 'Dashboard test fits');
    assert(get('preview-guidance').hidden && !get('preview-guidance').textContent, 'Guidance clears when the layout fits');
    const visible = panel.shadowRoot.querySelector('.pv-content:not([hidden])');
    assert(visible.textContent.includes('Press me') && visible.textContent.includes('Dashboard'), 'Final action and row retained');
    const shorter = structuredClone(vacuum);
    shorter.blocks[2].items = shorter.blocks[2].items.slice(0, 2);
    panel.renderPreview({ content: shorter });
    assert(!panel.fitPreview().overflow, 'Two-row vacuum summary fits');
  }
  get('preview-surface').value = 'lock';
  get('preview-width').value = '371';
  panel.renderPreview({ content: vacuum });
  const density = panel.fitPreview().density;
  // ResizeObserver must remeasure scaled cards without changing their point budget.
  get('phone').style.width = '200px';
  await new Promise(resolve => setTimeout(resolve, 100));
  assert(panel.shadowRoot.querySelector('.live-card').dataset.density === String(density), 'Sidebar scaling preserves density');
  assert(Number(panel.shadowRoot.querySelector('.phone').style.zoom) < 1, 'Narrow sidebar scales phone');
  get('phone').style.width = '';
  await new Promise(resolve => setTimeout(resolve, 100));
  // Alerts, the out-of-date marker, the restart and the fallback are ordinary form fields.
  for (const key of ['alerts', 'timing']) panel.shadowRoot.querySelector(`details[data-key="${key}"]`).open = true;
  panel.shadowRoot.querySelector('[data-action="add-alert"]').click();
  const change = (selector, value) => {
    const input = panel.shadowRoot.querySelector(selector);
    assert(input, `Missing ${selector}`);
    if (input.type === 'checkbox') input.checked = value; else input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  };
  change('[data-path="alerts.0.message"]', 'The dustbin is full');
  change('[data-path="alerts.0.sound"]', false);
  panel.shadowRoot.querySelector('[data-action="condition-mode"][data-path="alerts.0.when"][data-mode="template"]').click();
  change('[data-condition-template="alerts.0.when"]', "{{ is_state('sensor.bin', 'full') }}");
  change('[data-path="stale_minutes"]', '45');
  change('[data-path="restart_at_limit"]', true);
  change('[data-path="fallback_notification"]', true);
  assert(JSON.stringify(panel.draft.alerts) === JSON.stringify([{ when: "{{ is_state('sensor.bin', 'full') }}", message: 'The dustbin is full', sound: false }]), JSON.stringify(panel.draft.alerts));
  assert(panel.draft.stale_minutes === 45 && panel.draft.restart_at_limit === true && panel.draft.fallback_notification === true, 'Timing options are saved');
  change('[data-path="alerts.0.sound"]', true);
  assert(!('sound' in panel.draft.alerts[0]), 'Sound is on by default');
  const fields = get('fields');
  assert(fields.scrollWidth <= fields.clientWidth + 1, 'Alert fields fit the editor');
  if (location.hash === '#alerts') {
    get('preview-surface').value = 'small'; panel.fitPreview();
    const parts = ['alerts', 'timing'].map((key) => panel.shadowRoot.querySelector(`details[data-key="${key}"]`));
    panel.shadowRoot.querySelector('main').replaceChildren(...parts, panel.shadowRoot.querySelector('.preview-column'));
    window.scrollTo(0, 0);
    document.body.dataset.result = 'PASS alerts screenshot';
    return;
  }
  // The send checks below need the saved definition again.
  panel.renderEditor({ name: 'Vacuum', enabled: false, source: 'dashboard', definition, status: { state: 'idle', devices: {} } });
  await panel.preview();
  // Readiness and delivery evidence share the real responsive dashboard.
  const readyPhone = { id: 'fixture-ready', name: 'Ready fixture phone', os_version: '18.2', supports_custom: true,
    activities_enabled: true, token_ready: true, environment: 'production', notifications: 'ready', updated_at: '2026-12-21T12:00:00Z' };
  const needsSetup = { ...readyPhone, id: 'fixture-setup', name: 'Needs setup', supports_custom: false,
    activities_enabled: false, token_ready: false, environment: 'development' };
  const evidence = { state: 'awaiting_update_token', phase: 'active', update_token_ready: false,
    requested_at: '2026-12-21T12:00:00Z', deadline: '2026-12-21T12:02:00Z',
    events: [{ at: '2026-12-21T12:00:00Z', state: 'scheduled' }, { at: '2026-12-21T12:00:00Z', state: 'accepted_by_provider' }] };
  const item = { id: 'vacuum', name: 'Vacuum', enabled: true, source: 'dashboard', definition,
    status: { state: 'active', devices: {} }, delivery: { activity: { [readyPhone.id]: evidence },
      test: { [readyPhone.id]: { ...evidence, state: 'start_unconfirmed' } } } };
  Object.assign(panel.data, { devices: [readyPhone, needsSetup], activities: [item], max_activities: 20,
    provider_environment: 'production', provider: { state: 'apple' } });
  panel.renderOverview(); panel.renderPhones();
  assert(get('setup').textContent.includes('4 of 8 checks passed'), 'Partial readiness includes every phone');
  get('setup').querySelector('[data-manage-phones]').click();
  assert(get('phones').open, 'Readiness opens phone management');
  const phoneChecks = get('phones-content').querySelectorAll('.phone-readiness');
  phoneChecks.forEach(node => { node.open = true; });
  assert(phoneChecks[1].querySelectorAll('li').length === 4 && phoneChecks[1].textContent.includes('Needs attention'), 'Each failing phone check explains how to recover');
  assert(get('phones').scrollWidth <= get('phones').clientWidth + 1, 'Phone readiness fits dialog width');
  get('close-phones').click();
  get('delivery').outerHTML = panel.delivery(item);
  const delivery = get('delivery');
  delivery.querySelectorAll('details').forEach(node => { node.open = true; });
  assert(delivery.textContent.includes('Current automatic run') && delivery.textContent.includes('Latest preview test per phone'), 'Separate run/test evidence');
  assert(delivery.textContent.includes('No observation reported') && delivery.querySelectorAll('time').length === 4, 'Unconfirmed evidence and timestamped events visible');
  assert(delivery.scrollWidth <= delivery.clientWidth + 1, 'Delivery timeline fits narrow editor');
  panel.data.devices = [readyPhone];
  panel.renderOverview();
  assert(!get('setup').hidden && get('setup').textContent.includes('8 of 8 checks passed'), 'Completed readiness stays available');
  if (location.hash === '#delivery') {
    // Focus the actual components for review, avoiding nested editor scrolling.
    const main = panel.shadowRoot.querySelector('main');
    main.replaceChildren(get('setup'), delivery);
    main.style.maxWidth = '760px';
    window.scrollTo(0, 0);
    document.body.dataset.result = 'PASS delivery screenshot';
    return;
  }
  // Sending uses the selected visible snapshot, including demo data, without another live render.
  panel.renderOverview = () => {};
  panel.renderPhones = () => {};
  const sent = [];
  panel.request = async (command, data) => {
    if (command === 'test_activity') {
      sent.push(data);
      return { result: { devices: [] }, devices: [] };
    }
    return { active: false, content: vacuum, warnings: [], variables: { events: [] } };
  };
  for (const mode of ['demo', 'live']) {
    panel.shadowRoot.querySelector(`[data-preview-mode="${mode}"]`).click();
    await new Promise(resolve => setTimeout(resolve, 0));
    assert(!get('test-run').disabled, 'Selected preview can be sent');
    assert(get('test-run').textContent.includes(mode === 'demo' ? 'Send demo' : 'Send live preview'), 'Send label matches mode');
    const snapshot = { ...JSON.parse(get('payload').textContent), template: panel.selected };
    await panel.testRun();
    assert(JSON.stringify(sent.at(-1).content) === JSON.stringify(snapshot), 'Sent content matches rendered payload');
  }
  document.body.dataset.result = 'PASS ' + JSON.stringify(checks);
}

try {
  const source = fs.readFileSync('custom_components/home_live_activities/dashboard.js', 'utf8');
  const html = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <style>body{margin:0;background:#111;--primary-background-color:#111;--card-background-color:#202020;--primary-text-color:#ddd;--secondary-text-color:#999;--primary-color:#00b4d7}</style>
    <home-live-activities></home-live-activities><script>
    customElements.define('ha-icon',class extends HTMLElement {constructor(){super();this.attachShadow({mode:'open'}).innerHTML='<style>:host{display:inline-flex;width:var(--mdc-icon-size,24px);height:var(--mdc-icon-size,24px);flex:none}</style><svg viewBox="0 0 24 24" width="100%" height="100%"><path fill="currentColor" d="M4 4h16v16H4z"/></svg>'}});
    ${source}\n(${checkLayout.toString()})().catch(error => document.body.dataset.result = 'FAIL ' + error.stack);</script>`;
  const file = path.join(directory, 'index.html');
  fs.writeFileSync(file, html);
  for (const width of [1440, 500]) {
    const result = spawnSync(chrome, ['--headless', '--no-sandbox', '--disable-gpu', '--disable-background-networking',
      '--no-first-run', `--user-data-dir=${path.join(directory, 'chrome-' + width)}`, `--window-size=${width},1120`,
      '--virtual-time-budget=3000', '--dump-dom', ...(process.env.LAYOUT_SCREENSHOT ? [`--screenshot=${process.env.LAYOUT_SCREENSHOT.replace(/\.png$/, '')}-${width}.png`] : []),
      `file://${file}${process.env.LAYOUT_SCREENSHOT ? '#' + (process.env.LAYOUT_SECTION || 'delivery') : ''}`], { encoding: 'utf8', timeout: 30000, maxBuffer: 8e6 });
    assert.equal(result.status, 0, result.stderr);
    const report = result.stdout.match(/data-result="([^"]*)"/)?.[1];
    assert.ok(report?.startsWith('PASS'), report || 'Browser fixture did not finish');
    console.log(`PASS ${width}px: 12 width/surface/text cases, overflow, data preservation, final controls and resize`);
  }
} finally {
  fs.rmSync(directory, { recursive: true, force: true });
}
