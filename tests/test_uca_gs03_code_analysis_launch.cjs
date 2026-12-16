'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../pah/web/static/pah.js'), 'utf8');
const start = source.indexOf('  async function launchRegisteredModule(');
const end = source.indexOf('\n  // ---------------------------------------------------------------------------', start);
const url = 'http://127.0.0.1:12345/';
const launch = {launched: true, presentation: 'module_process', url, metadata: {module_instance_id: 'host:code_analyzer:1'}};
const ready = {ready: true, module_instance_id: launch.metadata.module_instance_id, url};
function harness(responses, {blocked = false, closeOnDelay = false} = {}) {
  const calls = [], messages = [], opened = [], navigated = [], surfaces = [];
  const popup = {closed: false, opener: {}, document: {title: '', body: {textContent: ''}},
    location: {replace(target) {navigated.push(target)}}, close() {this.closed = true}};
  const ctx = {
    window: {open(...args) {opened.push(args); return blocked ? null : popup},
      setTimeout(fn) {if (closeOnDelay) popup.closed = true; fn()}, location: {href: 'http://127.0.0.1:8765/'}},
    api: async (route, options) => {calls.push({route, options, reserved: opened.length});
      const next = responses.shift(); if (next instanceof Error) throw next;
      assert(next, 'unexpected API request'); return next},
    requireWorkspaceModule: () => {},
    openWindowSurface: async (surface, options) => surfaces.push({surface, detached: options.detached, pane: options.pane}),
    toast: msg => messages.push(msg), URL, Promise,
  };
  vm.runInNewContext(source.slice(start, end), ctx);
  return {run: ctx.launchCodeAnalysisStep, registered: ctx.launchRegisteredModule, calls, messages, opened, navigated, surfaces, popup};
}
test('reserve popup synchronously and wait for the exact child readiness', async () => {
  const h = harness([launch, {...ready, ready: false}, ready]);
  await h.run('repository_analysis', {detached: true});
  assert.equal(h.calls.length, 3);
  assert.equal(h.calls[0].reserved, 1);
  assert.equal(h.calls[1].route, '/api/orchestration/instances/host%3Acode_analyzer%3A1/code-analyzer-readiness');
  assert.deepEqual(h.navigated, [url]); assert.equal(h.popup.opener, null);
});
test('popup blocker prevents spawning an unseen instance', async () => {
  const h = harness([], {blocked: true});
  await assert.rejects(h.run('repository_analysis', {detached: true}), /No instance was started/);
  assert.equal(h.calls.length, 0);
});
test('launch failure closes reserved window and does not navigate', async () => {
  const h = harness([new Error('no runtime')]);
  await assert.rejects(h.run('repository_analysis', {detached: true}), /no runtime/);
  assert(h.popup.closed); assert.deepEqual(h.navigated, []);
});
test('closing while starting stops waiting but leaves instance registered', async () => {
  const h = harness([launch, {...ready, ready: false}], {closeOnDelay: true});
  await h.run('repository_analysis', {detached: true});
  assert.equal(h.calls.length, 2); assert.deepEqual(h.navigated, []);
  assert.match(h.messages[0], /registered/);
});
test('different readiness target or identity is rejected', async () => {
  for (const override of [{module_instance_id:'other'}, {url:'http://127.0.0.1:9999/'}]) {
    const h = harness([launch, {...ready, ...override}]);
    await assert.rejects(h.run('repository_analysis', {detached: true}), /changed during startup/);
    assert(h.popup.closed); assert.deepEqual(h.navigated, []);
  }
});
test('embedded route and other workflow launch behavior are preserved', async () => {
  const embedded = harness([{presentation:'host_surface', surface:'analysis'}]);
  await embedded.run('repository_analysis');
  assert.equal(embedded.opened.length, 0); assert.deepEqual(embedded.surfaces, [{surface:'analysis', detached:false, pane:'analyzer'}]);
  const other = harness([{url:'http://127.0.0.1:5555/?view=mi&focused=true&keep=1'}]);
  await other.run('mi_informed_analysis', {detached:true, fullWorkspace:true});
  assert.deepEqual(other.opened, [['http://127.0.0.1:5555/?keep=1', '_blank', 'noopener']]);
});

test('ordinary registered Code Analyzer launch docks the analyzer, with no popup', async () => {
  const h = harness([{launched:true,presentation:'host_surface',surface:'analysis'}]);
  await h.registered('code_analyzer');
  assert.equal(h.calls[0].route, '/api/orchestration/modules/code_analyzer/launch');
  assert.deepEqual(h.opened, []);
  assert.deepEqual(h.surfaces, [{surface:'analysis',detached:false,pane:'analyzer'}]);
});
test('explicit registered detach uses supervised child readiness', async () => {
  const h = harness([launch,ready]);
  await h.registered('code_analyzer',{detached:true});
  assert.equal(h.calls[0].route, '/api/orchestration/modules/code_analyzer/launch');
  assert.equal(h.calls[0].reserved,1);
  assert.deepEqual(h.navigated,[url]);
  assert.deepEqual(h.surfaces,[]);
});
