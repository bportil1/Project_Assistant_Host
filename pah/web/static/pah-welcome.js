(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const dialog = byId('pahWelcome');
  const choices = byId('welcomeChoices');
  const steps = {create:byId('welcomeCreate'),load:byId('welcomeLoad'),handoff:byId('welcomeHandoff')};
  const headings = {create:'createTitle',load:'loadTitle',handoff:'handoffTitle'};
  const error = byId('welcomeError');
  const form = byId('welcomeCreateForm');
  const nameInput = byId('welcomeWorkspaceName');
  const submit = form.querySelector('[type="submit"]');
  const backButtons = Array.from(document.querySelectorAll('[data-back]'));
  const reload = byId('welcomeReload');
  const review = byId('welcomeReviewSaved');
  let activeChoice = null;
  let lastChoiceButton = null;
  let catalogGeneration = 0;
  let creating = false;
  let creationUnconfirmed = false;
  let navigating = false;
  let configGeneration = 0;
  let initialConfig = null;
  let projectRows = [];
  let moduleChoices = [];
  const configure = byId('welcomeConfigure');
  const configPanel = byId('welcomeInitialConfig');
  const handoffProfiles = {
    software_quality: ['Project_Assistant_Host','PAH_Shared','pyPIQUE','HSQA_DBN'],
    code_data: ['Project_Assistant_Host','PAH_Shared','Code_Repository_Cataloguer','ML_Lab'],
  };
  let handoffRows = [];
  let handoffProfile = null;

  function field(parent, labelText, tag = 'input') {
    const label = document.createElement('label');
    label.textContent = labelText;
    const input = document.createElement(tag);
    label.append(input);
    parent.append(label);
    return input;
  }
  function resetInitialConfig() {
    ++configGeneration;
    initialConfig = null;
    projectRows = [];
    moduleChoices = [];
    configPanel.hidden = true;
    configPanel.disabled = true;
    configure.disabled = false;
    byId('welcomeProjectRows').replaceChildren();
    byId('welcomeInitialModules').replaceChildren();
  }
  function addProjectRow() {
    if (!initialConfig || creating || navigating) return;
    const row = document.createElement('div');
    row.className = 'welcome-project-row';
    const name = field(row, 'Project name'); name.required = true;
    const root = field(row, 'Registered local root', 'select'); root.required = true;
    const blank = document.createElement('option'); blank.value = ''; blank.textContent = 'Choose a root'; root.append(blank);
    for (const entry of initialConfig.roots) {
      const option = document.createElement('option');
      option.value = entry.id; option.textContent = `${entry.name || entry.id} — ${entry.local_path || 'unmapped'}`;
      root.append(option);
    }
    const relative = field(row, 'Relative project subdirectory (optional)');
    const remove = document.createElement('button'); remove.type = 'button'; remove.textContent = 'Remove project';
    const record = {row,name,root,relative};
    remove.addEventListener('click', () => { if (!creating) { projectRows = projectRows.filter(item => item !== record); row.remove(); } });
    row.append(remove); projectRows.push(record); byId('welcomeProjectRows').append(row);
    name.focus();
  }
  async function configureInitialWorkspace() {
    if (activeChoice !== 'create' || creating || navigating || creationUnconfirmed) return;
    if (initialConfig) { resetInitialConfig(); configure.textContent = 'Choose projects and applications'; return; }
    const generation = ++configGeneration;
    configure.disabled = true;
    submit.disabled = true;
    showError('');
    try {
      const data = await requestJson('/api/research-workspaces/initialization');
      if (activeChoice !== 'create' || generation !== configGeneration) return;
      if (!Array.isArray(data.shared_roots) || !Array.isArray(data.modules)) throw new Error('Initialization catalog is malformed.');
      initialConfig = {roots:data.shared_roots.filter(root => root?.available === true && typeof root.id === 'string')};
      for (const entry of data.modules) {
        if (!entry || entry.installed !== true || typeof entry.module_id !== 'string' || /^(pah[_-]?shared)$/i.test(entry.module_id)) continue;
        const checkbox = field(byId('welcomeInitialModules'), entry.display_name || entry.module_id);
        checkbox.type = 'checkbox'; checkbox.value = entry.module_id;
        moduleChoices.push(checkbox);
      }
      configPanel.hidden = false; configPanel.disabled = false;
      byId('welcomeAddProject').disabled = !initialConfig.roots.length;
      byId('welcomeInitialRootStatus').textContent = initialConfig.roots.length ? '' : 'No available registered roots. You can start without projects and register roots later in Environment.';
      configure.textContent = 'Start empty instead';
    } catch (caught) {
      if (activeChoice === 'create' && generation === configGeneration) showError(caught.message);
    } finally {
      if (activeChoice === 'create' && generation === configGeneration) {
        configure.disabled = false; submit.disabled = creationUnconfirmed;
      }
    }
  }
  function renderHandoffProfile() {
    const profile = byId('welcomeHandoffProfile').value || 'software_quality';
    if (!Object.prototype.hasOwnProperty.call(handoffProfiles, profile)) return;
    if (handoffProfile === profile) return;
    handoffProfile = profile;
    const container = byId('welcomeHandoffComponents'); container.replaceChildren();
    byId('welcomeHandoffPreview').value = '';
    handoffRows = handoffProfiles[profile].map(component => {
      const section = document.createElement('article');
      const title = document.createElement('h3'); title.textContent = component; section.append(title);
      const source = field(section, 'Local source path'); source.required = true;
      const revision = field(section, 'Requested revision'); revision.required = true;
      const attribution = field(section, 'Attribution / provenance notes'); attribution.required = true;
      container.append(section); return {component,source,revision,attribution};
    });
  }
  function previewHandoff(event) {
    event.preventDefault();
    if (activeChoice !== 'handoff' || !handoffRows.length) return;
    const destination = byId('welcomeHandoffDestination').value.trim();
    const components = handoffRows.map(({component,source,revision,attribution}) => ({component,source_path:source.value.trim(),requested_revision:revision.value.trim(),attribution:attribution.value.trim()}));
    const output = byId('welcomeHandoffPreview'); output.value = '';
    if (!destination || components.some(item => !item.source_path || !item.requested_revision || !item.attribution)) {
      showError('Provide a destination, local source, requested revision and attribution for each component.'); return;
    }
    showError('');
    output.value = JSON.stringify({schema:'pah-handoff-plan@1',profile:handoffProfile,destination,components,verification:'not_performed',assembly:'not_performed'}, null, 2);
  }

  function showError(message) {
    error.textContent = message || '';
    error.hidden = !message;
  }
  function setCreateBusy(busy) {
    creating = busy;
    submit.disabled = busy || creationUnconfirmed;
    nameInput.readOnly = busy;
    configPanel.disabled = busy || !initialConfig;
    configure.disabled = busy || creationUnconfirmed;
    for (const button of backButtons) button.disabled = busy;
    form.setAttribute('aria-busy', String(busy));
    byId('welcomeCreateStatus').textContent = busy ? 'Creating workspace…' : '';
  }
  function showChoice(choice) {
    if (creating || navigating) return;
    ++catalogGeneration; // invalidate pending list results even if the user returns quickly
    reload.disabled = false;
    byId('welcomeWorkspaceList').setAttribute('aria-busy', 'false');
    if (activeChoice === 'create' && choice !== 'create') {
      ++configGeneration; configure.disabled = false;
    }
    activeChoice = choice;
    showError('');
    choices.hidden = Boolean(choice);
    for (const [id, panel] of Object.entries(steps)) panel.hidden = id !== choice;
    if (choice === 'create') {
      review.hidden = !creationUnconfirmed;
      submit.disabled = creationUnconfirmed;
      configure.disabled = creationUnconfirmed;
      if (creationUnconfirmed) {
        showError('Creation was not confirmed. Review saved workspaces before attempting another creation.');
        review.focus();
      } else {
        nameInput.focus();
      }
    } else if (choice) {
      byId(headings[choice]).focus();
      if (choice === 'load') loadWorkspaces();
      if (choice === 'handoff') renderHandoffProfile();
    } else {
      if (lastChoiceButton && typeof lastChoiceButton.focus === 'function') lastChoiceButton.focus();
      else byId('welcomeTitle').focus();
    }
  }
  async function requestJson(url, options = {}) {
    const response = await fetch(url, {cache:'no-store', ...options});
    const data = await response.json();
    if (!response.ok || !data || typeof data !== 'object' || data.ok !== true) {
      throw new Error(typeof data?.error === 'string' ? data.error : `Request not confirmed (${response.status})`);
    }
    return data;
  }
  function workspacePath(id) {
    // The catalog uses normalized IDs, not arbitrary paths or navigation URLs.
    if (typeof id !== 'string' || !/^[a-z0-9](?:[a-z0-9._-]*[a-z0-9])?$/.test(id)) return null;
    return `/workspaces/${encodeURIComponent(id)}`;
  }
  async function loadWorkspaces() {
    if (activeChoice !== 'load' || creating || navigating) return;
    const generation = ++catalogGeneration;
    const current = () => activeChoice === 'load' && generation === catalogGeneration;
    const container = byId('welcomeWorkspaceList');
    showError('');
    reload.disabled = true;
    container.setAttribute('aria-busy', 'true');
    container.replaceChildren();
    container.textContent = 'Loading workspaces…';
    try {
      const data = await requestJson('/api/research-workspaces');
      if (!current()) return;
      if (!Array.isArray(data.workspaces)) throw new Error('Saved workspace catalog is unavailable or malformed.');
      const records = data.workspaces;
      const seen = new Set();
      container.replaceChildren();
      let invalid = false;
      for (const workspace of records) {
        const path = workspacePath(workspace?.id);
        if (!path || seen.has(workspace.id)) { invalid = true; continue; }
        seen.add(workspace.id);
        const link = document.createElement('a');
        link.className = 'welcome-workspace-link';
        link.href = path;
        link.textContent = workspace.name || workspace.id;
        const detail = document.createElement('span');
        const count = Array.isArray(workspace.projects) ? workspace.projects.length : 0;
        detail.textContent = `${workspace.id} · ${count} associated project${count === 1 ? '' : 's'}`;
        link.append(detail);
        if (Array.isArray(workspace.projects) || workspace.resources || Array.isArray(workspace.enabled_modules)) {
          const readiness = document.createElement('span');
          const projects = Array.isArray(workspace.projects) ? workspace.projects : [];
          const resources = Object.values(workspace.resources || {});
          const unavailable = [...projects, ...resources].filter(item => item?.available === false);
          const unknown = [...projects, ...resources].filter(item => typeof item?.available !== 'boolean');
          readiness.textContent = `${unavailable.length} unavailable project/resource bindings${unknown.length ? ` · ${unknown.length} readiness unknown` : ''} · ${Array.isArray(workspace.enabled_modules) ? workspace.enabled_modules.length : 'unknown'} saved application selections`;
          link.append(readiness);
        }
        container.append(link);
      }
      if (!seen.size) container.textContent = records.length ? 'No valid workspace entries.' : 'No saved workspaces. Return and create one to begin.';
      if (invalid) showError('Some saved workspace entries were invalid or duplicated. Review the catalog before creating another workspace.');
      // A successful catalog review is required after an ambiguous create outcome.
      // The user still decides whether to open a saved workspace or create another.
      if (!invalid && creationUnconfirmed) {
        creationUnconfirmed = false;
        showError('Saved workspaces refreshed. Check whether your workspace already exists before creating another.');
      }
    } catch (caught) {
      if (!current()) return;
      container.textContent = 'Unable to load saved workspaces. Use Refresh list to retry.';
      showError(caught.message);
    } finally {
      if (current()) {
        container.setAttribute('aria-busy', 'false');
        reload.disabled = false;
      }
    }
  }
  choices.addEventListener('click', event => {
    const button = event.target.closest('[data-choice]');
    if (button && !creating && !navigating && !activeChoice && Object.prototype.hasOwnProperty.call(steps, button.dataset.choice)) {
      lastChoiceButton = button;
      showChoice(button.dataset.choice);
    }
  });
  backButtons.forEach(button => button.addEventListener('click', () => showChoice(null)));
  reload.addEventListener('click', loadWorkspaces);
  review.addEventListener('click', () => showChoice('load'));
  configure.addEventListener('click', configureInitialWorkspace);
  byId('welcomeAddProject').addEventListener('click', addProjectRow);
  byId('welcomeHandoffProfile').addEventListener('change', renderHandoffProfile);
  byId('welcomeHandoffForm').addEventListener('submit', previewHandoff);
  byId('welcomeHandoffForm').addEventListener('input', () => { byId('welcomeHandoffPreview').value = ''; });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (activeChoice !== 'create' || creating || navigating || creationUnconfirmed || submit.disabled) return;
    const name = nameInput.value.trim();
    if (!name) { showError('Enter a workspace name.'); nameInput.focus(); return; }
    setCreateBusy(true);
    showError('');
    try {
      const payload = initialConfig ? {name, activate:false,
        enabled_modules:moduleChoices.filter(item => item.checked).map(item => item.value),
        projects:projectRows.map(item => ({name:item.name.value.trim(),root_id:item.root.value,relative_path:item.relative.value.trim()})),
        resources:{},
      } : {name, activate:false, enabled_modules:[]};
      const data = await requestJson(initialConfig ? '/api/research-workspaces/initialize' : '/api/research-workspaces', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify(payload),
      });
      const path = workspacePath(data.workspace?.id);
      if (!path) throw new Error('No valid workspace identifier was returned.');
      navigating = true;
      window.location.assign(path);
    } catch (caught) {
      navigating = false;
      creationUnconfirmed = true;
      showError(`Creation was not confirmed: ${caught.message}. The workspace may already exist. Review saved workspaces before retrying.`);
      review.hidden = false;
      review.focus();
    } finally {
      if (!navigating) setCreateBusy(false);
    }
  });
  // Escape must not dismiss the mandatory chooser. Only an explicit workflow
  // choice navigates to another page; there is no automatic workspace resume.
  dialog.addEventListener('cancel', event => event.preventDefault());
  if (typeof dialog.showModal === 'function' && !dialog.matches(':modal')) {
    dialog.removeAttribute('open');
    dialog.showModal();
  }
  // A successful navigation may leave this document in the browser back/forward
  // cache. Returning to it must reopen the chooser, not retain a submitted form.
  window.addEventListener('pageshow', event => {
    if (!event.persisted) return;
    if (navigating) {
      navigating = false;
      creationUnconfirmed = false;
      setCreateBusy(false);
      nameInput.value = '';
      resetInitialConfig();
      configure.textContent = 'Choose projects and applications';
      showChoice(null);
    }
  });
  document.querySelectorAll('[data-choice]').forEach(button => { button.disabled = false; });
  byId('welcomeStartupStatus').hidden = true;
  byId('welcomeTitle').focus();
})();
