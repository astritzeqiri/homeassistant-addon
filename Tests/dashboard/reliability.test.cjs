const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const { spawnSync } = require('node:child_process');
const context = vm.createContext({ structuredClone, clearTimeout, HTMLElement: class {}, customElements: { get: () => true } });
vm.runInContext(fs.readFileSync('custom_components/home_live_activities/dashboard.js', 'utf8') + '\nglobalThis.Panel = HomeLiveActivities; globalThis.demo = demoPreview; globalThis.artwork = binArtwork;', context);
const makePanel = () => Object.assign(Object.create(context.Panel.prototype), {
  draft: { id: 'fixture', name: 'Waste', active: false, devices: 'all', blocks: [{ type: 'text', text: 'Original' }] },
  isNew: false, readonly: false, mutating: false, jsonErrors: new Set(), invalidFields: new Map(), conditionEditors: new Map(), forceOpen: new Set(),
  shadowRoot: { querySelectorAll: () => [], activeElement: null, querySelector: () => null }, find: () => null,
  renderFields() {}, notice() {}, updateSaveState() {}, markDirty() { this.dirty = true; this.recordHistory(); },
});
test('add defaults, including repeated button additions, pass the real integration validator', () => {
  const panel = makePanel();
  panel.draft.actions = { button: { end: true }, button_2: { end: true } };
  const definitions = [];
  for (const type of ['header', 'text', 'progress', 'timer', 'rows', 'tiles', 'buttons', 'columns', 'divider']) {
    const block = panel.newBlock(type);
    if (type === 'buttons') {
      panel.draft.blocks = [block];
      block.items.push(panel.newBlockItem('buttons'));
      block.items.push(panel.newBlockItem('buttons'));
      const ids = Array.from(block.items, item => item.id);
      assert.deepEqual(ids, ['button_3', 'button_4', 'button_5']);
      assert.equal(new Set(ids).size, ids.length);
    }
    definitions.push({ ...panel.draft, blocks: [block] });
  }
  const result = spawnSync('python3', ['-c', 'import json,sys; sys.path.insert(0,"Tests/homeassistant"); from harness import core; [core.custom.validate_definition(item) for item in json.load(sys.stdin)]'],
    { input: JSON.stringify(definitions), encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
});
test('undo/redo retains raw JSON and action types and a new edit discards redo', () => {
  const panel = makePanel(); panel.resetHistory();
  panel.draft.blocks[0].text = 'Changed'; panel.recordHistory();
  panel.jsonBuffer = '{"unapplied":'; panel.jsonBufferDirty = true; panel.recordHistory();
  panel.restoreHistory(-1);
  assert.equal(panel.draft.blocks[0].text, 'Changed'); assert.equal(panel.jsonBufferDirty, false);
  panel.restoreHistory(-1);
  assert.equal(panel.draft.blocks[0].text, 'Original'); assert.equal(panel.dirty, false);
  panel.restoreHistory(1); panel.restoreHistory(1);
  assert.equal(panel.jsonBuffer, '{"unapplied":'); assert.equal(panel.jsonBufferDirty, true);
  panel.restoreHistory(-1);
  panel.draft.actions = { done: { set: { okay: false, count: 0, nested: { value: null } } } }; panel.recordHistory();
  const at = panel.historyIndex; panel.restoreHistory(1); assert.equal(panel.historyIndex, at);
  panel.restoreHistory(-1); panel.restoreHistory(1);
  assert.equal(panel.draft.actions.done.set.okay, false); assert.equal(panel.draft.actions.done.set.count, 0);
  assert.equal(panel.draft.actions.done.set.nested.value, null);
});
test('history entries describe each edit and jumping to one keeps later edits redoable', () => {
  const panel = makePanel(); panel.resetHistory();
  panel.draft.name = 'Bins'; panel.recordHistory();
  panel.draft.blocks.push({ type: 'progress', value: 40 }); panel.recordHistory();
  panel.draft.blocks.reverse(); panel.recordHistory();
  panel.draft.blocks[0].value = 55; panel.recordHistory();
  panel.draft.enabled = false; panel.recordHistory();
  panel.jsonBuffer = '{'; panel.jsonBufferDirty = true; panel.recordHistory();
  assert.deepEqual(Array.from(panel.editHistory, item => item.meta.title), ['Opened the activity', 'Changed Name', 'Added Progress block',
    'Reordered blocks', 'Changed Progress (block 1) · Value', 'Disabled the activity', 'Edited JSON']);
  assert.equal(panel.editHistory[1].meta.detail, 'Bins');
  assert.ok(panel.editHistory.every(item => typeof item.meta.at === 'number'));
  panel.restoreHistoryTo(1, 'jump');
  assert.equal(panel.historyIndex, 1); assert.equal(panel.draft.name, 'Bins'); assert.equal(panel.draft.blocks.length, 1);
  assert.equal(panel.editHistory.length, 7);
  panel.restoreHistoryTo(4, 'forward'); assert.equal(panel.draft.blocks[0].value, 55);
  panel.restoreHistoryTo(99, 'out of range'); assert.equal(panel.historyIndex, 4);
  panel.historyGroup = 'name';
  panel.draft.name = 'B'; panel.recordHistory(); panel.draft.name = 'Bi'; panel.recordHistory();
  assert.equal(panel.editHistory.length, 6); assert.equal(panel.editHistory.at(-1).meta.detail, 'Bi');
  assert.equal(context.historyTime(Date.now() - 5000), 'Just now');
  assert.equal(context.historyTime(Date.now() - 180000), '3 min ago');
});
test('typing coalesces per field, history is bounded, readonly has no undo mutations', () => {
  const panel = makePanel(); panel.resetHistory();
  panel.historyGroup = 'blocks.0.text';
  for (const text of ['A', 'AB', 'ABC']) { panel.draft.blocks[0].text = text; panel.recordHistory(); }
  assert.equal(panel.editHistory.length, 2);
  panel.restoreHistory(-1); assert.equal(panel.draft.blocks[0].text, 'Original');
  panel.restoreHistory(1); assert.equal(panel.draft.blocks[0].text, 'ABC');
  panel.historyGroup = null;
  for (let i = 0; i < 100; i++) { panel.draft.blocks[0].text = String(i); panel.recordHistory(); }
  assert.equal(panel.editHistory.length, 80);
  const value = panel.draft.blocks[0].text; panel.readonly = true; panel.restoreHistory(-1);
  assert.equal(panel.draft.blocks[0].text, value);
});
test('history restores incomplete visibility editors rather than silently saving them as always shown', () => {
  const panel = makePanel(); panel.resetHistory();
  panel.conditionEditors.set('blocks.0.visible', { owner: panel.draft.blocks[0], source: undefined, mode: 'visual',
    root: { type: 'group', match: 'all', rules: [{ type: 'state', entity: '', operator: 'is', value: '' }] } });
  panel.recordHistory(); panel.restoreHistory(-1);
  assert.equal(panel.conditionEditors.size, 0);
  panel.restoreHistory(1);
  assert.equal(panel.conditionEditors.get('blocks.0.visible').owner, panel.draft.blocks[0]);
  assert.throws(() => panel.validate(), /Complete the conditions/);
});
test('demo fills missing bin images but preserves custom artwork and never mutates the definition', () => {
  const definition = { name: 'Waste', blocks: [{ type: 'tiles', items: '{{ events }}' }], calendars: [
    { entity_id: 'calendar.bio', label: 'Bio waste' }, { entity_id: 'calendar.other_waste', label: 'Other waste' },
    { entity_id: 'calendar.paper', label: 'Paper' }, { entity_id: 'calendar.packaging', label: 'Mixed packaging', image: '/local/custom.png' },
  ] };
  const before = JSON.stringify(definition);
  const result = context.demo(definition);
  assert.deepEqual(Array.from(result.content.blocks[0].items, item => item.image),
    ['/local/waste/bio.png', '/local/waste/other-waste.png', '/local/waste/paper.png', '/local/custom.png']);
  assert.equal(JSON.stringify(definition), before);
  const literal = context.demo({ name: 'Waste', blocks: [{ type: 'tiles', items: [{ title: 'Paper' }] }] });
  assert.equal(literal.content.blocks[0].items[0].image, '/local/waste/paper.png');
});
test('integration assets are byte-identical to the four native Saubermacher images', () => {
  const names = ['BinBio', 'BinResidual', 'BinPaper', 'BinPackaging'];
  context.artwork.forEach((art, index) => {
    const data = fs.readFileSync('custom_components/home_live_activities/static/bin-images/' + art.source.split('/').pop());
    assert.deepEqual(data, fs.readFileSync(`Shared/Assets.xcassets/${names[index]}.imageset/container.png`));
  });
});
test('a phone whose previous test has not appeared is reported as held, not as showing', async () => {
  const run = async (devices) => {
    const panel = makePanel();
    const note = { textContent: '', classList: { remove() {} } };
    const button = { disabled: false };
    Object.assign(panel, {
      selected: 'fixture', dirty: false, jsonBufferDirty: false, previewResult: { content: { blocks: [] } },
      find: (id) => ({ 'test-run-note': note, 'test-run': button })[id] || null, renderOverview() {}, renderPhones() {},
      request: async () => ({ result: { devices }, provider: { state: 'ready' },
        devices: [{ id: 'a', name: 'Kitchen iPhone' }, { id: 'b', name: 'Hall iPhone' }] }),
    });
    await panel.testRun();
    return panel.testNote;
  };
  const mixed = await run([{ device_id: 'a', status: 'accepted_by_provider' }, { device_id: 'b', status: 'start_pending' }]);
  assert.match(mixed.text, /^Start request accepted for 1 phone\. Appearance is not confirmed\./);
  assert.match(mixed.text, /Hall iPhone: Its previous test hasn’t appeared yet, so it wasn’t sent again\./);
  assert.equal(mixed.error, false);
  const held = await run([{ device_id: 'b', status: 'start_pending' }]);
  assert.doesNotMatch(held.text, /Showing/);
  assert.equal(held.error, true);
});
