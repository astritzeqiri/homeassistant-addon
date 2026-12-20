const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const context = vm.createContext({ structuredClone, HTMLElement: class {}, customElements: { get: () => true } });
vm.runInContext(fs.readFileSync('custom_components/home_live_activities/dashboard.js', 'utf8') + '\nglobalThis.builder = { parseCondition, conditionTemplate, newCondition, HomeLiveActivities };', context);
const { parseCondition: parse, conditionTemplate: compile, HomeLiveActivities: Panel } = context.builder;
const plain = value => JSON.parse(JSON.stringify(value));

test('existing single-quoted vacuum membership becomes editable any-state conditions without changing the saved source', () => {
  const source = "{{ states('vacuum.cleaner') in ['cleaning', 'paused', 'returning', 'error'] }}";
  const panel = Object.create(Panel.prototype);
  panel.draft = { active: source };
  const state = panel.conditionState('active', source);
  assert.equal(state.root.match, 'any');
  assert.deepEqual(plain(state.root.rules.map(r => r.value)), ['cleaning', 'paused', 'returning', 'error']);
  assert.equal(panel.draft.active, source);
  assert.equal(state.mode, 'visual');
});

test('nested all/any conditions and numeric guards survive reopening', () => {
  const model = { type: 'group', match: 'all', rules: [
    { type: 'group', match: 'any', rules: [
      { type: 'state', entity: 'vacuum.cleaner', operator: 'is', value: 'cleaning' },
      { type: 'state', entity: 'vacuum.cleaner', operator: 'is_not', value: 'docked' },
    ] },
    { type: 'number', entity: 'sensor.battery', operator: '<=', value: '20' },
    { type: 'template', expression: "run.ready | default(false)" },
  ] };
  assert.deepEqual(plain(parse(compile(model))), model);
  assert.match(compile(model), /is_number/);
});

test('quoted operators, commas, parentheses and escaped text remain literal states', () => {
  for (const value of ['ready and waiting', 'x or y', 'a),b', 'He said "ready"', 'it\'s done', 'line\nnext', 'Žoga']) {
    const rule = { type: 'state', entity: 'sensor.fixture', operator: 'is', value };
    assert.deepEqual(plain(parse(compile(rule))), rule);
  }
  assert.equal(parse("{{ is_state('sensor.fixture', 'it\\'s done') }}").value, "it's done");
});

test('precedence stays intact and complex Jinja remains in template mode verbatim', () => {
  const expression = parse("{{ is_state('sensor.a', 'on') or is_state('sensor.b', 'on') and is_state('sensor.c', 'on') }}");
  assert.equal(expression.match, 'any');
  assert.equal(expression.rules[1].match, 'all');
  for (const source of ["{% set ready = true %}{{ ready }}", '{{- ready -}}', '{{ true }} {{ false }}']) {
    assert.equal(parse(source), null);
    const panel = Object.create(Panel.prototype);
    panel.draft = { active: source };
    assert.equal(panel.conditionState('active', source).mode, 'template');
    assert.equal(panel.draft.active, source);
  }
});

test('incomplete optional visibility cannot be silently saved as always visible', () => {
  const panel = Object.create(Panel.prototype);
  panel.draft = { id: 'fixture', name: 'Fixture', active: '{{ true }}', devices: 'all', blocks: [{}] };
  panel.jsonErrors = new Set();
  const state = panel.conditionState('blocks.0.visible', undefined);
  state.root.rules.push(context.builder.newCondition());
  assert.equal(compile(state.root), '');
  assert.throws(() => panel.validate(), /Complete the conditions/);
  panel.draft.blocks.splice(0, 1);
  assert.doesNotThrow(() => panel.validate());
});

test('visibility editor follows its content card when cards move', () => {
  const panel = Object.create(Panel.prototype);
  const first = {}, second = {};
  panel.draft = { blocks: [first, second] };
  const state = panel.conditionState('blocks.0.visible', undefined);
  state.root.rules.push(context.builder.newCondition());
  panel.draft.blocks.reverse();
  assert.equal(panel.conditionState('blocks.1.visible', undefined), state);
  assert.equal(panel.conditionState('blocks.0.visible', undefined).root.rules.length, 0);
});

test('unavailable values cannot be saved as numeric thresholds and Jinja statements are not embedded into expressions', () => {
  for (const value of ['', 'NaN', 'Infinity', 'not a number']) assert.equal(compile({ type: 'number', entity: 'sensor.x', operator: '>', value }), '');
  assert.equal(compile({ type: 'template', expression: '{% set x = 1 %}{{ x }}' }), '');
});

test('compiled templates evaluate correctly in Jinja, including unavailable numeric states', () => {
  const { spawnSync } = require('node:child_process');
  const rule = { type: 'group', match: 'all', rules: [
    parse("{{ states('vacuum.fixture') in ['cleaning', 'paused'] }}"),
    { type: 'number', entity: 'sensor.battery', operator: '<', value: '20' },
  ] };
  const fixtures = [
    [{ 'vacuum.fixture': 'cleaning', 'sensor.battery': '15' }, true],
    [{ 'vacuum.fixture': 'paused', 'sensor.battery': '19.9' }, true],
    [{ 'vacuum.fixture': 'cleaning', 'sensor.battery': '20' }, false],
    [{ 'vacuum.fixture': 'docked', 'sensor.battery': '15' }, false],
    [{ 'vacuum.fixture': 'cleaning', 'sensor.battery': 'unavailable' }, false],
    [{ 'vacuum.fixture': 'cleaning', 'sensor.battery': 'unknown' }, false],
  ];
  const result = spawnSync('python3', ['-c', `
import json, sys, math
from jinja2 import Environment
payload = json.load(sys.stdin)
def is_number(value):
    try: return math.isfinite(float(value))
    except (TypeError, ValueError): return False
for states, expected in payload['fixtures']:
    env = Environment()
    env.globals.update(states=lambda entity: states.get(entity, 'unknown'), is_state=lambda entity, state: states.get(entity) == state, is_number=is_number)
    observed = env.from_string(payload['template']).render().strip() == 'True'
    assert observed == expected, (states, expected, observed)
`], { input: JSON.stringify({ template: compile(rule), fixtures }), encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
});

test('saving action data preserves explicit empty strings, nulls and nested value types', () => {
  const panel = Object.create(Panel.prototype);
  panel.jsonErrors = new Set();
  panel.draft = { id: 'fixture', name: 'Fixture', active: '{{ true }}', devices: 'all',
    url: '', actions: { press: { action: 'script.fixture', data: { empty: '', missing: null, nested: { flag: false, value: 0, empty: '' } }, set: { acknowledged: false, note: '' } } } };
  const saved = panel.validate();
  assert.deepEqual(plain(saved.actions), plain(panel.draft.actions));
  assert.equal(saved.url, undefined);
});
