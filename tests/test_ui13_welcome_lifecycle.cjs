'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../pah/web/static/pah-welcome.js'), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));
const json = (data, status=200) => ({ok:status>=200&&status<300, status, json:async()=>data});
function harness() {
  const nodes = new Map(), calls = [], navigations = [], windowEvents = new Map();
  let focused;
  function el(id) {
    if (!nodes.has(id)) nodes.set(id, {
      id, hidden:false, disabled:false, readOnly:false, value:'', children:[], attributes:{}, listeners:{}, dataset:{},
      _text:'', get textContent(){return this._text}, set textContent(value){this._text=value; this.children=[]},
      addEventListener(name, cb){this.listeners[name]=cb},
      setAttribute(name,value){this.attributes[name]=value}, removeAttribute(name){delete this.attributes[name]},
      matches(){return false}, showModal(){this.modal=true}, focus(){focused=this},
      replaceChildren(){this.children=[];this._text=''}, append(node){this.children.push(node)},
      querySelector(){return el('submit')},
    });
    return nodes.get(id);
  }
  const buttons = ['create','load','handoff'].map(choice=>Object.assign(el(`choice-${choice}`),{dataset:{choice},disabled:true}));
  const backs = ['create','load','handoff'].map(choice=>el(`back-${choice}`));
  const ctx = {
    document:{getElementById:el,querySelectorAll(selector){return selector==='[data-choice]'?buttons:backs},createElement(tag){return el(`${tag}-${nodes.size}`)}},
    window:{location:{assign(url){navigations.push(url)}},addEventListener(name,fn){windowEvents.set(name,fn)}},
    fetch(url,options){return new Promise((resolve,reject)=>calls.push({url,options,resolve,reject}))},
  };
  vm.runInNewContext(source,ctx);
  return {el,calls,navigations,windowEvents,focused:()=>focused,backs,
    choose(choice){el('welcomeChoices').listeners.click({target:{closest:()=>el(`choice-${choice}`)}})},
    back(choice){el(`back-${choice}`).listeners.click()},
    submit(){return el('welcomeCreateForm').listeners.submit({preventDefault(){}})},
    refresh(){return el('welcomeReload').listeners.click()},
    review(){el('welcomeReviewSaved').listeners.click()},
  };
}

test('startup is inactive, focus enters and returns to the selected choice', () => {
  const h=harness();
  assert.equal(h.focused().id,'welcomeTitle');
  assert.equal(h.el('pahWelcome').modal,true);
  assert.equal(h.el('welcomeStartupStatus').hidden,true);
  assert.equal(h.el('choice-create').disabled,false);
  let cancelled=false;
  h.el('pahWelcome').listeners.cancel({preventDefault(){cancelled=true}});
  assert(cancelled);
  h.choose('handoff'); assert.equal(h.focused().id,'handoffTitle');
  h.back('handoff'); assert.equal(h.focused().id,'choice-handoff');
  h.choose('create'); assert.equal(h.focused().id,'welcomeWorkspaceName');
  assert.equal(h.calls.length,0); assert.deepEqual(h.navigations,[]);
});

test('abandoned or superseded catalog responses cannot alter the current choice', async () => {
  const h=harness(); h.choose('load');
  assert.equal(h.focused().id,'loadTitle');
  assert.equal(h.el('welcomeReload').disabled,true);
  h.back('load'); h.choose('create');
  h.calls[0].reject(new Error('abandoned request')); await tick();
  assert.equal(h.el('welcomeError').hidden,true);
  h.back('create'); h.choose('load');
  h.back('load'); h.choose('load');
  h.calls[2].resolve(json({ok:true,workspaces:[{id:'current',name:'Current'}]})); await tick();
  h.calls[1].resolve(json({ok:true,workspaces:[{id:'old',name:'Old'}]})); await tick();
  assert.equal(h.el('welcomeWorkspaceList').children[0].href,'/workspaces/current');
  assert.equal(h.el('welcomeReload').disabled,false);
  assert.equal(h.el('welcomeWorkspaceList').attributes['aria-busy'],'false');
});

test('catalog failures are visible and retryable; malformed links are not emitted', async () => {
  const h=harness(); h.choose('load');
  h.calls[0].resolve(json({ok:true})); await tick();
  assert.match(h.el('welcomeError').textContent,/malformed/);
  h.refresh();
  h.calls[1].resolve(json({ok:true,workspaces:[{id:'..'},{id:'//other.example'},{id:'valid-id'},{id:'valid-id'}]})); await tick();
  assert.equal(h.el('welcomeWorkspaceList').children.length,1);
  assert.equal(h.el('welcomeWorkspaceList').children[0].href,'/workspaces/valid-id');
  assert.match(h.el('welcomeError').textContent,/invalid or duplicated/);
  await Promise.resolve();
  assert(h.calls.every(c=>c.url==='/api/research-workspaces'&&!c.options.method));
});

test('only one create request is allowed, and success opens the scoped page', async () => {
  const h=harness();h.choose('create'); h.el('welcomeWorkspaceName').value=' Example ';
  const pending=h.submit(); await h.submit(); h.back('create');
  assert.equal(h.calls.length,1);
  assert(h.backs.every(x=>x.disabled));
  assert.equal(h.el('welcomeWorkspaceName').readOnly,true);
  assert.equal(h.el('welcomeCreateForm').attributes['aria-busy'],'true');
  assert.deepEqual(JSON.parse(h.calls[0].options.body),{name:'Example',activate:false,enabled_modules:[]});
  h.calls[0].resolve(json({ok:true,workspace:{id:'example'}})); await pending;
  assert.deepEqual(h.navigations,['/workspaces/example']);
  await h.submit(); assert.equal(h.calls.length,1);
  h.windowEvents.get('pageshow')({persisted:true});
  assert.equal(h.el('welcomeChoices').hidden,false);
  assert.equal(h.el('welcomeWorkspaceName').value,'');
  assert.equal(h.calls.length,1);
});

test('ambiguous creation cannot be retried until the saved catalog is reviewed', async () => {
  const h=harness();h.choose('create');h.el('welcomeWorkspaceName').value='Example';
  const pending=h.submit();h.calls[0].reject(new Error('connection lost'));await pending;
  assert.match(h.el('welcomeError').textContent,/may already exist/);
  assert.equal(h.focused().id,'welcomeReviewSaved');
  assert.equal(h.el('submit').disabled,true);
  await h.submit();assert.equal(h.calls.length,1);
  h.review();h.calls[1].resolve(json({ok:false,error:'Unavailable'},503));await tick();
  h.back('load');h.choose('create');await h.submit();assert.equal(h.calls.length,2);
  h.review();h.calls[2].resolve(json({ok:true,workspaces:[{id:'example'}]}));await tick();
  assert.match(h.el('welcomeError').textContent,/already exists/);
  h.back('load');h.choose('create');assert.equal(h.el('submit').disabled,false);
  assert.equal(h.navigations.length,0);
});

test('invalid successful-create response never navigates or silently retries', async()=>{
  const h=harness();h.choose('create');h.el('welcomeWorkspaceName').value='Example';
  const pending=h.submit();h.calls[0].resolve(json({ok:true,workspace:{id:'..'}}));await pending;
  assert.equal(h.navigations.length,0);assert.equal(h.el('submit').disabled,true);
});

test('initialization response cannot change another startup journey', async () => {
  const h=harness(); h.choose('create');
  const pending=h.el('welcomeConfigure').listeners.click();
  assert.equal(h.el('submit').disabled,true);
  assert.equal(h.calls[0].url,'/api/research-workspaces/initialization');
  h.back('create'); h.choose('handoff');
  h.calls[0].resolve(json({ok:true,shared_roots:[{id:'local',available:true}],modules:[]}));
  await pending;
  assert.equal(h.el('welcomeInitialModules').children.length,0);
  assert.equal(h.el('welcomeError').hidden,true);
  h.back('handoff'); h.choose('create');
  assert.equal(h.el('submit').disabled,false);
  assert.equal(h.el('welcomeConfigure').disabled,false);
});
