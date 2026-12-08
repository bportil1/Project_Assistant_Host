(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const dialog = byId('pahWelcome');
  const choices = byId('welcomeChoices');
  const steps = {create:byId('welcomeCreate'),load:byId('welcomeLoad'),handoff:byId('welcomeHandoff')};
  const error = byId('welcomeError');

  function showError(message) {
    error.textContent = message || '';
    error.hidden = !message;
  }
  function showChoice(choice) {
    showError('');
    choices.hidden = Boolean(choice);
    for (const [id, panel] of Object.entries(steps)) panel.hidden = id !== choice;
    if (choice === 'load') loadWorkspaces();
    if (choice === 'create') byId('welcomeWorkspaceName').focus();
  }
  async function requestJson(url, options = {}) {
    const response = await fetch(url, {cache:'no-store', ...options});
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.ok === false) throw new Error(data.error || `Request failed (${response.status})`);
    return data;
  }
  async function loadWorkspaces() {
    const container = byId('welcomeWorkspaceList');
    container.replaceChildren();
    container.textContent = 'Loading workspaces…';
    try {
      const data = await requestJson('/api/research-workspaces');
      const records = Array.isArray(data.workspaces) ? data.workspaces : [];
      container.replaceChildren();
      if (!records.length) {
        container.textContent = 'No saved workspaces. Return and create one to begin.';
        return;
      }
      for (const workspace of records) {
        if (!workspace || typeof workspace.id !== 'string' || !workspace.id) continue;
        const link = document.createElement('a');
        link.className = 'welcome-workspace-link';
        link.href = `/workspaces/${encodeURIComponent(workspace.id)}`;
        link.textContent = workspace.name || workspace.id;
        const detail = document.createElement('span');
        const count = Array.isArray(workspace.projects) ? workspace.projects.length : 0;
        detail.textContent = `${workspace.id} · ${count} associated project${count === 1 ? '' : 's'}`;
        link.append(detail);
        container.append(link);
      }
    } catch (caught) {
      container.textContent = 'Unable to load saved workspaces.';
      showError(caught.message);
    }
  }
  byId('welcomeChoices').addEventListener('click', event => {
    const button = event.target.closest('[data-choice]');
    if (button && Object.prototype.hasOwnProperty.call(steps, button.dataset.choice)) showChoice(button.dataset.choice);
  });
  document.querySelectorAll('[data-back]').forEach(button => button.addEventListener('click', () => showChoice(null)));
  byId('welcomeReload').addEventListener('click', loadWorkspaces);
  byId('welcomeCreateForm').addEventListener('submit', async event => {
    event.preventDefault();
    const name = byId('welcomeWorkspaceName').value.trim();
    if (!name) { showError('Enter a workspace name.'); return; }
    const submit = event.currentTarget.querySelector('[type="submit"]');
    submit.disabled = true;
    showError('');
    try {
      const data = await requestJson('/api/research-workspaces', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({name, activate:false, enabled_modules:[]}),
      });
      const id = data.workspace?.id;
      if (!id) throw new Error('Workspace was created but no identifier was returned. Inspect the workspace directory before retrying.');
      window.location.assign(`/workspaces/${encodeURIComponent(id)}`);
    } catch (caught) { showError(caught.message); }
    finally { submit.disabled = false; }
  });
  // Escape must not dismiss the mandatory chooser. Only an explicit workflow
  // choice navigates to another page; there is no automatic workspace resume.
  dialog.addEventListener('cancel', event => event.preventDefault());
  if (typeof dialog.showModal === 'function' && !dialog.matches(':modal')) {
    dialog.removeAttribute('open');
    dialog.showModal();
  }
})();
