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

  function showError(message) {
    error.textContent = message || '';
    error.hidden = !message;
  }
  function setCreateBusy(busy) {
    creating = busy;
    submit.disabled = busy || creationUnconfirmed;
    nameInput.readOnly = busy;
    for (const button of backButtons) button.disabled = busy;
    form.setAttribute('aria-busy', String(busy));
    byId('welcomeCreateStatus').textContent = busy ? 'Creating workspace…' : '';
  }
  function showChoice(choice) {
    if (creating || navigating) return;
    ++catalogGeneration; // invalidate pending list results even if the user returns quickly
    reload.disabled = false;
    byId('welcomeWorkspaceList').setAttribute('aria-busy', 'false');
    activeChoice = choice;
    showError('');
    choices.hidden = Boolean(choice);
    for (const [id, panel] of Object.entries(steps)) panel.hidden = id !== choice;
    if (choice === 'create') {
      review.hidden = !creationUnconfirmed;
      submit.disabled = creationUnconfirmed;
      if (creationUnconfirmed) {
        showError('Creation was not confirmed. Review saved workspaces before attempting another creation.');
        review.focus();
      } else {
        nameInput.focus();
      }
    } else if (choice) {
      byId(headings[choice]).focus();
      if (choice === 'load') loadWorkspaces();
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
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (activeChoice !== 'create' || creating || navigating || creationUnconfirmed) return;
    const name = nameInput.value.trim();
    if (!name) { showError('Enter a workspace name.'); nameInput.focus(); return; }
    setCreateBusy(true);
    showError('');
    try {
      const data = await requestJson('/api/research-workspaces', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({name, activate:false, enabled_modules:[]}),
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
      showChoice(null);
    }
  });
  document.querySelectorAll('[data-choice]').forEach(button => { button.disabled = false; });
  byId('welcomeStartupStatus').hidden = true;
  byId('welcomeTitle').focus();
})();
