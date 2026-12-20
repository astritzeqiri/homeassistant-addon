// Isolated browser fixture. No Home Assistant connection, credentials, pushes or equipment actions.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const chrome = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'hla-builder-'));
fs.copyFileSync('custom_components/home_live_activities/dashboard.js', path.join(folder, 'dashboard.js'));
const exercise = () => {
  const assert = (ok, message) => { if (!ok) throw Error(message); };
  try {
    const viewportWidth = Number(new URL(location.href).searchParams.get('width'));
    // Chromium's desktop window minimum can exceed a mobile screenshot width.
    document.body.style.width = `${viewportWidth}px`;
    document.body.style.maxWidth = '100vw';
    const panel = document.querySelector('home-live-activities');
    panel.refresh = () => {}; panel.loadEntities = () => {}; panel.initialize();
    panel._hass = { states: { 'vacuum.fixture': { state: 'cleaning', attributes: { friendly_name: 'Fixture vacuum' } } }, services: { vacuum: { pause: { name: 'Pause vacuum', fields: { duration: { name: 'Duration', selector: { number: { min: 1 } } } } } } } };
    panel.entities = ['vacuum.fixture', 'sensor.fixture_battery'];
    panel.data = { activities: [], devices: [], layout: { max_blocks: 8, max_items: { rows: 6, tiles: 4, buttons: 3, columns: 3 }, text_styles: ['body', 'caption', 'headline', 'title'], column_types: ['text', 'progress', 'timer'] } };
    panel.request = async () => ({ active: false, variables: { events: [] }, warnings: [], content: { blocks: [{ type: 'header', title: 'Vacuum cleaner', status: 'Cleaning' }] } });
    const definition = { id: 'fixture', name: 'Vacuum cleaner', enabled: true, devices: 'all',
      active: "{{ states('vacuum.fixture') in ['cleaning', 'paused'] }}", accent: 'blue',
      blocks: [{ type: 'header', title: 'Vacuum cleaner' }, { type: 'rows', items: [{ label: 'Battery', value: '@sensor.fixture_battery' }] },
        { type: 'buttons', items: [{ id: 'pause', label: 'Pause' }] }],
      actions: { pause: { action: 'vacuum.pause', data: { entity_id: 'vacuum.fixture', speed: 10, options: { quiet: true } }, set: { paused: true } } } };
    panel.renderEditor({ id: 'fixture', name: definition.name, enabled: true, source: 'dashboard', definition, status: { state: 'idle', devices: {} } });
    const root = panel.shadowRoot, q = selector => root.querySelector(selector);
    const click = selector => { const node = q(selector); assert(node, 'Missing ' + selector); node.click(); };
    const fill = (selector, value) => {
      const node = q(selector); assert(node, 'Missing ' + selector);
      for (let parent = node.parentElement; parent; parent = parent.parentElement) if (parent.tagName === 'DETAILS') parent.open = true;
      node.value = value;
      node.dispatchEvent(new Event('input', { bubbles: true }));
      node.dispatchEvent(new Event('change', { bubbles: true }));
    };
    q('[data-key="trigger"]').open = true; q('[data-key="actions"]').open = true;
    assert(panel.draft.active === definition.active, 'Opening preserves original template');
    assert(q('[data-condition="active"] [data-condition-field="match"]').value === 'any', 'Membership loads as any');
    fill('[data-condition-path="active"][data-rule="rules.1"][data-condition-field="value"]', 'returning');
    assert(panel.draft.active.includes('returning'), 'State edit compiles');
    click('[data-condition="active"] [data-action="condition-add"]');
    fill('[data-condition-path="active"][data-rule="rules.2"][data-condition-field="type"]', 'number');
    fill('[data-condition-path="active"][data-rule="rules.2"][data-condition-field="entity"]', 'sensor.fixture_battery');
    fill('[data-condition-path="active"][data-rule="rules.2"][data-condition-field="operator"]', '<');
    fill('[data-condition-path="active"][data-rule="rules.2"][data-condition-field="value"]', '20');
    assert(panel.draft.active.includes('is_number'), 'Numeric conditions include unavailable guard');
    assert(panel.draft.active.includes('< 20'), 'Numeric threshold compiled');
    click('[data-condition="active"] [data-action="condition-add"]');
    fill('[data-condition-path="active"][data-rule="rules.3"][data-condition-field="type"]', 'group');
    fill('[data-condition-path="active"][data-rule="rules.3.rules.0"][data-condition-field="entity"]', 'vacuum.fixture');
    fill('[data-condition-path="active"][data-rule="rules.3.rules.0"][data-condition-field="value"]', 'error');
    assert(panel.draft.active.includes('error'), 'Nested groups compile');
    click('[data-condition="active"] [data-action="condition-mode"][data-mode="template"]');
    const compiled = panel.draft.active;
    click('[data-condition="active"] [data-action="condition-mode"][data-mode="visual"]');
    assert(panel.draft.active === compiled, 'Mode round trip preserves source');
    const visible = '[data-condition="blocks.0.visible"]';
    click(visible + ' [data-action="condition-add"]');
    assert(q(visible + ' .condition-error').textContent.includes('Complete'), 'Incomplete visibility shows error');
    let blocked = false; try { panel.validate(); } catch { blocked = true; }
    assert(blocked, 'Incomplete optional visibility blocks save');
    click(visible + ' [data-action="condition-remove"]');
    assert(panel.draft.blocks[0].visible === undefined, 'Empty visibility means always');
    click('[data-condition="active"] [data-action="condition-mode"][data-mode="template"]');
    const complex = '{% set ready = true %}{{ ready }}';
    fill('[data-condition-template="active"]', complex);
    click('[data-condition="active"] [data-action="condition-mode"][data-mode="visual"]');
    assert(panel.draft.active === complex && q('[data-condition-template="active"]'), 'Complex Jinja is preserved without replacement');
    fill('[data-condition-template="active"]', compiled);
    click('[data-condition="active"] [data-action="condition-mode"][data-mode="visual"]');
    assert(q('#ha-actions option[value="vacuum.pause"]'), 'HA action picker populated');
    fill('[data-action-target="actions.pause"]', 'vacuum.fixture, vacuum.second_fixture');
    assert(panel.draft.actions.pause.data.entity_id.length === 2, 'Multiple targets stored as list');
    fill('[data-map="actions.pause.data"][data-entry-key="speed"][data-entry="value"]', '25');
    assert(panel.draft.actions.pause.data.speed === 25, 'Numeric action data keeps type');
    fill('[data-map="actions.pause.set"][data-entry-key="paused"][data-entry="value"]', 'false');
    assert(panel.draft.actions.pause.set.paused === false, 'Remembered boolean stays boolean');
    assert(panel.draft.actions.pause.data.options.quiet === true, 'Nested existing data preserved');
    click('[data-action="entry-add"][data-path="actions.pause.data"]');
    assert(panel.draft.actions.pause.data.duration === 1, 'Action fields use the HA service schema');
    click('[data-action="entry-add"][data-path="actions.pause.set"]');
    fill('[data-map="actions.pause.set"][data-entry-key="value"][data-entry="key"]', 'done');
    fill('[data-map="actions.pause.set"][data-entry-key="done"][data-entry="value"]', 'yes');
    assert(panel.draft.actions.pause.set.done === 'yes', 'New named values work');
    fill('[data-json="actions.pause.data"]', '{"entity_id":"vacuum.fixture","nested":{"values":[1,true]}}');
    assert(q('[data-action-target="actions.pause"]').value === 'vacuum.fixture', 'Advanced JSON updates visual target');
    assert(panel.draft.actions.pause.data.nested.values[1] === true, 'Advanced JSON retains nested types');
    fill('[data-json="actions.pause.data"]', '{broken');
    assert(panel.jsonErrors.size === 1, 'Invalid JSON blocks saving');
    click('[data-condition="active"] [data-action="condition-add"]');
    assert(q('[data-json="actions.pause.data"]').value === '{broken', 'Invalid JSON text survives other builder edits');
    click('[data-condition="active"] [data-action="condition-remove"][data-rule="rules.4"]');
    fill('[data-json="actions.pause.data"]', '{"entity_id":"vacuum.fixture"}');
    assert(panel.jsonErrors.size === 0, 'Valid JSON clears error');
    assert(panel.validate().actions.pause.set.paused === false, 'Validated output preserves false');
    const button = q('[data-action="condition-add"][data-path="active"]');
    button.focus({ preventScroll: true }); assert(root.activeElement === button, 'Condition controls are keyboard focusable');
    const overflow = [...root.querySelectorAll('.condition-editor, .condition-rule, .action-card, #editor')].filter(n => n.getBoundingClientRect().width && n.scrollWidth > n.clientWidth + 1);
    assert(!overflow.length, 'Builder fits viewport: ' + overflow.map(n => n.className).join(','));
    assert(q('main').scrollWidth <= viewportWidth, 'No page overflow');
    root.activeElement?.blur();
    window.scrollTo(0, 0);
    if (new URL(location.href).searchParams.has('actions')) {
      ['trigger', 'layout', 'recipients'].forEach(key => { q(`[data-key="${key}"]`).open = false; });
    }
    document.body.dataset.result = 'PASS';
  } catch (error) { document.body.dataset.result = 'FAIL ' + error.message; }
};
fs.writeFileSync(path.join(folder, 'index.html'), `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><style>body{margin:0;background:#111;color:#ddd;--primary-background-color:#111;--card-background-color:#202020;--primary-text-color:#ddd;--secondary-text-color:#aaa;--primary-color:#00b4d7}</style><home-live-activities></home-live-activities><script src="dashboard.js"></script><script>(${exercise})();</script>`);
for (const [width, section] of [[1600, "conditions"], [420, "conditions"], [1600, "actions"], [420, "actions"]]) {
  const output = spawnSync(chrome, ['--headless', '--disable-gpu', '--force-prefers-reduced-motion', '--no-first-run', '--no-default-browser-check', `--user-data-dir=${folder}/profile-${width}`, `--window-size=${width},1500`, '--virtual-time-budget=1500', '--dump-dom', `--screenshot=${folder}/builder-${section}-${width}.png`, `file://${folder}/index.html?width=${width}${section === "actions" ? "&actions" : ""}`], { encoding: 'utf8', maxBuffer: 8 * 1024 * 1024 });
  const result = output.stdout?.match(/data-result="([^"]*)"/)?.[1];
  console.log(`${section} ${width}px: ${result || 'Chrome did not return a result'}`);
  if (result !== 'PASS') { console.error(output.stderr?.slice(-1000)); process.exitCode = 1; }
}
console.log(`Fixture and screenshots: ${folder}`);
