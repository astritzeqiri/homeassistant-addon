const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const context = vm.createContext({ structuredClone, clearTimeout, HTMLElement: class {}, customElements: { get: () => true } });
vm.runInContext(fs.readFileSync('custom_components/home_live_activities/dashboard.js', 'utf8') + '\nglobalThis.demo = demoPreview; globalThis.Panel = HomeLiveActivities;', context);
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
