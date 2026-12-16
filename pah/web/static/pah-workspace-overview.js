(() => {
  'use strict';
  const home = document.getElementById('workspaceHome');
  let interactiveSessionId = null;
  let sessionClosing = false;
  let pendingLaunches = 0;
  const launchButtons = [...document.querySelectorAll('.workspace-project-launch button')];
  function updateLaunchButtons() {
    for (const button of launchButtons) button.disabled = !interactiveSessionId || sessionClosing || button.closest('form').dataset.pending === 'true' || !button.closest('form').elements.namedItem('project_id').value;
  }
  updateLaunchButtons();
  // Per-tab, per-workspace, per-host presentation preferences only. Storage
  // failures (private browsing, file fixtures) leave native disclosure usable.
  const disclosureKey = home && JSON.stringify(['pah.workspace.home.v1', home.dataset.hostId, home.dataset.workspaceId]);
  function restoreDisclosure() {
    if (!home || !disclosureKey) return;
    const sections = [...home.querySelectorAll('details[data-disclosure]')];
    let saved = {};
    try { saved = JSON.parse(sessionStorage.getItem(disclosureKey) || '{}') || {}; } catch (_) { /* optional */ }
    for (const section of sections) {
      if (typeof saved[section.dataset.disclosure] === 'boolean') section.open = saved[section.dataset.disclosure];
      section.addEventListener('toggle', () => {
        const state = Object.fromEntries(sections.map(item => [item.dataset.disclosure, item.open]));
        try { sessionStorage.setItem(disclosureKey, JSON.stringify(state)); } catch (_) { /* optional */ }
      });
    }
  }
  function updateProjectLaunchChoices(projects) {
    for (const select of document.querySelectorAll('.workspace-project-launch select')) {
      const previous = select.value;
      select.replaceChildren(new Option('Select a project…', ''));
      for (const project of projects) if (project.available) select.add(new Option(project.name, project.id));
      select.disabled = !projects.some(project => project.available);
      select.value = previous;
      if (!select.value) select.selectedIndex = 0;
    }
    const recovery = document.getElementById('workspaceProjectRecovery');
    if (recovery) recovery.hidden = projects.some(project => project.available);
    updateLaunchButtons();
  }
  async function waitForCodeAnalyzer(instance) {
    const identity = instance.module_instance_id;
    // Reuse the exact-child readiness contract used by the existing Lab.
    // Slow repository initialization has no arbitrary startup deadline.
    while (true) {
      const response = await fetch(`/api/orchestration/instances/${encodeURIComponent(identity)}/code-analyzer-readiness`, {cache:'no-store'});
      const readiness = await response.json();
      if (!response.ok || !readiness.ok) {
        throw new Error(readiness.error || `Code Analyzer readiness failed (${response.status})`);
      }
      if (readiness.module_instance_id !== identity) throw new Error('Code Analyzer instance identity changed during startup');
      if (readiness.ready) {
        if (!instance.url || readiness.url !== instance.url) throw new Error('Code Analyzer browser target changed during startup');
        return;
      }
      await new Promise(resolve => window.setTimeout(resolve, 750));
    }
  }
  for (const launch of document.querySelectorAll('.workspace-project-launch')) {
    launch.elements.namedItem('project_id').addEventListener('change', updateLaunchButtons);
    launch.addEventListener('submit', async event => {
      event.preventDefault();
      const button = event.submitter || launch.querySelector('button');
      if (launch.dataset.pending === 'true') return;
      if (button.disabled || !interactiveSessionId || sessionClosing) return;
      const launchSession = interactiveSessionId;
      const status = launch.querySelector('.launch-status');
      const project = launch.elements.namedItem('project_id').value;
      if (!project || !home) return;
      const embedded = launch.dataset.embeddedAnalyzer === 'true' && button.dataset.detached !== 'true';
      if (embedded && !window.confirm('Open this project in the current PAH host? Save any unsaved editor changes in other host tabs first.')) return;
      launch.dataset.pending = 'true';
      pendingLaunches++;
      updateLaunchButtons();
      status.textContent = embedded ? 'Opening Code Analyzer for selected project…' : 'Requesting independent instance…';
      try {
        const path = [home.dataset.workspaceId, project, launch.dataset.moduleId].map(encodeURIComponent);
        if (embedded) {
          const response = await fetch(`/api/research-workspaces/${path[0]}/projects/${path[1]}/code-analyzer/open`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({session_id:launchSession})});
          const data = await response.json();
          if (!response.ok || !data.ok) throw new Error(data.error || 'Embedded launch failed');
          if (data.workspace_id !== home.dataset.workspaceId || data.project_id !== project || data.host_instance_id !== home.dataset.hostId || data.url !== '/host?app_focus=code_analyzer') throw new Error('Unconfirmed embedded project selection');
          const target = new URL(data.url, window.location.origin);
          target.searchParams.set("workspace", data.workspace_id);
          target.searchParams.set("project", data.project_id);
          window.location.assign(target.href);
          return;
        }
        const response = await fetch(`/api/research-workspaces/${path[0]}/projects/${path[1]}/modules/${path[2]}/instances`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({session_id:launchSession,...(launch.dataset.runtimeMode === "isolated" ? {runtime_mode:"isolated"} : {})})});
        const data = await response.json();
        const instance = data.instance;
        if (!response.ok || !data.ok) throw new Error(data.error || 'Launch failed');
        if ((launch.dataset.runtimeMode === 'isolated' && instance?.runtime_mode !== 'isolated') || instance?.workspace_id !== home.dataset.workspaceId || instance?.owner_instance_id !== home.dataset.hostId || instance?.workspace_project_id !== project || instance?.launch_session_id !== launchSession || instance?.module_id !== launch.dataset.moduleId || !instance?.module_instance_id) throw new Error('Unconfirmed instance registration');
        if (instance.module_id === 'code_analyzer') {
          // A registered PID is not proof that the child HTTP app initialized.
          status.textContent = 'Code Analyzer registered; checking browser readiness…';
          await waitForCodeAnalyzer(instance);
          status.textContent = 'Code Analyzer is ready. ';
        } else {
          status.textContent = 'Instance registered; browser readiness not verified. ';
        }
        const link = document.createElement('a');
        link.href = `/workspaces/${path[0]}/instances/${encodeURIComponent(instance.module_instance_id)}/open`;
        link.target = '_blank'; link.rel = 'noopener'; link.textContent = 'Open registered instance';
        status.append(link);
      } catch (error) { status.textContent = `${error.message}. Check registered activity and the application process log before retrying.`; }
      finally { delete launch.dataset.pending; pendingLaunches--; updateLaunchButtons(); if (instancesPanel?.open) loadActivity(); }
    });
  }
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
  function renderProjects(projects) {
      const list = document.getElementById('workspaceProjectList');
      const count = document.getElementById('workspaceProjectCount');
      if (list) {
        list.replaceChildren();
        for (const project of projects) {
          const row = document.createElement('article'); row.className = 'project';
          const title = document.createElement('h3'); title.textContent = project.name;
          const identity = document.createElement('p'); identity.textContent = `${project.id} · ${project.available ? 'Available' : project.status}`;
          const path = document.createElement('p'); path.className = 'path'; path.textContent = project.path || 'Source path not mapped';
          row.append(title, identity, path); list.append(row);
        }
      }
      if (count) count.textContent = `${projects.length} associated`;
      updateProjectLaunchChoices(projects);
  }
  const legacyButton = document.getElementById('associateLegacyRepository');
  const recoveryStatus = document.getElementById('projectRecoveryStatus');
  document.getElementById('showProjectAssociation')?.addEventListener('click', () => {
    document.getElementById('workspaceProjectsPanel').open = true;
    form.closest('details').open = true;
    form.elements.namedItem('name').focus();
  });
  legacyButton?.addEventListener('click', async () => {
    if (projectBusy || !window.confirm(`Associate the existing directory as a project?\n${legacyButton.dataset.path}\nNo files will be moved.`)) return;
    projectBusy = true;
    legacyButton.disabled = true;
    try {
      const response = await fetch(`/api/research-workspaces/${encodeURIComponent(home.dataset.workspaceId)}/projects/from-legacy`, {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({expected_path:legacyButton.dataset.path})
      });
      const data = await response.json();
      if (!response.ok || !data.ok || data.workspace?.id !== home.dataset.workspaceId || !Array.isArray(data.workspace.projects)) throw new Error(data.error || 'Association could not be confirmed; reload before retrying.');
      renderProjects(data.workspace.projects);
      document.getElementById('workspaceProjectsPanel').open = true;
    } catch (error) { recoveryStatus.textContent = error.message; }
    finally { projectBusy = false; legacyButton.disabled = false; }
  });
  let projectBusy = false;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (projectBusy) return;
    projectBusy = true;
    const submit = form.querySelector('button[type="submit"]');
    if (submit) submit.disabled = true;
    status.textContent = '';
    status.dataset.result = 'pending';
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
      if (data.workspace?.id !== form.dataset.workspaceId || !Array.isArray(data.workspace.projects)) {
        throw new Error('Project response could not be confirmed. Review the workspace before retrying.');
      }
      renderProjects(data.workspace.projects);
      form.reset();
      status.dataset.result = 'success';
      status.textContent = 'Project associated. Current interactive session unchanged.';
    } catch (error) { status.dataset.result = 'error'; status.textContent = error.message; }
    finally { projectBusy = false; if (submit) submit.disabled = false; }
  });
  // UI-07: instance and job activity can only be attributed through the
  // recorded workspace/host instance and an exact instance-addressed reader.
  // Do not query global /api/jobs here: it may contain jobs with no proof of
  // membership in the workspace shown on this page.
  const instancesPanel = document.getElementById('workspaceInstancesPanel');
  const instancesHolder = document.getElementById('workspaceInstances');
  const activityRefresh = document.getElementById('workspaceActivityRefresh');
  const activityScope = document.getElementById('workspaceActivityScope');
  let activityBusy = false;
  async function loadActivity() {
    if (!instancesPanel || !instancesHolder || activityBusy) return;
    const session = activityScope?.value === 'all' ? null : interactiveSessionId;
    if (activityScope?.value !== 'all' && !session) { instancesHolder.textContent = 'Current session unavailable. Choose all registered instances to inspect workspace activity explicitly.'; return; }
    activityBusy = true;
    if (activityScope) activityScope.disabled = true;
    instancesHolder.textContent = 'Loading workspace instance activity…';
    if (activityRefresh) activityRefresh.disabled = true;
    try {
      const workspace = encodeURIComponent(instancesPanel.dataset.workspaceId);
      const suffix = session ? `?launch_session_id=${encodeURIComponent(session)}` : '';
      const response = await fetch(`/api/research-workspaces/${workspace}/instance-activity${suffix}`, {cache: 'no-store'});
      if (!response.ok) throw new Error(`Could not load workspace activity (${response.status})`);
      const data = await response.json();
      if (data.workspace_id !== instancesPanel.dataset.workspaceId || data.host_instance_id !== home.dataset.hostId || (data.launch_session_id ?? null) !== session || (session && session !== interactiveSessionId)) throw new Error('Workspace activity scope mismatch.');
      const count = document.getElementById('workspaceInstanceCount');
      if (count) count.textContent = `${data.instance_count} registered`;
      instancesHolder.replaceChildren();
      if (!data.instances?.length) {
        instancesHolder.textContent = session ? 'No registered application instances launched by this session.' : 'No registered application instances in this workspace and PAH host.';
        return;
      }
      const summary = document.createElement('p');
      summary.className = 'note';
      summary.textContent = `${data.instance_count} instance${data.instance_count === 1 ? '' : 's'} · ${data.monitored_instances} monitored · ${data.reported_active_count ?? 0} reported active · ${data.recorded_other_count ?? 0} other recorded`;
      const warning = document.createElement('p');
      warning.className = 'note';
      warning.textContent = 'Jobs are observations from exact instance readers, not proof of live execution or of which browser session initiated a job.';
      instancesHolder.appendChild(warning);
      instancesHolder.appendChild(summary);
      for (const instance of data.instances) {
        const item = document.createElement('article');
        item.className = 'workspace-activity';
        const name = document.createElement('strong');
        name.textContent = `${instance.module_id} · ${instance.module_instance_id}`;
        const context = document.createElement('p');
        context.textContent = `Lifecycle: ${instance.lifecycle} · Project association: ${instance.workspace_project_id || 'Not recorded'} · Project path: ${instance.host_project_id || 'Not specified'} · Launch session: ${instance.launch_session_id || 'Unassigned'}`;
        const monitor = document.createElement('p');
        monitor.textContent = `Instance job monitoring: ${instance.monitoring === 'attached' ? 'Available' : instance.monitoring === 'unavailable' ? 'Unavailable' : 'Not attached'}`;
        item.append(name, context, monitor);
        if (instance.openable === true) {
          const link = document.createElement('a');
          link.href = `/workspaces/${workspace}/instances/${encodeURIComponent(instance.module_instance_id)}/open`;
          link.target = '_blank'; link.rel = 'noopener';
          link.textContent = 'Open existing instance';
          item.append(link);
        }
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
    finally { activityBusy = false; if (activityRefresh) activityRefresh.disabled = false; if (activityScope) activityScope.disabled = false; }
  }
  if (instancesPanel) {
    instancesPanel.addEventListener('toggle', () => { if (instancesPanel.open) loadActivity(); });
  }
  if (activityRefresh) activityRefresh.addEventListener('click', loadActivity);
  if (activityScope) activityScope.addEventListener('change', loadActivity);
  // Read-only artifact navigation uses the workspace ID from this page, not
  // the host-global selected workspace or a free-form project path.
  const artifactPanel = document.getElementById('workspaceArtifactsPanel');
  const artifactHolder = document.getElementById('workspaceArtifacts');
  const artifactRefresh = document.getElementById('workspaceArtifactsRefresh');
  let artifactBusy = false;
  async function loadArtifacts() {
    if (artifactBusy || !artifactPanel || !artifactHolder) return;
    artifactBusy = true;
    if (artifactRefresh) artifactRefresh.disabled = true;
    artifactHolder.textContent = 'Loading published artifacts…';
    try {
      const workspace = encodeURIComponent(artifactPanel.dataset.workspaceId);
      const response = await fetch(`/api/research-workspaces/${workspace}/published-artifacts`, {cache: 'no-store'});
      if (!response.ok) throw new Error(`Could not load published artifacts (${response.status})`);
      const data = await response.json();
      if (data.workspace_id !== artifactPanel.dataset.workspaceId || data.host_instance_id !== home.dataset.hostId) throw new Error('Workspace artifact scope mismatch.');
      const summaryCount = document.getElementById('workspaceArtifactCount');
      if (summaryCount) summaryCount.textContent = `${data.count} published`;
      artifactHolder.replaceChildren();
      if (!data.artifacts?.length) {
        artifactHolder.textContent = 'No explicitly published artifacts for this workspace in this PAH host.';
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
    } catch (error) { artifactHolder.textContent = error.message; }
    finally { artifactBusy = false; if (artifactRefresh) artifactRefresh.disabled = false; }
  }
  if (artifactPanel) {
    artifactPanel.addEventListener('toggle', () => { if (artifactPanel.open) loadArtifacts(); });
  }
  if (artifactRefresh) artifactRefresh.addEventListener('click', loadArtifacts);
  // One interactive page session per visit. Record original launch provenance;
  // never infer scientific job initiation or mutate another workspace.
  const sessionPanel = document.getElementById('workspaceSessionPanel');
  const sessionStatus = document.getElementById('workspaceSessionStatus');
  const closeButton = document.getElementById('workspaceCloseSession');
  const closeDialog = document.getElementById('workspaceCloseDialog');
  const closeForm = document.getElementById('workspaceCloseForm');
  const closeError = document.getElementById('workspaceCloseError');
  const backLink = document.getElementById('workspaceBackToLauncher');
  const historyPanel = document.getElementById('workspaceSessionHistoryPanel');
  const historyHolder = document.getElementById('workspaceSessionHistory');
  const historyRefresh = document.getElementById('workspaceSessionHistoryRefresh');
  const sessionBase = sessionPanel ? `/api/research-workspaces/${encodeURIComponent(sessionPanel.dataset.workspaceId)}/sessions` : null;
  async function createInteractiveSession() {
    if (!sessionBase) return;
    try {
      const response = await fetch(sessionBase, {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}', cache:'no-store'});
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.session?.session_id || data.session.workspace_id !== sessionPanel.dataset.workspaceId || data.session.host_instance_id !== sessionPanel.dataset.hostId || data.session.state !== 'open') throw new Error(data.error || `Cannot confirm session (${response.status})`);
      interactiveSessionId = data.session.session_id;
      sessionStatus.textContent = `Session ${interactiveSessionId.slice(0,12)}… · Workspace ${sessionPanel.dataset.workspaceId} · Host ${sessionPanel.dataset.hostId}`;
      closeButton.disabled = false;
      updateLaunchButtons();
      if (instancesPanel?.open) loadActivity();
    } catch (error) {
      sessionStatus.textContent = `Session tracking unavailable: ${error.message}. No session closure will be recorded.`;
      closeButton.disabled = true;
      updateLaunchButtons();
    }
  }
  function promptForClose(event) {
    if (!closeDialog || !interactiveSessionId) return;
    if (event) event.preventDefault();
    closeError.textContent = '';
    closeDialog.showModal();
  }
  if (closeButton) closeButton.addEventListener('click', promptForClose);
  if (backLink) backLink.addEventListener('click', event => {
    if (interactiveSessionId) promptForClose(event);
  });
  const stayOpen = document.getElementById('workspaceStayOpen');
  if (stayOpen) stayOpen.addEventListener('click', () => closeDialog.close());
  if (closeForm) closeForm.addEventListener('submit', async event => {
    event.preventDefault();
    if (!sessionBase || !interactiveSessionId || sessionClosing) return;
    if (pendingLaunches) { closeError.textContent = 'Wait for the pending launch result before closing.'; return; }
    sessionClosing = true;
    updateLaunchButtons();
    const submit = document.getElementById('workspaceConfirmClose');
    submit.disabled = true;
    closeError.textContent = '';
    try {
      const response = await fetch(`${sessionBase}/${encodeURIComponent(interactiveSessionId)}/close`, {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({policy:'keep_background'}), cache:'no-store',
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || data.session?.state !== 'closed' || data.session.session_id !== interactiveSessionId || data.session.workspace_id !== sessionPanel.dataset.workspaceId || data.session.host_instance_id !== sessionPanel.dataset.hostId) throw new Error(data.error || `Could not archive session (${response.status})`);
      interactiveSessionId = null;
      window.location.assign('/launcher');
    } catch (error) {
      closeError.textContent = `${error.message}. Closure not confirmed; retry closure or inspect history. No stop was requested.`;
    } finally {
      sessionClosing = false;
      updateLaunchButtons();
      submit.disabled = false;
    }
  });
  async function loadSessionHistory() {
    if (!sessionBase || !historyHolder) return;
    if (historyRefresh) historyRefresh.disabled = true;
    historyHolder.textContent = 'Loading previous sessions…';
    try {
      const response = await fetch(sessionBase, {cache:'no-store'});
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || `Cannot load history (${response.status})`);
      historyHolder.replaceChildren();
      if (data.unreadable_records) {
        const warning = document.createElement('p');
        warning.className = 'note';
        warning.textContent = `${data.unreadable_records} unreadable session records; inspect the local session archive.`;
        historyHolder.append(warning);
      }
      const previous = (data.sessions || []).filter(item => item.session_id !== interactiveSessionId);
      if (!previous.length) { historyHolder.append('No previous recorded sessions.'); return; }
      for (const entry of previous) {
        const row = document.createElement('article');
        row.className = 'workspace-session-history-row';
        const name = document.createElement('strong');
        name.textContent = `Session ${(entry.session_id || '').slice(0,12)}… · ${entry.unconfirmed_open ? 'Unclosed / status unconfirmed' : 'Closed'}`;
        const detail = document.createElement('p');
        detail.textContent = `Host: ${entry.host_instance_id || 'Unrecorded'} · Opened: ${entry.opened_at || 'Unrecorded'} · Closed: ${entry.closed_at || 'Not confirmed'}`;
        const observed = document.createElement('p');
        observed.textContent = entry.observed_job_count === null ? 'No closure observation recorded' : `Observed at closure: ${entry.observed_instance_count ?? 0} registered instances, ${entry.observed_job_count} jobs (not proven session-owned)`;
        const scoped = document.createElement('p');
        scoped.textContent = entry.session_instance_count == null ? 'No launch-session observation recorded' : `Session-launched at closure: ${entry.session_instance_count} registered instances, ${entry.session_job_count} observed jobs`;
        row.append(name, detail, scoped, observed);
        historyHolder.append(row);
      }
    } catch (error) { historyHolder.textContent = error.message; }
    finally { if (historyRefresh) historyRefresh.disabled = false; }
  }
  if (historyPanel) historyPanel.addEventListener('toggle', () => { if (historyPanel.open) loadSessionHistory(); });
  if (historyRefresh) historyRefresh.addEventListener('click', loadSessionHistory);
  // Browser tab close is not a reliable, authenticated archival or stop event.
  // An unclosed visit stays an unconfirmed record; never fabricate job outcomes.
  createInteractiveSession();
  loadRoots();
  restoreDisclosure();
  function openProjectDisclosure() {
    const panel = document.getElementById('workspaceProjectsPanel');
    if (panel) panel.open = true;
  }
  document.querySelector('[data-pah-projects-link]')?.addEventListener('click', openProjectDisclosure);
  function followProjectHash() {
    if (location.hash === '#workspaceProjectsPanel') openProjectDisclosure();
  }
  window.addEventListener('hashchange', followProjectHash);
  followProjectHash();
})();
