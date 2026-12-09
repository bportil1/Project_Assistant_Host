"""UI-09B: mandatory welcome chooser and non-destructive workspace entry."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_server_root_is_welcome_and_full_host_remains_available():
    source = (ROOT / 'pah/app.py').read_text(encoding='utf-8')
    assert '@app.get("/")\n    def welcome_home()' in source
    assert 'return render_template("welcome.html")' in source
    assert '@app.get("/host")\n    def index()' in source
    assert 'return render_template("index.html")' in source
    assert 'landing_path = "/"' in (ROOT / 'run.py').read_text(encoding='utf-8')


def test_startup_choices_and_workspace_entry_are_explicit():
    template = (ROOT / 'pah/web/templates/welcome.html').read_text(encoding='utf-8')
    script = (ROOT / 'pah/web/static/pah-welcome.js').read_text(encoding='utf-8')
    stylesheet = (ROOT / 'pah/web/static/pah-welcome.css').read_text(encoding='utf-8')
    assert all(label in template for label in (
        'Create New Workspace', 'Load Existing Workspace', 'Create PAH Handoff Package'))
    assert 'dialog id="pahWelcome"' in template
    assert 'aria-hidden="true" inert' in template
    assert 'data-choice="create"' in template
    assert 'data-choice="load"' in template
    assert 'data-choice="handoff"' in template
    assert 'not implemented yet' in template
    assert 'id="welcomeWorkspaceList"' in template
    assert 'id="welcomeCreateForm"' in template
    assert ' : {name, activate:false, enabled_modules:[]};' in script
    assert 'body:JSON.stringify(payload)' in script
    assert 'dialog.addEventListener(\'cancel\', event => event.preventDefault())' in script
    assert 'dialog.showModal()' in script
    assert '#welcomeChoices[hidden]' in stylesheet
    assert 'href="/host"' in (ROOT / 'pah/web/templates/launcher.html').read_text(encoding='utf-8')


def test_welcome_requires_choice_and_never_retargets_existing_workspace():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js unavailable')
    script = ROOT / 'pah/web/static/pah-welcome.js'
    harness = r'''
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const handlers = new Map();
const nodes = new Map();
function el(id) {
  if (!nodes.has(id)) nodes.set(id, {
    id, hidden:false, disabled:false, textContent:'', value:'', href:'',
    dataset:{}, children:[],
    addEventListener(name,cb){handlers.set(`${id}:${name}`,cb)},
    setAttribute(){}, removeAttribute(){}, matches(){return false},showModal(){this.shown=true},
    focus(){}, replaceChildren(){this.children=[]},append(node){this.children.push(node)},
    querySelector(){return el('submit')},closest(){return null},
  });
  return nodes.get(id);
}
const calls=[];
const context={
  document:{getElementById:el,querySelectorAll(query){return query==='[data-back]'?[el('back')]:[]},
  createElement(tag){return el(`created-${tag}-${nodes.size}`)}},
  window:{addEventListener(){},location:{assign(url){calls.push(['navigate',url])}}},
  fetch:async (url,options={})=>{
    calls.push(['fetch',url,options]);
    if(url==='/api/research-workspaces' && !options.method)return {ok:true,json:async()=>({ok:true,workspaces:[{id:'alpha',name:'Alpha',projects:[{id:'x'}]},{id:'beta',name:'Beta'}]})};
    if(url==='/api/research-workspaces' && options.method==='POST')return {ok:true,json:async()=>({ok:true,workspace:{id:'new-workspace'}})};
    throw Error(url);
  },
  console,
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),context);
assert(el('pahWelcome').shown);
assert.equal(calls.length,0,'startup must not auto-activate or retrieve workspaces');
handlers.get('welcomeChoices:click')({target:{closest(){return {dataset:{choice:'load'}}}}});
setImmediate(async()=>{
  await new Promise(resolve=>setImmediate(resolve));
  assert(calls.some(x=>x[1]==='/api/research-workspaces'));
  const list=el('welcomeWorkspaceList');
  assert.equal(list.children.length,2);
  assert.equal(list.children[0].href,'/workspaces/alpha');
  assert.equal(list.children[1].href,'/workspaces/beta');
  assert(!calls.some(x=>String(x[1]).includes('/activate')));
  handlers.get('back:click')();
  handlers.get('welcomeChoices:click')({target:{closest(){return {dataset:{choice:'create'}}}}});
  el('welcomeWorkspaceName').value='Another Workspace';
  await handlers.get('welcomeCreateForm:submit')({preventDefault(){},currentTarget:{querySelector(){return el('submit')}}});
  const post=calls.find(x=>x[1]==='/api/research-workspaces' && x[2].method==='POST');
  assert(post);
  const body=JSON.parse(post[2].body);
  assert.deepEqual(body,{name:'Another Workspace',activate:false,enabled_modules:[]});
  assert(calls.some(x=>x[0]==='navigate' && x[1]==='/workspaces/new-workspace'));
  console.log('UI-09B welcome workflow: PASS');
});
'''
    result = subprocess.run([node, '-e', harness, str(script)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


def test_flask_routes_render_independently_when_flask_is_available(tmp_path):
    pytest.importorskip('flask')
    from pah.app import create_app
    app = create_app(state_dir=tmp_path)
    client = app.test_client()
    welcome = client.get('/')
    assert welcome.status_code == 200
    assert b'Create PAH Handoff Package' in welcome.data
    host = client.get('/host')
    assert host.status_code == 200
    assert b'Project Assistant Host' in host.data
