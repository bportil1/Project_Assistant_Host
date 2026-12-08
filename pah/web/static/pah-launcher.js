(() => {
  'use strict';

  const $ = id => document.getElementById(id);
  let launcherState = null;

  function escapeHtml(value) {
    return String(value ?? '')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#39;');
  }

  function setMessage(message, isError = false) {
    const node = $('launcherMessage');
    if (!message) {
      node.textContent = '';
      node.classList.add('hidden');
      return;
    }
    node.textContent = message;
    node.dataset.kind = isError ? 'error' : 'info';
    node.classList.remove('hidden');
  }

  async function requestJson(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.ok === false) throw new Error(data.error || `Request failed (${response.status})`);
    return data;
  }

  function instanceRow(instance) {
    const status = instance.running ? `Running · PID ${instance.pid}` : `${instance.health || 'stopped'} · PID ${instance.pid || '—'}`;
    const target = instance.url
      ? `<a href="${escapeHtml(instance.url)}">${escapeHtml(instance.url)}</a>`
      : '<span>URL unavailable</span>';
    const current = instance.current ? ' · current launcher process' : '';
    const stopDisabled = !instance.running || instance.current ? 'disabled' : '';
    return `
      <div class="launcher-instance" data-instance-id="${escapeHtml(instance.instance_id)}">
        <div>
          <div class="launcher-instance-id">${escapeHtml(instance.instance_id)}${current}</div>
          <div class="launcher-instance-status">${escapeHtml(status)}</div>
        </div>
        <div>${target}</div>
        <div class="launcher-instance-actions">
          <button type="button" data-stop-instance="${escapeHtml(instance.instance_id)}" ${stopDisabled}>Stop</button>
        </div>
      </div>`;
  }

  // UI-09: the launcher is a workspace directory. Detailed capabilities and
  // PAH host process controls stay accessible, but never crowd every card.
  function workspaceCard(workspace) {
    const running = Number(workspace.running_count || 0);
    const allModules = Array.isArray(workspace.modules) ? workspace.modules : [];
    const installedModules = allModules.filter(item => item.installed);
    const missingModules = allModules.filter(item => !item.installed);
    const capabilityLabels = Array.isArray(workspace.capability_labels) ? workspace.capability_labels : [];
    const instanceList = Array.isArray(workspace.instances) ? workspace.instances : [];
    const warnings = Array.isArray(workspace.warnings) ? workspace.warnings : [];
    const projects = Array.isArray(workspace.projects) ? workspace.projects : [];
    const modules = installedModules.length
      ? installedModules.map(item => `<li>${escapeHtml(item.display_name)}</li>`).join('')
      : '<li>No installed applications enabled for this workspace</li>';
    const capabilities = capabilityLabels.length
      ? capabilityLabels.map(label => `<span class="launcher-tag">${escapeHtml(label)}</span>`).join('')
      : '<span class="launcher-module-list">No capabilities available</span>';
    const warningList = warnings.length
      ? `<div class="launcher-warning" role="status"><strong>Workspace needs attention</strong><ul class="launcher-warning-list">${warnings.map(item => `<li>${escapeHtml(item)}</li>`).join('')}</ul></div>`
      : '';
    const missingList = missingModules.length
      ? `<p class="launcher-module-list">Enabled but unavailable: ${missingModules.map(item => escapeHtml(item.display_name)).join(', ')}</p>`
      : '';
    const instances = instanceList.length
      ? `<div class="launcher-instances">${instanceList.map(instanceRow).join('')}</div>`
      : '<p class="launcher-module-list">No recorded PAH host processes for this workspace.</p>';
    const id = escapeHtml(workspace.id);
    return `
      <article class="launcher-card" data-workspace-id="${id}">
        <div class="launcher-card-top">
          <div>
            <h2>${escapeHtml(workspace.name || workspace.id)}</h2>
            <div class="launcher-workspace-id">Workspace · ${id}</div>
            <p class="launcher-card-caption">${projects.length} associated project${projects.length === 1 ? '' : 's'} · ${installedModules.length} installed application${installedModules.length === 1 ? '' : 's'}</p>
          </div>
          <div class="launcher-state ${running ? 'running' : ''}">${running ? `${running} running PAH process${running === 1 ? '' : 'es'}` : 'No running PAH processes'}</div>
        </div>
        <a class="launcher-primary-link" href="/workspaces/${encodeURIComponent(workspace.id)}">View workspace page</a>
        ${warningList}
        <details class="launcher-details" data-section="applications">
          <summary>Applications and capabilities <span class="launcher-detail-count">${installedModules.length} installed</span></summary>
          <div class="launcher-detail-body">
            <h3>Enabled applications available here</h3>
            <ul class="launcher-application-list">${modules}</ul>
            ${missingList}
            <h3>Capabilities</h3>
            <div class="launcher-tags">${capabilities}</div>
          </div>
        </details>
        <details class="launcher-details" data-section="host-processes">
          <summary>PAH host processes <span class="launcher-detail-count">${running} running · ${instanceList.length} recorded</span></summary>
          <div class="launcher-detail-body">
            <p class="launcher-module-list">These actions manage PAH host processes, not scientific application instances or interactive session history.</p>
            <div class="launcher-actions">
              <button type="button" data-open-workspace="${id}">${running ? 'Open existing PAH process' : 'Start PAH process'}</button>
              <button type="button" data-new-instance="${id}">Open New Instance</button>
            </div>
            ${instances}
          </div>
        </details>
      </article>`;
  }

  function expandedSections() {
    const expanded = new Set();
    document.querySelectorAll('.launcher-card details.launcher-details[open]').forEach(details => {
      const workspaceId = details.closest('[data-workspace-id]')?.dataset.workspaceId;
      if (workspaceId) expanded.add(JSON.stringify([workspaceId, details.dataset.section]));
    });
    return expanded;
  }

  function render(data) {
    const expanded = expandedSections();
    launcherState = data;
    const workspaces = data.workspaces || [];
    $('launcherSummary').textContent = `${workspaces.length} workspace${workspaces.length === 1 ? '' : 's'} · ${data.running_count || 0} running PAH process${data.running_count === 1 ? '' : 'es'}`;
    $('launcherCurrentInstance').textContent = data.current_instance_id ? `This host: ${data.current_instance_id}` : '';
    $('launcherWorkspaces').innerHTML = workspaces.map(workspaceCard).join('');
    $('launcherWorkspaces').querySelectorAll('details.launcher-details').forEach(details => {
      const workspaceId = details.closest('[data-workspace-id]')?.dataset.workspaceId;
      details.open = expanded.has(JSON.stringify([workspaceId, details.dataset.section]));
    });
    $('launcherEmpty').classList.toggle('hidden', workspaces.length > 0);
  }

  async function loadLauncher() {
    try {
      const data = await requestJson('/api/launcher');
      render(data);
      setMessage('');
    } catch (error) {
      setMessage(error.message, true);
    }
  }

  async function resolveStartedUrl(workspaceId, instanceId) {
    for (let attempt = 0; attempt < 20; attempt += 1) {
      await new Promise(resolve => window.setTimeout(resolve, 100));
      const data = await requestJson('/api/launcher');
      const workspace = (data.workspaces || []).find(item => item.id === workspaceId);
      const instance = (workspace?.instances || []).find(item => item.instance_id === instanceId);
      if (instance?.url) return instance.url;
    }
    return null;
  }

  async function openWorkspace(workspaceId, newInstance) {
    setMessage(newInstance ? 'Starting a new isolated PAH instance…' : 'Opening workspace…');
    try {
      const result = await requestJson(`/api/launcher/workspaces/${encodeURIComponent(workspaceId)}/open`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({new_instance: Boolean(newInstance)}),
      });
      let url = result.url;
      if (!url && result.instance?.instance_id) {
        url = await resolveStartedUrl(workspaceId, result.instance.instance_id);
      }
      if (!url) throw new Error('PAH instance started, but its URL is not available yet. Refresh the launcher to inspect it.');
      window.location.href = url;
    } catch (error) {
      setMessage(error.message, true);
      await loadLauncher();
    }
  }

  async function stopInstance(instanceId) {
    setMessage('Stopping PAH instance…');
    try {
      await requestJson(`/api/launcher/instances/${encodeURIComponent(instanceId)}/stop`, {method: 'POST'});
      await new Promise(resolve => window.setTimeout(resolve, 120));
      await loadLauncher();
    } catch (error) {
      setMessage(error.message, true);
    }
  }

  document.addEventListener('click', event => {
    const openButton = event.target.closest('[data-open-workspace]');
    if (openButton) {
      openWorkspace(openButton.dataset.openWorkspace, false);
      return;
    }
    const newButton = event.target.closest('[data-new-instance]');
    if (newButton) {
      openWorkspace(newButton.dataset.newInstance, true);
      return;
    }
    const stopButton = event.target.closest('[data-stop-instance]');
    if (stopButton) stopInstance(stopButton.dataset.stopInstance);
  });

  $('launcherRefresh')?.addEventListener('click', loadLauncher);
  loadLauncher();
})();
