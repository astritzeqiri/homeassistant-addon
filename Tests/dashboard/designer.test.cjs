const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const context = vm.createContext({ structuredClone, clearTimeout, HTMLElement: class {}, customElements: { get: () => true } });
vm.runInContext(fs.readFileSync('custom_components/home_live_activities/dashboard.js', 'utf8') + '\nglobalThis.Panel = HomeLiveActivities; globalThis.demo = demoPreview; globalThis.shape = checkDesignShape;', context);
test('canvas provenance selects the original block after hidden entries, never by display offset', () => {
  const draft = { blocks: [{ type: 'text', text: 'Hidden', visible: false }, { type: 'header', title: 'Visible' }] };
  const result = context.demo(draft);
  assert.deepEqual(Array.from(result.block_paths), ['blocks.1']);
  const panel = Object.assign(Object.create(context.Panel.prototype), { designerOpen: true, draft, previewResult: result, designerIndex: 1 });
  const html = panel.previewBlocks(result.content.blocks, '#74b4ff', 0);
  assert.match(html, /data-design-index="1"/);
  assert.doesNotMatch(html, /data-design-index="0"/);
  assert.equal(JSON.stringify(draft), JSON.stringify({ blocks: [{ type: 'text', text: 'Hidden', visible: false }, { type: 'header', title: 'Visible' }] }));
});
test('template-generated demo blocks have no fabricated editable source', () => {
  const result = context.demo({ name: 'Template', blocks: '{{ custom_blocks }}' });
  assert.ok(result.block_paths.every(path => path === null));
  const panel = Object.assign(Object.create(context.Panel.prototype), { designerOpen: true, draft: { blocks: '{{ custom_blocks }}' }, previewResult: result });
  assert.doesNotMatch(panel.previewBlocks(result.content.blocks, '#74b4ff', 0), /data-design-index/);
});
test('JSON shape checks reject unrenderable blocks and retain bindings and action types', () => {
  for (const value of [null, [], { blocks: [null] }, { blocks: [{ type: 'rows', items: [null] }] },
    { blocks: [{ type: 'other' }] }, { blocks: [], actions: { pause: false } }]) assert.throws(() => context.shape(value));
  const definition = { blocks: [{ type: 'progress', value: '{{ states("sensor.progress") }}' },
    { type: 'rows', items: '{{ events }}' }], actions: { pause: { data: { count: 2, paused: false, extra: null } } } };
  assert.equal(context.shape(definition), definition);
  assert.equal(context.shape({ blocks: '{{ blocks }}' }).blocks, '{{ blocks }}');
  const templated = { blocks: ['{{ one_block }}', { type: 'columns', items: ['{{ child_block }}'] }] };
  assert.equal(context.shape(templated), templated);
  assert.equal(context.demo(templated).block_paths[0], 'blocks.0');
});
test('reordering preserves selection, conditional visibility and action configuration', () => {
  const block = { type: 'buttons', visible: '{{ ready }}', items: [{ id: 'pause', label: 'Pause' }] };
  const panel = Object.assign(Object.create(context.Panel.prototype), { designerOpen: true, designerIndex: 1,
    draft: { blocks: [{ type: 'header' }, block], actions: { pause: { action: 'vacuum.pause' } } },
    jsonErrors: new Set(), find() { return null; }, renderFields() {}, markDirty() {} });
  panel.moveDesignerBlock(1, 0);
  assert.equal(panel.draft.blocks[0], block);
  assert.equal(panel.designerIndex, 0);
  assert.equal(panel.draft.blocks[0].visible, '{{ ready }}');
  assert.equal(panel.draft.actions.pause.action, 'vacuum.pause');
  panel.moveDesignerBlock(10, -1);
  assert.equal(panel.draft.blocks[0], block);
  panel.readonly = true;
  panel.moveDesignerBlock(0, 1);
  assert.equal(panel.draft.blocks[0], block);
});
test('incomplete visibility follows a reordered block and cannot silently become always visible', () => {
  const block = { type: 'text', text: 'Conditional' };
  const state = { owner: block, source: undefined, mode: 'visual', root: { type: 'group', match: 'all', rules: [{ type: 'state', entity: '', operator: 'is', value: '' }] } };
  const panel = Object.assign(Object.create(context.Panel.prototype), { designerOpen: true, designerIndex: 1,
    conditionEditors: new Map([['blocks.1.visible', state]]), jsonErrors: new Set(),
    draft: { id: 'fixture', name: 'Fixture', active: true, devices: 'all', blocks: [{ type: 'header' }, block] },
    find() { return null; }, renderFields() {}, markDirty() {} });
  panel.moveDesignerBlock(1, 0);
  assert.equal(panel.conditionEditors.get('blocks.0.visible'), state);
  assert.throws(() => panel.validate(), /Complete the conditions/);
  panel.structural(() => panel.draft.blocks.splice(0, 1));
  assert.equal(panel.conditionEditors.size, 0);
  assert.equal(panel.validate().blocks[0].type, 'header');
});
