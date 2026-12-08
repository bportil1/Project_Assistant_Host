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
  // UI-07: instance and job activity can only be attributed through the
  // recorded workspace/host instance and an exact instance-addressed reader.
  // Do not query global /api/jobs here: it may contain jobs with no proof of
  // membership in the workspace shown on this page.
  const instancesPanel = document.getElementById('workspaceInstancesPanel');
  const instancesHolder = document.getElementById('workspaceInstances');
  const activityRefresh = document.getElementById('workspaceActivityRefresh');
  let activityBusy = false;
  async function loadActivity() {
    if (!instancesPanel || !instancesHolder || activityBusy) return;
    activityBusy = true;
    instancesHolder.textContent = 'Loading workspace instance activity…';
    if (activityRefresh) activityRefresh.disabled = true;
    try {
      const workspace = encodeURIComponent(instancesPanel.dataset.workspaceId);
      const response = await fetch(`/api/research-workspaces/${workspace}/instance-activity`, {cache: 'no-store'});
      if (!response.ok) throw new Error(`Could not load workspace activity (${response.status})`);
      const data = await response.json();
      instancesHolder.replaceChildren();
      if (!data.instances?.length) {
        instancesHolder.textContent = 'No registered application instances in this workspace and PAH host.';
        return;
      }
      const summary = document.createElement('p');
      summary.className = 'note';
      summary.textContent = `${data.instance_count} instance${data.instance_count === 1 ? '' : 's'} · ${data.monitored_instances} monitored · ${data.reported_active_count ?? 0} reported active · ${data.recorded_other_count ?? 0} other recorded`;
      const warning = document.createElement('p');
      warning.className = 'note';
      warning.textContent = 'Reported active means a producer recorded an active state; it is not proof that its process is still alive or belongs to this browser session.';
      instancesHolder.appendChild(warning);
      instancesHolder.appendChild(summary);
      for (const instance of data.instances) {
        const item = document.createElement('article');
        item.className = 'workspace-activity';
        const name = document.createElement('strong');
        name.textContent = `${instance.module_id} · ${instance.module_instance_id}`;
        const context = document.createElement('p');
        context.textContent = `Lifecycle: ${instance.lifecycle} · Project path (legacy context): ${instance.host_project_id || 'Not specified'}`;
        const monitor = document.createElement('p');
        monitor.textContent = `Instance job monitoring: ${instance.monitoring === 'attached' ? 'Available' : instance.monitoring === 'unavailable' ? 'Unavailable' : 'Not attached'}`;
        item.append(name, context, monitor);
        const jobs = Array.isArray(instance.jobs) ? instance.jobs : [];
        const activeJobs = jobs.filter(job => job.activity_group === 'reported_active');
        const otherJobs = jobs.filter(job => job.activity_group !== 'reported_active');
        function appendJob(target, job) {
          const record = document.createElement('p');
          record.className = 'workspace-activity-job';
          const progress = typeof job.progress === 'number' ? ` · ${Math.round(job.progress * 100)}%` : '';
          const cpu = typeof job.cpu_seconds === 'number' ? ` · CPU ${job.cpu_seconds.toFixed(1)} s` : '';
          const memory = typeof job.rss_bytes === 'number' ? ` · ${(job.rss_bytes / 1048576).toFixed(1)} MiB` : '';
          const time = job.updated_at ? ` · Last update ${job.updated_at}` : '';
          const process = job.pid ? ` · PID ${job.pid}` : '';
          const lastOutput = job.last_output_at ? ` · Output ${job.last_output_at}` : '';
          record.textContent = `${job.label} · ${job.state}${progress}${process}${cpu}${memory}${time}${lastOutput} · Observation ${job.observation_status || 'not reported'}`;
          target.appendChild(record);
          if (job.reason) {
            const reason = document.createElement('p');
            reason.className = 'note';
            reason.textContent = `Recorded reason: ${job.reason}`;
            target.appendChild(reason);
          }
        }
        for (const job of activeJobs) appendJob(item, job);
        if (!activeJobs.length) {
          const empty = document.createElement('p');
          empty.className = 'note';
          empty.textContent = 'No jobs currently report an active state for this instance.';
          item.appendChild(empty);
        }
        if (otherJobs.length) {
          const history = document.createElement('details');
          history.className = 'workspace-recorded-jobs';
          const heading = document.createElement('summary');
          heading.textContent = `Other recorded outcomes (${otherJobs.length}) — completed, cancelled, or unresolved`;
          history.appendChild(heading);
          for (const job of otherJobs) appendJob(history, job);
          item.appendChild(history);
        }
        instancesHolder.appendChild(item);
      }
    } catch (error) { instancesHolder.textContent = error.message; }
    finally { activityBusy = false; if (activityRefresh) activityRefresh.disabled = false; }
  }
  if (instancesPanel) {
    instancesPanel.addEventListener('toggle', () => { if (instancesPanel.open) loadActivity(); });
  }
  if (activityRefresh) activityRefresh.addEventListener('click', loadActivity);
  // Read-only artifact navigation uses the workspace ID from this page, not
  // the host-global selected workspace or a free-form project path.
  const artifactPanel = document.getElementById('workspaceArtifactsPanel');
  const artifactHolder = document.getElementById('workspaceArtifacts');
  let artifactLoaded = false;
  async function loadArtifacts() {
    if (artifactLoaded || !artifactPanel || !artifactHolder) return;
    artifactHolder.textContent = 'Loading published artifacts…';
    try {
      const workspace = encodeURIComponent(artifactPanel.dataset.workspaceId);
      const response = await fetch(`/api/research-workspaces/${workspace}/published-artifacts`);
      if (!response.ok) throw new Error(`Could not load published artifacts (${response.status})`);
      const data = await response.json();
      artifactHolder.replaceChildren();
      if (!data.artifacts?.length) {
        artifactHolder.textContent = 'No explicitly published artifacts for this workspace in this PAH host.';
        artifactLoaded = true;
        return;
      }
      const count = document.createElement('p');
      count.className = 'note';
      count.textContent = `${data.count} published artifact${data.count === 1 ? '' : 's'}`;
      artifactHolder.appendChild(count);
      for (const artifact of data.artifacts) {
        const row = document.createElement('article');
        row.className = 'workspace-artifact';
        const heading = document.createElement('strong');
        heading.textContent = `${artifact.kind} · ${artifact.producer_module}`;
        const identity = document.createElement('p');
        identity.textContent = `Artifact: ${artifact.artifact_id} · Producer project: ${artifact.host_project_id}`;
        const meta = document.createElement('p');
        meta.textContent = `Instance: ${artifact.module_instance_id} · Validation: ${artifact.validation_state} · Created: ${artifact.created_at || 'Not recorded'}`;
        row.append(heading, identity, meta);
        artifactHolder.appendChild(row);
      }
      artifactLoaded = true;
    } catch (error) { artifactHolder.textContent = error.message; }
  }
  if (artifactPanel) {
    artifactPanel.addEventListener('toggle', () => { if (artifactPanel.open) loadArtifacts(); });
  }
  loadRoots();
})();
