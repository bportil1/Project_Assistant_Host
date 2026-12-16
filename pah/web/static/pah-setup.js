(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const post = (path, body) => json(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  async function json(path, options={}) {
    const response = await fetch(path, {...options, cache:'no-store'});
    const value = await response.json();
    if (!response.ok || value.ok === false) throw new Error(value.error || value.message || `HTTP ${response.status}`);
    return value;
  }
  let snapshot = null, review = null, sourceKey = null, busy = false, dirty = false, timer = null, uncertain = false, generation = 0;
  const status = message => { $('setupStatus').textContent = message; };
  const nullable = id => $(id).value.trim() || null;
  const activeJob = () => ['queued','running'].includes(snapshot?.job?.state);
  const blocked = () => busy || uncertain || activeJob() || snapshot?.restart_required;
  function selected() {
    const profile = $('setupProfile').value;
    return {profile, components:profile === 'custom' ? Array.from($('setupApplicationChoices').querySelectorAll('input:checked'), x=>x.value).sort() : []};
  }
  function sync() {
    const waiting = blocked();
    $('setupRefresh').disabled = busy;
    $('setupSelection').disabled = !snapshot || waiting || !!review;
    $('setupAcquisition').disabled = waiting || !!review || dirty || !snapshot?.selection_saved || !sourceKey;
    $('setupInstallation').disabled = waiting || !!review || dirty || !!sourceKey || !snapshot?.selection_saved;
    for (const b of $('setupSources').querySelectorAll('button')) b.disabled = waiting || dirty || !snapshot?.selection_saved || !!review || !!sourceKey;
    $('setupSharedRepair').hidden = snapshot?.shared_ready !== false;
    $('setupExecute').disabled = !review || waiting || !!review?.plan.network_blocked;
    $('setupCancelReview').disabled = busy;
  }
  function clearReview() {
    review = null; $('setupNetwork').checked = false; $('setupReview').hidden = true; $('setupReviewText').textContent = ''; sync();
  }
  function closeSource() {
    sourceKey = null; $('setupAcquisition').hidden = true; clearReview();
  }
  function option(parent, key, label) { const o = document.createElement('option'); o.value = key; o.textContent = label; parent.append(o); }
  function profileScope() {
    const selection = selected();
    $('setupCustom').hidden = selection.profile !== 'custom';
    const ids = selection.profile === 'custom' ? selection.components : snapshot?.profiles.find(p=>p.key===selection.profile)?.applications || [];
    $('setupScope').textContent = `Always includes PAH Core and PAH_Shared. Selected applications: ${ids.map(id=>snapshot?.applications.find(a=>a.key===id)?.label || id).join(', ') || 'none'}.${dirty ? ' Save selection to continue.' : ''}`;
  }
  function renderJob(job) {
    $('setupJob').hidden = !job;
    $('setupJob').textContent = job ? `${job.key}: ${job.state}\n${job.message || ''}\nLog: ${job.log || 'not reported'}\nObserved log bytes: ${job.log_bytes ?? 'unknown'}${job.restart_required ? '\nRestart PAH before continuing.' : ''}` : '';
  }
  function render(data) {
    if (data.schema !== 'pah-setup-wizard@1' || !Array.isArray(data.rows) || !Array.isArray(data.profiles) || !Array.isArray(data.applications)) throw new Error('Invalid setup status.');
    snapshot = data; dirty = false; uncertain = false; closeSource();
    $('setupSourceAction').value = data.missing_sources?.length ? 'acquire' : 'reconcile';
    $('setupProfile').replaceChildren(); $('setupApplicationChoices').replaceChildren();
    for (const p of data.profiles) option($('setupProfile'), p.key, p.label);
    option($('setupProfile'), 'custom', 'Custom applications'); $('setupProfile').value = data.selection.profile;
    for (const a of data.applications) {
      const label = document.createElement('label'), input = document.createElement('input'); input.type='checkbox'; input.value=a.key;
      input.checked=data.selection.components.includes(a.key); label.append(input, ` ${a.label} — ${a.installation_status}`); $('setupApplicationChoices').append(label);
    }
    profileScope(); $('setupSources').replaceChildren();
    for (const row of data.rows) {
      const li = document.createElement('li'), title = document.createElement('strong'), detail = document.createElement('span'), pkg = document.createElement('span');
      title.textContent = row.label; detail.textContent = `Source: ${row.source.standalone_eligible ? 'valid' + (row.source_version ? ' · v' + row.source_version : '') + ' — ' + row.source.resolved_path : row.source.status + ' — ' + (row.source.diagnostic || '')}`;
      pkg.textContent = `Installation observation: ${row.installation_status}${row.installation_diagnostic ? ' — ' + row.installation_diagnostic : ''}`; li.append(title, detail, pkg);
      if (row.role !== 'host' && !row.source.standalone_eligible) {
        const b = document.createElement('button'); b.type='button'; b.textContent='Manage source'; b.setAttribute('aria-label', `Manage source for ${row.label}`); b.onclick=()=>openSource(row); li.append(b);
      }
      $('setupSources').append(li);
    }
    renderJob(data.job);
    const labels = {infrastructure_incomplete:'Required infrastructure incomplete',core_with_infrastructure:'Core and required infrastructure observed; no application package metadata found',applications_present:'Existing application package metadata observed',application_metadata_unknown:'Application metadata inspection incomplete'};
    const next = {select_profile:'Select and save a profile.',acquire_sources:'Acquire missing sources, or review an acquire-and-install operation.',review_installation:'Review the selected profile installation.',installing:'Installation is running; observe its job status.',restart_required:'Restart PAH before continuing.',observed_available:'Selected metadata and registration are observed; continue or explicitly reconcile.'};
    status(`${labels[data.host_state] || data.host_state}. ${data.selection_saved ? 'Saved profile restored.' : 'Choose and save a profile to resume later.'}\nNext: ${next[data.step] || 'Inspect observations.'}${data.selection_diagnostic ? '\n'+data.selection_diagnostic : ''}`);
    $('setupFinish').textContent = data.restart_required ? 'Restart PAH, then return to this page. The profile is retained.' : data.selected_metadata_and_registration_observed && data.selection_saved ? 'Required infrastructure and selected application metadata/registration are observed. This is not a full runtime or dependency audit; launch acceptance is separate. You may continue or explicitly reconcile.' : 'Selected installation is not yet observed available. Acquire missing sources and review installation, or return for diagnostics.';
    sync(); schedulePoll();
  }
  async function refresh() {
    if (busy) return;
    clearTimeout(timer); ++generation; clearReview(); busy=true; sync();
    try { render(await json('/api/setup/status')); }
    catch(e) { uncertain=true; status(`Cannot verify current setup — ${e.message}. Refresh before retrying.`); }
    finally { busy=false; sync(); schedulePoll(); }
  }
  function schedulePoll() {
    clearTimeout(timer);
    if (activeJob()) timer=setTimeout(poll, 1500);
  }
  async function poll() {
    if (busy) { schedulePoll(); return; }
    const current = generation;
    try {
      const result = await json('/api/components/installation-status');
      if (current !== generation) return;
      if (result.schema !== 'pah-installation-job@1' || result.job?.id !== snapshot?.job?.id) { await refresh(); return; }
      snapshot.job=result.job; renderJob(result.job);
      if (!activeJob()) { await refresh(); return; }
    } catch(e) { if (current !== generation) return; uncertain=true; status(`Installation status uncertain — ${e.message}. Refresh before retrying.`); }
    sync(); schedulePoll();
  }
  function changeSelection() { if (blocked()) return; dirty=true; closeSource(); profileScope(); sync(); }
  $('setupProfile').onchange=changeSelection; $('setupApplicationChoices').onchange=changeSelection;
  $('setupSave').onclick=async()=>{
    if (blocked() || review) return;
    const choice=selected(); busy=true; sync();
    try { await post('/api/setup/selection',choice); }
    catch(e) { status(`Selection save failed or uncertain — ${e.message}. Refresh to inspect saved selection.`); uncertain=true; busy=false; sync(); return; }
    busy=false; await refresh();
  };
  function methodFields() {
    const method=$('setupMethod').value;
    $('setupGitFields').hidden=method!=='git'; $('setupPathFields').hidden=method==='git'; $('setupDestinationFields').hidden=true;
  }
  async function openSource(row) {
    if (blocked() || dirty || review || sourceKey || !snapshot?.selection_saved) return;
    sourceKey=row.key; $('setupAcquireTitle').textContent=`Manage source — ${row.label}`;
    $('setupAcquisition').hidden=false; $('setupMethod').value='git';
    for (const id of ['setupRemote','setupBranch','setupPath','setupDestination']) $(id).value='';
    $('setupConfiguredRemote').textContent='Blank remote uses saved or environment configuration. No remote is inferred.';
    methodFields(); sync();
  }
  $('setupMethod').onchange=()=>{clearReview();methodFields();};
  for (const id of ['setupRemote','setupBranch','setupPath','setupDestination','setupMode','setupSourceAction']) $(id).oninput=clearReview;
  $('setupSourceClose').onclick=closeSource;
  $('setupSaveRemote').onclick=async()=>{
    if (blocked() || !sourceKey || review) return;
    const remote=nullable('setupRemote'); if (!remote) {status('Enter an explicit remote to save.');return;}
    busy=true;sync();
    try { await post('/api/components/acquisition-configuration',{key:sourceKey,remote,branch:nullable('setupBranch')}); $('setupConfiguredRemote').textContent='Remote settings saved; no clone performed.'; }
    catch(e){status(`Remote save failed — ${e.message}`);}
    finally{busy=false;sync();}
  };
  async function prepare(kind, request) {
    if (blocked() || review || dirty) return;
    busy=true;sync();
    try {
      const plan=await post(`/api/components/${kind==='source'?'acquisition':'installation'}-review`,request);
      if (typeof plan.plan_token!=='string' || typeof plan.network_blocked!=='boolean' || plan.execution_authorized!==false) throw new Error('Invalid review response.');
      const network=kind==='source'?plan.network_required:(plan.network_required ?? (request.mode==='online'));
      let lines;
      if (kind==='source') {
        if (plan.schema!=='pah-acquisition-review@1'||plan.component_id!==request.key||plan.method!==request.method||typeof network!=='boolean'||!plan.destination) throw new Error('Invalid source review.');
        lines=[`Method: ${plan.method}`,`Managed destination: ${plan.destination}`,`Previous source: ${plan.previous_source?.candidate || 'none'}`];
        if (plan.clone) lines.push(`Remote: ${plan.clone.remote}`,`Branch/tag: ${plan.clone.requested_branch_or_tag || 'remote HEAD'}`);
        if (plan.archive) lines.push(`Archive: ${plan.archive}`,`SHA-256: ${plan.archive_sha256}`);
        lines.push('Creates or reuses the managed source. No installation until the installation action.');
      } else {
        const scopeMatches=request.key ? plan.key===request.key : plan.profile===request.profile && JSON.stringify(plan.components)===JSON.stringify(request.components);
        if (plan.schema!=='pah-installation-review@1'||!scopeMatches||plan.mode!==request.mode||!Array.isArray(plan.sources)||(plan.source_action || 'reconcile')!==(request.source_action || 'reconcile')) throw new Error('Invalid installation review.');
        lines=[`Profile: ${plan.profile}`,`Interpreter: ${plan.interpreter}`,`Python dependency mode: ${plan.mode}`,`Source operation: ${plan.source_action || 'reconcile'}`,...plan.sources.map(s=>`${s.key}: ${s.path}${s.source_version?' · v'+s.source_version:''}${s.extra?' ['+s.extra+']':''}${s.action==='acquire'?' (acquire)':''}`)];
        for(const a of plan.acquisitions || []) lines.push(`Acquire ${a.request.key}: ${a.plan.clone.remote} → ${a.plan.destination}`);
        for(const u of plan.updates || []) lines.push(`Update ${u.update.key}: ${u.update.old.slice(0,10)} → ${u.update.target.slice(0,10)}${plan.source_action==='update_refresh'?' (cached target; will refresh before applying)':''}`);
        lines.push('Modifies the existing host environment. Restart required.');
      }
      lines.push(`Network: ${network?'subject to host external communication policy':'none'}`);
      if (plan.network_blocked) lines.push(`External communication blocked: ${(plan.network_policy?.blockers || []).join(' ')}`);
      review={kind,request,plan,network}; $('setupReviewText').textContent=lines.join('\n'); $('setupReview').hidden=false; $('setupNetwork').checked=false; $('setupNetworkLabel').hidden=true; $('setupReviewTitle').focus();
    } catch(e) { status(`Review failed — ${e.message}`); }
    finally {busy=false;sync();}
  }
  $('setupSourceReview').onclick=()=>{
    const method=$('setupMethod').value;
    prepare('source',{key:sourceKey,method,remote:method==='git'?nullable('setupRemote'):null,branch:method==='git'?nullable('setupBranch'):null,destination:null,path:method==='git'?null:nullable('setupPath')});
  };
  function installRequest(scope) {
    const source_action=$('setupSourceAction').value;
    return {...scope,mode:$('setupMode').value,...(source_action==='reconcile'?{}:{source_action})};
  }
  $('setupInstallReview').onclick=()=>{ if (!$('setupInstallation').disabled) prepare('install',installRequest(snapshot.selection)); };
  $('setupSharedRepair').onclick=()=>{
    if ($('setupInstallation').disabled) return;
    const request=installRequest({key:'pah_shared'});
    const sharedMissing=snapshot.missing_sources?.includes('pah_shared');
    if (!sharedMissing && request.source_action==='acquire') delete request.source_action;
    if (sharedMissing && !request.source_action) request.source_action='acquire';
    prepare('install',request);
  };
  $('setupCancelReview').onclick=clearReview; $('setupNetwork').onchange=sync;
  $('setupExecute').onclick=async()=>{
    if (!review || $('setupExecute').disabled) return;
    const action=review, allow_network=Boolean(action.network);
    busy=true;clearReview();sync();status('Executing reviewed action…');
    let message;
    try {
      const result=await post(action.kind==='source'?'/api/components/acquisition-execute':'/api/components/installation-start',{request:action.request,plan_token:action.plan.plan_token,allow_network});
      if (action.kind==='source' && (result.schema!=='pah-acquisition-result@1'||result.component_id!==action.request.key||result.destination!==action.plan.destination||result.registered!==true)) throw new Error('Managed source acquisition not confirmed.');
      if (action.kind==='install' && (result.schema!=='pah-installation-job@1'||result.job?.key!==action.plan.key)) throw new Error('Installation submission not confirmed.');
      message=action.kind==='source'?'Managed source ready. Local state rechecked.':'Installation submitted. Observe job status below.';
    } catch(e) {message=`Action failed or uncertain — ${e.message}. Local state rechecked; inspect before retrying.`;}
    busy=false;await refresh(); status(`${message}\n${$('setupStatus').textContent}`);
  };
  $('setupRefresh').onclick=refresh;
  window.addEventListener('pageshow',event=>{if(event.persisted) refresh();});
  refresh();
})();
