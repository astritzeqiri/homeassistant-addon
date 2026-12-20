// HTTP fixture with real bundled PNGs; no Home Assistant, real pushes or equipment actions.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn, spawnSync } = require('node:child_process');
const { once } = require('node:events');
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'hla-reliability-'));
async function exercise() {
  const assert = (ok, message) => { if (!ok) throw Error(message); };
  const panel = document.querySelector('home-live-activities');
  panel.refresh = () => {}; panel.loadEntities = () => {}; panel.initialize();
  panel.entities = [];
  panel.data = { activities: [], devices: [], layout: { max_blocks: 8, max_items: { rows: 6, tiles: 4, buttons: 3, columns: 3 },
    text_styles: ['body', 'caption', 'headline', 'title'], column_types: ['text', 'progress', 'timer'] } };
  const definition = { id: 'waste', name: 'Waste collection', active: false, enabled: false, devices: 'all', accent: 'orange',
    blocks: [{ type: 'header', title: 'Waste collection', subtitle: 'Put out tonight', symbol: 'trash.fill', status: 'Tomorrow' },
      { type: 'tiles', items: '{{ events }}' }, { type: 'text', text: 'Ready by 06:00', style: 'caption' },
      { type: 'buttons', items: [{ id: 'done', label: 'Bins are out', symbol: 'checkmark', color: 'purple', style: 'prominent' }] }],
    actions: { done: { set: { bins_out: true }, end: true } },
    calendars: [{ entity_id: 'calendar.bio', label: 'Bio waste' }, { entity_id: 'calendar.other_waste', label: 'Other waste' },
      { entity_id: 'calendar.paper', label: 'Paper' }, { entity_id: 'calendar.packaging', label: 'Mixed packaging' }] };
  const item = { id: 'waste', name: definition.name, enabled: false, source: 'dashboard', definition, status: { state: 'idle', devices: {} } };
  panel.data.activities = [item];
  let previews = 0;
  panel.request = async command => {
    assert(command === 'preview', 'Only preview requests are authorized in fixture'); previews++;
    for (const block of panel.draft.blocks) if (block.type === 'buttons' && Array.isArray(block.items)) {
      assert(block.items.every(item => /^[a-z][a-z0-9_]{0,31}$/.test(item.id) && item.label), 'Added buttons are valid immediately');
    }
    return { ...demoPreview(panel.draft), active: false, variables: { events: [] }, warnings: [] };
  };
  panel.renderEditor(item); await panel.preview();
  const root = panel.shadowRoot, q = selector => root.querySelector(selector);
  const click = selector => { const element = q(selector); assert(element && !element.disabled, 'Control available: ' + selector); element.click(); };
  const fill = (selector, value) => { const element = q(selector); assert(element, 'Field exists: ' + selector); element.focus(); element.value = value;
    element.dispatchEvent(new Event('input', { bubbles: true })); element.dispatchEvent(new Event('change', { bubbles: true })); };
  const waitImages = async () => {
    for (let i = 0; i < 80; i++) {
      if ([...root.querySelectorAll('.pv-content:not([hidden]) .pv-image')].every(image => image.complete && image.naturalWidth > 0)) return;
      await new Promise(resolve => setTimeout(resolve, 20));
    }
    throw Error('Bin artwork did not load from bundled fallback');
  };
  await waitImages();
  assert(root.querySelectorAll('.pv-content:not([hidden]) .pv-image').length === 4, 'Four bin photographs, not symbol placeholders');
  assert([...root.querySelectorAll('.pv-content:not([hidden]) .pv-image')].every(image => image.getAttribute('src').includes('/assets/bin-images/')), 'Missing /local files use native-equivalent artwork');
  assert(definition.calendars.every(calendar => !calendar.image) && panel.draft.calendars.every(calendar => !calendar.image), 'Demo does not rewrite saved artwork');
  q('.designer-launch').open = true; click('#open-designer');
  click('[data-action="designer-select"][data-index="3"]');
  click('[data-action="swatch"][data-path="blocks.3.items.0.color"][data-value="green"]');
  assert(panel.draft.blocks[3].items[0].color === 'green', 'Named colour swatch writes JSON');
  assert(q('[data-path="blocks.3.items.0.color"]').closest('.swatch-field').querySelector('.colour-value').textContent === 'Green', 'Colour selection has readable name');
  fill('[data-native-color="blocks.3.items.0.color"]', '#123456');
  assert(panel.draft.blocks[3].items[0].color === '#123456', 'Native custom picker writes a supported hex value');
  click('#designer [data-edit-history="undo"]');
  assert(panel.draft.blocks[3].items[0].color === 'green', 'Undo custom colour');
  click('#designer [data-edit-history="redo"]');
  assert(panel.draft.blocks[3].items[0].color === '#123456', 'Redo custom colour');
  click('[data-action="swatch"][data-path="blocks.3.items.0.color"][data-value=""]');
  assert(panel.draft.blocks[3].items[0].color === undefined, 'Default clears colour rather than sending invalid empty colour');
  click('[data-action="add-item"][data-path="blocks.3"]');
  assert(panel.draft.blocks[3].items[1].id && panel.draft.blocks[3].items[1].label, 'Add button has valid defaults');
  const id = panel.draft.blocks[3].items[1].id;
  await panel.preview();
  assert(panel.previewResult?.content, 'Add does not break preview');
  click('#designer [data-edit-history="undo"]');
  assert(panel.draft.blocks[3].items.length === 1, 'Undo add restores prior item count');
  click('#designer [data-edit-history="redo"]');
  assert(panel.draft.blocks[3].items[1].id === id, 'Redo restores the same button ID');
  click('[data-action="remove"][data-path="blocks.3.items.1"]');
  click('#designer [data-edit-history="undo"]');
  assert(panel.draft.blocks[3].items[1].id === id, 'Undo removal restores button');
  click('[data-action="designer-select"][data-index="0"]');
  fill('[data-path="blocks.0.title"]', 'Waste A'); fill('[data-path="blocks.0.title"]', 'Waste AB');
  q('[data-path="blocks.0.title"]').focus();
  q('[data-path="blocks.0.title"]').dispatchEvent(new KeyboardEvent('keydown', { key: 'z', metaKey: true, bubbles: true, cancelable: true }));
  assert(panel.draft.blocks[0].title === 'Waste collection', 'Keyboard undo groups typing');
  assert(root.activeElement.dataset.path === 'blocks.0.title', 'Keyboard undo retains editing focus');
  root.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', metaKey: true, shiftKey: true, bubbles: true, cancelable: true }));
  assert(panel.draft.blocks[0].title === 'Waste AB', 'Keyboard redo works repeatedly');
  click('#designer [data-edit-history="undo"]');
  fill('[data-path="blocks.0.title"]', 'New branch');
  assert(q('#designer [data-edit-history="redo"]').disabled, 'New edit invalidates redo');
  click('[data-action="designer-tab"][data-tab="json"]');
  const priorJSON = q('#json').value;
  fill('#json', '{broken');
  assert(panel.jsonBufferDirty, 'Manual raw JSON edits are tracked');
  click('#designer [data-edit-history="undo"]');
  assert(!panel.jsonBufferDirty && q('#json').value === priorJSON, 'Undo malformed raw JSON');
  click('#designer [data-edit-history="redo"]');
  assert(panel.jsonBufferDirty && q('#json').value === '{broken', 'Redo retains unapplied raw JSON');
  click('#designer [data-edit-history="undo"]');
  click('#close-designer');
  assert(!q('[data-edit-history="undo"]').disabled, 'Same undo history remains in standard editor');
  q('[data-key="calendars"]').open = true;
  click('[data-action="bin-art"][data-path="calendars.0.image"]');
  assert(panel.draft.calendars[0].image === '/local/waste/bio.png', 'Artwork chooser sets an actual importable image path');
  click('[data-edit-history="undo"]');
  assert(panel.draft.calendars[0].image === undefined, 'Artwork assignment is undoable');
  const opened = JSON.stringify(panel.editHistory[0].draft);
  fill('[data-path="name"]', 'Renamed bins');
  click('[data-edit-history="list"]');
  const history = q('#edit-history');
  assert(history?.open, 'History opens in a dialog');
  const entries = [...history.querySelectorAll('.history-entry')];
  assert(entries.length === panel.editHistory.length, 'Every draft edit is listed');
  assert(entries[0].textContent.includes('Changed Name') && entries[0].textContent.includes('Renamed bins') && entries[0].disabled, 'Newest edit first, described and marked current');
  assert(entries.at(-1).textContent.includes('Opened the activity'), 'Oldest entry is the opened draft');
  entries.at(-1).click();
  assert(!q('#history-confirm').hidden && panel.draft.name === 'Renamed bins', 'Choosing asks for confirmation and changes nothing yet');
  assert(q('#history-confirm-text').textContent.includes('Go back to'), 'Confirmation explains going back');
  click('[data-history="cancel"]');
  assert(q('#history-confirm').hidden && q('#edit-history') && panel.draft.name === 'Renamed bins', 'Cancel keeps the draft and the dialog');
  q('#edit-history .history-entry:last-of-type'); [...q('#edit-history').querySelectorAll('.history-entry')].at(-1).click();
  click('[data-history="confirm"]');
  assert(!q('#edit-history') && JSON.stringify(panel.draft) === opened && panel.historyIndex === 0, 'Confirm restores the chosen point and closes the dialog');
  assert(!q('[data-edit-history="redo"]').disabled, 'Later edits stay redoable');
  click('[data-edit-history="list"]');
  [...q('#edit-history').querySelectorAll('.history-entry')][0].click();
  assert(q('#history-confirm-text').textContent.startsWith('Redo'), 'Choosing a later edit offers redo');
  click('[data-history="confirm"]');
  assert(panel.draft.name === 'Renamed bins', 'History can move forward again');
  click('[data-edit-history="undo"]');
  const changed = JSON.stringify(panel.draft);
  click('#open-designer'); click('#close-designer');
  assert(JSON.stringify(panel.draft) === changed, 'Mode changes are not history edits');
  const before = previews;
  panel.renderEditor(item);
  assert(q('[data-edit-history="undo"]').disabled && panel.editHistory.length === 1, 'New editor/saved definition resets draft history');
  await panel.preview(); await waitImages();
  click('#open-designer'); click('[data-action="designer-select"][data-index="3"]');
  assert(q('#designer').scrollWidth <= q('#designer').clientWidth + 1, 'No modal horizontal overflow');
  assert([...root.querySelectorAll('.swatch-field')].filter(node => node.getBoundingClientRect().width).every(node => node.scrollWidth <= node.clientWidth + 1), 'Colour picker fits narrow inspector');
  assert(previews >= before, 'Preview remains functional');
  if (location.hash === '#history') { click('#close-designer'); fill('[data-path="name"]', 'Bins tonight'); click('[data-edit-history="list"]'); [...q('#edit-history').querySelectorAll('.history-entry')].at(-1).click(); }
  document.body.dataset.result = 'PASS swatches/custom/default colour, valid add/preview, undo/redo/shortcuts/typing/JSON/reset, history dialog with confirmation, real PNG fallback and artwork selection';
}
(async () => {
  let server;
  try {
    const source = fs.readFileSync('custom_components/home_live_activities/dashboard.js', 'utf8');
    fs.writeFileSync(path.join(folder, 'index.html'), `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><style>body{margin:0;background:#141618;--primary-background-color:#141618;--card-background-color:#202326;--primary-text-color:#eee;--secondary-text-color:#9da4ac;--primary-color:#03a9f4;--divider-color:#383d43}</style><home-live-activities></home-live-activities><script>
    customElements.define('ha-icon',class extends HTMLElement {constructor(){super();this.attachShadow({mode:'open'}).innerHTML='<style>:host{display:inline-flex;width:var(--mdc-icon-size,24px);height:var(--mdc-icon-size,24px);flex:none}</style><svg viewBox="0 0 24 24" width="100%" height="100%"><path fill="currentColor" d="M5 5h14v14H5z"/></svg>'}});
    ${source}\n(${exercise.toString()})().catch(error=>document.body.dataset.result='FAIL '+error.stack);</script>`);
    const serverCode = `const http=require('node:http'),fs=require('node:fs'),path=require('node:path');
      const files=['bio.png','other-waste.png','paper.png','packaging.png'];
      const server=http.createServer((req,res)=>{const name=req.url.split('/').pop();
        if(req.url==='/'||req.url==='/index.html'){res.setHeader('content-type','text/html');res.end(fs.readFileSync(process.argv[1]));}
        else if(req.url.startsWith('/api/home_live_activities/assets/bin-images/')&&files.includes(name)){res.setHeader('content-type','image/png');res.end(fs.readFileSync(path.join(process.argv[2],name)));}
        else {res.statusCode=404;res.end();}});server.listen(0,'127.0.0.1',()=>console.log(server.address().port));`;
    server = spawn(process.execPath, ['-e', serverCode, path.join(folder, 'index.html'), path.resolve('custom_components/home_live_activities/static/bin-images')], { stdio: ['ignore', 'pipe', 'pipe'] });
    const [line] = await once(server.stdout, 'data'); const port = Number(line.toString().trim()); assert.ok(port);
    for (const width of [1600, 500]) {
      const args = ['--headless', '--no-sandbox', '--disable-gpu', '--no-first-run', '--disable-background-networking',
        `--user-data-dir=${path.join(folder, 'chrome-' + width)}`, `--window-size=${width},1120`, '--virtual-time-budget=7000', '--dump-dom'];
      const shot = process.env.HISTORY_SCREENSHOT || process.env.RELIABILITY_SCREENSHOT;
      if (shot && width === 1600) args.push(`--screenshot=${shot}`);
      args.push(`http://127.0.0.1:${port}/index.html${process.env.HISTORY_SCREENSHOT ? '#history' : ''}`);
      const result = spawnSync(process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', args,
        { encoding: 'utf8', timeout: 30000, maxBuffer: 8e6 });
      assert.equal(result.status, 0, result.stderr);
      const report = result.stdout.match(/data-result="([^"]*)"/)?.[1];
      if (!report?.startsWith('PASS')) fs.writeFileSync('/tmp/hla-reliability-failure.html', result.stdout);
      assert.ok(report?.startsWith('PASS'), report || 'Fixture did not finish');
      console.log(`PASS ${width}px: ${report}`);
    }
  } finally { server?.kill(); fs.rmSync(folder, { recursive: true, force: true }); }
})().catch(error => { console.error(error); process.exitCode = 1; });
