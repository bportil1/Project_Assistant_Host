(() => {
  'use strict';
  const form = document.getElementById('addProjectForm');
  if (!form) return;
  const roots = form.elements.namedItem('root_id');
  const status = document.getElementById('projectFormError');
  async function loadRoots() {
    try {
      const response = await fetch('/api/research-workspaces');
      if (!response.ok) throw new Error(`Could not load registered sources (${response.status})`);
      const data = await response.json();
      for (const root of data.shared_roots || []) {
        if (!root.available) continue;
        const option = document.createElement('option');
        option.value = root.id;
        option.textContent = root.name || root.id;
        roots.appendChild(option);
      }
    } catch (error) { status.textContent = error.message; }
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    status.textContent = '';
    const values = new FormData(form);
    const payload = {
      name: String(values.get('name') || ''), root_id: String(values.get('root_id') || ''),
      relative_path: String(values.get('relative_path') || ''),
    };
    try {
      const workspace = encodeURIComponent(form.dataset.workspaceId);
      const response = await fetch(`/api/research-workspaces/${workspace}/projects`, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.ok === false) throw new Error(data.error || `Request failed (${response.status})`);
      window.location.reload();
    } catch (error) { status.textContent = error.message; }
  });
  async function loadInstances() {
    const holder = document.getElementById('workspaceInstances');
    try {
      const workspace = encodeURIComponent(form.dataset.workspaceId);
      const response = await fetch(`/api/research-workspaces/${workspace}`);
      if (!response.ok) throw new Error(`Could not inspect instances (${response.status})`);
      const data = await response.json();
      holder.replaceChildren();
      if (!data.instances?.length) {
        holder.textContent = 'No running application instances from this host for this workspace.';
        return;
      }
      for (const instance of data.instances) {
        const row = document.createElement('p');
        // Use textContent; instance metadata must never be treated as HTML.
        row.textContent = `${instance.module_id} · ${instance.module_instance_id} · Project path: ${instance.host_project_id || 'Not specified'}`;
        holder.appendChild(row);
      }
    } catch (error) { holder.textContent = error.message; }
  }
  loadRoots();
  loadInstances();
})();
