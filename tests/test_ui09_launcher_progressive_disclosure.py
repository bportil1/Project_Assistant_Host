"""UI-09 launcher: progressive disclosure without losing PAH host actions."""
from __future__ import annotations

from pathlib import Path
import json
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "pah" / "web" / "static" / "pah-launcher.js"
TEMPLATE = ROOT / "pah" / "web" / "templates" / "launcher.html"
STYLES = ROOT / "pah" / "web" / "static" / "pah-launcher.css"


def test_launcher_retains_original_host_process_routes_and_clear_workspace_entry():
    js = SCRIPT.read_text(encoding="utf-8")
    assert 'href="/workspaces/${encodeURIComponent(workspace.id)}"' in js
    assert 'data-open-workspace="${id}"' in js
    assert 'data-new-instance="${id}"' in js
    assert 'data-stop-instance=' in js
    assert '/api/launcher/workspaces/${encodeURIComponent(workspaceId)}/open' in js
    assert '/api/launcher/instances/${encodeURIComponent(instanceId)}/stop' in js
    assert 'Open New Instance' in js
    assert 'data-section="applications"' in js
    assert 'data-section="host-processes"' in js


def test_launcher_keeps_warning_notices_outside_collapsible_sections():
    js = SCRIPT.read_text(encoding="utf-8")
    card = js[js.index("  function workspaceCard(workspace)"):js.index("  function expandedSections()")]
    assert card.index("${warningList}") < card.index("<details class=\"launcher-details\"")
    assert 'role="status"' in card
    assert "item.installed" in card
    assert "Enabled but unavailable" in card


def test_launcher_has_keyboard_accessible_disclosure_and_unambiguous_page_copy():
    html = TEMPLATE.read_text(encoding="utf-8")
    css = STYLES.read_text(encoding="utf-8")
    assert 'id="launcherWorkspaces"' in html
    assert "Choose a workspace to view its projects, artifacts, and activity" in html
    assert "launcher-details > summary:focus-visible" in css
    assert ".launcher-primary-link" in css


def test_launcher_renders_multiple_scoped_cards_with_escaped_untrusted_names():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node unavailable")
    # The production script is evaluated with a minimal DOM stub; no fetches leave
    # the test environment and all fixture identifiers are fake.
    harness = r'''
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const script = fs.readFileSync(process.argv[1], 'utf8');
const nodes = new Map();
function node(id) {
  if (!nodes.has(id)) nodes.set(id, {
    id, textContent: '', innerHTML: '', dataset: {},
    classList: {add() {}, remove() {}, toggle() {}},
    querySelectorAll: () => [],
    addEventListener() {},
  });
  return nodes.get(id);
}
const sample = {ok:true, running_count:1, current_instance_id:'host-001',workspaces:[
  {id:'alpha',name:'Alpha <unsafe> & team',projects:[{id:'p1'}],
   running_count:1,capability_labels:['Analysis'],warnings:['Enabled but not installed: absent-tool'],
   modules:[{installed:true,display_name:'pyPIQUE'},{installed:false,display_name:'absent-tool'}],
   instances:[{instance_id:'host-001',running:true,pid:123,url:'http://127.0.0.1:8000/',current:true}]},
  {id:'beta',name:'Beta',projects:[],running_count:0,capability_labels:[],warnings:[],modules:[],instances:[]},
]};
const context = {
  document: {getElementById:node, addEventListener(){},querySelectorAll(){return []}},
  fetch: async () => ({ok:true, status:200, json: async () => sample}),
  window: {location:{href:''}, setTimeout},
  console,
  setTimeout,
};
vm.createContext(context);
vm.runInContext(script, context);
setImmediate(() => {
  const html=node('launcherWorkspaces').innerHTML;
  assert(html.includes('Alpha &lt;unsafe&gt; &amp; team'));
  assert(!html.includes('Alpha <unsafe>'));
  assert(html.includes('href="/workspaces/alpha"'));
  assert(html.includes('href="/workspaces/beta"'));
  assert(html.includes('>pyPIQUE</li>'));
  assert(!html.includes('>absent-tool</li>'));
  assert(html.includes('Enabled but not installed: absent-tool'));
  assert(html.includes('data-open-workspace="alpha"'));
  assert(html.includes('data-new-instance="alpha"'));
  assert(html.includes('data-stop-instance="host-001"'));
  assert(html.includes('<details class="launcher-details" data-section="applications">'));
  assert(html.includes('<details class="launcher-details" data-section="host-processes">'));
  assert(!html.includes('<details class="launcher-details" data-section="applications" open'));
  assert(html.indexOf('Workspace needs attention') < html.indexOf('data-section="applications"'));
  assert.equal(node('launcherSummary').textContent, '2 workspaces · 1 running PAH process');
  process.stdout.write('UI-09 launcher rendering: PASS\\n');
});
'''
    completed = subprocess.run([node, "-e", harness, str(SCRIPT)], capture_output=True, text=True, timeout=15)
    assert completed.returncode == 0, completed.stdout + completed.stderr
