(() => {
  'use strict';
  const panel = document.querySelector('[data-external-policy]');
  if (!panel) return;
  const endpoint = '/api/external-policy';
  const warning = 'Allow external services communication?\n\nThis permits supported PAH operations to contact outside services and may transmit local information, repository identifiers or credentials. Continue only if you accept this risk. Hard offline restrictions still apply. This is not a firewall.';
  const operationNames = {
    git_acquisition: 'Repository acquisition', git_refresh: 'Repository refresh', workspace_git: 'Workspace Git transfers',
    dependency_download: 'Dependency downloads', browser_asset_download: 'Browser asset downloads',
    system_tool_download: 'System-tool downloads', research_service: 'Research services', application_service: 'Application services'
  };
  const find = key => panel.querySelector(`[data-policy-${key}]`);
  const choice = find('choice'), refresh = find('apply'), status = find('status');
  const message = find('message'), overrides = find('overrides'), decisions = find('decisions'), runtimes = find('runtimes');
  let observed = null, busy = false;
  async function request(payload) {
    const response = await fetch(endpoint, {
      cache: 'no-store', credentials: 'same-origin',
      ...(payload ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)} : {})
    });
    const data = await response.json();
    if (!response.ok || data.ok !== true) throw new Error(data.error || `HTTP ${response.status}`);
    if (data.schema !== 'pah-external-policy@1' || data.scope !== 'host_installation') throw new Error('Unrecognized policy response.');
    return data;
  }
  function sync() {
    choice.disabled = busy || observed?.valid !== true;
    refresh.disabled = busy;
  }
  function render(data) {
    observed = data;
    document.dispatchEvent(new CustomEvent('pah:external-policy-observed', {detail: data}));
    choice.checked = data.valid && data.configured_allow_external === true;
    if (!data.valid) status.textContent = 'Local only — invalid policy';
    else if (data.base_external_permitted) status.textContent = 'External enabled — subject to restrictions';
    else if (data.configured_allow_external) status.textContent = 'Local only — hard offline override';
    else status.textContent = 'Local only';
    const hard = data.hard_offline_overrides || [];
    overrides.textContent = `Hard offline overrides: ${hard.length ? hard.join(', ') : 'none'}. Git transport restriction: ${data.git_transport_restriction_present ? 'present' : 'none'}.`;
    decisions.replaceChildren();
    for (const decision of data.decisions || []) {
      const item = document.createElement('li');
      const name = operationNames[decision.operation] || decision.operation;
      const transport = decision.transport ? ` (${decision.transport})` : '';
      const pending = (data.pending_operations || []).includes(decision.operation);
      const partial = data.partial_operations?.[decision.operation];
      item.textContent = `${name}${transport}: ${pending ? (partial ? 'Partial coverage — ' + (decision.permitted ? 'permitted by host policy' : 'blocked by host policy') + '. ' + partial : 'Not yet enforced') : decision.permitted ? 'Permitted by policy' : 'Blocked'}${!pending && decision.blockers?.length ? ' — ' + decision.blockers.join(' ') : ''}`;
      decisions.append(item);
    }
    if (Array.isArray(data.managed_runtimes)) {
      const items = data.managed_runtimes;
      const changed = items.filter(item => item.restart_required_to_refresh_launch_environment);
      runtimes.textContent = `Managed children in this PAH process: ${items.length}. ${changed.length} ${changed.length === 1 ? 'requires' : 'require'} a restart to refresh launch settings. Installed owner enforcement is unverified; source audit is not runtime proof.`;
      for (const runtime of items) {
        const item = document.createElement('li');
        item.textContent = `${runtime.module_id} (${runtime.module_instance_id}): ${runtime.launch_external_permitted ? 'External permission at launch' : 'Local-only at launch'}${runtime.isolated_offline ? ' — isolated offline recipe' : ''}${runtime.restart_required_to_refresh_launch_environment ? ' — policy changed; restart required to refresh launch settings' : ''}.`;
        decisions.append(item);
      }
    } else runtimes.textContent = 'Live managed runtime diagnostics unavailable.';
  }
  async function update(payload = null) {
    if (busy) return;
    busy = true;
    sync();
    if (payload) document.dispatchEvent(new CustomEvent('pah:external-policy-observed', {detail: null}));
    message.textContent = payload ? 'Saving host policy…' : 'Reading local restrictions…';
    try {
      const data = await request(payload);
      render(data);
      message.textContent = data.valid ? (payload ? 'Policy saved. Review pending external operations again.' : 'Restrictions refreshed from this host.') : (data.diagnostic || 'Repair the invalid local policy before changing the setting.');
    } catch (error) {
      // A failed or conflicting write is not proof of the current policy.
      observed = null;
      document.dispatchEvent(new CustomEvent('pah:external-policy-observed', {detail: null}));
      choice.checked = false;
      status.textContent = 'Current restrictions not confirmed';
      overrides.textContent = 'Current overrides not confirmed.';
      runtimes.textContent = 'Current runtime restrictions not confirmed.';
      decisions.replaceChildren();
      message.textContent = `${error.message} Use Apply & Refresh Restrictions before retrying.`;
    } finally {
      busy = false;
      sync();
    }
  }
  choice.addEventListener('change', () => {
    if (busy || observed?.valid !== true) return;
    const desired = choice.checked;
    // Keep the control aligned with the last confirmed setting until saved.
    choice.checked = observed.configured_allow_external;
    if (desired === observed.configured_allow_external) return;
    if (desired && !window.confirm(warning)) return;
    update({allow_external: desired, expected_revision: observed.revision, acknowledge_risk: desired});
  });
  // Managed executors already re-read the saved policy on each dispatch.
  // Refresh is a read-only observation, never a stale permission write.
  refresh.addEventListener('click', () => update());
  document.addEventListener('pah:external-policy-open', () => update());
  const dialog = panel.closest('dialog');
  if (!dialog || (dialog.open && !panel.closest('[data-env-panel]').hidden)) update();
})();
