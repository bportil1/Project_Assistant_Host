const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../pah/web/static/pah-workspace-overview.js'), 'utf8');
const begin = source.indexOf('  async function waitForCodeAnalyzer(');
const end = source.indexOf('  for (const launch of', begin);
const instance = {module_instance_id:'host:code_analyzer:child', url:'http://127.0.0.1:12345/'};
const ready = {ok:true, ready:true, ...instance};
function harness(responses) {
  const calls = [];
  const context = {fetch: async (url, options) => {
    calls.push([url, options.cache]);
    const result = responses.shift();
    assert(result, 'unexpected request');
    return {ok:result.ok, status:result.ok ? 200 : 404, json:async()=>result};
  }, window:{setTimeout:fn=>fn()}};
  vm.runInNewContext(source.slice(begin, end), context);
  return {calls, wait:context.waitForCodeAnalyzer};
}
test('wait for exact registered child before publishing a link', async()=>{
  const h = harness([{...ready,ready:false}, ready]);
  await h.wait(instance);
  assert.equal(h.calls.length,2);
  assert.equal(h.calls[0][0],'/api/orchestration/instances/host%3Acode_analyzer%3Achild/code-analyzer-readiness');
  assert.equal(h.calls[0][1],'no-store');
  assert(source.indexOf('await waitForCodeAnalyzer(instance)') < source.indexOf("const link = document.createElement('a')"));
});
test('child exit or wrong identity or target prevents opening', async()=>{
  for (const [response, error] of [
    [{ok:false,error:'instance is not registered'}, /not registered/],
    [{...ready,module_instance_id:'other'}, /identity changed/],
    [{...ready,url:'http://127.0.0.1:9999/'}, /target changed/],
  ]) {
    const h = harness([response]);
    await assert.rejects(h.wait(instance),error);
  }
});
