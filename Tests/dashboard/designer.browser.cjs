// Optional designer regression checks, isolated from HA and APNs.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'hla-designer-'));
async function exercise() {
  const assert = (ok, text) => { if (!ok) throw Error(text); };
  const panel = document.querySelector('home-live-activities');
  panel.refresh = () => {}; panel.loadEntities = () => {}; panel.initialize();
  panel.entities = ['sensor.vacuum_progress', 'sensor.vacuum_battery', 'vacuum.fixture'];
  panel._hass = { states: {}, services: { vacuum: { pause: { name: 'Pause cleaning' } } } };
  panel.data = { activities: [], devices: [], layout: { max_blocks: 8, max_items: { rows: 6, tiles: 4, buttons: 3, columns: 3 },
    text_styles: ['body', 'caption', 'headline', 'title'], column_types: ['text', 'progress', 'timer'] } };
  const definition = { id: 'vacuum', name: 'Vacuum cleaning', enabled: false, devices: 'all',
    active: "{{ is_state('vacuum.fixture', 'cleaning') }}", accent: 'blue',
    blocks: [{ type: 'text', text: 'Hidden', visible: false }, { type: 'header', symbol: 'house.fill', title: 'Roborock Saros 10R', status: 'Cleaning' },
      { type: 'progress', label: 'Cleaning progress', value: '{{ states("sensor.vacuum_progress") }}' },
      { type: 'timer', end: '{{ states("sensor.vacuum_finish") }}' },
      { type: 'rows', items: [{ label: 'Battery', value: '{{ states("sensor.vacuum_battery") }}' }] },
      { type: 'buttons', items: [{ id: 'pause', label: 'Pause cleaning', visible: "{{ is_state('vacuum.fixture', 'cleaning') }}" }] }],
    actions: { pause: { action: 'vacuum.pause', data: { entity_id: 'vacuum.fixture', nested: { value: false } }, set: { paused: true } } } };
  const item = { id: 'vacuum', name: definition.name, enabled: false, source: 'dashboard', definition, status: { state: 'idle', devices: {} } };
  panel.data.activities = [item];
  panel.request = async command => {
    assert(command === 'preview', 'Designer must not save or send while editing');
    return demoPreview(panel.draft);
  };
  panel.renderEditor(item);
  await panel.preview();
  const root = panel.shadowRoot, q = selector => root.querySelector(selector);
  const click = selector => { const node = q(selector); assert(node && !node.disabled, 'Control available: ' + selector); node.click(); };
  const fill = (selector, value) => { const node = q(selector); assert(node, 'Field exists: ' + selector); node.value = value; node.dispatchEvent(new Event('input', { bubbles: true })); node.dispatchEvent(new Event('change', { bubbles: true })); };
  const before = JSON.stringify(panel.draft);
  assert(!q('#designer') && q('[data-key="trigger"]') && q('#json'), 'Standard editor remains default');
  q('.designer-launch').open = true;
  click('#open-designer');
  assert(q('#designer').matches(':modal'), 'Advanced mode is a modal');
  assert(root.activeElement.id === 'close-designer', 'Initial focus');
  assert(JSON.stringify(panel.draft) === before, 'Opening does not rewrite definitions');
  assert(root.querySelectorAll('#fields').length === 1 && root.querySelectorAll('#phone').length === 1, 'One form and one preview');
  const source = q('.pv-content:not([hidden]) [data-design-index="1"]');
  assert(source, 'Hidden first block does not offset canvas selection');
  source.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
  assert(panel.designerIndex === 1 && q('[data-path="blocks.1.title"]'), 'Keyboard canvas selection opens correct source');
  fill('[data-path="blocks.1.title"]', 'Vacuum downstairs');
  assert(panel.draft.blocks[1].title === 'Vacuum downstairs', 'Inspector edits canonical JSON');
  assert(!q('[data-design-index]'), 'Editing invalidates stale canvas selection until the new preview arrives');
  click('[data-action="designer-select"][data-index="2"]');
  fill('[data-path="blocks.2.value"]', '@sensor.vacuum_progress');
  assert(panel.draft.blocks[2].value.includes('states("sensor.vacuum_progress")'), 'Entity binding uses existing template format');
  const selected = panel.draft.blocks[2];
  click('[data-action="designer-move"][data-index="2"][data-dir="-1"]');
  assert(panel.draft.blocks[1] === selected && panel.designerIndex === 1, 'Reordering follows selected object');
  assert(root.activeElement.dataset.action === 'designer-select', 'Keyboard reorder preserves focus');
  const reorder = new DataTransfer();
  q('.designer-layer[data-index="1"]').dispatchEvent(new DragEvent('dragstart', { bubbles: true, dataTransfer: reorder }));
  q('[data-design-drop="4"]').dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: reorder }));
  assert(panel.draft.blocks[4] === selected && panel.designerIndex === 4, 'Dragging a layer reorders canonical blocks and selection');
  panel.moveDesignerBlock(4, 1);
  // Drag a palette item onto the end of the layout using the actual event handlers.
  const drag = new DataTransfer();
  q('[data-action="designer-add"][data-type="text"]').dispatchEvent(new DragEvent('dragstart', { bubbles: true, dataTransfer: drag }));
  q('.designer-drop-end').dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: drag }));
  assert(panel.draft.blocks.length === 7 && panel.draft.blocks[6].type === 'text', 'Palette drag adds a supported block');
  fill('[data-path="blocks.6.text"]', 'Optional note');
  click('[data-action="designer-toggle"][data-index="6"]');
  assert(panel.draft.blocks[6].visible === false, 'Hide is serialized');
  click('[data-action="designer-toggle"][data-index="6"]');
  assert(panel.draft.blocks[6].visible == null, 'Show removes static visibility override');
  click('[data-action="designer-select"][data-index="6"]');
  click('[data-action="remove"][data-path="blocks.6"]');
  assert(panel.draft.blocks.length === 6 && panel.draft.actions.pause.data.nested.value === false, 'Remove preserves unrelated action data');
  click('[data-action="designer-select"][data-index="5"]');
  const originalData = JSON.stringify(panel.draft.actions.pause.data);
  fill('[data-json="actions.pause.data"]', '{broken');
  panel.renderFields();
  assert(q('[data-json="actions.pause.data"]').value === '{broken', 'Invalid action JSON survives inspector refresh');
  fill('[data-json="actions.pause.data"]', originalData);
  assert(!panel.jsonErrors.size, 'Invalid action JSON can be corrected');
  click('[data-action="designer-tab"][data-tab="settings"]');
  assert(q('[data-key="trigger"]') && q('[data-key="recipients"]'), 'Existing activity controls remain available');
  click('[data-action="designer-tab"][data-tab="json"]');
  let imported = structuredClone(panel.draft);
  imported.id = 'different_import_id'; imported.blocks[0].text = 'Imported note';
  const file = new File([JSON.stringify(imported)], 'vacuum.json', { type: 'application/json' });
  const input = q('#design-import'); const files = new DataTransfer(); files.items.add(file); input.files = files.files;
  await panel.importDesign(input);
  assert(panel.jsonBufferDirty && panel.draft.blocks[0].text !== 'Imported note', 'Import is staged, not auto-applied');
  let refused = false; try { panel.validate(); } catch { refused = true; }
  assert(refused, 'Unapplied JSON cannot be saved');
  click('#close-designer');
  assert(!q('#designer') && q('#json').value.includes('Imported note'), 'Return to standard editor retains JSON buffer');
  assert(root.activeElement.id === 'open-designer', 'Focus returns to launch');
  click('[data-action="apply-json"]');
  assert(panel.draft.id === 'vacuum' && panel.draft.blocks[0].text === 'Imported note', 'Apply imports while retaining existing identity');
  assert(!panel.jsonBufferDirty, 'Apply clears pending state');
  click('#open-designer'); click('[data-action="designer-tab"][data-tab="json"]');
  let downloaded;
  const originalURL = URL.createObjectURL, originalClick = HTMLAnchorElement.prototype.click;
  URL.createObjectURL = blob => { downloaded = blob; return 'blob:fixture'; };
  HTMLAnchorElement.prototype.click = function () {};
  click('[data-action="export-design"]');
  URL.createObjectURL = originalURL; HTMLAnchorElement.prototype.click = originalClick;
  const exported = JSON.parse(await downloaded.text());
  assert(JSON.stringify(exported) === JSON.stringify(panel.validate()), 'Downloaded JSON is the importable canonical definition');
  fill('#json', '{"blocks":[null]}'); click('[data-action="apply-json"]');
  assert(q('#designer-notice').textContent.includes('supported type'), 'Malformed import is reported inside the designer');
  assert(panel.draft.blocks[0].text === 'Imported note', 'Malformed JSON does not replace current draft');
  fill('#json', JSON.stringify(exported)); click('[data-action="apply-json"]');
  q('#designer').dispatchEvent(new Event('cancel', { cancelable: true }));
  assert(!q('#designer'), 'Escape closes advanced mode without discarding changes');
  // Reopen a JSON-produced definition. No designer-only settings are required.
  panel.renderEditor(null, exported);
  click('#open-designer');
  assert(panel.draft.blocks.length === exported.blocks.length, 'JSON-imported definitions reopen in designer');
  click('#close-designer');
  const template = { ...definition, blocks: '{{ custom_blocks }}' };
  panel.renderEditor({ ...item, definition: template }); click('#open-designer');
  assert(q('.designer-empty').textContent.includes('Template-generated'), 'Whole-layout templates are preserved');
  assert([...root.querySelectorAll('[data-action="designer-add"]')].every(node => node.disabled), 'Whole-layout templates are not silently converted');
  click('#close-designer');
  panel.renderEditor({ ...item, source: 'yaml' }); click('#open-designer');
  assert(q('#designer').textContent.includes('Read only'), 'YAML designer is read only');
  assert([...root.querySelectorAll('[data-action="designer-add"]')].every(node => node.disabled), 'YAML mutations unavailable');
  click('#close-designer');
  panel.renderEditor(item); panel.previewMode = 'demo'; await panel.preview(); click('#open-designer');
  click('[data-action="designer-select"][data-index="2"]');
  assert(q('#designer').scrollWidth <= q('#designer').clientWidth + 1, 'Dialog fits viewport');
  assert(q('.designer-layout').scrollWidth <= q('.designer-layout').clientWidth + 1, 'Designer grid fits viewport');
  document.body.dataset.result = 'PASS optional mode, canonical edits, source selection, drag, reorder, visibility, JSON file roundtrip, staged import, malformed data, template preservation, readonly and responsive layout';
}
try {
  const source = fs.readFileSync('custom_components/home_live_activities/dashboard.js', 'utf8');
  fs.writeFileSync(path.join(directory, 'index.html'), `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
  <style>body{margin:0;background:#141618;--primary-background-color:#141618;--card-background-color:#202326;--primary-text-color:#eee;--secondary-text-color:#9da4ac;--primary-color:#03a9f4;--divider-color:#383d43}</style><home-live-activities></home-live-activities>
  <script>customElements.define('ha-icon',class extends HTMLElement {constructor(){super();this.attachShadow({mode:'open'}).innerHTML='<style>:host{display:inline-flex;width:var(--mdc-icon-size,24px);height:var(--mdc-icon-size,24px);flex:none}</style><svg viewBox="0 0 24 24" width="100%" height="100%"><path fill="currentColor" d="M4 4h16v16H4z"/></svg>'}});
  ${source}\n(${exercise.toString()})().catch(error => document.body.dataset.result='FAIL '+error.stack);</script>`);
  for (const width of [1600, 500]) {
    const args = ['--headless', '--no-sandbox', '--disable-gpu', '--no-first-run', '--disable-background-networking',
      `--user-data-dir=${path.join(directory, 'chrome-' + width)}`, `--window-size=${width},1120`, '--virtual-time-budget=5000', '--dump-dom'];
    if (process.env.DESIGNER_SCREENSHOT && width === 1600) args.push(`--screenshot=${process.env.DESIGNER_SCREENSHOT}`);
    args.push(`file://${path.join(directory, 'index.html')}`);
    const result = spawnSync(process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', args,
      { encoding: 'utf8', timeout: 30000, maxBuffer: 8e6 });
    assert.equal(result.status, 0, result.stderr);
    const report = result.stdout.match(/data-result="([^"]*)"/)?.[1];
    if (!report?.startsWith('PASS')) fs.writeFileSync('/tmp/hla-designer-failure.html', result.stdout);
    assert.ok(report?.startsWith('PASS'), report || 'Fixture did not finish');
    console.log(`PASS ${width}px: ${report}`);
  }
} finally { fs.rmSync(directory, { recursive: true, force: true }); }
