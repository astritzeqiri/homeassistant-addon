const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const context = vm.createContext({ structuredClone, clearTimeout, HTMLElement: class {}, customElements: { get: () => true } });
vm.runInContext(fs.readFileSync('custom_components/home_live_activities/dashboard.js', 'utf8') + '\nglobalThis.Panel = HomeLiveActivities;', context);
const panel = () => Object.assign(Object.create(context.Panel.prototype), { data: {
  devices: [{ id: 'fixture', name: '<Phone>', supports_custom: true, activities_enabled: true, token_ready: true, environment: 'production' }],
  provider_environment: 'production', provider: { state: 'apple' }, activities: [],
} });
test('delivery evidence separates test and automatic run and never equates acceptance with display', () => {
  const instance = panel();
  const evidence = { state: 'awaiting_update_token', phase: 'active', update_token_ready: false,
    events: [{ at: '2026-12-21T12:00:00Z', state: 'accepted_by_provider' }], deadline: '2026-12-21T12:02:00Z' };
  const html = instance.delivery({ enabled: true, status: { state: 'active', devices: {} }, delivery: {
    activity: { fixture: evidence }, test: { fixture: { ...evidence, state: 'start_unconfirmed' } },
  } });
  assert.match(html, /Current automatic run/);
  assert.match(html, /Latest preview test per phone/);
  assert.match(html, /No observation reported/);
  assert.match(html, /Start outcome uncertain/);
  assert.match(html, /Accepted by push provider/);
  assert.match(html, /test mode records requests without contacting Apple/);
  assert.match(html, /&lt;Phone&gt;/);
  assert.doesNotMatch(html, /Showing|<Phone>/);
  const ended = instance.delivery({ status: {}, delivery: { activity: { fixture: {
    ...evidence, ended_at: '2026-12-21T12:02:00Z', observed_at: '2026-12-21T12:00:01Z', device_state: 'active',
  } } } });
  assert.match(ended, /Last app observation/);
  assert.match(ended, /does not confirm removal/);
});
test('readiness reports every failing check and stays available after setup', () => {
  const instance = panel();
  assert.ok(instance.phoneReadiness(instance.data.devices[0]).every(check => check.done));
  const broken = instance.phoneReadiness({ environment: 'development' });
  assert.ok(broken.every(check => !check.done));
  assert.ok(broken.every(check => check.detail.length > 10));
  const setup = { hidden: true, innerHTML: '', querySelector: () => null };
  instance.find = () => setup;
  instance.data.activities = [{}];
  instance.renderSetup(1);
  assert.equal(setup.hidden, false);
  assert.match(setup.innerHTML, /8 of 8 checks passed/);
  assert.doesNotMatch(setup.innerHTML, /<details open/);
  instance.data.devices.push({ id: 'other', environment: 'development' });
  instance.renderSetup(1);
  assert.match(setup.innerHTML, /<details open/);
  assert.match(setup.innerHTML, /Manage phones/);
  assert.match(setup.innerHTML, /4 of 8 checks passed/);
});
test('a rejected or uncertain start never produces a showing or accepted message', async () => {
  for (const state of ['apns_rejected', 'start_unconfirmed', 'delivery_failed', 'future_unknown']) {
    const instance = panel();
    const note = { textContent: '', classList: { remove() {} } };
    Object.assign(instance, { selected: 'fixture', previewResult: { content: { blocks: [] } },
      find: id => ({ 'test-run': {}, 'test-run-note': note })[id], renderOverview() {}, renderPhones() {}, updateSaveState() {},
      request: async () => ({ ...instance.data, result: { devices: [{ device_id: 'fixture', status: state }] } }),
    });
    await instance.testRun();
    assert.equal(instance.testNote.error, true);
    assert.doesNotMatch(instance.testNote.text, /Showing|Start request accepted|undefined/);
  }
});
