const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const context = vm.createContext({ structuredClone, clearTimeout, HTMLElement: class {}, customElements: { get: () => true } });
vm.runInContext(fs.readFileSync('custom_components/home_live_activities/dashboard.js', 'utf8') + '\nglobalThis.demo = demoPreview; globalThis.Panel = HomeLiveActivities; globalThis.small = smallSummary;', context);
const now = Date.parse('2026-12-20T12:00:00Z');
const definition = {
  name: 'Irrigation', accent: 'teal', enabled: false,
  blocks: [
    { type: 'header', title: 'Irrigation', subtitle: '{{ zone }}', status: '{{ state }}' },
    { type: 'timer', end: '{{ finish }}', visible: '{{ running }}' },
    { type: 'rows', items: [{ label: 'Flow', value: '{{ flow }}' }] },
    { type: 'buttons', items: [{ id: 'stop', label: 'Stop', visible: '{{ running }}' }] },
    { type: 'text', text: 'Hidden', visible: false },
  ],
  compact: { trailing: { timer: { end: '{{ finish }}' } } },
};
test('demo fills active data and conditional sections without mutating the draft', () => {
  const before = JSON.stringify(definition);
  const content = context.demo(definition, now).content;
  assert.equal(content.blocks[0].status, 'Watering');
  assert.equal(content.blocks[1].end, '2026-12-20T12:12:00.000Z');
  assert.equal(content.blocks[2].items[0].value, '8.4 L/min');
  assert.equal(content.blocks[3].items[0].label, 'Stop');
  assert.equal(content.blocks.length, 4);
  assert.equal(content.compact.trailing.timer.end, content.blocks[1].end);
  assert.equal(JSON.stringify(definition), before);
});
test('templated tiles use configured calendars, capped at four', () => {
  const result = context.demo({ name: 'Waste', blocks: [{ type: 'tiles', items: '{{ events }}' }],
    calendars: Array.from({ length: 5 }, (_, i) => ({ label: `Bin ${i}`, symbol: 'trash.fill', image: '/local/bin.png' })) }, now);
  assert.equal(result.content.blocks[0].items.length, 4);
  assert.equal(result.content.blocks[0].items[0].title, 'Bin 0');
  assert.equal(result.content.blocks[0].items[0].image, '/local/bin.png');
});
test('mode switch prevents a late live response from replacing demo data', async () => {
  const panel = Object.create(context.Panel.prototype);
  const nodes = Object.fromEntries(['preview-message', 'warnings', 'preview-help'].map((id) => [id, {
    classList: { remove() {}, add() {} }, replaceChildren() {}, textContent: '',
  }]));
  Object.assign(panel, { draft: definition, jsonErrors: new Set(), previewVersion: 0, previewMode: 'live',
    find: (id) => nodes[id], renderPreview: (result) => { panel.rendered = result; } });
  let resolve;
  let requests = 0;
  panel.request = () => { requests++; return new Promise((done) => { resolve = done; }); };
  const live = panel.preview();
  panel.previewMode = 'demo';
  await panel.preview();
  const demo = panel.rendered;
  resolve({ content: { blocks: [] } });
  await live;
  assert.equal(panel.rendered, demo);
  assert.equal(requests, 1);
  assert.match(nodes['preview-message'].textContent, /Demo data/);
});
test('printer progress, nested columns and a fully templated layout have usable samples', () => {
  const content = context.demo({ name: '3D print', blocks: [
    { type: 'header', status: '{{ state }}' },
    { type: 'columns', items: [{ type: 'progress', value: 68 }, { type: 'timer', end: '{{ finish }}' }] },
    { type: 'progress', value: '{{ progress }}', text: '{{ progress }}%' },
  ] }, now).content;
  assert.equal(content.blocks[0].status, 'Printing');
  assert.equal(content.blocks[1].items[0].value, 0.68);
  assert.equal(content.blocks[1].items[1].end, '2026-12-20T13:24:00.000Z');
  assert.equal(content.blocks[2].value, 0.68);
  assert.equal(context.demo({ name: 'Custom', blocks: '{{ layout }}' }, now).content.blocks.length, 3);
});

test('preview presentation budget matches the integration and native card insets', () => {
  const policy = vm.runInContext('presentationPolicy', context);
  const python = fs.readFileSync('custom_components/home_live_activities/core/view.py', 'utf8');
  const swift = fs.readFileSync('Shared/ActivityPresentation.swift', 'utf8');
  for (const key of ['max_height', 'lock_padding', 'expanded_insets', 'densities', 'small_width', 'small_height']) {
    assert.match(python, new RegExp(`"${key}": ${policy[key]}\\b`));
  }
  // The phone and the preview try the same layouts, with the same tight tile-picture sizes.
  const layouts = vm.runInContext('previewLayouts', context).map(([density, roomy]) => `(${density}, ${roomy})`).join(', ');
  assert.match(swift, new RegExp(`static let layouts: \\[\\(density: Int, roomyArt: Bool\\)\\] = \\[${layouts.replace(/[()]/g, '\\$&')}\\]`));
  assert.match(swift, /density == 1 \? \(expanded \? 30 : 34\) : roomyArt \? 28 : 14/);
  const js = fs.readFileSync('custom_components/home_live_activities/dashboard.js', 'utf8');
  assert.match(js, /\.pv-content\[data-density="2"\] \.pv-image \{ height: 14px; \}/);
  assert.match(js, /\.pv-content\[data-density="2"\]\.pv-roomy-art \.pv-image \{ height: 28px; \}/);
  assert.match(swift, new RegExp(`FirstFitLayout\\(limit: expanded \\? ${policy.max_height - policy.expanded_insets} : ${policy.max_height - 2 * policy.lock_padding}\\)`));
});
test('compact preview keeps progress, countdown and final actions without mutating server content', () => {
  const panel = Object.create(context.Panel.prototype);
  const blocks = [
    { type: 'header', title: 'Test Live Activity', subtitle: 'Ends on its own in two minutes' },
    { type: 'progress', value: .5, text: '50%' },
    { type: 'timer', end: '2026-12-20T12:02:00Z' },
    { type: 'rows', items: [{ label: 'Sent by', value: 'Dashboard' }] },
    { type: 'buttons', items: [{ id: 'test', label: 'Press me' }] },
  ];
  const before = JSON.stringify(blocks);
  for (const density of [0, 1, 2]) {
    const html = panel.previewBlocks(blocks, '#74b4ff', density);
    assert.match(html, /Press me/);
    assert.match(html, /Sent by/);
    assert.equal((html.match(/pv-timer/g) || []).length, 1);
    assert.equal(html.includes('pv-work'), density > 0);
    assert.equal(html.includes('pv-progress-inline'), density > 0);
    assert.equal(JSON.stringify(blocks), before);
  }
});

test('phone test sends the displayed live or demo snapshot without rendering again', async () => {
  for (const mode of ['live', 'demo']) {
    const panel = Object.create(context.Panel.prototype);
    const shown = mode === 'demo' ? context.demo(definition, now).content
      : { template: 'irrigation', blocks: [{ type: 'header', title: 'Idle live data' }] };
    const before = JSON.stringify(shown);
    const nodes = { 'test-run': {}, 'test-run-note': { classList: { remove() {} } } };
    const requests = [];
    Object.assign(panel, { selected: 'irrigation', previewMode: mode, previewResult: { content: shown },
      find: (id) => nodes[id], renderOverview() {}, renderPhones() {}, updateSaveState() {},
      async request(command, data) {
        requests.push({ command, data });
        return { result: { devices: [] }, devices: [] };
      } });
    await panel.testRun();
    assert.equal(requests.length, 1);
    assert.equal(requests[0].command, 'test_activity');
    assert.equal(requests[0].data.activity_id, 'irrigation');
    assert.deepEqual(JSON.parse(JSON.stringify(requests[0].data.content)), { ...JSON.parse(before), template: 'irrigation' });
    assert.equal(JSON.stringify(shown), before);
    assert.notEqual(requests[0].data.content.blocks, shown.blocks);
  }
});

test('phone test waits for a valid current preview and saved recipients', async () => {
  for (const state of [{ previewResult: null }, { dirty: true, previewResult: { content: {} } }]) {
    const panel = Object.create(context.Panel.prototype);
    Object.assign(panel, { find: () => ({}), request() { throw new Error('must not send'); }, ...state });
    await panel.testRun();
  }
});

// The same cases run against ActivityView.small in Tests/iOS/SmallActivityTests.swift.
test('watch card picks the same content as the iPhone app', () => {
  const cases = JSON.parse(fs.readFileSync('Tests/Fixtures/small-card.json', 'utf8'));
  assert.ok(cases.length >= 5);
  for (const { name, blocks, expected } of cases) {
    const { symbol, title, status, detail, progress, timer } = context.small({ blocks });
    assert.deepEqual(JSON.parse(JSON.stringify({ symbol, title, status, detail, progress: progress?.value, timer: Boolean(timer) })), expected, name);
  }
});
