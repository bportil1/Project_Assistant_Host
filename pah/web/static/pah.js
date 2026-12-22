(() => {
  const $ = id => document.getElementById(id);
  const editorHost = $('editor');
  let editor = null;
  let terminal = null;
  let terminalFitAddon = null;
  let terminalResizeObserver = null;

  const state = {
    workspace: null,
    researchWorkspace: {catalog: null, selectedRootId: null},
    workspaceInitialization: {data: null, selectedModules: new Set(), presetId: 'full_research'},
    moduleProfile: {workspace_id: null, context_token: null, modules: [], categories: {}},
    tabs: [],
    active: null,
    selectedTree: null,
    terminalId: null,
    terminalPoll: null,
    terminalStartPromise: null,
    terminalRawHistory: '',
    analyzer: {
      available: false,
      importError: null,
      analyzed: false,
      stale: false,
      generation: 0,
      summary: null,
      overview: null,
      functions: [],
      selectedId: null,
      selectedEntity: null,
    },
    documents: {
      available: false,
      projectRoot: null,
      compilers: {latexmk: false, tectonic: false},
      files: [],
      normalizedDiagram: null,
    },
    references: {
      available: false,
      configured: false,
      libraryRoot: null,
      summary: null,
      papers: [],
      statuses: [],
      topics: [],
      selected: null,
    },
    mode: 'workspace',
    codeAnalysisLab: {snapshot: null, selectedStep: null, railCollapsed: false},
    mlLab: {available: false, running: false, url: null, message: null, artifacts: []},
    git: {git_available: false, workspace: null, is_repository: false, repository_root: null, branch: null, detached: false, head: null, changes: [], staged_count: 0, unstaged_count: 0, untracked_count: 0, submodules: [], remotes: [], tracking: null, connectivity_mode: 'local_only', local_only: true, remote_enabled: false},
    overleaf: {lastImport: null, sync: null},
    componentVersions: {snapshot: null, busy: false, review: null, stale: true},
    fullTools: {
      analysis: {available: false, url: null, error: null},
      documents: {available: false, url: null, error: null},
      references: {available: false, url: null, error: null},
      research_search: {available: false, url: null, error: null, owner: 'references', window_only: true},
    },
    surfaceWindows: {
      analysis: {popup: null},
      documents: {popup: null},
      references: {popup: null},
      research_search: {popup: null},
      git: {popup: null},
      terminal: {popup: null},
    },
    surfaceWindowWatch: null,
    panes: {
      project: {collapsed: false},
      context: {collapsed: false},
      terminal: {collapsed: false},
    },
    layout: {
      projectWidth: 265,
      contextWidth: 360,
      terminalHeight: 250,
      lastMode: 'workspace',
    },
  };

  async function api(url, options = {}) {
    const method = String(options.method || 'GET').toUpperCase();
    const contextToken = state.moduleProfile.context_token;
    const guarded = url.startsWith('/api/orchestration/') && !['GET', 'HEAD'].includes(method);
    const response = await fetch(url, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        ...(guarded && contextToken ? {'X-PAH-Context-Token': contextToken} : {}),
        ...(options.headers || {}),
      },
    });
    let data = {};
    try { data = await response.json(); } catch (_) {}
    if (!response.ok || data.ok === false) {
      throw new Error(data.error || `${response.status} ${response.statusText}`);
    }
    return data;
  }

  async function apiForm(url, formData) {
    const response = await fetch(url, {method: 'POST', body: formData});
    let data = {};
    try { data = await response.json(); } catch (_) {}
    if (!response.ok || data.ok === false) {
      throw new Error(data.error || `${response.status} ${response.statusText}`);
    }
    return data;
  }

  function toast(message, error = false) {
    const el = $('toast');
    el.textContent = message;
    el.classList.toggle('error', error);
    el.classList.add('show');
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.remove('show'), 2400);
  }

  function activeTab() { return state.tabs.find(tab => tab.path === state.active) || null; }
  function basename(path) { return String(path || '').split('/').pop(); }
  function parentPath(path) { const parts = String(path || '').split('/'); parts.pop(); return parts.join('/'); }
  function fmt(value, digits = 3) {
    const number = Number(value);
    return Number.isFinite(number) ? number.toFixed(digits) : String(value ?? '');
  }

  function aceModeForTab(tab) {
    const path = String(tab?.path || '').toLowerCase();
    if (path.endsWith('.bib')) return 'bibtex';
    if (path.endsWith('.ts') || path.endsWith('.tsx')) return 'typescript';
    if (path.endsWith('.xml') || path.endsWith('.svg')) return 'xml';
    const modes = {
      python: 'python',
      markdown: 'markdown',
      json: 'json',
      yaml: 'yaml',
      toml: 'toml',
      latex: 'latex',
      shell: 'sh',
      javascript: 'javascript',
      markup: 'html',
      css: 'css',
      text: 'text',
    };
    return modes[tab?.language] || 'text';
  }

  function ensureEditorSession(tab) {
    if (!editor || !tab) return null;
    if (tab.editorSession) return tab.editorSession;
    const session = window.ace.createEditSession(tab.content || '', `ace/mode/${aceModeForTab(tab)}`);
    session.setUseWorker(false);
    session.setUseWrapMode(false);
    session.setTabSize(4);
    session.setUseSoftTabs(true);
    session.on('change', () => {
      if (tab._editorSyncing) return;
      tab.content = session.getValue();
      tab.dirty = tab.content !== tab.saved;
      if (state.active === tab.path) {
        renderTabs();
        updateCursor();
      }
    });
    session.selection.on('changeCursor', () => {
      if (state.active === tab.path) updateCursor();
    });
    session.selection.on('changeSelection', () => {
      if (state.active === tab.path) updateCursor();
    });
    tab.editorSession = session;
    return session;
  }

  function setTabEditorContent(tab, content) {
    if (!tab) return;
    tab.content = String(content ?? '');
    const session = ensureEditorSession(tab);
    if (session && session.getValue() !== tab.content) {
      const position = session.selection.getCursor();
      tab._editorSyncing = true;
      session.setValue(tab.content);
      tab._editorSyncing = false;
      const row = Math.min(position.row, Math.max(0, session.getLength() - 1));
      const column = Math.min(position.column, session.getLine(row).length);
      session.selection.moveTo(row, column);
    }
    if (editor && state.active === tab.path && editor.session !== session) editor.setSession(session);
  }

  function initWorkspaceEditor() {
    if (!editorHost) return;
    if (!window.ace) {
      editorHost.classList.add('editor-vendor-missing');
      editorHost.textContent = 'Ace editor assets are not installed.\nRun: python3 scripts/vendor_ace.py\nThen restart PAH.';
      return;
    }
    const basePath = editorHost.dataset.aceBase || '/static/vendor/ace';
    window.ace.config.set('basePath', basePath);
    window.ace.config.set('modePath', basePath);
    window.ace.config.set('themePath', basePath);
    window.ace.config.set('workerPath', basePath);
    editor = window.ace.edit(editorHost);
    editor.setTheme('ace/theme/tomorrow_night');
    editor.setOptions({
      fontSize: '13px',
      showPrintMargin: false,
      displayIndentGuides: true,
      highlightActiveLine: true,
      highlightGutterLine: true,
      showFoldWidgets: true,
      showLineNumbers: true,
      showGutter: true,
      useSoftTabs: true,
      tabSize: 4,
      wrap: false,
      scrollPastEnd: 0.35,
      animatedScroll: false,
      behavioursEnabled: true,
      wrapBehavioursEnabled: true,
    });
    editor.session.setUseWorker(false);
    editor.commands.addCommand({
      name: 'pah-save',
      bindKey: {win: 'Ctrl-S', mac: 'Command-S'},
      exec: () => saveActive().catch(error => toast(error.message, true)),
      readOnly: false,
    });
  }
  function setText(id, text) { $(id).textContent = text; }
  function clearElement(id) { $(id).replaceChildren(); }

  // ---------------------------------------------------------------------------
  // Local workspace-layout preferences
  // ---------------------------------------------------------------------------
  const LAYOUT_STORAGE_KEY = 'pah.workspace.layout.v1';
  const layoutDefaults = Object.freeze({
    projectWidth: 265,
    contextWidth: 360,
    terminalHeight: 250,
    lastMode: 'workspace',
  });
  const layoutSizeConfig = Object.freeze({
    project: {stateKey: 'projectWidth', targetId: 'workspaceMode', cssVar: '--project-pane-expanded-width', min: 180, max: 480},
    context: {stateKey: 'contextWidth', targetId: 'workspaceMode', cssVar: '--context-pane-expanded-width', min: 260, max: 560},
    terminal: {stateKey: 'terminalHeight', targetId: 'app', cssVar: '--terminal-pane-height', min: 120, max: 520},
  });

  function clampNumber(value, min, max) {
    const number = Number(value);
    if (!Number.isFinite(number)) return min;
    return Math.min(max, Math.max(min, number));
  }

  function loadLayoutPreferences() {
    let saved = null;
    try {
      saved = JSON.parse(window.localStorage.getItem(LAYOUT_STORAGE_KEY) || 'null');
    } catch (_) {
      saved = null;
    }
    if (!saved || typeof saved !== 'object') return;

    for (const name of Object.keys(state.panes)) {
      if (typeof saved.panes?.[name] === 'boolean') state.panes[name].collapsed = saved.panes[name];
    }
    for (const [name, config] of Object.entries(layoutSizeConfig)) {
      const savedValue = saved.sizes?.[config.stateKey];
      if (Number.isFinite(Number(savedValue))) {
        state.layout[config.stateKey] = clampNumber(savedValue, config.min, config.max);
      }
    }
    if (['workspace', 'uca', 'analysis', 'documents', 'references'].includes(saved.lastMode)) {
      state.layout.lastMode = saved.lastMode === 'uca' ? 'workspace' : saved.lastMode;
    }
  }

  function persistLayoutPreferences() {
    const payload = {
      version: 1,
      panes: Object.fromEntries(Object.entries(state.panes).map(([name, pane]) => [name, Boolean(pane.collapsed)])),
      sizes: {
        projectWidth: Math.round(state.layout.projectWidth),
        contextWidth: Math.round(state.layout.contextWidth),
        terminalHeight: Math.round(state.layout.terminalHeight),
      },
      lastMode: state.layout.lastMode,
    };
    try {
      window.localStorage.setItem(LAYOUT_STORAGE_KEY, JSON.stringify(payload));
    } catch (_) {
      // Layout persistence is a convenience only; PAH must remain usable when
      // browser storage is disabled or unavailable.
    }
  }

  function effectiveLayoutMax(name, config) {
    if (name === 'terminal') return Math.min(config.max, Math.max(config.min, window.innerHeight - 180));
    const width = $('workspaceMode')?.getBoundingClientRect().width || window.innerWidth;
    const minimumEditor = window.innerWidth <= 850 ? 300 : (window.innerWidth <= 1150 ? 330 : 360);
    const otherName = name === 'project' ? 'context' : 'project';
    const otherConfig = layoutSizeConfig[otherName];
    const otherPanel = $(paneConfig?.[otherName]?.panelId);
    const otherHiddenByCss = otherPanel ? window.getComputedStyle(otherPanel).display === 'none' : false;
    const otherWidth = (state.panes[otherName].collapsed || otherHiddenByCss)
      ? 34
      : Number(state.layout[otherConfig.stateKey] || layoutDefaults[otherConfig.stateKey]);
    return Math.min(config.max, Math.max(config.min, width - otherWidth - minimumEditor));
  }

  function setLayoutPaneSize(name, value, {persist = false} = {}) {
    const config = layoutSizeConfig[name];
    if (!config) return;
    const max = effectiveLayoutMax(name, config);
    const size = clampNumber(value, config.min, max);
    state.layout[config.stateKey] = size;
    $(config.targetId)?.style.setProperty(config.cssVar, `${Math.round(size)}px`);
    if (persist) persistLayoutPreferences();
  }

  function applyLayoutSizes() {
    for (const [name, config] of Object.entries(layoutSizeConfig)) {
      setLayoutPaneSize(name, state.layout[config.stateKey], {persist: false});
    }
    if (editor) window.requestAnimationFrame(() => editor.resize(true));
    scheduleTerminalFit();
  }

  function beginPaneResize(name, event) {
    const config = layoutSizeConfig[name];
    if (!config || state.panes[name]?.collapsed) return;
    if (name === 'terminal' && isSurfaceDetached('terminal')) return;
    event.preventDefault();

    const startX = event.clientX;
    const startY = event.clientY;
    const startSize = Number(state.layout[config.stateKey]);
    const cursorClass = name === 'terminal' ? 'pane-resizing-row' : 'pane-resizing-column';
    document.body.classList.add(cursorClass);

    const onMove = moveEvent => {
      let delta = 0;
      if (name === 'project') delta = moveEvent.clientX - startX;
      else if (name === 'context') delta = startX - moveEvent.clientX;
      else delta = startY - moveEvent.clientY;
      setLayoutPaneSize(name, startSize + delta, {persist: false});
    };
    const onUp = () => {
      document.body.classList.remove(cursorClass);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      persistLayoutPreferences();
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp, {once: true});
  }

  function resetWorkspaceLayout() {
    state.layout.projectWidth = layoutDefaults.projectWidth;
    state.layout.contextWidth = layoutDefaults.contextWidth;
    state.layout.terminalHeight = layoutDefaults.terminalHeight;
    for (const pane of Object.values(state.panes)) pane.collapsed = false;
    renderWorkspacePanes();
    applyLayoutSizes();
    persistLayoutPreferences();
    closeServiceMenus();
    toast('Workspace layout reset');
  }

  async function focusWorkspaceEditor() {
    if (state.mode !== 'workspace') await setMode('workspace');
    const tab = activeTab();
    if (tab && editor) editor.focus();
    else $('workspacePath')?.focus();
  }

  async function restoreLastMode() {
    const focus = new URLSearchParams(window.location.search);
    if (focus.get('app_focus') === 'code_analyzer') {
      if (focus.get('workspace') !== state.selectedWorkspaceId || focus.get('project') !== state.selectedWorkspaceProject || !state.workspace) {
        throw new Error('The selected project changed. Reopen Code Analyzer from Workspace Applications.');
      }
      await setMode('analysis');
      return;
    }
    // Old unified pane URLs and saved workflow modes must not reopen them.
    const mode = ['documents', 'references'].includes(state.layout.lastMode) ? state.layout.lastMode : 'workspace';
    await setMode(workspaceModeSelected(mode) ? mode : 'workspace');
  }

  // ---------------------------------------------------------------------------
  // Flexible workspace pane state
  // ---------------------------------------------------------------------------
  const paneConfig = {
    project: {
      panelId: 'projectPane',
      toggleId: 'projectPaneToggle',
      layoutId: 'workspaceMode',
      layoutClass: 'project-pane-collapsed',
      expandedText: '‹',
      collapsedText: '›',
      expandedTitle: 'Collapse project tree',
      collapsedTitle: 'Show project tree',
    },
    context: {
      panelId: 'contextPane',
      toggleId: 'contextPaneToggle',
      layoutId: 'workspaceMode',
      layoutClass: 'context-pane-collapsed',
      expandedText: '›',
      collapsedText: '‹',
      expandedTitle: 'Collapse project tools',
      collapsedTitle: 'Show project tools',
    },
    terminal: {
      panelId: 'terminalPanel',
      toggleId: 'terminalToggle',
      layoutId: 'app',
      layoutClass: 'terminal-collapsed',
      expandedText: 'Hide',
      collapsedText: 'Show',
      expandedTitle: 'Collapse terminal',
      collapsedTitle: 'Show terminal',
    },
  };

  function renderPaneState(name) {
    const config = paneConfig[name];
    const pane = state.panes[name];
    if (!config || !pane) return;
    const panel = $(config.panelId);
    const toggle = $(config.toggleId);
    const layout = $(config.layoutId);
    if (panel) panel.classList.toggle('collapsed', pane.collapsed);
    if (layout && config.layoutClass) layout.classList.toggle(config.layoutClass, pane.collapsed);
    if (toggle) {
      toggle.textContent = pane.collapsed ? config.collapsedText : config.expandedText;
      toggle.title = pane.collapsed ? config.collapsedTitle : config.expandedTitle;
      toggle.setAttribute('aria-expanded', String(!pane.collapsed));
    }
    const indicator = document.querySelector(`[data-pane-indicator="${name}"]`);
    if (indicator) {
      indicator.textContent = (name === 'terminal' && isSurfaceDetached('terminal')) ? 'Detached' : (pane.collapsed ? 'Collapsed' : 'Shown');
    }
  }

  function setPaneCollapsed(name, collapsed, {persist = true} = {}) {
    if (!state.panes[name]) return;
    state.panes[name].collapsed = Boolean(collapsed);
    renderPaneState(name);
    if (persist) persistLayoutPreferences();
    if (name === 'terminal' && !state.panes.terminal.collapsed && !isSurfaceDetached('terminal')) scheduleTerminalFit();
  }

  function togglePane(name) {
    if (!state.panes[name]) return;
    setPaneCollapsed(name, !state.panes[name].collapsed);
  }

  function renderWorkspacePanes() {
    for (const name of Object.keys(paneConfig)) renderPaneState(name);
    if (editor) window.requestAnimationFrame(() => editor.resize(true));
  }

  // ---------------------------------------------------------------------------
  // Compact service/tool launcher menus
  // ---------------------------------------------------------------------------
  function setServiceMenuOpen(menuId, open) {
    const menu = $(menuId);
    if (!menu) return;
    menu.classList.toggle('hidden', !open);
    const toggle = document.querySelector(`[data-menu-toggle="${menuId}"]`);
    if (toggle) {
      toggle.setAttribute('aria-expanded', String(open));
      toggle.classList.toggle('menu-open', open);
    }
  }

  function closeServiceMenus(exceptId = null) {
    document.querySelectorAll('.service-menu').forEach(menu => {
      if (menu.id !== exceptId) {
        setServiceMenuOpen(menu.id, false);
        menu.querySelectorAll('details[open]').forEach(detail => detail.removeAttribute('open'));
      }
    });
  }

  function toggleServiceMenu(menuId) {
    const menu = $(menuId);
    if (!menu) return;
    const willOpen = menu.classList.contains('hidden');
    closeServiceMenus(menuId);
    setServiceMenuOpen(menuId, willOpen);
    if (willOpen && menuId === 'toolsMenu') refreshGitStatus().catch(() => {});
  }
  function functionLabel(id) {
    const item = state.analyzer.functions.find(row => row.id === id);
    return item ? (item.qualified_name || item.name) : id;
  }

  // ---------------------------------------------------------------------------
  // Generic dock / detach window controller
  // ---------------------------------------------------------------------------
  const windowSurfaceConfig = {
    analysis: {kind: 'hosted', title: 'Code Analyzer', width: 1220, height: 820},
    documents: {kind: 'hosted', title: 'Document Workbench', width: 1220, height: 820},
    references: {kind: 'hosted', title: 'Reference Manager', width: 1220, height: 820},
    research_search: {kind: 'companion', title: 'Research Search', width: 1280, height: 900, dockable: false},
    git: {kind: 'local', title: 'Git', width: 1180, height: 820, dockable: true, url: '/git', dialogId: 'gitDialog', frameId: 'gitFrame'},
    terminal: {kind: 'terminal', title: 'PAH Terminal', width: 980, height: 620},
  };

  function toolFrameId(tool) {
    return `${tool}ToolFrame`;
  }

  function toolStatusId(tool) {
    return `${tool}ToolStatus`;
  }

  function surfaceConfig(name) {
    return windowSurfaceConfig[name] || null;
  }

  function rawSurfaceWindow(name) {
    return state.surfaceWindows[name]?.popup || null;
  }

  function surfaceWindow(name) {
    const popup = rawSurfaceWindow(name);
    if (!popup || popup.closed) return null;
    return popup;
  }

  function isSurfaceDetached(name) {
    return Boolean(surfaceWindow(name));
  }

  function surfacePresentationState(name) {
    const config = surfaceConfig(name);
    if (!config) return 'closed';
    if (isSurfaceDetached(name)) return 'detached';
    if (name === 'terminal') return state.panes.terminal.collapsed ? 'collapsed' : 'docked';
    if (config.kind === 'local') return $(config.dialogId)?.open ? 'docked' : 'closed';
    return state.mode === name ? 'docked' : 'closed';
  }

  function renderWindowSurfaceState() {
    for (const tool of ['analysis', 'documents', 'references']) {
      const detached = surfacePresentationState(tool) === 'detached';
      const modeButton = document.querySelector(`.mode-button[data-mode="${tool}"]`);
      if (modeButton) {
        modeButton.classList.toggle('detached', detached);
        const info = state.fullTools[tool] || {};
        modeButton.title = detached
          ? `Focus detached ${tool} window`
          : (info.available ? `Open full ${tool} workspace` : (info.error || `${tool} module unavailable`));
      }
      const detachButton = document.querySelector(`[data-tool-detach="${tool}"]`);
      if (detachButton) {
        detachButton.textContent = detached ? 'Focus Window' : 'Open in New Window';
        detachButton.disabled = !(state.fullTools[tool]?.available);
      }
    }

    const researchSearchInfo = state.fullTools.research_search || {};
    const researchSearchDetached = surfacePresentationState('research_search') === 'detached';
    const researchSearchButton = $('referencesResearchSearch');
    const researchSearchStatus = $('researchSearchMenuStatus');
    if (researchSearchButton) {
      researchSearchButton.disabled = !researchSearchInfo.available;
      const label = researchSearchButton.querySelector('span:first-child');
      if (label) label.textContent = researchSearchDetached ? 'Focus Research Search' : 'Research Search';
      researchSearchButton.title = researchSearchInfo.available
        ? (researchSearchDetached ? 'Focus the existing Research Search window' : 'Open Research Search in a separate window')
        : (researchSearchInfo.error || 'Research Search unavailable');
    }
    if (researchSearchStatus) {
      researchSearchStatus.textContent = researchSearchDetached
        ? 'Detached'
        : (researchSearchInfo.available ? 'Open' : 'Unavailable');
    }

    const gitState = surfacePresentationState('git');
    const gitOpen = $('gitOpenSurface');
    const gitWindow = $('gitOpenWindow');
    if (gitOpen) {
      const label = gitOpen.querySelector('span:first-child');
      const meta = gitOpen.querySelector('.service-menu-meta');
      if (label) label.textContent = gitState === 'detached' ? 'Focus Git' : 'Open Git';
      if (meta) meta.textContent = gitState === 'detached' ? 'Detached' : (gitState === 'docked' ? 'Open' : 'Open');
      gitOpen.disabled = !state.workspace;
    }
    if (gitWindow) {
      const label = gitWindow.querySelector('span:first-child');
      const meta = gitWindow.querySelector('.service-menu-meta');
      if (label) label.textContent = gitState === 'detached' ? 'Focus Git Window' : 'Open in New Window';
      if (meta) meta.textContent = gitState === 'detached' ? 'Detached' : 'Detach';
      gitWindow.disabled = !state.workspace;
    }

    const terminalIsDetached = surfacePresentationState('terminal') === 'detached';
    const terminalButton = $('terminalDetach');
    if (terminalButton) terminalButton.textContent = terminalIsDetached ? 'Focus window' : 'Detach';
    const terminalWindowButton = $('toolsTerminalWindow');
    if (terminalWindowButton) {
      const label = terminalWindowButton.querySelector('span:first-child');
      const meta = terminalWindowButton.querySelector('.service-menu-meta');
      if (label) label.textContent = terminalIsDetached ? 'Focus Terminal Window' : 'Terminal Window';
      if (meta) meta.textContent = terminalIsDetached ? 'Detached' : 'Open';
    }
    $('terminalPanel')?.classList.toggle('detached', terminalIsDetached);
    renderPaneState('terminal');
  }

  function popupFeatures(width = 1220, height = 820) {
    const left = Math.max(0, Math.round((window.screenX || 0) + 80));
    const top = Math.max(0, Math.round((window.screenY || 0) + 70));
    return `popup=yes,width=${width},height=${height},left=${left},top=${top},resizable=yes,scrollbars=yes`;
  }

  function writeDetachedHostedShell(popup, tool, url) {
    const config = surfaceConfig(tool);
    const title = config?.title || tool;
    popup.document.open();
    const dockable = config?.dockable !== false;
    const returnLabel = dockable ? 'Reattach' : 'Close';
    const contextLabel = dockable ? 'Detached from PAH' : 'PAH companion service';
    popup.document.write(`<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PAH — ${title}</title><style>html,body{margin:0;height:100%;background:#111318;color:#d9dee7;font-family:Inter,system-ui,sans-serif}body{display:grid;grid-template-rows:36px minmax(0,1fr)}header{display:flex;align-items:center;gap:10px;padding:4px 8px;background:#171a21;border-bottom:1px solid #303642;font-size:12px}header strong{flex:0 0 auto}header span{flex:1;color:#8993a3;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}button{background:#252b35;color:#d9dee7;border:1px solid #303642;border-radius:5px;padding:4px 9px;cursor:pointer}button:hover{background:#303744}iframe{width:100%;height:100%;border:0;background:#fff}</style></head><body><header><strong>${title}</strong><span>${contextLabel}</span><button id="reattachButton">${returnLabel}</button></header><iframe id="detachedFrame" title="${title}"></iframe></body></html>`);
    popup.document.close();
    const frame = popup.document.getElementById('detachedFrame');
    const separator = url.includes('?') ? '&' : '?';
    frame.src = `${url}${separator}pahDetached=${Date.now()}`;
    popup.document.getElementById('reattachButton').onclick = () => reattachSurface(tool, {activate: dockable});
    popup.focus();
  }

  async function syncReturnedTool(mode) {
    if (!['analysis', 'documents', 'references'].includes(mode)) return;
    try {
      await api('/api/full-tools/return', {method: 'POST', body: JSON.stringify({mode})});
    } catch (error) {
      toast(`Full-tool sync warning: ${error.message}`, true);
    }
    await refreshTree().catch(() => {});
    await refreshCleanTabsFromDisk();
    await refreshAnalyzerStatus().catch(() => {});
    await refreshReferenceStatus().catch(() => {});
  }

  async function prepareHostedSurface(name, popup) {
    await refreshFullTools();
    const info = state.fullTools[name];
    if (!info?.available || !info.url) {
      popup.close();
      toast(info?.error || `${name} module is unavailable.`, true);
      return false;
    }
    state.surfaceWindows[name].popup = popup;
    writeDetachedHostedShell(popup, name, info.url);
    const frame = $(toolFrameId(name));
    if (frame) {
      frame.src = 'about:blank';
      delete frame.dataset.toolUrl;
    }
    if (state.mode === name) await setMode('workspace');
    return true;
  }

  async function prepareCompanionSurface(name, popup) {
    if (name !== 'research_search') return false;
    try {
      const data = await api('/api/research-search/launch', {method: 'POST', body: '{}'});
      const url = data.url || state.fullTools.research_search?.url;
      if (!url) throw new Error('Research Search did not provide a launch URL.');
      state.fullTools.research_search = {
        ...(state.fullTools.research_search || {}),
        available: true,
        url,
        error: null,
        owner: data.owner || 'references',
        window_only: true,
      };
      state.surfaceWindows[name].popup = popup;
      writeDetachedHostedShell(popup, name, url);
      if (!data.already_running) toast('Research Search started');
      return true;
    } catch (error) {
      popup.close();
      toast(`Unable to launch Research Search: ${error.message}`, true);
      return false;
    }
  }

  async function prepareLocalSurface(name, popup) {
    const config = surfaceConfig(name);
    if (!config || config.kind !== 'local' || !state.workspace) {
      popup.close();
      if (!state.workspace) toast('Open a workspace first', true);
      return false;
    }
    state.surfaceWindows[name].popup = popup;
    const dialog = $(config.dialogId);
    if (dialog?.open) dialog.close();
    writeDetachedHostedShell(popup, name, config.url);
    return true;
  }

  async function prepareTerminalSurface(popup) {
    if (!state.workspace) {
      popup.close();
      toast('Open a workspace first', true);
      return false;
    }
    if (!state.terminalId) await startTerminal();
    state.surfaceWindows.terminal.popup = popup;
    clearInterval(state.terminalPoll);
    state.terminalPoll = null;
    await writeDetachedTerminalShell(popup);
    setPaneCollapsed('terminal', true, {persist: false});
    return true;
  }

  async function detachSurface(name) {
    const config = surfaceConfig(name);
    if (!config) return;
    const existing = surfaceWindow(name);
    if (existing) { existing.focus(); return; }

    // Open synchronously from the click event so browser popup blocking does not
    // turn a normal detach action into a silent failure.
    const popup = window.open('', `pah-detached-${name}`, popupFeatures(config.width, config.height));
    if (!popup) {
      toast('The browser blocked the detached window. Allow popups for this local PAH site.', true);
      return;
    }
    popup.document.title = `PAH — Preparing ${config.title}`;

    let prepared = false;
    if (config.kind === 'hosted') prepared = await prepareHostedSurface(name, popup);
    else if (config.kind === 'companion') prepared = await prepareCompanionSurface(name, popup);
    else if (config.kind === 'local') prepared = await prepareLocalSurface(name, popup);
    else if (config.kind === 'terminal') prepared = await prepareTerminalSurface(popup);
    if (!prepared) return;

    renderWindowSurfaceState();
    ensureWindowSurfaceWatch();
  }

  async function activateDockedSurface(name) {
    const config = surfaceConfig(name);
    if (!config) return;
    if (config.kind === 'hosted') {
      await setMode(name);
      return;
    }
    if (config.kind === 'companion') {
      await detachSurface(name);
      return;
    }
    if (config.kind === 'local') {
      if (!state.workspace) return toast('Open a workspace first', true);
      const dialog = $(config.dialogId);
      const frame = $(config.frameId);
      if (frame && (!frame.src || frame.src.endsWith('about:blank'))) frame.src = `${config.url}?pah=${Date.now()}`;
      if (dialog && !dialog.open) dialog.showModal();
      renderWindowSurfaceState();
      return;
    }
    if (name === 'terminal') {
      setPaneCollapsed('terminal', false);
      scheduleTerminalFit();
      terminal?.focus();
    }
  }

  async function reattachSurface(name, {activate = true, expand = true, closeWindow = true} = {}) {
    const config = surfaceConfig(name);
    if (!config) return;
    const popup = rawSurfaceWindow(name);

    if (config.kind === 'terminal') {
      if (popup && popup._pahTerminalPoll) popup.clearInterval(popup._pahTerminalPoll);
      if (popup && popup._pahTerminalResize) popup.clearTimeout(popup._pahTerminalResize);
      try { popup?._pahTerminal?.dispose?.(); } catch (_) {}
      clearInterval(state.terminalPoll);
      state.terminalPoll = state.terminalId ? setInterval(pollTerminal, 120) : null;
      replayDockedTerminal();
      if (expand) setPaneCollapsed('terminal', false, {persist: false});
      scheduleTerminalFit();
    }

    state.surfaceWindows[name].popup = null;
    if (closeWindow && popup && !popup.closed) popup.close();
    renderWindowSurfaceState();

    if (config.kind === 'hosted') await syncReturnedTool(name);
    if (activate) await activateDockedSurface(name);
  }

  async function handleSurfaceWindowClosed(name) {
    const popup = rawSurfaceWindow(name);
    if (!popup || !popup.closed) return;
    await reattachSurface(name, {activate: false, expand: false, closeWindow: false});
  }

  function ensureWindowSurfaceWatch() {
    if (state.surfaceWindowWatch) return;
    state.surfaceWindowWatch = window.setInterval(() => {
      for (const name of Object.keys(windowSurfaceConfig)) {
        handleSurfaceWindowClosed(name).catch(() => {});
      }
    }, 700);
  }

  function refreshDetachedSurface(name) {
    const popup = surfaceWindow(name);
    const info = state.fullTools[name];
    if (!popup || !info?.available || !info.url) return;
    const frame = popup.document.getElementById('detachedFrame');
    if (!frame) return;
    const separator = info.url.includes('?') ? '&' : '?';
    frame.src = `${info.url}${separator}pahDetached=${Date.now()}`;
  }

  async function openWindowSurface(name, {detached = false, pane = null} = {}) {
    closeServiceMenus();
    // Workspace is a normal docked PAH mode, not a detachable service surface.
    // Route it directly through setMode so the Workspace button always returns
    // from Analysis/Documents/References to the editor workspace.
    if (name === 'workspace' || name === 'uca') {
      await setMode('workspace');
      return;
    }
    const config = surfaceConfig(name);
    if (!config) return;
    if (surfaceModuleIds[name] && !navigationModuleSelected(surfaceModuleIds[name])) {
      toast('This application is not selected and installed in the current workspace.', true);
      return;
    }
    if (detached || config.kind === 'companion') {
      await detachSurface(name);
      return;
    }
    if (isSurfaceDetached(name)) {
      surfaceWindow(name)?.focus();
      return;
    }
    await activateDockedSurface(name);
  }

  async function reloadTool(tool) {
    closeServiceMenus();
    await refreshFullTools();
    const info = state.fullTools[tool];
    if (!info?.available || !info.url) {
      toast(info?.error || `${tool} module is unavailable.`, true);
      return;
    }
    if (isSurfaceDetached(tool)) refreshDetachedSurface(tool);
    else loadToolFrame(tool, true);
  }

  function renderFullToolStatus() {
    for (const tool of ['analysis', 'documents', 'references']) {
      const info = state.fullTools[tool] || {};
      const button = document.querySelector(`.mode-button[data-mode="${tool}"]`);
      if (button) {
        button.classList.toggle('unavailable', !info.available);
        button.title = info.available ? `Open full ${tool} workspace` : (info.error || `${tool} module unavailable`);
      }
      document.querySelectorAll(`[data-service-tool="${tool}"], [data-tool-detach="${tool}"], [data-tool-reload="${tool}"]`).forEach(action => {
        action.disabled = !info.available;
      });
      const status = $(toolStatusId(tool));
      if (status) {
        if (info.available) {
          if (tool === 'analysis' && info.bound_workspace) {
            status.textContent = info.bound_workspace + (info.selection_differs ? ' · different PAH workspace selected' : '');
          } else if (tool === 'documents') status.textContent = 'Workbench projects (independent of PAH workspace)';
          else if (tool === 'references' && info.library_root) status.textContent = info.library_root;
          else status.textContent = 'Ready';
          if (isSurfaceDetached(tool)) status.textContent += ' · detached';
        } else {
          status.textContent = info.error || 'Module unavailable';
        }
      }
    }
    const researchSearchInfo = state.fullTools.research_search || {};
    const researchSearchAction = $('referencesResearchSearch');
    if (researchSearchAction) researchSearchAction.disabled = !researchSearchInfo.available;
    renderWindowSurfaceState();
  }

  async function refreshFullTools({reloadActive = false} = {}) {
    try {
      const data = await api('/api/full-tools/status');
      state.fullTools = {...state.fullTools, ...(data.tools || {})};
      renderFullToolStatus();
      if (reloadActive) {
        for (const tool of ['analysis', 'documents', 'references']) {
          if (isSurfaceDetached(tool)) refreshDetachedSurface(tool);
        }
      }
      if (reloadActive && state.mode !== 'workspace' && !isSurfaceDetached(state.mode)) loadToolFrame(state.mode, true);
    } catch (error) {
      for (const tool of ['analysis', 'documents', 'references', 'research_search']) {
        state.fullTools[tool] = {available: false, url: null, error: error.message};
      }
      renderFullToolStatus();
    }
  }

  function renderGitLauncher() {
    const info = state.git || {};
    const branch = $('gitMenuBranch');
    const status = $('gitMenuStatus');
    const tracking = $('gitMenuTracking');
    const init = $('gitInitRepository');
    if (branch) {
      if (!state.workspace) branch.textContent = 'No workspace';
      else if (!info.git_available) branch.textContent = 'Git unavailable';
      else if (!info.is_repository) branch.textContent = 'Not enabled';
      else branch.textContent = info.branch || (info.detached ? 'Detached HEAD' : 'Local repository');
    }
    if (status) {
      if (!info.git_available) status.textContent = 'Unavailable';
      else status.textContent = info.remote_enabled ? 'Manual remote' : 'Local only';
    }
    if (tracking) {
      const track = info.tracking || null;
      if (track?.upstream) {
        const ahead = Number.isInteger(track.ahead) ? track.ahead : '?';
        const behind = Number.isInteger(track.behind) ? track.behind : '?';
        tracking.textContent = `${track.upstream} · ↑${ahead} ↓${behind}`;
      } else {
        const count = (info.remotes || []).length;
        tracking.textContent = count ? `${count} remote${count === 1 ? '' : 's'}` : 'No remote configured';
      }
    }
    if (init) {
      init.disabled = !state.workspace || !info.git_available || info.is_repository;
      const meta = init.querySelector('.service-menu-meta');
      if (meta) meta.textContent = info.is_repository ? 'Enabled' : 'git init';
    }
    $('toolsGitGroup')?.classList.toggle('unavailable', Boolean(state.workspace && !info.git_available));
    const dialogStatus = $('gitDialogStatus');
    if (dialogStatus) {
      const mode = info.remote_enabled ? 'manual remote' : 'local only';
      dialogStatus.textContent = info.is_repository
        ? `${info.branch || 'local'} · ${(info.changes || []).length} changes · ${mode}`
        : mode;
    }
    renderWindowSurfaceState();
  }

  async function refreshGitStatus() {
    try {
      const data = await api('/api/git/status');
      state.git = data;
    } catch (error) {
      state.git = {...state.git, git_available: false, is_repository: false, error: error.message};
    }
    renderGitLauncher();
    renderOverleafConnectivity();
    return state.git;
  }

  async function enableLocalGit() {
    closeServiceMenus();
    if (!state.workspace) return toast('Open a workspace first', true);
    if (!window.confirm('Enable Local Git for this workspace? This creates a local .git repository only and does not configure or contact a remote.')) return;
    try {
      const data = await api('/api/git/init', {method: 'POST', body: '{}'});
      state.git = data;
      renderGitLauncher();
      toast('Local Git enabled for this workspace');
      await openWindowSurface('git');
      const frame = $('gitFrame');
      if (frame) frame.src = `/git?pah=${Date.now()}`;
    } catch (error) {
      toast(error.message, true);
    }
  }

  window._pahGitHost = {
    hasDirtyBuffers: () => state.tabs.some(tab => tab.dirty),
    statusChanged: () => refreshGitStatus(),
    worktreeChanged: async () => {
      await refreshTree().catch(() => {});
      await refreshCleanTabsFromDisk();
      await refreshAnalyzerStatus().catch(() => {});
      await refreshDocumentStatus().catch(() => {});
      await refreshReferenceStatus().catch(() => {});
      await refreshGitStatus().catch(() => {});
    },
    openWorkspacePath: async path => {
      await openWorkspace(path);
    },
  };

  // ---------------------------------------------------------------------------
  // Overleaf project import (Documents-side convenience)
  // ---------------------------------------------------------------------------
  function renderOverleafConnectivity() {
    const badge = $('overleafGitConnectivity');
    const enable = $('overleafEnableRemote');
    const clone = $('overleafCloneGit');
    const available = state.git?.git_available !== false;
    const enabled = available && Boolean(state.git?.remote_enabled);
    if (badge) {
      badge.textContent = available ? (enabled ? 'MANUAL REMOTE' : 'LOCAL ONLY') : 'GIT UNAVAILABLE';
      badge.classList.toggle('remote', enabled);
    }
    if (enable) {
      enable.textContent = enabled ? 'Manual Remote Enabled' : 'Enable Manual Remote';
      enable.disabled = !available || enabled;
    }
    if (clone) clone.disabled = !available || !enabled;
  }

  async function openOverleafDialog() {
    closeServiceMenus();
    await refreshGitStatus();
    renderOverleafConnectivity();
    $('overleafDialog')?.showModal();
  }

  async function enableOverleafManualRemote() {
    if (state.git?.remote_enabled) return;
    const ok = window.confirm('Enable Manual Remote Git for this PAH session? This permits Overleaf Git clone/sync only when you explicitly click a remote action. Credentials remain with Git/your credential helper.');
    if (!ok) return;
    const data = await api('/api/git/connectivity', {method: 'POST', body: JSON.stringify({mode: 'manual_remote'})});
    state.git = {...state.git, ...data};
    renderGitLauncher();
    renderOverleafConnectivity();
    toast('Manual Remote enabled for this workspace session.');
  }

  function appendOverleafSummaryCell(holder, label, value, {wide = false, code = false} = {}) {
    const cell = document.createElement('div');
    if (wide) cell.className = 'wide';
    const caption = document.createElement('span');
    caption.textContent = label;
    const content = document.createElement(code ? 'code' : 'strong');
    content.textContent = String(value ?? '—');
    content.title = content.textContent;
    cell.append(caption, content);
    holder.appendChild(cell);
  }

  function renderOverleafImportResult(data) {
    state.overleaf.lastImport = data;
    const result = $('overleafImportResult');
    const holder = $('overleafImportSummary');
    holder.replaceChildren();
    const project = data.project || {};
    const counts = project.counts || {};
    appendOverleafSummaryCell(holder, 'TeX files', counts.tex || 0);
    appendOverleafSummaryCell(holder, 'BibTeX files', counts.bib || 0);
    appendOverleafSummaryCell(holder, 'Figures', counts.figures || 0);
    appendOverleafSummaryCell(holder, 'Support files', counts.support || 0);
    appendOverleafSummaryCell(holder, 'Likely main document', project.likely_main || 'Not detected', {wide: true, code: true});
    appendOverleafSummaryCell(holder, 'Local project directory', data.destination || project.root || '—', {wide: true, code: true});
    if ((project.bib_files || []).length) {
      appendOverleafSummaryCell(holder, 'Detected bibliography', project.bib_files.join(', '), {wide: true, code: true});
    }
    $('overleafImportMode').textContent = data.acquisition_mode === 'git' ? 'Git-backed' : 'Local ZIP';
    result.classList.remove('hidden');
  }

  async function importOverleafZip() {
    const input = $('overleafZipFile');
    const file = input?.files?.[0];
    const destination = $('overleafZipDestination').value.trim();
    if (!file) return toast('Choose an Overleaf source ZIP.', true);
    if (!destination) return toast('Choose a destination directory.', true);
    const button = $('overleafImportZip');
    button.disabled = true;
    button.textContent = 'Importing…';
    try {
      const form = new FormData();
      form.append('archive', file, file.name);
      form.append('destination', destination);
      const data = await apiForm('/api/overleaf/import-zip', form);
      renderOverleafImportResult(data);
      toast('Overleaf source ZIP imported locally.');
    } catch (error) {
      toast(error.message, true);
    } finally {
      button.disabled = false;
      button.textContent = 'Import ZIP';
    }
  }

  async function cloneOverleafGit() {
    if (!state.git?.remote_enabled) return toast('Enable Manual Remote before cloning an Overleaf Git project.', true);
    const url = $('overleafGitUrl').value.trim();
    const destination = $('overleafGitDestination').value.trim();
    const branch = $('overleafGitBranch').value.trim();
    if (!url || !destination) return toast('Enter the Overleaf Git URL and destination directory.', true);
    if (!window.confirm(`Clone the Overleaf Git project into ${destination}? This is an explicit network-capable Git operation.`)) return;
    const button = $('overleafCloneGit');
    button.disabled = true;
    button.textContent = 'Cloning…';
    try {
      const data = await api('/api/overleaf/clone', {
        method: 'POST',
        body: JSON.stringify({url, destination, branch}),
      });
      renderOverleafImportResult(data);
      toast('Overleaf Git project cloned.');
    } catch (error) {
      toast(error.message, true);
    } finally {
      renderOverleafConnectivity();
      button.textContent = 'Clone Project';
    }
  }

  async function openImportedOverleafProject() {
    const destination = state.overleaf.lastImport?.destination;
    if (!destination) return;
    $('overleafDialog')?.close();
    await openWorkspace(destination);
    toast('Imported project opened in PAH.');
  }

  function overleafRelationLabel(comparison) {
    const stateName = comparison?.state || 'unknown';
    if (stateName === 'up_to_date') return 'Up to date';
    if (stateName === 'ahead') return `Ahead by ${comparison.ahead ?? '?'}`;
    if (stateName === 'behind') return `Behind by ${comparison.behind ?? '?'}`;
    if (stateName === 'diverged') return `Diverged · ↑${comparison.ahead ?? '?'} ↓${comparison.behind ?? '?'}`;
    if (stateName === 'not_fetched') return 'Remote ref not fetched';
    if (stateName === 'detached') return 'Detached HEAD';
    return 'Unknown';
  }

  function renderOverleafSync(data) {
    state.overleaf.sync = data;
    if (data.git) state.git = data.git;
    renderGitLauncher();

    const select = $('overleafSyncRemote');
    const previous = data.selected_remote || select?.value || '';
    if (select) {
      select.replaceChildren();
      const remotes = data.overleaf_remotes || [];
      if (!remotes.length) {
        const option = document.createElement('option');
        option.value = '';
        option.textContent = 'No recognized Overleaf remote';
        select.appendChild(option);
      } else {
        if (!previous && remotes.length > 1) {
          const placeholder = document.createElement('option');
          placeholder.value = '';
          placeholder.textContent = 'Choose an Overleaf remote…';
          select.appendChild(placeholder);
        }
        for (const remote of remotes) {
          const option = document.createElement('option');
          option.value = remote.name;
          option.textContent = `${remote.name} — ${remote.fetch_url || remote.push_url || 'configured remote'}`;
          option.selected = remote.name === previous;
          select.appendChild(option);
        }
        if (!select.value && remotes.length === 1) select.value = remotes[0].name;
      }
    }

    const remoteEnabled = Boolean(data.git?.remote_enabled);
    const connection = $('overleafSyncConnectivity');
    if (connection) {
      connection.textContent = data.git?.git_available === false ? 'GIT UNAVAILABLE' : (remoteEnabled ? 'MANUAL REMOTE' : 'LOCAL ONLY');
      connection.classList.toggle('remote', remoteEnabled);
    }
    const enable = $('overleafSyncEnableRemote');
    if (enable) {
      enable.disabled = data.git?.git_available === false || remoteEnabled;
      enable.textContent = remoteEnabled ? 'Manual Remote Enabled' : 'Enable Manual Remote';
    }

    const holder = $('overleafSyncSummary');
    holder?.replaceChildren();
    const comparison = data.comparison || null;
    appendOverleafSummaryCell(holder, 'Branch', data.git?.branch || '—');
    appendOverleafSummaryCell(holder, 'Overleaf remote', data.selected_remote || 'Not selected');
    appendOverleafSummaryCell(holder, 'Remote relation', overleafRelationLabel(comparison));
    appendOverleafSummaryCell(holder, 'Ahead / behind', comparison?.available ? `↑${comparison.ahead ?? '?'} / ↓${comparison.behind ?? '?'}` : '—');
    appendOverleafSummaryCell(holder, 'Likely main document', data.project?.likely_main || 'Not detected', {wide: true, code: true});
    appendOverleafSummaryCell(holder, 'Unresolved conflicts', (data.git?.conflict_paths || []).length, {wide: false});

    const freshness = $('overleafSyncFreshness');
    const lastFetch = data.sync_events?.last_fetch_at || null;
    if (freshness) freshness.textContent = data.comparison_fresh && lastFetch ? `Fetched ${lastFetch}` : 'Cached · Fetch to verify remote state';

    const warnings = [];
    if (!data.git?.is_repository) warnings.push('The current workspace is not a Git repository. Overleaf Git synchronization is unavailable; ZIP-imported projects can remain local.');
    if (data.git?.is_repository && !(data.overleaf_remotes || []).length) warnings.push('No recognized Overleaf remote was found. Use a remote named “overleaf” or an Overleaf Git URL, configurable under Tools → Git.');
    if ((data.git?.conflict_paths || []).length) warnings.push(`Resolve Git conflicts before synchronization: ${data.git.conflict_paths.join(', ')}`);
    if ((data.git?.changes || []).length) warnings.push('The working tree has local changes. Pull is blocked until those disk changes are committed or otherwise cleaned.');
    if (state.tabs.some(tab => tab.dirty)) warnings.push('PAH has unsaved editor buffers. Save or close them before Pull.');
    if (comparison?.state === 'behind' || comparison?.state === 'diverged') warnings.push('Push is blocked while the cached Overleaf state is behind/diverged. Fetch/Pull and resolve remote changes first.');
    const warning = $('overleafSyncWarning');
    if (warning) {
      warning.textContent = warnings.join(' ');
      warning.classList.toggle('hidden', warnings.length === 0);
    }

    const hasRemote = Boolean(data.selected_remote);
    const networkReady = remoteEnabled && hasRemote && data.git?.is_repository;
    $('overleafSyncFetch').disabled = !networkReady;
    $('overleafSyncPull').disabled = !networkReady || Boolean((data.git?.changes || []).length) || Boolean((data.git?.conflict_paths || []).length) || state.tabs.some(tab => tab.dirty);
    $('overleafSyncPush').disabled = !networkReady || Boolean((data.git?.conflict_paths || []).length) || ['behind', 'diverged'].includes(comparison?.state);

    const ref = data.references || {};
    $('overleafBibReferenceStatus').textContent = ref.configured ? `Library: ${ref.library_root || 'configured'}` : 'Reference library not configured';
    const bibList = $('overleafBibList');
    bibList?.replaceChildren();
    const bibs = data.project?.bib_files || [];
    if (!bibs.length) {
      const empty = document.createElement('div');
      empty.className = 'overleaf-bib-empty';
      empty.textContent = 'No .bib files detected in the current workspace.';
      bibList?.appendChild(empty);
    } else {
      for (const path of bibs) {
        const row = document.createElement('div');
        row.className = 'overleaf-bib-row';
        const code = document.createElement('code');
        code.textContent = path;
        code.title = path;
        const actions = document.createElement('div');
        actions.className = 'overleaf-bib-actions';
        const open = document.createElement('button');
        open.type = 'button';
        open.textContent = 'Open';
        open.onclick = () => openOverleafBib(path).catch(error => toast(error.message, true));
        const importButton = document.createElement('button');
        importButton.type = 'button';
        importButton.textContent = 'Import to References';
        importButton.disabled = !ref.available || !ref.configured;
        importButton.onclick = () => importOverleafBib(path).catch(error => toast(error.message, true));
        actions.append(open, importButton);
        row.append(code, actions);
        bibList?.appendChild(row);
      }
    }

    const menuMeta = $('overleafSyncMenuStatus');
    if (menuMeta) menuMeta.textContent = hasRemote ? overleafRelationLabel(comparison) : 'No remote';
  }

  async function refreshOverleafSync(remote = null) {
    const selected = remote || $('overleafSyncRemote')?.value || '';
    const suffix = selected ? `?remote=${encodeURIComponent(selected)}` : '';
    const data = await api(`/api/overleaf/status${suffix}`);
    renderOverleafSync(data);
    return data;
  }

  async function openOverleafSyncDialog() {
    closeServiceMenus();
    if (!state.workspace) return toast('Open a PAH workspace first.', true);
    await refreshGitStatus();
    $('overleafSyncDialog')?.showModal();
    await refreshOverleafSync();
  }

  async function overleafSyncAction(action) {
    const sync = state.overleaf.sync || {};
    const remote = $('overleafSyncRemote')?.value || sync.selected_remote || '';
    if (!remote) return toast('Choose a recognized Overleaf remote first.', true);
    if (!state.git?.remote_enabled) return toast('Enable Manual Remote before contacting Overleaf.', true);
    if (action === 'pull' && state.tabs.some(tab => tab.dirty)) return toast('Save or close unsaved PAH editor buffers before pulling.', true);
    if (action === 'fetch' && !window.confirm(`Fetch from Overleaf remote “${remote}”?`)) return;
    if (action === 'pull' && !window.confirm(`Pull from Overleaf remote “${remote}” using fast-forward only?`)) return;
    if (action === 'push' && !window.confirm(`Push the current branch to Overleaf remote “${remote}”?`)) return;
    try {
      const data = await api(`/api/overleaf/${action}`, {method: 'POST', body: JSON.stringify({remote})});
      renderOverleafSync(data);
      if (action === 'pull') {
        await refreshCleanTabsFromDisk();
        await refreshTree();
        await refreshAnalyzerStatus().catch(() => {});
        await refreshDocumentStatus().catch(() => {});
      }
      toast(`Overleaf ${action} completed.`);
    } catch (error) {
      toast(error.message, true);
      await refreshOverleafSync(remote).catch(() => {});
    }
  }

  async function openOverleafBib(path) {
    $('overleafSyncDialog')?.close();
    await setMode('workspace');
    await openFile(path);
  }

  async function importOverleafBib(path) {
    if (!window.confirm(`Import BibTeX entries from ${path} into the currently selected Reference Manager library? The document .bib file itself will not be modified.`)) return;
    const data = await api('/api/overleaf/bibtex/import', {method: 'POST', body: JSON.stringify({path})});
    await refreshReferenceStatus().catch(() => {});
    toast(`BibTeX import completed for ${path}.`);
    await refreshOverleafSync($('overleafSyncRemote')?.value || null).catch(() => {});
    return data;
  }

  function loadToolFrame(tool, force = false) {
    if (isSurfaceDetached(tool)) return false;
    const info = state.fullTools[tool];
    const frame = $(toolFrameId(tool));
    if (!frame || !info?.available || !info.url) return false;
    const current = frame.dataset.toolUrl || '';
    if (force || current !== info.url || !frame.src) {
      const separator = info.url.includes('?') ? '&' : '?';
      frame.src = `${info.url}${separator}pah=${Date.now()}`;
      frame.dataset.toolUrl = info.url;
    }
    return true;
  }

  async function refreshCleanTabsFromDisk() {
    let skippedDirty = 0;
    for (const tab of state.tabs) {
      if (tab.dirty) { skippedDirty += 1; continue; }
      try {
        const data = await api(`/api/file?path=${encodeURIComponent(tab.path)}`);
        tab.saved = data.content;
        tab.sourceSha256 = data.source_sha256;
        tab.language = data.language;
        setTabEditorContent(tab, data.content);
        tab.dirty = false;
        if (tab.editorSession) tab.editorSession.setMode(`ace/mode/${aceModeForTab(tab)}`);
      } catch (_) {
        // A full tool may have moved/deleted a file. Leave the tab as-is so the
        // user can decide what to do rather than silently discarding content.
      }
    }
    renderTabs();
    showActive();
    if (skippedDirty) toast(`${skippedDirty} unsaved PAH tab${skippedDirty === 1 ? '' : 's'} not refreshed from disk.`);
  }

  const surfaceModuleIds = {
    analysis: 'code_analyzer',
    documents: 'tech_documents',
    references: 'reference_manager',
    ml_lab: 'ml_lab',
    research_search: 'research_search',
  };

  function workspaceModule(moduleId) {
    return (state.moduleProfile.modules || []).find(item => item.module_id === moduleId) || null;
  }

  function workspaceModuleEnabled(moduleId) {
    const item = workspaceModule(moduleId);
    return item ? Boolean(item.enabled && item.installed) : true;
  }

  function requireWorkspaceModule(moduleId) {
    const item = workspaceModule(moduleId);
    if (!item) return true;
    if (!item.installed && item.enabled) throw new Error(`${item.display_name || moduleId} is enabled for this workspace but is not installed.`);
    if (!item.enabled) throw new Error(`${item.display_name || moduleId} is disabled for the active research workspace.`);
    return true;
  }

  async function setMode(mode) {
    if (!['workspace', 'analysis', 'documents', 'references', 'code_analysis_lab', 'ml_lab'].includes(mode)) return;
    closeServiceMenus();
    if (!workspaceModeSelected(mode)) {
      toast('This application is not selected and installed in the current workspace.', true);
      return;
    }
    if (surfaceModuleIds[mode]) requireWorkspaceModule(surfaceModuleIds[mode]);
    if (mode !== 'workspace' && isSurfaceDetached(mode)) {
      surfaceWindow(mode).focus();
      return;
    }
    const previousMode = state.mode;
    if (previousMode !== 'workspace' && previousMode !== mode) {
      await syncReturnedTool(previousMode);
    }
    if (!workspaceModeSelected(mode)) return;
    if (['analysis', 'documents', 'references'].includes(mode)) {
      await refreshFullTools();
      if (!workspaceModeSelected(mode)) return;
      const info = state.fullTools[mode];
      if (mode === 'analysis' && info?.selection_differs) {
        throw new Error('The hosted Code Analyzer is bound to another repository. Save its work and restart PAH, or open a separate instance.');
      }
      if (!info?.available) {
        toast(info?.error || `${mode} module is unavailable.`, true);
        return;
      }
      loadToolFrame(mode);
    }
    state.mode = mode;
    if (!['editor','pypique','analyzer'].includes(new URLSearchParams(window.location.search).get('uca_pane'))) {
      state.layout.lastMode = mode;
      persistLayoutPreferences();
    }
    document.querySelectorAll('.mode-button').forEach(button => {
      button.classList.toggle('active', button.dataset.mode === mode);
    });
    $('workspaceMode').classList.toggle('hidden', mode !== 'workspace');
    $('ucaMode')?.classList.toggle('hidden', mode !== 'uca');
    $('analysisMode').classList.toggle('hidden', mode !== 'analysis');
    $('documentsMode').classList.toggle('hidden', mode !== 'documents');
    $('referencesMode').classList.toggle('hidden', mode !== 'references');
    $('codeAnalysisLabMode')?.classList.toggle('hidden', mode !== 'code_analysis_lab');
    $('mlLabMode')?.classList.toggle('hidden', mode !== 'ml_lab');
    $('labsMenuToggle')?.classList.toggle('active', ['code_analysis_lab', 'ml_lab'].includes(mode));
    $('app').classList.toggle('full-mode', mode !== 'workspace');
    // The UCA shell owns only the docking location; this controller retains
    // the sole Ace instance, tabs, dirty buffers, and save permissions.
    window.dispatchEvent(new CustomEvent('pah:uca-mode', {detail: {active: mode === 'uca'}}));
    if (['workspace', 'uca'].includes(mode) && editor) window.requestAnimationFrame(() => editor.resize(true));
  }

  async function launchRegisteredModule(moduleId, {detached = false} = {}) {
    requireWorkspaceModule(moduleId);
    if (moduleId === 'code_analyzer') {
      return launchCodeAnalysisStep('repository_analysis', {detached, moduleRoute: true});
    }
    const data = await api(`/api/orchestration/modules/${encodeURIComponent(moduleId)}/launch`, {
      method: 'POST',
      body: JSON.stringify({detached: Boolean(detached)}),
    });
    if (data.presentation === 'host_surface' && data.surface) {
      await openWindowSurface(data.surface, {detached: Boolean(detached)});
      return data;
    }
    if (data.url) {
      window.open(data.url, '_blank', 'noopener');
      return data;
    }
    if (data.message) toast(data.message);
    return data;
  }

  async function launchCodeAnalysisStep(stepId, {detached = false, fullWorkspace = false, moduleRoute = false} = {}) {
    // Reserve the browser window in the initiating click, before awaiting the
    // API. Otherwise popup blockers can hide a successfully launched child.
    const managedAnalyzer = stepId === 'repository_analysis' && detached;
    const popup = managedAnalyzer ? window.open('about:blank', '_blank') : null;
    if (managedAnalyzer && !popup) throw new Error('Allow popups for PAH to open Code Analyzer. No instance was started.');
    if (popup) {
      popup.opener = null;
      popup.document.title = 'Starting Code Analyzer';
      popup.document.body.textContent = 'Starting Code Analyzer and loading the selected repository. Closing this window stops waiting, not the managed instance.';
    }
    try {
      const route = moduleRoute && stepId === 'repository_analysis'
        ? '/api/orchestration/modules/code_analyzer/launch'
        : `/api/orchestration/code-analysis/steps/${encodeURIComponent(stepId)}/launch`;
      const data = await api(route, {
        method: 'POST',
        body: JSON.stringify({detached: Boolean(detached)}),
      });
      if (managedAnalyzer) {
        if (!data.launched || data.presentation !== 'module_process' || !data.url || !data.metadata?.module_instance_id) {
          throw new Error(data.message || 'Code Analyzer did not return a managed instance.');
        }
        const instanceId = data.metadata.module_instance_id;
        // The module may be building a large repository catalog before its
        // HTTP server binds. Do not impose a catalog-size or startup limit.
        while (!popup.closed) {
          const readiness = await api(`/api/orchestration/instances/${encodeURIComponent(instanceId)}/code-analyzer-readiness`, {cache: 'no-store'});
          if (readiness.module_instance_id !== instanceId) throw new Error('Code Analyzer instance identity changed during startup.');
          if (popup.closed) break;
          if (readiness.ready) {
            if (readiness.url !== data.url) throw new Error('Code Analyzer browser target changed during startup.');
            popup.location.replace(readiness.url);
            return data;
          }
          await new Promise(resolve => window.setTimeout(resolve, 750));
        }
        toast('Code Analyzer instance is registered. Reopen it from Instances.');
        return data;
      }
      if (data.presentation === 'host_surface' && data.surface) {
        await openWindowSurface(data.surface, {detached: Boolean(detached),
          pane: stepId === 'repository_analysis' ? 'analyzer' : null});
        return data;
      }
      if (data.url) {
        let targetUrl = data.url;
        if (fullWorkspace) {
          try {
            const parsed = new URL(targetUrl, window.location.href);
            parsed.searchParams.delete('view');
            parsed.searchParams.delete('focused');
            targetUrl = parsed.toString();
          } catch (_) {}
        }
        window.open(targetUrl, '_blank', 'noopener');
        return data;
      }
      if (data.message) toast(data.message);
      return data;
    } catch (error) {
      if (popup && !popup.closed) popup.close();
      throw error;
    }
  }

  // ---------------------------------------------------------------------------
  // Code Analysis Lab
  // ---------------------------------------------------------------------------
  const labStateLabels = {
    complete: 'Complete',
    ready: 'Ready',
    blocked: 'Blocked',
    missing_provider: 'Module unavailable',
    missing_capability: 'Capability unavailable',
    ambiguous: 'Provider choice required',
    stale: 'Stale — rerun required',
  };

  function codeAnalysisStep(stepId) {
    return state.codeAnalysisLab.snapshot?.workflow?.steps?.find(step => step.step_id === stepId) || null;
  }

  let codeAnalysisRail = null;
  let codeAnalysisRailLoad = null;

  async function ensureCodeAnalysisWorkflowRail() {
    if (codeAnalysisRail) return codeAnalysisRail;
    if (!codeAnalysisRailLoad) {
      codeAnalysisRailLoad = (async () => {
        const root = $('codeAnalysisLabRail');
        try {
          const {mountLabWorkflowRail} = await import('/pah-shared/lab_workflow_rail.mjs');
          if (typeof mountLabWorkflowRail !== 'function') throw new Error('Missing shared rail API');
          codeAnalysisRail = mountLabWorkflowRail(root, {
            heading: 'CODE ANALYSIS LAB', navigationLabel: 'Code Analysis Lab workflow',
            ids: {toggle:'codeAnalysisRailToggle', summary:'codeAnalysisWorkflowSummary',
                  steps:'codeAnalysisWorkflowSteps', refresh:'refreshCodeAnalysisLab'},
            collapsed: state.codeAnalysisLab.railCollapsed,
            onCollapse: collapsed => { state.codeAnalysisLab.railCollapsed = collapsed; },
            onRefresh: () => refreshCodeAnalysisLab().catch(error => toast(error.message, true)),
            onSelect: stepId => {
              if (!codeAnalysisStep(stepId)) return;
              state.codeAnalysisLab.selectedStep = stepId;
              renderCodeAnalysisWorkflowRail();
              renderCodeAnalysisStepDetail(stepId);
            },
          });
          return codeAnalysisRail;
        } catch (error) {
          const message = 'Shared Lab Workflow Rail unavailable. Install the patched PAH_Shared (0.4.2 or newer compatible release) in the PAH environment, restart PAH, and reload this page.';
          if (root) {
            const notice = document.createElement('p');
            notice.setAttribute('role', 'alert');
            notice.textContent = message;
            root.replaceChildren(notice);
          }
          throw new Error(message, {cause: error});
        }
      })();
    }
    try { return await codeAnalysisRailLoad; }
    finally { codeAnalysisRailLoad = null; }
  }

  function setCodeAnalysisRailCollapsed(collapsed) {
    state.codeAnalysisLab.railCollapsed = Boolean(collapsed);
    codeAnalysisRail?.setCollapsed(state.codeAnalysisLab.railCollapsed);
  }

  function renderCodeAnalysisModuleHealth() {
    const holder = $('codeAnalysisModuleHealth');
    if (!holder) return;
    holder.replaceChildren();
    const modules = state.codeAnalysisLab.snapshot?.expected_modules || [];
    for (const item of modules) {
      const card = document.createElement('div');
      card.className = `lab-module-card ${item.registered ? 'registered' : 'missing'}`;
      const name = document.createElement('strong');
      name.textContent = item.display_name;
      const status = document.createElement('span');
      if (item.registered) {
        const version = item.manifest?.version ? ` · ${item.manifest.version}` : '';
        const runtime = item.runtime || null;
        if (!runtime) status.textContent = `Registered${version}`;
        else if (runtime.running) status.textContent = `Registered${version} · Running`;
        else if (runtime.launchable) status.textContent = `Registered${version} · Ready to open`;
        else status.textContent = `Registered${version} · No launch adapter`;
      } else {
        status.textContent = 'Not registered with PAH';
      }
      card.append(name, status);
      holder.appendChild(card);
    }
  }


  function renderCodeAnalysisWorkflowRail() {
    const snapshot = state.codeAnalysisLab.snapshot;
    if (!codeAnalysisRail || !snapshot) return;
    const steps = (snapshot.workflow?.steps || []).map((step, index) => {
      const qualityImpact = step.step_id === 'mi_informed_analysis';
      const status = labStateLabels[step.state] || step.state;
      return {
        id: step.step_id, label: step.label,
        provider: qualityImpact ? 'PAH · verified pyPIQUE package'
          : (step.resolution?.provider?.display_name || step.provider_module || step.capability),
        status: qualityImpact ? 'Select model' : status,
        indicator: qualityImpact ? null : step.state,
        complete: step.state === 'complete',
        tooltip: `${index + 1}. ${step.label} — ${qualityImpact ? 'Read-only concluded-model inspector' : status}`,
      };
    });
    codeAnalysisRail.render({steps, selectedId: state.codeAnalysisLab.selectedStep,
      recommendedId: snapshot.recommended_step});
  }

  function appendLabContractRow(holder, left, right) {
    const row = document.createElement('div');
    row.className = 'lab-contract-row';
    const label = document.createElement('span');
    label.textContent = left;
    const value = document.createElement('code');
    value.textContent = right;
    row.append(label, value);
    holder.appendChild(row);
  }

  // QI-1/QI-2: immutable concluded sources with ephemeral diagnostic scenarios. Stage 2 continues to
  // own evidence generation and model development; no model editing here.
  function qiElement(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined && text !== null) node.textContent = String(text);
    if (className) node.className = className;
    return node;
  }

  function qiGraph(holder, network, onSelect, highlights = {}) {
    const nodes = network.nodes || [];
    const edges = network.edges || [];
    const pathNodes = new Set(highlights.reachable_nodes || []);
    const changedNodes = new Set(highlights.native_changed_nodes || []);
    const pathEdges = new Set(highlights.recorded_edge_indices || []);
    const kinds = [...new Set(nodes.map(node => String(node.kind || 'untyped')))];
    const precedence = ['diagnostic', 'cwe', 'feature', 'measure', 'latent', 'hidden',
      'product_factor', 'quality_aspect', 'tqi'];
    kinds.sort((a, b) => {
      const left = precedence.indexOf(a), right = precedence.indexOf(b);
      return (left < 0 ? 100 : left) - (right < 0 ? 100 : right) || a.localeCompare(b);
    });
    const buckets = new Map(kinds.map(kind => [kind, []]));
    nodes.forEach(node => buckets.get(String(node.kind || 'untyped')).push(node));
    const nodeById = new Map();
    kinds.forEach((kind, column) => buckets.get(kind).forEach((node, row) => {
      nodeById.set(String(node.id), {node, x: 20 + column * 215, y: 42 + row * 37});
    }));
    const svgNS = 'http://www.w3.org/2000/svg';
    const make = (tag, attrs) => {
      const element = document.createElementNS(svgNS, tag);
      Object.entries(attrs).forEach(([key, value]) => element.setAttribute(key, String(value)));
      return element;
    };
    const viewWidth = Math.max(320, kinds.length * 215 + 25);
    const viewHeight = Math.max(100, 65 + Math.max(0, ...[...buckets.values()].map(rows => rows.length)) * 37);
    const scrolling = qiElement('div', null, 'qi-network-scroll');
    const svg = make('svg', {width: viewWidth, height: viewHeight,
      viewBox: `0 0 ${viewWidth} ${viewHeight}`, role: 'img',
      'aria-label': `Recorded ${network.role} network with ${nodes.length} nodes and ${edges.length} edges`});
    const lines = make('g', {});
    edges.forEach((edge, index) => {
      const src = nodeById.get(String(edge.source)), dst = nodeById.get(String(edge.target));
      if (!src || !dst) return; // Do not invent unresolved endpoints.
      const line = make('line', {x1: src.x + 155, y1: src.y + 12,
        x2: dst.x, y2: dst.y + 12,
        class: pathEdges.has(index) ? 'qi-network-edge qi-path-edge' : 'qi-network-edge'});
      const tooltip = make('title', {});
      tooltip.textContent = `${edge.source} → ${edge.target} · ${edge.relationship || 'recorded'} · ${JSON.stringify(edge)}`;
      line.appendChild(tooltip);
      lines.appendChild(line);
    });
    svg.appendChild(lines);
    kinds.forEach(kind => {
      const x = 20 + kinds.indexOf(kind) * 215;
      const heading = make('text', {x, y: 24, class: 'qi-network-heading'});
      heading.textContent = kind;
      svg.appendChild(heading);
      buckets.get(kind).forEach(node => {
        const coords = nodeById.get(String(node.id));
        const group = make('g', {class: `qi-network-node${pathNodes.has(String(node.id)) ? ' qi-path-node' : ''}${changedNodes.has(String(node.id)) ? ' qi-value-changed' : ''}`, tabindex: 0, role: 'button',
          'aria-label': `Inspect ${node.id}`});
        group.appendChild(make('rect', {x: coords.x, y: coords.y, width: 155, height: 25, rx: 4}));
        const text = make('text', {x: coords.x + 5, y: coords.y + 16});
        const title = make('title', {});
        title.textContent = String(node.id);
        text.textContent = String(node.id).slice(0, 22);
        group.append(text, title);
        group.addEventListener('click', () => onSelect(node));
        group.addEventListener('keydown', event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault(); onSelect(node);
          }
        });
        svg.appendChild(group);
      });
    });
    scrolling.appendChild(svg);
    holder.appendChild(scrolling);
  }

  // P5-04: PAH provides read-only Quality Impact rows; PAH_Shared owns
  // filtering, sorting, pagination, rendering and CSV/PNG/SVG/TeX exports.
  let qiSharedTableIndex = 0;
  function qiTable(holder, headers, records) {
    const host = qiElement('div', null, 'qi-table-scroll');
    holder.appendChild(host);
    const n = ++qiSharedTableIndex;
    const columnIds = headers.map((_,i)=>`column-${i}`);
    const columns = headers.map((title,i)=>{
      const numeric = records.length > 0 && records.every(row=>{
        const v=row[i]; return v==null || (typeof v==='number' && Number.isFinite(v));
      });
      return {id:columnIds[i],title:String(title),kind:numeric?'number':'text'};
    });
    const rows = records.map((values,index)=>({id:`row-${index}`,
      values:Object.fromEntries(values.map((value,i)=>{
        const typed=columns[i].kind==='number'?(value??null):String(value??'—');
        return [columnIds[i],typed];
      })),
      display_values:Object.fromEntries(values.map((value,i)=>[columnIds[i],String(value??'—')]))
    }));
    const snapshot={schema_version:'1.0',data_scope:'complete',
      source:{owner:'PAH',artifact_id:`quality-impact/table-${n}`,revision:'selected-read-only-analysis'},
      columns,rows,view:{page:{index:0,size:50}},capabilities:{export:true}};
    import('/pah-shared/table_component.mjs').then(({mountTable})=>{
      if(!host.isConnected)return;
      mountTable(host,snapshot,{title:String(headers[0]??'Quality impact analysis'),filename:`pah-quality-impact-${n}`});
    }).catch(error=>{host.textContent=`Shared table unavailable: ${error.message}`;});
  }

  function renderQualityImpactPanel(holder) {
    holder.replaceChildren();
    holder.appendChild(qiElement('h2', '4. Quality Impact Analysis'));
    holder.appendChild(qiElement('p', 'Load one verified, immutable concluded Standard or MI-Informed PIQUE model. Inspect its exact recorded network and explicitly source-linked SAT diagnostics. Stage 2 remains unchanged.'));
    const controls = qiElement('div', null, 'qi-controls');
    const model = qiElement('input');
    model.type = 'text';
    model.placeholder = 'Local finalized model ZIP or version directory';
    model.setAttribute('aria-label', 'Concluded model path');
    const findings = qiElement('input');
    findings.type = 'text';
    findings.placeholder = 'Optional local SAT findings.json';
    findings.setAttribute('aria-label', 'SAT findings JSON path');
    const load = qiElement('button', 'Load verified model');
    load.type = 'button';
    const clear = qiElement('button', 'Clear selection');
    clear.type = 'button';
    const message = qiElement('p', 'Choose a finalized model ZIP or version directory.', 'qi-status');
    controls.append(model, findings, load, clear);
    holder.append(controls, message);
    const content = qiElement('section', null, 'qi-results');
    holder.appendChild(content);
    let displayId = 0;
    let selectedScenarioNode = null;

    function renderData(payload) {
      content.replaceChildren();
      if (!payload.selected) {
        message.textContent = payload.diagnostic || 'No finalized model selected. Nothing has been modified.';
        return;
      }
      model.value = payload.model_path || '';
      findings.value = payload.evidence?.source?.path || '';
      message.textContent = `${payload.family} · ${payload.version_id} · SHA256 ${payload.archive_sha256}`;
      content.appendChild(qiElement('p', payload.notice, 'qi-status'));
      const summary = qiElement('div', null, 'qi-summary');
      summary.appendChild(qiElement('strong', 'Verified concluded model · read-only'));
      summary.appendChild(qiElement('span', `Aggregation: ${payload.choice}`));
      summary.appendChild(qiElement('span', `Linked observations: ${payload.evidence.linked_observations}; unmatched: ${payload.evidence.unmatched.length}`));
      content.appendChild(summary);
      const scenario = payload.scenario;
      const scenarioSection = qiElement('section', null, 'qi-scenario');
      scenarioSection.appendChild(qiElement('h3', 'Temporary diagnostic evidence scenario'));
      scenarioSection.appendChild(qiElement('p', scenario.warning, 'qi-status'));
      scenarioSection.appendChild(qiElement('p', 'SAT-linked record counts are observed evidence, not necessarily native model inputs. No PF/TQI evaluation or population MI update occurs in QI-2.', 'qi-status'));
      const scenarioControls = qiElement('div', null, 'qi-scenario-controls');
      const selector = qiElement('select');
      selector.setAttribute('aria-label', 'Editable diagnostic input');
      const placeholder = qiElement('option', 'Choose a source-linked diagnostic');
      placeholder.value = '';
      selector.appendChild(placeholder);
      scenario.rows.forEach(row => {
        const option = qiElement('option', `${row.node_id} (${row.unit}: ${row.baseline_value})`);
        option.value = row.node_id;
        selector.appendChild(option);
      });
      if (selectedScenarioNode && scenario.rows.some(row => row.node_id === selectedScenarioNode)) {
        selector.value = selectedScenarioNode;
      }
      const newCount = qiElement('input');
      newCount.type = 'number'; newCount.min = '0'; newCount.max = '1000000000'; newCount.step = '1';
      newCount.setAttribute('aria-label', 'Hypothetical SAT observation count');
      const applyScenario = qiElement('button', 'Set hypothetical count');
      applyScenario.type = 'button';
      const undo = qiElement('button', 'Undo last change');
      undo.type = 'button'; undo.disabled = !scenario.undo_available;
      const reset = qiElement('button', 'Reset scenario');
      reset.type = 'button'; reset.disabled = !scenario.changed_count && !scenario.undo_available;
      const scenarioMessage = qiElement('p', `${scenario.changed_count} altered inputs; revision ${scenario.revision}. Changes live only in this PAH process's in-memory workspace state.`, 'qi-status');
      function fillScenario() {
        selectedScenarioNode = selector.value || null;
        const row = scenario.rows.find(item => item.node_id === selector.value);
        newCount.disabled = !row;
        applyScenario.disabled = !row;
        newCount.value = row ? String(row.scenario_value) : '';
      }
      selector.addEventListener('change', fillScenario);
      fillScenario();
      async function scenarioAction(action, extra = {}) {
        try {
          const result = await api('/api/orchestration/code-analysis/quality-impact/scenario', {
            method: 'POST', body: JSON.stringify({action, expected_revision: scenario.revision, ...extra}),
          });
          ++displayId;
          renderData(result);
        } catch (error) { scenarioMessage.textContent = error.message; }
      }
      applyScenario.addEventListener('click', () => {
        if (!selector.value || !/^\d+$/.test(newCount.value.trim())) {
          scenarioMessage.textContent = 'Enter a nonnegative whole number and choose an observed input.';
          return;
        }
        const value = Number(newCount.value);
        if (!Number.isSafeInteger(value) || value > 1000000000) {
          scenarioMessage.textContent = 'The count is outside the supported range.';
          return;
        }
        scenarioAction('set', {node_id: selector.value, value});
      });
      undo.addEventListener('click', () => scenarioAction('undo'));
      reset.addEventListener('click', () => scenarioAction('reset'));
      scenarioControls.append(selector, newCount, applyScenario, undo, reset);
      scenarioSection.append(scenarioControls, scenarioMessage);
      const scenarioRows = qiElement('details');
      scenarioRows.open = true;
      scenarioRows.appendChild(qiElement('summary', `Observed diagnostic inputs (${scenario.rows.length} explicitly linked)`));
      qiTable(scenarioRows, ['Diagnostic node', 'Baseline', 'Hypothetical', 'Δ', 'Unit', 'Source IDs', 'Mapped measures', 'Evidence SHA256'],
        scenario.rows.map(row => [row.node_id, row.baseline_value, row.scenario_value, row.delta,
          row.unit, row.diagnostic_ids.join(', '), row.measure_ids.join(', ') || 'Not mapped', row.evidence_sha256]));
      scenarioSection.appendChild(scenarioRows);
      const history = qiElement('details');
      history.appendChild(qiElement('summary', `Scenario audit trail (${scenario.history.length} reversible events)`));
      qiTable(history, ['Revision', 'Action', 'Node', 'Old', 'New', 'Recorded at'],
        scenario.history.map(event => [event.revision, event.action, event.node_id,
          event.old_value, event.new_value, event.recorded_at]));
      scenarioSection.appendChild(history);
      if (!payload.scenarios_enabled) {
        scenarioMessage.textContent = 'No explicitly matched SAT diagnostic input is available. Provide matching SAT JSON evidence to enable QI-2.';
      }
      content.appendChild(scenarioSection);
      const forward = payload.forward_evaluation || {};
      const forwardSection = qiElement('section', null, 'qi-scenario');
      forwardSection.appendChild(qiElement('h3', 'Standard PIQUE native forward evaluation (QI-3)'));
      if (payload.family === 'standard_pique') {
        const description = qiElement('p', 'This requires a complete native diagnostic JSON mapping bound to this model and evidence SHA256. An observed SAT count is NOT automatically a model-native diagnostic input. All output evaluations use the concluded pyPIQUE evaluators.', 'qi-status');
        forwardSection.appendChild(description);
        const forwardControls = qiElement('div', null, 'qi-scenario-controls');
        const nativeMapping = qiElement('input');
        nativeMapping.type = 'text';
        nativeMapping.placeholder = 'Local native diagnostic mapping.json';
        nativeMapping.setAttribute('aria-label', 'Explicit native diagnostic input mapping path');
        nativeMapping.value = forward.mapping_path || '';
        const bind = qiElement('button', 'Bind verified native inputs');
        bind.type = 'button';
        const unbind = qiElement('button', 'Clear native input mapping');
        unbind.type = 'button';
        const status = qiElement('p', `Native evaluation: ${forward.status || 'not configured'} — ${forward.reason || forward.note || ''}`, 'qi-status');
        bind.addEventListener('click', async () => {
          try {
            const result = await api('/api/orchestration/code-analysis/quality-impact/forward/inputs', {
              method: 'POST', body: JSON.stringify({path: nativeMapping.value}),
            });
            ++displayId;
            renderData(result);
          } catch (error) { status.textContent = error.message; }
        });
        unbind.addEventListener('click', async () => {
          try {
            const result = await api('/api/orchestration/code-analysis/quality-impact/forward/clear', {
              method: 'POST', body: '{}',
            });
            ++displayId;
            renderData(result);
          } catch (error) { status.textContent = error.message; }
        });
        forwardControls.append(nativeMapping, bind, unbind);
        forwardSection.append(forwardControls, status);
        function nativeTable(caption, record) {
          if (!record) return;
          const details = qiElement('details');
          details.open = caption === 'Baseline';
          details.appendChild(qiElement('summary', `${caption} — concluded native QualityModel evaluation`));
          const entries = Object.entries(record.node_values || {}).flatMap(([kind, nodes]) =>
            Object.entries(nodes).map(([name, value]) => [kind, name, value]));
          qiTable(details, ['Layer', 'Node', 'Native value'], entries);
          forwardSection.appendChild(details);
        }
        nativeTable('Baseline', forward.baseline);
        nativeTable('Hypothetical scenario', forward.scenario);
        if (forward.native_input_transformations?.length) {
          const conversion = qiElement('details');
          conversion.appendChild(qiElement('summary', 'Explicit hypothetical input conversions (not learned relationships)'));
          qiTable(conversion, ['Diagnostic', 'Count Δ', 'Declared native units/finding', 'Baseline native value', 'Scenario native value', 'Provenance'],
            forward.native_input_transformations.map(row => [row.diagnostic_id, row.observed_count_delta,
              row.declared_native_units_per_finding, row.baseline_native_value,
              row.hypothetical_native_value, row.provenance]));
          forwardSection.appendChild(conversion);
        }
      } else {
        forwardSection.appendChild(qiElement('p', forward.reason || 'MI uses a separate inference contract (QI-5).', 'qi-status'));
      }
      content.appendChild(forwardSection);
      if (payload.family === 'mi_informed_pique') {
        const mi = payload.mi_handoff || {};
        const miSection = qiElement('section', null, 'qi-scenario');
        miSection.appendChild(qiElement('h3', 'MI inference provider handoff (QI-5)'));
        miSection.appendChild(qiElement('p',
          'This is an evidence-to-provider request contract, NOT an inference execution. A changed SAT count is not a changed population distribution, PMI, PF or TQI.', 'qi-status'));
        const miControls = qiElement('div', null, 'qi-scenario-controls');
        const adapterPath = qiElement('input');
        adapterPath.type = 'text';
        adapterPath.placeholder = 'Local MI provider/feature adapter JSON';
        adapterPath.setAttribute('aria-label', 'MI provider and feature adapter JSON path');
        const bindAdapter = qiElement('button', 'Bind MI provider mapping');
        bindAdapter.type = 'button';
        const clearAdapter = qiElement('button', 'Clear MI mapping');
        clearAdapter.type = 'button';
        const prepare = qiElement('button', 'Export unexecuted MI request');
        prepare.type = 'button';
        prepare.disabled = mi.status !== 'ready_to_prepare';
        const miStatus = qiElement('p',
          `${mi.status || 'needs_adapter'} · ${mi.reason || ''}. Provider identity is declared, not connected or authenticated.`, 'qi-status');
        bindAdapter.addEventListener('click', async () => {
          try {
            const result = await api('/api/orchestration/code-analysis/quality-impact/mi/adapter', {
              method: 'POST', body: JSON.stringify({path: adapterPath.value}),
            });
            ++displayId; renderData(result);
          } catch (error) { miStatus.textContent = error.message; }
        });
        clearAdapter.addEventListener('click', async () => {
          try {
            const result = await api('/api/orchestration/code-analysis/quality-impact/mi/clear', {
              method: 'POST', body: '{}',
            });
            ++displayId; renderData(result);
          } catch (error) { miStatus.textContent = error.message; }
        });
        prepare.addEventListener('click', async () => {
          try {
            const result = await api('/api/orchestration/code-analysis/quality-impact/mi/prepare', {
              method: 'POST', body: JSON.stringify({expected_revision: scenario.revision}),
            });
            const envelope = result.request;
            const blob = new Blob([JSON.stringify(envelope, null, 2) + '\n'], {type: 'application/json'});
            const url = URL.createObjectURL(blob);
            const link = document.createElement('a');
            link.href = url;
            link.download = `mi-inference-request-${scenario.revision}-${envelope.request_sha256.slice(0, 12)}.json`;
            document.body.appendChild(link);
            link.click(); link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
            miStatus.textContent = 'An unexecuted, fingerprint-bound request was offered for local download. No provider was invoked and no new MI statistics were computed.';
          } catch (error) { miStatus.textContent = error.message; }
        });
        miControls.append(adapterPath, bindAdapter, clearAdapter, prepare);
        miSection.append(miControls, miStatus);
        if (mi.provider) {
          miSection.appendChild(qiElement('p',
            `Declared provider: ${mi.provider.id} (${mi.provider.version}); capability: ${mi.provider.capability}; mapped inputs: ${mi.mapped_inputs}.`, 'qi-status'));
        }
        miSection.appendChild(qiElement('p',
          `Unmapped changed features: ${(mi.unmapped_changed_inputs || []).join(', ') || 'none'}. Statistical reestimation begins only in the later MI-U provider implementation.`, 'qi-status'));
        content.appendChild(miSection);
      }
      const comparison = payload.comparison || {};
      const comparisonSection = qiElement('section', null, 'qi-scenario');
      comparisonSection.appendChild(qiElement('h3', 'Result comparison & recorded network paths (QI-4)'));
      comparisonSection.appendChild(qiElement('p',
        'Observed SAT counts and native Standard PIQUE outputs use distinct units. Highlighted edges indicate recorded structural reachability, not causal influence. MI information statistics are not reestimated here.', 'qi-status'));
      const comparisonControls = qiElement('div', null, 'qi-compare-controls');
      const checkpointLabel = qiElement('input');
      checkpointLabel.type = 'text'; checkpointLabel.maxLength = 64;
      checkpointLabel.value = `Scenario revision ${scenario.revision}`;
      checkpointLabel.setAttribute('aria-label', 'Temporary checkpoint label');
      const capture = qiElement('button', 'Capture in-memory checkpoint');
      capture.type = 'button';
      const against = qiElement('select');
      against.setAttribute('aria-label', 'Compare current scenario against');
      const baseOption = qiElement('option', 'Observed / native baseline');
      baseOption.value = 'baseline'; against.appendChild(baseOption);
      (payload.comparison_checkpoints || []).forEach(item => {
        const opt = qiElement('option', `${item.label} (revision ${item.revision})`);
        opt.value = item.id; against.appendChild(opt);
      });
      against.value = comparison.reference_id || 'baseline';
      const compareButton = qiElement('button', 'Compare');
      compareButton.type = 'button';
      const removeCheckpoint = qiElement('button', 'Remove checkpoint');
      removeCheckpoint.type = 'button';
      removeCheckpoint.disabled = against.value === 'baseline';
      against.addEventListener('change', () => {
        removeCheckpoint.disabled = against.value === 'baseline';
      });
      const exportButton = qiElement('button', 'Export explicit JSON report');
      exportButton.type = 'button';
      const compareStatus = qiElement('p',
        `Compared with: ${comparison.reference_label || 'baseline'} · ${comparison.status || 'unavailable'}. Checkpoints live only in memory; exports require a deliberate click.`, 'qi-status');
      async function compareAction(action, extra = {}) {
        try {
          const result = await api('/api/orchestration/code-analysis/quality-impact/comparison', {
            method: 'POST', body: JSON.stringify({action, expected_revision: scenario.revision, ...extra}),
          });
          ++displayId;
          renderData(result);
        } catch (error) { compareStatus.textContent = error.message; }
      }
      capture.addEventListener('click', () => compareAction('capture', {label: checkpointLabel.value}));
      compareButton.addEventListener('click', () => compareAction('select', {checkpoint_id: against.value}));
      removeCheckpoint.addEventListener('click', () => {
        if (against.value !== 'baseline') compareAction('remove', {checkpoint_id: against.value});
      });
      exportButton.addEventListener('click', async () => {
        try {
          const response = await api('/api/orchestration/code-analysis/quality-impact/export', {
            method: 'POST', body: JSON.stringify({expected_revision: scenario.revision}),
          });
          const blob = new Blob([JSON.stringify(response.report, null, 2) + '\n'], {type: 'application/json'});
          const url = URL.createObjectURL(blob);
          const link = document.createElement('a');
          link.href = url;
          link.download = `quality-impact-${scenario.revision}-${String(payload.version_id).replace(/[^a-zA-Z0-9_-]/g, '_')}.json`;
          document.body.appendChild(link);
          link.click(); link.remove();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
          compareStatus.textContent = 'Report generated from verified sources and offered as a local download; no source files changed.';
        } catch (error) { compareStatus.textContent = error.message; }
      });
      comparisonControls.append(checkpointLabel, capture, against, compareButton, removeCheckpoint, exportButton);
      comparisonSection.append(comparisonControls, compareStatus);
      const observations = qiElement('details'); observations.open = true;
      observations.appendChild(qiElement('summary', 'SAT observation counts — comparison reference / scenario / Δ'));
      qiTable(observations, ['Input node', 'Reference count', 'Hypothetical count', 'Count Δ', 'Unit'],
        (comparison.observations || []).map(row => [row.node_id, row.baseline, row.scenario, row.delta, row.unit]));
      comparisonSection.appendChild(observations);
      const native = qiElement('details'); native.open = true;
      native.appendChild(qiElement('summary',
        `Native Standard values — comparison reference / scenario / Δ (${(comparison.native_values || []).length} nodes)`));
      native.appendChild(qiElement('p', comparison.native_note || 'No native values available.', 'qi-status'));
      qiTable(native, ['Layer', 'Node', 'Reference', 'Scenario', 'Native Δ', 'Unit'],
        (comparison.native_values || []).map(row => [row.kind, row.node_id,
          row.baseline, row.scenario, row.delta, row.unit]));
      comparisonSection.appendChild(native);
      const paths = comparison.network_highlights || {};
      comparisonSection.appendChild(qiElement('p',
        `${(paths.source_nodes || []).length} changed observed inputs; ${(paths.reachable_nodes || []).length} reachable recorded nodes; ${(paths.native_changed_nodes || []).length} nodes changed in native evaluation. ${paths.meaning || ''}`, 'qi-status'));
      content.appendChild(comparisonSection);
      const networkLabel = qiElement('label', 'Recorded network: ');
      const which = qiElement('select');
      [['primary', payload.network.role], ...(payload.probabilistic_backing
        ? [['backing', 'Separate learned probabilistic backing']] : [])].forEach(([key, label]) => {
        const opt = qiElement('option', label);
        opt.value = key;
        which.appendChild(opt);
      });
      networkLabel.appendChild(which);
      content.appendChild(networkLabel);
      const networkPane = qiElement('div', null, 'qi-network-pane');
      content.appendChild(networkPane);
      function drawNetwork() {
        networkPane.replaceChildren();
        const network = which.value === 'backing' ? payload.probabilistic_backing : payload.network;
        networkPane.appendChild(qiElement('p', `${network.semantics}. ${network.nodes.length} recorded nodes, ${network.edges.length} recorded links.`));
        const inspector = qiElement('pre', 'Select a node to inspect its recorded properties and explicitly matched findings.', 'qi-inspector');
        const inspect = node => {
          const observations = which.value === 'primary' ? (payload.evidence.linked[node.id] || []) : [];
          inspector.textContent = JSON.stringify({node, matched_findings: observations,
            hypothetical_observation: scenario.rows.find(row => row.node_id === node.id) || null}, null, 2);
          if (which.value === 'primary' && scenario.rows.some(row => row.node_id === node.id)) {
            selector.value = node.id;
            fillScenario();
          }
        };
        qiGraph(networkPane, network, inspect, which.value === 'primary' ? (comparison.network_highlights || {}) : {});
        networkPane.appendChild(inspector);
        const nodeDetails = qiElement('details');
        nodeDetails.appendChild(qiElement('summary', `All ${network.nodes.length} nodes (exact IDs and kinds)`));
        qiTable(nodeDetails, ['Node', 'Kind', 'Source-linked SAT findings'], network.nodes.map(n => [
          n.id, n.kind || '—', which.value === 'primary' ? (payload.evidence.linked[n.id] || []).length : 'separate backing',
        ]));
        const edgeDetails = qiElement('details');
        edgeDetails.appendChild(qiElement('summary', `All ${network.edges.length} recorded links (no inferred links)`));
        qiTable(edgeDetails, ['Source', 'Target', 'Relationship', 'Recorded fields'], network.edges.map(e => [
          e.source, e.target, e.relationship || '—', JSON.stringify(e),
        ]));
        networkPane.append(nodeDetails, edgeDetails);
      }
      which.addEventListener('change', drawNetwork);
      drawNetwork();
      const evidenceSection = qiElement('details');
      evidenceSection.appendChild(qiElement('summary', `Source-linked diagnostic evidence (${payload.evidence.linked_observations} links, ${payload.evidence.unmatched.length} unmatched)`));
      evidenceSection.appendChild(qiElement('p', payload.evidence.note));
      qiTable(evidenceSection, ['Diagnostic', 'File', 'Line', 'Provider', 'Message'],
        Object.values(payload.evidence.linked).flat().concat(payload.evidence.unmatched).map(row => [
          row.diagnostic_id, row.file_path, row.line, row.provider, row.message,
        ]));
      content.appendChild(evidenceSection);
      const acceptance = qiElement('details');
      acceptance.appendChild(qiElement('summary', 'Historical reference vs concluded acceptance (not a hypothetical scenario)'));
      acceptance.appendChild(qiElement('p', `Recorded unit: ${payload.acceptance.unit}`));
      qiTable(acceptance, ['PF / TQI', 'Reference', 'Concluded', 'Recorded Δ'],
        (payload.acceptance.rows || []).map(row => [row.name, row.reference, row.concluded, row.delta]));
      content.appendChild(acceptance);
    }

    async function loadSnapshot() {
      const requestId = ++displayId;
      try {
        const result = await api('/api/orchestration/code-analysis/quality-impact');
        if (requestId === displayId && state.codeAnalysisLab.selectedStep === 'mi_informed_analysis') renderData(result);
      } catch (error) {
        if (requestId === displayId) message.textContent = error.message;
      }
    }
    load.addEventListener('click', async () => {
      try {
        const result = await api('/api/orchestration/code-analysis/quality-impact/select', {
          method: 'POST', body: JSON.stringify({path: model.value, findings_path: findings.value || null}),
        });
        ++displayId;
        renderData(result);
      } catch (error) { message.textContent = error.message; }
    });
    clear.addEventListener('click', async () => {
      try {
        const result = await api('/api/orchestration/code-analysis/quality-impact/clear', {
          method: 'POST', body: '{}',
        });
        ++displayId;
        model.value = ''; findings.value = '';
        renderData(result);
      } catch (error) { message.textContent = error.message; }
    });
    loadSnapshot();
  }

  function renderCodeAnalysisStepDetail(stepId) {
    const holder = $('codeAnalysisStepDetail');
    const step = codeAnalysisStep(stepId);
    if (!holder || !step) return;
    holder.replaceChildren();

    if (stepId === 'mi_informed_analysis') {
      renderQualityImpactPanel(holder);
      return;
    }
    const title = document.createElement('h2');
    title.textContent = step.label;
    const description = document.createElement('p');
    description.textContent = step.description || '';
    const banner = document.createElement('div');
    banner.className = `lab-step-banner ${step.state}`;

    if (step.state === 'complete') banner.textContent = 'Complete — expected output artifacts are registered with PAH.';
    else if (step.state === 'ready') banner.textContent = 'Ready — the provider is registered and required input artifacts are available.';
    else if (step.state === 'stale') banner.textContent = `Stale — ${step.blocking_reason || 'the registered output belongs to a different input lineage. Re-run this stage.'}`;
    else if (step.state === 'blocked') banner.textContent = `Blocked — ${step.blocking_reason || 'one or more required cross-module artifacts have not been registered yet.'}`;
    else if (step.state === 'missing_provider') banner.textContent = `Blocked — ${step.provider_module || 'a required provider'} is not registered with PAH.`;
    else if (step.state === 'missing_capability') banner.textContent = 'Blocked — the registered provider does not advertise the required capability.';
    else if (step.state === 'ambiguous') banner.textContent = 'Provider choice required — more than one module advertises this capability.';
    else banner.textContent = labStateLabels[step.state] || step.state;

    holder.append(title, description, banner);

    const grid = document.createElement('div');
    grid.className = 'lab-detail-grid';

    const providerSection = document.createElement('div');
    providerSection.className = 'lab-detail-section';
    const providerHeading = document.createElement('h3');
    providerHeading.textContent = 'Provider';
    providerSection.appendChild(providerHeading);
    const provider = step.resolution?.provider;
    let bundleDiscovery = null;
    if (provider) {
      appendLabContractRow(providerSection, 'Module', provider.display_name || provider.module_id);
      appendLabContractRow(providerSection, 'Capability', step.capability);
      if (provider.version) appendLabContractRow(providerSection, 'Version', provider.version);
      const runtime = provider.runtime || null;
      if (runtime) {
        appendLabContractRow(
          providerSection,
          'Runtime',
          runtime.running ? 'Running' : (runtime.launchable ? 'Ready' : 'Unavailable'),
        );
        if (runtime.message) appendLabContractRow(providerSection, 'Runtime note', runtime.message);
        const discovery = runtime.metadata?.handoff?.artifact_discovery || null;
        bundleDiscovery = discovery;
        if (discovery?.message) appendLabContractRow(providerSection, 'Artifact discovery', discovery.message);
        if (step.step_id === 'representation_analysis' && discovery?.bundles_found) {
          appendLabContractRow(providerSection, 'Current-compatible bundles', String(discovery.matching_current_input || 0));
          appendLabContractRow(providerSection, 'Historical-compatible bundles', String(discovery.matching_historical_input || 0));
          appendLabContractRow(providerSection, 'Unmatched bundles', String(discovery.unmatched_input || 0));
          if (discovery.invalid_bundles) appendLabContractRow(providerSection, 'Invalid bundles', String(discovery.invalid_bundles));

          const details = document.createElement('details');
          details.className = 'lab-bundle-compatibility';
          const summary = document.createElement('summary');
          summary.textContent = `Show ${discovery.bundles_found} discovered bundle${discovery.bundles_found === 1 ? '' : 's'} and compatibility`;
          details.appendChild(summary);
          const wrap = document.createElement('div');
          wrap.style.overflowX = 'auto';
          wrap.style.marginTop = '8px';
          const table = document.createElement('table');
          table.className = 'pah-data-table';
          const head = document.createElement('thead');
          const headRow = document.createElement('tr');
          for (const label of ['Trial', 'Compatibility', 'Matching feature_dataset', 'Source fingerprint', 'Use']) {
            const th = document.createElement('th');
            th.textContent = label;
            headRow.appendChild(th);
          }
          head.appendChild(headRow);
          table.appendChild(head);
          const body = document.createElement('tbody');
          for (const bundle of discovery.bundles || []) {
            const row = document.createElement('tr');
            const identity = bundle.trial_identity || {};
            const trialBits = [
              identity.dataset,
              identity.generation_condition_label || (identity.augmentation_ratio !== undefined ? `aug ${identity.augmentation_ratio}` : null),
              identity.rbm_type,
              identity.training_method,
              identity.trial !== undefined ? `trial ${identity.trial}` : null,
            ].filter(Boolean);
            const trialCell = document.createElement('td');
            trialCell.textContent = trialBits.join(' · ') || bundle.path || 'RepresentationBundle';
            trialCell.title = bundle.path || '';
            row.appendChild(trialCell);

            const compatibilityCell = document.createElement('td');
            const compatibility = bundle.compatibility || 'unknown';
            compatibilityCell.textContent = compatibility === 'current'
              ? 'CURRENT — usable now'
              : compatibility === 'historical'
                ? 'HISTORICAL — usable with matching snapshot'
                : compatibility === 'invalid'
                  ? 'INVALID'
                  : 'UNMATCHED — not usable with registered datasets';
            row.appendChild(compatibilityCell);

            const matchCell = document.createElement('td');
            const matches = bundle.matching_feature_dataset_artifact_ids || [];
            matchCell.textContent = compatibility === 'current'
              ? (discovery.selected_feature_dataset_artifact_id || 'Current (automatic)')
              : (matches.length ? matches.join(', ') : '—');
            row.appendChild(matchCell);

            const fingerprintCell = document.createElement('td');
            const fingerprint = bundle.source_sha256 || '';
            fingerprintCell.textContent = fingerprint ? `${fingerprint.slice(0, 12)}…` : 'unrecorded';
            fingerprintCell.title = fingerprint;
            row.appendChild(fingerprintCell);

            const actionCell = document.createElement('td');
            const representationInput = (step.requirements || []).find(item => item.kind === 'representation');
            const selectedPath = representationInput?.selected?.location || '';
            if (selectedPath && selectedPath === (bundle.path || '')) {
              const selected = document.createElement('strong');
              selected.textContent = 'Selected';
              actionCell.appendChild(selected);
            } else if (compatibility === 'current') {
              const use = document.createElement('button');
              use.type = 'button';
              use.textContent = 'Use bundle';
              use.addEventListener('click', async () => {
                try {
                  await api('/api/orchestration/code-analysis/steps/representation_analysis/bundles/select', {
                    method: 'POST',
                    body: JSON.stringify({path: bundle.path}),
                  });
                  await refreshCodeAnalysisLab();
                  toast('Selected exported RepresentationBundle. Existing HSQA analysis will be reused when available.');
                } catch (error) {
                  toast(error.message, true);
                  await refreshCodeAnalysisLab();
                }
              });
              actionCell.appendChild(use);
            } else {
              const note = document.createElement('small');
              note.textContent = compatibility === 'historical'
                ? 'Select its matching feature_dataset first'
                : 'Not compatible';
              actionCell.appendChild(note);
            }
            row.appendChild(actionCell);
            body.appendChild(row);
          }
          table.appendChild(body);
          wrap.appendChild(table);
          details.appendChild(wrap);
          providerSection.appendChild(details);

          const representationInput = (step.requirements || []).find(item => item.kind === 'representation');
          if (representationInput?.selected) {
            const selectedActions = document.createElement('div');
            selectedActions.className = 'lab-provider-actions';
            const selectedNote = document.createElement('small');
            selectedNote.textContent = 'Using the selected exported bundle; completed HSQA analysis can be registered without rerunning it.';
            const clear = document.createElement('button');
            clear.type = 'button';
            clear.textContent = 'Clear bundle selection';
            clear.addEventListener('click', async () => {
              try {
                await api('/api/orchestration/code-analysis/steps/representation_analysis/inputs/representation/select', {
                  method: 'POST',
                  body: JSON.stringify({artifact_id: null}),
                });
                await refreshCodeAnalysisLab();
                toast('Exported bundle selection cleared.');
              } catch (error) {
                toast(error.message, true);
              }
            });
            selectedActions.append(selectedNote, clear);
            providerSection.appendChild(selectedActions);
          }
        }
      }
      const stepLaunchable = runtime?.launchable && ['ready', 'stale', 'complete'].includes(step.state);
      if (stepLaunchable) {
        const actions = document.createElement('div');
        actions.className = 'lab-provider-actions';
        const open = document.createElement('button');
        open.type = 'button';
        const focusedMi = step.step_id === 'mi_informed_analysis';
        open.textContent = focusedMi ? 'Open MI Analysis' : step.step_id === 'repository_analysis' ? 'Open Code Analyzer' : 'Open Provider';
        open.addEventListener('click', () => launchCodeAnalysisStep(step.step_id, {detached: focusedMi}).catch(error => toast(error.message, true)));
        const detach = document.createElement('button');
        detach.type = 'button';
        detach.textContent = focusedMi ? 'Open full pyPIQUE' : 'Open Detached';
        detach.addEventListener('click', async () => {
          if (detach.disabled) return;
          detach.disabled = true;
          try {
            await launchCodeAnalysisStep(step.step_id, focusedMi
              ? {detached: true, fullWorkspace: true}
              : {detached: true});
          } catch (error) { toast(error.message, true); }
          finally { detach.disabled = false; }
        });
        actions.append(open, detach);
        providerSection.appendChild(actions);
      }
    } else {
      appendLabContractRow(providerSection, 'Expected module', step.provider_module || 'Capability provider');
      appendLabContractRow(providerSection, 'Capability', step.capability);
    }

    const inputs = document.createElement('div');
    inputs.className = 'lab-detail-section';
    const inputsHeading = document.createElement('h3');
    inputsHeading.textContent = 'Required artifacts';
    inputs.appendChild(inputsHeading);
    const inputAlternatives = step.input_alternatives || [];
    if (inputAlternatives.length) {
      const selectedAlternative = step.selected_alternative_kind || null;
      appendLabContractRow(
        inputs,
        'Input source',
        selectedAlternative ? `${selectedAlternative} selected` : 'choose one of the alternatives below',
      );
      for (const alternative of inputAlternatives) {
        const selected = alternative.kind === selectedAlternative && alternative.selected;
        appendLabContractRow(
          inputs,
          `Alternative · ${alternative.expected || alternative.kind}`,
          selected ? 'ACTIVE' : (alternative.selected ? 'available' : 'not available'),
        );
      }
    }
    if (!(step.requirements || []).length && !inputAlternatives.length) {
      appendLabContractRow(inputs, 'Inputs', 'No cross-module artifact required');
    } else {
      for (const requirement of step.requirements || []) {
        const suffix = requirement.optional
          ? (requirement.selected ? `optional · ${requirement.selection_mode}` : 'optional')
          : (requirement.satisfied ? `available · ${requirement.selection_mode}` : 'missing');
        appendLabContractRow(inputs, requirement.expected || requirement.kind, suffix);

        if (step.step_id === 'representation_analysis' && requirement.kind === 'representation') {
          const hint = document.createElement('small');
          hint.textContent = requirement.selected
            ? 'Selected from the compatible exported bundles shown above.'
            : 'Optional: choose a compatible exported bundle above to reuse completed HSQA analysis, or open HSQA_DBN to create/run a representation.';
          inputs.appendChild(hint);
          continue;
        }

        const history = requirement.history || [];
        const selectable = history.filter(item => item.selectable);
        if (selectable.length || requirement.selection_mode === 'pinned') {
          const chooser = document.createElement('label');
          chooser.className = 'lab-artifact-choice';
          const caption = document.createElement('span');
          caption.textContent = `${requirement.kind} input`;
          const select = document.createElement('select');
          const current = document.createElement('option');
          current.value = '';
          const currentMatches = requirement.kind === 'feature_dataset'
            ? Number(bundleDiscovery?.matching_current_input || 0)
            : 0;
          current.textContent = requirement.kind === 'feature_dataset' && bundleDiscovery
            ? `Current (automatic) · ${currentMatches} matching bundle${currentMatches === 1 ? '' : 's'}`
            : 'Current (automatic)';
          select.appendChild(current);
          for (const artifact of history) {
            const option = document.createElement('option');
            option.value = artifact.artifact_id;
            const stamp = artifact.created_at ? new Date(artifact.created_at).toLocaleString() : 'unknown time';
            const status = artifact.metadata?.superseded ? 'historical' : 'latest snapshot';
            const branches = artifact.dependents ? ` · ${artifact.dependents} descendant${artifact.dependents === 1 ? '' : 's'}` : '';
            const bundleMatches = requirement.kind === 'feature_dataset'
              ? Number(bundleDiscovery?.history_match_counts?.[artifact.artifact_id] || 0)
              : 0;
            const compatible = bundleMatches
              ? ` · ${bundleMatches} matching bundle${bundleMatches === 1 ? '' : 's'}`
              : '';
            option.textContent = `${stamp} · ${status}${branches}${compatible} · ${artifact.artifact_id}`;
            option.disabled = !artifact.selectable;
            select.appendChild(option);
          }
          select.value = requirement.selection_mode === 'pinned' ? (requirement.selected_artifact_id || '') : '';
          select.addEventListener('change', async () => {
            try {
              await api(`/api/orchestration/code-analysis/steps/${encodeURIComponent(step.step_id)}/inputs/${encodeURIComponent(requirement.kind)}/select`, {
                method: 'POST',
                body: JSON.stringify({artifact_id: select.value || null}),
              });
              await refreshCodeAnalysisLab();
              toast(select.value ? `Pinned ${requirement.kind} to historical artifact.` : `${requirement.kind} restored to current selection.`);
            } catch (error) {
              toast(error.message, true);
              await refreshCodeAnalysisLab();
            }
          });
          const note = document.createElement('small');
          const selectedBundleMatches = requirement.kind === 'feature_dataset' && requirement.selection_mode === 'pinned'
            ? Number(bundleDiscovery?.history_match_counts?.[requirement.selected_artifact_id] || 0)
            : 0;
          note.textContent = requirement.selection_mode === 'pinned'
            ? `Pinned branch: downstream outputs must descend from this artifact.${selectedBundleMatches ? ` ${selectedBundleMatches} discovered RepresentationBundle${selectedBundleMatches === 1 ? '' : 's'} match this snapshot.` : ''}`
            : (requirement.kind === 'feature_dataset' && bundleDiscovery?.matching_current_input === 0 && bundleDiscovery?.matching_historical_input
              ? 'No discovered bundle matches Current. Choose a preserved snapshot labeled with matching bundles, or rerun HSQA using Current.'
              : 'Choose a preserved snapshot to branch from earlier results.');
          chooser.append(caption, select, note);
          inputs.appendChild(chooser);
        }
      }
    }

    const outputs = document.createElement('div');
    outputs.className = 'lab-detail-section';
    const outputsHeading = document.createElement('h3');
    outputsHeading.textContent = 'Expected outputs';
    outputs.appendChild(outputsHeading);
    if (!(step.outputs || []).length) appendLabContractRow(outputs, 'Outputs', 'None declared');
    for (const output of step.outputs || []) {
      const invalid = output.invalid_artifacts || [];
      let status = output.available ? 'registered' : 'not registered';
      if (!output.available && invalid.length) status = `registered but invalid (${invalid.length})`;
      else if (!output.available && (output.stale_artifacts || []).length) status = `stale (${output.stale_artifacts.length})`;
      const historyCount = (output.history || []).length;
      if (historyCount) status += ` · history ${historyCount}`;
      appendLabContractRow(outputs, output.kind, status);
      if (!output.available && invalid.length) {
        const errors = invalid[0]?.validation_errors || [];
        if (errors.length) appendLabContractRow(outputs, `${output.kind} diagnostic`, errors[0]);
      }
    }

    const registry = document.createElement('div');
    registry.className = 'lab-detail-section';
    const registryHeading = document.createElement('h3');
    registryHeading.textContent = 'Registered artifacts';
    registry.appendChild(registryHeading);
    const summary = state.codeAnalysisLab.snapshot?.artifact_registry?.summary || {};
    appendLabContractRow(registry, 'Total records', String(summary.total || 0));
    appendLabContractRow(registry, 'Current aliases', String(summary.current || 0));
    appendLabContractRow(registry, 'Historical snapshots', String(summary.history || 0));
    const byProducer = summary.by_producer || {};
    for (const [producer, count] of Object.entries(byProducer)) {
      appendLabContractRow(registry, producer, String(count));
    }

    grid.append(providerSection, inputs, outputs, registry);
    holder.appendChild(grid);
  }

  function renderCodeAnalysisLab() {
    const snapshot = state.codeAnalysisLab.snapshot;
    if (!snapshot) return;
    renderCodeAnalysisModuleHealth();
    if (!state.codeAnalysisLab.selectedStep || !codeAnalysisStep(state.codeAnalysisLab.selectedStep)) {
      state.codeAnalysisLab.selectedStep = snapshot.recommended_step || snapshot.workflow?.steps?.[0]?.step_id || null;
    }
    renderCodeAnalysisWorkflowRail();
    if (state.codeAnalysisLab.selectedStep) renderCodeAnalysisStepDetail(state.codeAnalysisLab.selectedStep);
    setCodeAnalysisRailCollapsed(state.codeAnalysisLab.railCollapsed);
  }

  async function refreshCodeAnalysisLab() {
    await ensureCodeAnalysisWorkflowRail();
    const data = await api('/api/orchestration/code-analysis');
    state.codeAnalysisLab.snapshot = data;
    renderCodeAnalysisLab();
    return data;
  }

  async function openCodeAnalysisLab() {
    if (!workspaceModeSelected('code_analysis_lab')) return;
    closeServiceMenus();
    await ensureCodeAnalysisWorkflowRail();
    await setMode('code_analysis_lab');
    await refreshCodeAnalysisLab();
  }

  async function refreshMlLabStatus() {
    const button = $('openMlLab');
    const menuStatus = $('mlLabMenuStatus');
    try {
      const data = await api('/api/orchestration/ml-lab');
      const runtime = data.runtime || {};
      state.mlLab = {
        available: Boolean(runtime.available),
        running: Boolean(runtime.running),
        url: runtime.url || state.mlLab.url || null,
        message: runtime.message || null,
        artifacts: data.artifacts || [],
      };
      if (button) {
        button.disabled = !state.mlLab.available;
        button.title = state.mlLab.available ? 'Open ML Lab' : (state.mlLab.message || 'ML Lab unavailable');
      }
      if (menuStatus) menuStatus.textContent = state.mlLab.running ? 'Running' : (state.mlLab.available ? 'Ready' : 'Unavailable');
      const status = $('mlLabToolStatus');
      if (status) {
        const count = state.mlLab.artifacts.length;
        status.textContent = state.mlLab.available
          ? `${state.mlLab.running ? 'Running' : 'Ready'} · ${count} registered artifact${count === 1 ? '' : 's'}`
          : (state.mlLab.message || 'ML Lab unavailable');
      }
      return data;
    } catch (error) {
      state.mlLab = {...state.mlLab, available: false, running: false, message: error.message};
      if (button) { button.disabled = true; button.title = error.message; }
      if (menuStatus) menuStatus.textContent = 'Unavailable';
      if ($('mlLabToolStatus')) $('mlLabToolStatus').textContent = error.message;
      return null;
    }
  }

  function loadMlLabFrame(url, force = false) {
    const frame = $('mlLabToolFrame');
    if (!frame || !url) return;
    if (!force && frame.dataset.toolUrl === url && frame.src) return;
    const separator = url.includes('?') ? '&' : '?';
    frame.src = `${url}${separator}pah=${Date.now()}`;
    frame.dataset.toolUrl = url;
  }

  async function openMlLab() {
    if (!workspaceModeSelected('ml_lab')) return;
    closeServiceMenus();
    requireWorkspaceModule('ml_lab');
    const status = await refreshMlLabStatus();
    if (!status?.runtime?.available) throw new Error(status?.runtime?.message || 'ML Lab is unavailable.');
    const launch = await api('/api/orchestration/modules/ml_lab/launch', {method: 'POST', body: JSON.stringify({detached: false})});
    if (!launch.url) throw new Error(launch.message || 'ML Lab did not provide a UI URL.');
    state.mlLab.running = true;
    state.mlLab.url = launch.url;
    loadMlLabFrame(launch.url, true);
    await setMode('ml_lab');
    await refreshMlLabStatus();
  }

  async function reloadMlLab() {
    if (!state.mlLab.url) await openMlLab();
    else loadMlLabFrame(state.mlLab.url, true);
  }

  // ---------------------------------------------------------------------------
  // Research workspaces / shared resources
  // ---------------------------------------------------------------------------
  // Navigation must fail closed until BOTH observations identify the same workspace.
  // The legacy runtime helpers deliberately retain their separate compatibility semantics.
  function navigationModuleSelected(moduleId) {
    const workspace = activeResearchWorkspace();
    const item = workspaceModule(moduleId);
    return Boolean(workspace?.id && state.moduleProfile.workspace_id === workspace.id &&
      Array.isArray(workspace.enabled_modules) && workspace.enabled_modules.includes(moduleId) &&
      item?.installed === true && item.enabled === true);
  }

  function workspaceModeSelected(mode) {
    if (mode === 'workspace') return true;
    if (mode === 'uca') return false;
    if (mode === 'code_analysis_lab') return (state.moduleProfile.modules || []).some(item =>
      navigationModuleSelected(item.module_id) && (item.collections || []).includes('code_analysis_lab'));
    return Boolean(surfaceModuleIds[mode] && navigationModuleSelected(surfaceModuleIds[mode]));
  }

  function renderModuleNavigation() {
    const installedEnabled = navigationModuleSelected;
    const documentsLauncher = document.querySelector('[data-tool-launcher="documents"]');
    const referencesLauncher = document.querySelector('[data-tool-launcher="references"]');
    if (documentsLauncher) documentsLauncher.hidden = !installedEnabled('tech_documents');
    if (referencesLauncher) referencesLauncher.hidden = !installedEnabled('reference_manager');

    const researchSearch = $('referencesResearchSearch');
    if (researchSearch) researchSearch.hidden = !installedEnabled('research_search');
    const fullAnalysis = $('openFullAnalysis');
    if (fullAnalysis) fullAnalysis.hidden = !installedEnabled('code_analyzer');

    const codeButton = $('openCodeAnalysisLab');
    const mlButton = $('openMlLab');
    if (codeButton) codeButton.hidden = !workspaceModeSelected('code_analysis_lab');
    if (mlButton) {
      const item = workspaceModule('ml_lab');
      const selected = Boolean(item?.enabled && activeResearchWorkspace()?.enabled_modules?.includes('ml_lab'));
      mlButton.hidden = !selected;
      mlButton.disabled = !installedEnabled('ml_lab');
      mlButton.title = mlButton.disabled ? 'Install or reconcile ML Lab in Workspace modules, then restart PAH.' : 'Open ML Lab';
      $('mlLabMenuStatus').textContent = mlButton.disabled ? 'Registration required' : 'Open';
    }
    const labsLauncher = document.querySelector('.labs-launcher');
    if (labsLauncher) labsLauncher.hidden = Boolean(codeButton?.hidden && mlButton?.hidden);

    // Close any now-hidden menu and return to the host editor if a selected
    // application was removed. Do not stop independent scientific instances.
    for (const launcher of document.querySelectorAll('.mode-nav .mode-launcher[hidden]')) {
      for (const menu of launcher.querySelectorAll('.service-menu')) setServiceMenuOpen(menu.id, false);
    }
    if (!workspaceModeSelected(state.mode)) setMode('workspace').catch(error => toast(error.message, true));

    const analyzerButton = $('analyzeButton');
    if (analyzerButton && !installedEnabled('code_analyzer')) {
      analyzerButton.disabled = true;
      analyzerButton.title = 'Code Analyzer is disabled for the active research workspace.';
    }
  }

  function moduleStateLabel(item) {
    if (item.lifecycle && !item.lifecycle.ready) {
      const labels = {source_unavailable: 'Source unavailable', environment_missing: 'PAH environment missing',
        reconciliation_required: 'Reconcile installation', registration_failed: 'Restart / registration failed',
        host_environment_mismatch: 'Restart with PAH environment'};
      return labels[item.lifecycle.status] || item.lifecycle.status.replaceAll('_', ' ');
    }
    if (!item.installed && item.managed_installation?.source_available) return item.enabled
      ? 'Enabled · source available · registration required' : 'Source available · registration required';
    if (!item.installed && item.enabled) return 'Enabled · not installed';
    if (!item.installed) return 'Not installed';
    if (!item.enabled) return 'Installed · disabled';
    if (item.running) return 'Installed · enabled · running';
    return 'Installed · enabled';
  }

  const WORKSPACE_RESOURCE_LABELS = {
    repository: 'Repository Root',
    documents: 'Document Root',
    papers: 'Paper Library',
    bibliography: 'Bibliography',
    datasets: 'Dataset Root',
    assets: 'Asset Root',
    notes: 'Notes',
    outputs: 'Output Root',
    archive: 'Archive',
  };

  function workspaceResourceLabel(role) {
    return WORKSPACE_RESOURCE_LABELS[role] || String(role || '').replaceAll('_', ' ');
  }

  function workspaceInitModuleCategory(item) {
    return item?.metadata?.category || 'data_research_utilities';
  }

  function markWorkspaceInitializationCustom() {
    state.workspaceInitialization.presetId = 'custom';
    const preset = $('workspaceInitPreset');
    if (preset && [...preset.options].some(option => option.value === 'custom')) preset.value = 'custom';
    if ($('workspaceInitPresetDescription')) {
      $('workspaceInitPresetDescription').textContent = 'Custom module/capability selection based on the chosen starting preset.';
    }
  }

  function renderWorkspaceInitPresetOptions() {
    const data = state.workspaceInitialization.data || {presets: []};
    const select = $('workspaceInitPreset');
    if (!select) return;
    select.replaceChildren();
    for (const preset of data.presets || []) {
      const option = document.createElement('option');
      option.value = preset.id;
      option.textContent = preset.label || preset.id;
      select.appendChild(option);
    }
    const custom = document.createElement('option');
    custom.value = 'custom';
    custom.textContent = 'Custom';
    select.appendChild(custom);
    select.value = state.workspaceInitialization.presetId || 'full_research';
  }

  function applyWorkspaceInitializationPreset(presetId) {
    const data = state.workspaceInitialization.data || {presets: []};
    const preset = (data.presets || []).find(item => item.id === presetId);
    if (!preset) return;
    state.workspaceInitialization.presetId = preset.id;
    state.workspaceInitialization.selectedModules = new Set(preset.enabled_modules || []);
    if ($('workspaceInitPreset')) $('workspaceInitPreset').value = preset.id;
    if ($('workspaceInitPresetDescription')) {
      $('workspaceInitPresetDescription').textContent = preset.description || '';
    }
    renderWorkspaceInitCapabilities();
    renderWorkspaceInitModules();
    validateWorkspaceInitialization();
  }

  function renderWorkspaceInitCapabilities() {
    const data = state.workspaceInitialization.data || {categories: {}, modules: []};
    const holder = $('workspaceInitCapabilityRows');
    if (!holder) return;
    holder.replaceChildren();
    for (const [category, label] of Object.entries(data.categories || {})) {
      const categoryModules = (data.modules || []).filter(item => workspaceInitModuleCategory(item) === category);
      const selectedCount = categoryModules.filter(item => state.workspaceInitialization.selectedModules.has(item.module_id)).length;
      const row = document.createElement('label');
      row.className = 'workspace-init-capability';
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.checked = categoryModules.length > 0 && selectedCount === categoryModules.length;
      checkbox.indeterminate = selectedCount > 0 && selectedCount < categoryModules.length;
      checkbox.disabled = categoryModules.length === 0;
      checkbox.dataset.initCapability = category;
      checkbox.addEventListener('change', () => {
        for (const item of categoryModules) {
          if (checkbox.checked) state.workspaceInitialization.selectedModules.add(item.module_id);
          else state.workspaceInitialization.selectedModules.delete(item.module_id);
        }
        markWorkspaceInitializationCustom();
        renderWorkspaceInitCapabilities();
        renderWorkspaceInitModules();
        validateWorkspaceInitialization();
      });
      const text = document.createElement('span');
      text.textContent = categoryModules.length ? `${label} (${selectedCount}/${categoryModules.length})` : `${label} (no installed modules)`;
      row.append(checkbox, text);
      holder.appendChild(row);
    }
  }

  function renderWorkspaceInitModules() {
    const data = state.workspaceInitialization.data || {categories: {}, modules: []};
    const holder = $('workspaceInitModuleRows');
    if (!holder) return;
    holder.replaceChildren();
    const grouped = new Map();
    for (const item of data.modules || []) {
      const category = workspaceInitModuleCategory(item);
      if (!grouped.has(category)) grouped.set(category, []);
      grouped.get(category).push(item);
    }
    if (!grouped.size) {
      const empty = document.createElement('span');
      empty.className = 'small-muted';
      empty.textContent = 'No PAH modules are installed.';
      holder.appendChild(empty);
      return;
    }
    for (const [category, items] of grouped.entries()) {
      const group = document.createElement('div');
      group.className = 'workspace-init-module-group';
      for (const item of items) {
        const row = document.createElement('label');
        row.className = 'workspace-init-module-row';
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.checked = state.workspaceInitialization.selectedModules.has(item.module_id);
        checkbox.dataset.initModuleId = item.module_id;
        checkbox.addEventListener('change', () => {
          if (checkbox.checked) state.workspaceInitialization.selectedModules.add(item.module_id);
          else state.workspaceInitialization.selectedModules.delete(item.module_id);
          markWorkspaceInitializationCustom();
          renderWorkspaceInitCapabilities();
          validateWorkspaceInitialization();
        });
        const meta = document.createElement('span');
        meta.className = 'module-meta';
        const name = document.createElement('strong');
        name.textContent = item.display_name || item.module_id;
        const desc = document.createElement('small');
        desc.textContent = item.description || (item.capabilities || []).join(', ') || item.module_id;
        meta.append(name, desc);
        const categoryLabel = document.createElement('span');
        categoryLabel.className = 'workspace-init-module-category';
        categoryLabel.textContent = data.categories?.[category] || item.metadata?.category_label || category;
        row.append(checkbox, meta, categoryLabel);
        group.appendChild(row);
      }
      holder.appendChild(group);
    }
  }

  function renderWorkspaceInitResources() {
    const data = state.workspaceInitialization.data || {resource_roles: [], shared_roots: []};
    const holder = $('workspaceInitResourceRows');
    if (!holder) return;
    holder.replaceChildren();
    for (const role of data.resource_roles || []) {
      const row = document.createElement('div');
      row.className = 'workspace-init-resource-row';
      const name = document.createElement('div');
      name.className = 'workspace-init-resource-name';
      name.textContent = workspaceResourceLabel(role);
      const hint = document.createElement('small');
      hint.textContent = 'optional';
      name.appendChild(hint);

      const rootLabel = document.createElement('label');
      rootLabel.textContent = 'Registered root';
      const root = document.createElement('select');
      root.dataset.initResourceRoot = role;
      const blank = document.createElement('option');
      blank.value = '';
      blank.textContent = 'Not mapped';
      root.appendChild(blank);
      const sortedRoots = [...(data.shared_roots || [])].sort((a, b) => {
        const aMatch = a.role === role ? 0 : 1;
        const bMatch = b.role === role ? 0 : 1;
        return aMatch - bMatch || String(a.name || a.id).localeCompare(String(b.name || b.id));
      });
      for (const shared of sortedRoots) {
        const option = document.createElement('option');
        option.value = shared.id;
        option.disabled = !shared.available;
        option.textContent = `${shared.name || shared.id}${shared.available ? '' : ' (unavailable on this machine)'}`;
        root.appendChild(option);
      }
      root.addEventListener('change', validateWorkspaceInitialization);
      rootLabel.appendChild(root);

      const pathLabel = document.createElement('label');
      pathLabel.textContent = 'Subpath within root';
      const path = document.createElement('input');
      path.type = 'text';
      path.placeholder = 'optional/relative/path';
      path.spellcheck = false;
      path.dataset.initResourcePath = role;
      path.addEventListener('input', validateWorkspaceInitialization);
      pathLabel.appendChild(path);

      row.append(name, rootLabel, pathLabel);
      holder.appendChild(row);
    }
    if (!(data.shared_roots || []).length) {
      const note = document.createElement('span');
      note.className = 'small-muted';
      note.textContent = 'No registered roots exist yet. You can create the workspace without resources and add roots later from Resources.';
      holder.prepend(note);
    }
  }

  function workspaceInitializationResources() {
    const resources = {};
    document.querySelectorAll('[data-init-resource-root]').forEach(select => {
      const role = select.dataset.initResourceRoot;
      const rootId = select.value;
      if (!role || !rootId) return;
      const relativePath = document.querySelector(`[data-init-resource-path="${role}"]`)?.value.trim() || '';
      resources[role] = {root_id: rootId, relative_path: relativePath};
    });
    return resources;
  }

  function validateWorkspaceInitialization() {
    const data = state.workspaceInitialization.data || {modules: [], shared_roots: []};
    const validation = $('workspaceInitValidation');
    const create = $('workspaceInitCreate');
    if (!validation || !create) return false;
    const errors = [];
    const warnings = [];
    const name = $('workspaceInitName')?.value.trim() || '';
    if (!name) errors.push('Enter a workspace name.');
    const installedIds = new Set((data.modules || []).map(item => item.module_id));
    const missingModules = [...state.workspaceInitialization.selectedModules].filter(moduleId => !installedIds.has(moduleId));
    if (missingModules.length) errors.push(`Unavailable modules selected: ${missingModules.join(', ')}.`);
    const roots = new Map((data.shared_roots || []).map(item => [item.id, item]));
    for (const binding of Object.values(workspaceInitializationResources())) {
      const root = roots.get(binding.root_id);
      if (!root?.available) errors.push(`Resource root ${binding.root_id} is unavailable on this machine.`);
      if (String(binding.relative_path || '').split('/').includes('..')) errors.push('Resource subpaths must stay within their registered root.');
    }
    if (!state.workspaceInitialization.selectedModules.size) warnings.push('No modules are enabled; this is valid for a Blank Workspace.');
    if (!Object.keys(workspaceInitializationResources()).length) warnings.push('No resources are mapped yet; they can be added later.');
    validation.className = `workspace-init-validation${errors.length ? ' error' : (warnings.length ? ' warning' : '')}`;
    validation.textContent = errors.length ? errors.join(' ') : (warnings.length ? warnings.join(' ') : 'Ready to create this research workspace.');
    create.disabled = errors.length > 0;
    return errors.length === 0;
  }

  async function loadWorkspaceInitialization() {
    const data = await api('/api/research-workspaces/initialization');
    state.workspaceInitialization.data = data;
    const presetIds = new Set((data.presets || []).map(item => item.id));
    state.workspaceInitialization.presetId = presetIds.has('full_research') ? 'full_research' : ((data.presets || [])[0]?.id || 'custom');
    state.workspaceInitialization.selectedModules = new Set();
    renderWorkspaceInitPresetOptions();
    renderWorkspaceInitResources();
    applyWorkspaceInitializationPreset(state.workspaceInitialization.presetId);
    return data;
  }

  async function openWorkspaceInitialization() {
    await loadWorkspaceInitialization();
    const prefill = $('workspaceCreateName')?.value.trim() || '';
    $('workspaceInitName').value = prefill;
    $('workspaceInitActivate').checked = true;
    validateWorkspaceInitialization();
    if ($('workspaceResourcesDialog')?.open) $('workspaceResourcesDialog').close();
    $('workspaceInitializationDialog').showModal();
    window.requestAnimationFrame(() => $('workspaceInitName')?.focus());
  }

  async function submitWorkspaceInitialization() {
    if (!validateWorkspaceInitialization()) return;
    const name = $('workspaceInitName').value.trim();
    const data = await api('/api/research-workspaces/initialize', {
      method: 'POST',
      body: JSON.stringify({
        name,
        activate: Boolean($('workspaceInitActivate').checked),
        enabled_modules: [...state.workspaceInitialization.selectedModules],
        resources: workspaceInitializationResources(),
      }),
    });
    $('workspaceInitializationDialog').close();
    $('workspaceCreateName').value = '';
    state.researchWorkspace.catalog = data;
    if (data.workspace?.active) {
      moduleNavigationRequest++;
      state.moduleProfile = {workspace_id: null, modules: [], categories: {}};
      renderModuleNavigation();
      state.tabs = [];
      state.active = null;
      state.selectedTree = null;
      resetAnalyzerView();
      resetDocumentsView();
      resetReferencesView();
      renderTabs();
      showActive();
      await loadWorkspaceInfo();
      await loadModuleProfile();
      await refreshFullTools({reloadActive: false});
      await refreshMlLabStatus();
    }
    await loadResearchWorkspaceCatalog();
    toast(`Created ${data.workspace?.name || name}`);
  }

  function renderWorkspaceModuleRows() {
    const holder = $('workspaceModuleRows');
    if (!holder) return;
    holder.replaceChildren();
    const modules = state.moduleProfile.modules || [];
    const categories = state.moduleProfile.categories || {};
    if (!activeResearchWorkspace()) {
      const empty = document.createElement('span');
      empty.className = 'small-muted';
      empty.textContent = 'Create or activate a workspace to configure modules.';
      holder.appendChild(empty);
      return;
    }
    if (!modules.length) {
      const empty = document.createElement('span');
      empty.className = 'small-muted';
      empty.textContent = 'No PAH modules are installed or recorded for this workspace.';
      holder.appendChild(empty);
      return;
    }

    const grouped = new Map();
    for (const item of modules) {
      const category = item.metadata?.category || 'data_research_utilities';
      if (!grouped.has(category)) grouped.set(category, []);
      grouped.get(category).push(item);
    }
    for (const [category, items] of grouped.entries()) {
      const group = document.createElement('div');
      group.className = 'workspace-module-group';
      const heading = document.createElement('div');
      heading.className = 'workspace-module-group-title';
      heading.textContent = categories[category] || items[0]?.metadata?.category_label || category.replaceAll('_', ' ');
      group.appendChild(heading);
      for (const item of items) {
        const row = document.createElement('div');
        row.className = `workspace-module-row${item.installed ? '' : ' unavailable'}`;
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.checked = Boolean(item.enabled);
        checkbox.dataset.moduleId = item.module_id;
        checkbox.disabled = !item.installed && !item.enabled;
        checkbox.setAttribute('aria-label', `Enable ${item.display_name || item.module_id}`);
        checkbox.addEventListener('change', () => saveWorkspaceModule(item.module_id, checkbox.checked).catch(error => {
          checkbox.checked = !checkbox.checked;
          toast(error.message, true);
        }));
        const text = document.createElement('span');
        text.className = 'workspace-module-name';
        const name = document.createElement('strong');
        name.textContent = item.display_name || item.module_id;
        const desc = document.createElement('small');
        desc.textContent = item.description || (item.capabilities || []).join(', ') || item.module_id;
        text.append(name, desc);
        const status = document.createElement('span');
        status.className = 'workspace-module-status';
        status.textContent = moduleStateLabel(item);
        if (item.lifecycle?.detail) {
          status.title = item.lifecycle.detail;
          if (!item.lifecycle.ready) {
            const detail = document.createElement('small');
            detail.textContent = item.lifecycle.detail;
            text.appendChild(detail);
          }
        }
        row.append(checkbox, text, status);
        if (!item.installed && item.managed_installation?.repairable) {
          const errors = item.managed_installation.discovery_errors || [];
          if (errors.length) {
            const detail = document.createElement('small');
            detail.textContent = errors.map(e => `${e.entry_point}: ${e.error}`).join(' · ');
            text.appendChild(detail);
          }
          const repair = document.createElement('button');
          repair.type = 'button';
          repair.textContent = 'Install / reconcile…';
          repair.addEventListener('click', event => {
            event.preventDefault();
            if (managerMutationBlocked()) return;
            $('workspaceResourcesDialog').close();
            openHostEnvironmentDialog('applications');
            openInstallationPanel(item.module_id, item.display_name || item.module_id);
            reviewInstallationAction();
          });
          row.appendChild(repair);
        }
        group.appendChild(row);
      }
      holder.appendChild(group);
    }
  }

  let moduleNavigationRequest = 0;
  async function loadModuleProfile() {
    const request = ++moduleNavigationRequest;
    let data;
    try { data = await api('/api/orchestration/modules'); }
    catch (error) {
      if (request === moduleNavigationRequest) {
        state.moduleProfile = {workspace_id: null, modules: [], categories: {}};
        renderModuleNavigation();
      }
      throw error;
    }
    if (request !== moduleNavigationRequest) return data;
    state.moduleProfile = {
      workspace_id: data.workspace_id || null,
      context_token: data.context_token || null,
      host_project_id: data.host_project_id || null,
      modules: data.modules || [],
      categories: data.categories || {},
    };
    renderModuleNavigation();
    renderWorkspaceModuleRows();
    environmentModuleRequest++;
    renderEnvironmentModuleSummary();
    return data;
  }

  async function saveWorkspaceModule(moduleId, enabled) {
    const workspace = activeResearchWorkspace();
    if (!workspace) throw new Error('Activate a research workspace first.');
    const data = await api(`/api/research-workspaces/${encodeURIComponent(workspace.id)}/modules/${encodeURIComponent(moduleId)}`, {
      method: 'PUT',
      body: JSON.stringify({enabled: Boolean(enabled)}),
    });
    state.researchWorkspace.catalog = data;
    if (data.module_profile) {
      moduleNavigationRequest++;
      state.moduleProfile = data.module_profile;
    } else {
      await loadModuleProfile();
    }
    renderResearchWorkspaceCatalog();
    renderModuleNavigation();
    environmentModuleRequest++;
    renderEnvironmentModuleSummary();
    await refreshFullTools({reloadActive: false});
    await refreshMlLabStatus();
    toast(`${enabled ? 'Enabled' : 'Disabled'} ${workspaceModule(moduleId)?.display_name || moduleId}`);
  }

  function workspaceById(id) {
    return (state.researchWorkspace.catalog?.workspaces || []).find(item => item.id === id) || null;
  }

  function activeResearchWorkspace() {
    const catalog = state.researchWorkspace.catalog;
    return workspaceById(catalog?.active_workspace_id || '');
  }

  // UI-09C: keep the host's read-only identity in sync with its existing state.
  // Do not infer the project of any scientific instance from this host editor root.
  function refreshHostContextSummary() {
    const workspace = activeResearchWorkspace();
    const contextKey = JSON.stringify([workspace?.id || null, state.workspace || null]);
    if (refreshHostContextSummary.contextKey !== contextKey) {
      refreshHostContextSummary.contextKey = contextKey;
      environmentModuleRequest++;
      environmentPythonRequest++;
      $('pahEnvironmentEditorPython').textContent = 'Editor context changed; refresh Python status.';
      $('toolsEnvironmentStatus').textContent = 'Check';
      renderEnvironmentModuleSummary();
    }
    const name = $('pahActiveWorkspaceName');
    const root = $('pahActiveRepositoryRoot');
    if (name) name.textContent = workspace?.name || 'No research workspace selected';
    if (root) {
      root.textContent = state.workspace || 'No repository root mapped';
      root.title = state.workspace || 'No repository root mapped';
    }
  }

  // UI-16: Environment is a read-only projection of existing owners, not a
  // second workspace/profile store. Check context before displaying observations.
  let environmentModuleRequest = 0;
  let environmentSharedRequest = 0;
  let environmentPythonRequest = 0;

  function environmentContextMatches(profile) {
    return (profile.workspace_id || null) === (activeResearchWorkspace()?.id || null)
      && (profile.host_project_id || null) === (state.workspace || null);
  }

  // REL-LC-05D-03: host-wide source actions, not workspace package installation.
  const acquireState = {key: null, sequence: 0, busy: false, review: null};
  let managerObservation = null;
  let managerWorkspaceBusy = false;
  function managerMutationBlocked() {
    return acquireState.busy || installState.busy || installState.restartRequired || managerWorkspaceBusy ||
      managerObservation?.restart_required === true ||
      ['queued','running'].includes(managerObservation?.installation_job?.state);
  }
  function syncManagerActions() {
    for (const button of document.querySelectorAll('[data-manager-mutation]'))
      button.disabled = managerMutationBlocked();
  }
  function showManagerJob(job, restartRequired = false) {
    $('pahManagerJob').textContent = job ? `${job.key}: ${job.state} — ${job.message || ''}${restartRequired || job.restart_required ? ' · Restart PAH before further installation or launch.' : ''}${job.log ? ` · Log: ${job.log}` : ''}` : 'No installation job in this host session.';
  }
  function closeManagerAcquisition() {
    clearAcquisitionReview(); acquireState.key = null; acquireState.sequence++;
    $('pahAcquirePanel').hidden = true;
  }
  function closeManagerInstallation() {
    clearInstallReview(); installState.key = null;
    $('pahInstallPanel').hidden = true;
  }
  const acquireInputs = ['pahAcquireMethod', 'pahAcquireRemote', 'pahAcquireBranch', 'pahAcquirePath', 'pahAcquireDestination'];
  function clearAcquisitionReview() {
    acquireState.review = null;
    $('pahAcquirePlan').hidden = true;
    $('pahAcquirePlan').textContent = '';
    $('pahAcquireNetwork').checked = false;
    $('pahAcquireNetworkLabel').hidden = true;
    $('pahAcquireExecute').hidden = true;
    $('pahAcquireExecute').disabled = true;
  }
  function syncAcquisitionFields() {
    const method = $('pahAcquireMethod').value;
    $('pahAcquireGitFields').hidden = method !== 'git';
    $('pahAcquireLocalFields').hidden = method === 'git';
    $('pahAcquireDestinationFields').hidden = true;
  }
  function setAcquisitionBusy(busy) {
    acquireState.busy = busy;
    syncManagerActions();
    for (const id of [...acquireInputs, 'pahAcquireSaveRemote', 'pahAcquireReview', 'pahAcquireClose', 'pahAcquireNetwork']) $(id).disabled = busy;
    $('pahAcquireExecute').disabled = busy || !acquireState.review || acquireState.review.plan.network_blocked === true;
  }
  function acquisitionPayload() {
    const method = $('pahAcquireMethod').value;
    const val = id => $(id).value.trim() || null;
    return {key: acquireState.key, method, remote: method === 'git' ? val('pahAcquireRemote') : null,
      branch: method === 'git' ? val('pahAcquireBranch') : null, path: method === 'git' ? null : val('pahAcquirePath'),
      destination: null};
  }
  const acquisitionPost = (path, body) => api(path, {method:'POST', body: JSON.stringify(body)});
  async function openAcquisitionPanel(key, label) {
    if (managerMutationBlocked()) return;
    closeManagerInstallation();
    const seq = ++acquireState.sequence;
    acquireState.key = key;
    const panel = key === 'pah_shared' ? 'infrastructure' : 'applications';
    selectEnvironmentPanel(panel, {refresh:false});
    $(panel === 'infrastructure' ? 'pahEnvInfrastructurePanel' : 'pahEnvApplicationsPanel').appendChild($('pahAcquirePanel'));
    $('pahAcquirePanel').hidden = false;
    $('pahAcquireTitle').textContent = `Manage source — ${label}`;
    $('pahAcquireCurrent').textContent = 'Checking canonical source and saved acquisition settings…';
    $('pahAcquireEffective').textContent = '';
    $('pahAcquireStatus').textContent = '';
    for (const id of acquireInputs.slice(1)) $(id).value = '';
    $('pahAcquireMethod').value = 'git';
    clearAcquisitionReview(); syncAcquisitionFields(); setAcquisitionBusy(true);
    try {
      const data = await api('/api/components/acquisition-configuration');
      if (seq !== acquireState.sequence) return;
      const row = (data.components || []).find(item => item.component_id === key);
      if (data.schema !== 'pah-acquisition-settings@1' || !row) throw new Error('No managed acquisition configuration returned.');
      $('pahAcquireCurrent').textContent = `Current source: ${row.source?.candidate || 'none'} — ${row.source?.diagnostic || ''}`;
      $('pahAcquireEffective').textContent = row.effective ? `Effective remote: ${row.effective.remote} (${row.effective.remote_origin}); branch/tag: ${row.effective.requested_branch_or_tag || 'remote HEAD'}` : 'No remote configured.';
      if (row.reuse_existing || row.source?.source_kind !== 'missing') $('pahAcquireMethod').value = 'locate';
      syncAcquisitionFields();
      $('pahAcquireStatus').textContent = row.diagnostic || 'Review before acquiring. No files or packages have changed.';
    } catch (error) {
      $('pahAcquireStatus').textContent = `Configuration unavailable — ${error.message}`;
    } finally { if (seq === acquireState.sequence) setAcquisitionBusy(false); }
    $('pahAcquireMethod').focus();
  }
  async function saveAcquisitionRemote() {
    if (acquireState.busy || !acquireState.key) return;
    const request = acquisitionPayload();
    if (!request.remote) { $('pahAcquireStatus').textContent = 'Enter an explicit remote to save.'; return; }
    clearAcquisitionReview(); setAcquisitionBusy(true);
    try {
      await acquisitionPost('/api/components/acquisition-configuration', {key:request.key, remote:request.remote, branch:request.branch});
      $('pahAcquireEffective').textContent = 'Remote saved. Explicit request and environment overrides still take precedence.';
      $('pahAcquireStatus').textContent = 'Saved acquisition settings only. No clone performed.';
    } catch (error) { $('pahAcquireStatus').textContent = `Save failed — ${error.message}`; }
    finally { setAcquisitionBusy(false); }
  }
  async function reviewAcquisitionAction() {
    if (acquireState.busy || !acquireState.key) return;
    const request = acquisitionPayload();
    clearAcquisitionReview(); setAcquisitionBusy(true);
    $('pahAcquireStatus').textContent = 'Inspecting proposed source action…';
    try {
      const plan = await acquisitionPost('/api/components/acquisition-review', request);
      if (plan.schema !== 'pah-acquisition-review@1' || plan.component_id !== request.key || plan.method !== request.method || typeof plan.plan_token !== 'string' || !plan.destination || typeof plan.network_required !== 'boolean') throw new Error('Invalid acquisition review.');
      const panel = request.key === 'pah_shared' ? 'pahEnvInfrastructurePanel' : 'pahEnvApplicationsPanel';
      if (!$('pahEnvironmentDialog').open || $(panel).hidden) {
        $('pahAcquireStatus').textContent = 'Review discarded after leaving the source panel. Review again.';
        return;
      }
      acquireState.review = {request, plan};
      const lines = [`Method: ${plan.method}`, `Previous source: ${plan.previous_source?.candidate || 'none'}`, `Managed destination: ${plan.destination}`];
      if (plan.clone) lines.push(`Remote: ${plan.clone.remote}`, `Branch/tag: ${plan.clone.requested_branch_or_tag || 'remote HEAD'}`);
      if (plan.archive) lines.push(`Archive: ${plan.archive}`, `SHA-256: ${plan.archive_sha256}`);
      lines.push(`Network: ${plan.network_required ? 'subject to host policy' : 'none'}`, 'Creates or reuses managed source. No package installation or launch.');
      $('pahAcquirePlan').textContent = lines.join('\n'); $('pahAcquirePlan').hidden = false;
      $('pahAcquireNetworkLabel').hidden = true;
      $('pahAcquireExecute').hidden = false;
      $('pahAcquireStatus').textContent = plan.network_blocked === true ? `External communication blocked: ${(plan.network_policy?.blockers || []).join(' ')}` : 'Review the exact source and destination, then apply.';
    } catch (error) { $('pahAcquireStatus').textContent = `Review failed — ${error.message}`; }
    finally { setAcquisitionBusy(false); }
  }
  async function executeAcquisitionAction() {
    if (acquireState.busy || !acquireState.review || $('pahAcquireExecute').disabled) return;
    const {request, plan} = acquireState.review;
    const allow_network = Boolean(plan.network_required);
    clearAcquisitionReview(); setAcquisitionBusy(true);
    $('pahAcquireStatus').textContent = 'Acquiring managed source… Do not repeat this operation.';
    try {
      const result = await acquisitionPost('/api/components/acquisition-execute', {request, plan_token:plan.plan_token, allow_network});
      if (result.schema !== 'pah-acquisition-result@1' || result.component_id !== request.key || result.method !== request.method || result.destination !== plan.destination || result.registered !== true) throw new Error('Unconfirmed acquisition outcome.');
      $('pahAcquireStatus').textContent = `Managed source available: ${result.destination}. Package installation remains separate.`;
      $('pahAcquireCurrent').textContent = `Managed source: ${result.destination}`;
    } catch (error) {
      $('pahAcquireStatus').textContent = `Acquisition failed or outcome uncertain — ${error.message}. Inspect current sources before retrying; a published source may have been retained.`;
    } finally {
      setAcquisitionBusy(false);
      refreshEnvironmentModules(); refreshSharedInfrastructure(); refreshEnvironmentSources();
    }
  }
  function bindAcquisitionPanel() {
    for (const id of acquireInputs) $(id).addEventListener('input', () => { clearAcquisitionReview(); syncAcquisitionFields(); });
    $('pahAcquireNetwork').onchange = () => { if (!acquireState.busy) setAcquisitionBusy(false); };
    $('pahEnvironmentDialog').addEventListener('close', () => { if (!acquireState.busy) clearAcquisitionReview(); });
    $('pahAcquireReview').onclick = reviewAcquisitionAction;
    $('pahAcquireExecute').onclick = executeAcquisitionAction;
    $('pahAcquireSaveRemote').onclick = saveAcquisitionRemote;
    $('pahAcquireClose').onclick = () => { if (!acquireState.busy) closeManagerAcquisition(); };
  }

  const installState = {key:null, review:null, busy:false, timer:null, jobId:null, sequence:0, restartRequired:false, submitting:false};
  function clearInstallReview() {
    installState.review = null;
    $('pahInstallPlan').hidden = true;
    $('pahInstallPlan').textContent = '';
    $('pahInstallNetwork').checked = false;
    $('pahInstallNetworkLabel').hidden = true;
    $('pahInstallStart').hidden = true;
    $('pahInstallStart').disabled = true;
  }
  function syncInstallControls() {
    const busy = installState.busy || installState.restartRequired || !installState.key;
    syncManagerActions();
    for (const id of ['pahInstallMode','pahInstallSourceAction','pahInstallReview','pahInstallNetwork']) $(id).disabled = busy;
    $('pahInstallStart').disabled = busy || !installState.review || installState.review.plan.network_blocked;
  }
  async function checkInstallationStatus() {
    if (installState.submitting) return;
    installState.busy = true; syncInstallControls();
    if (installState.timer) clearTimeout(installState.timer);
    installState.timer = null;
    const seq = ++installState.sequence;
    try {
      const result = await api('/api/components/installation-status');
      if (seq !== installState.sequence) return;
      if (result.schema !== 'pah-installation-job@1') throw new Error('Invalid installation status');
      const job = result.job;
      const wasActive = installState.jobId && installState.busy;
      installState.busy = Boolean(job && ['queued','running'].includes(job.state));
      installState.restartRequired = Boolean(job?.restart_required);
      if (managerObservation) { managerObservation.installation_job = job; managerObservation.restart_required = installState.restartRequired; }
      showManagerJob(job, installState.restartRequired);
      if (job) {
        installState.jobId = job.id;
        $('pahInstallStatus').textContent = `${job.key}: ${job.state} — ${job.message}\nLog: ${job.log}\nLog bytes: ${job.log_bytes ?? 'unknown'}${job.restart_required ? '\nRestart required before relying on discovery.' : ''}`;
        if (installState.busy) { clearInstallReview(); installState.timer = setTimeout(checkInstallationStatus, 1000); }
        else if (wasActive) { refreshEnvironmentModules(); refreshSharedInfrastructure(); }
      } else $('pahInstallStatus').textContent = 'No installation job in this host session.';
    } catch (error) {
      if (seq !== installState.sequence) return;
      installState.busy = true;
      $('pahManagerJob').textContent = 'Installation status uncertain. Open diagnostics to check again.';
      $('pahInstallStatus').textContent = `Installation status uncertain — ${error.message}. Check status before retrying.`;
    } finally { if (seq === installState.sequence) syncInstallControls(); }
  }
  function openInstallationPanel(key, label) {
    if (managerMutationBlocked()) return;
    closeManagerAcquisition();
    const panel = key === 'pah_shared' ? 'infrastructure' : 'applications';
    selectEnvironmentPanel(panel, {refresh:false});
    $(panel === 'infrastructure' ? 'pahEnvInfrastructurePanel' : 'pahEnvApplicationsPanel').appendChild($('pahInstallPanel'));
    installState.key = key;
    $('pahInstallPanel').hidden = false;
    $('pahInstallTitle').textContent = `Install / reconcile — ${label}`;
    $('pahInstallMode').value = 'offline'; $('pahInstallSourceAction').value = 'synchronize'; clearInstallReview();
    installState.busy = true; syncInstallControls(); checkInstallationStatus();
  }
  async function reviewInstallationAction() {
    if (managerMutationBlocked() || !installState.key) return;
    const source_action = $('pahInstallSourceAction').value;
    const request = {key:installState.key, mode:$('pahInstallMode').value, source_action};
    clearInstallReview(); installState.busy = true; installState.submitting = true; syncInstallControls();
    try {
      const plan = await acquisitionPost('/api/components/installation-review', request);
      if (plan.schema !== 'pah-installation-review@1' || plan.key !== request.key || plan.mode !== request.mode || typeof plan.plan_token !== 'string' || !Array.isArray(plan.sources) || (plan.source_action || 'synchronize') !== source_action) throw new Error('Invalid installation review');
      const panel = request.key === 'pah_shared' ? 'pahEnvInfrastructurePanel' : 'pahEnvApplicationsPanel';
      if (!$('pahEnvironmentDialog').open || $(panel).hidden || $('pahInstallPanel').hidden || installState.key !== request.key) return;
      installState.review = {request, plan};
      $('pahInstallPlan').textContent = [`Interpreter: ${plan.interpreter}`, `Python dependency mode: ${plan.mode}`, `Source operation: ${plan.source_action || 'synchronize'}`, ...plan.sources.map(s => `${s.key}: ${s.path}${s.source_version ? ` · v${s.source_version}` : ''}${s.extra ? ` [${s.extra}]` : ''}${s.action==='acquire'?' (acquire)':''}`), ...(plan.acquisitions || []).map(a=>`Acquire ${a.request.key}: ${(a.plan.clone?.remote || a.plan.archive || a.request.path)} → ${a.plan.destination}`), ...(plan.source_plan?.preserved || []).map(p=>`Preserve ${p.key}: ${p.reason}`), ...(plan.updates || []).map(u=>`Update ${u.update.key}: ${u.update.old.slice(0,10)} → ${u.update.target.slice(0,10)}${u.mode==='refresh'?' (cached target; will refresh before applying)':u.refresh_skipped?' (external refresh blocked; cached only)':''}`), 'Existing host environment will be modified. Restart required.'].join('\n');
      $('pahInstallPlan').hidden = false;
      $('pahInstallNetworkLabel').hidden = true;
      $('pahInstallStart').hidden = false;
      $('pahInstallStatus').textContent = plan.network_blocked ? `External communication blocked: ${(plan.network_policy?.blockers || []).join(' ')}` : 'Review selected sources and interpreter before installing.';
    } catch (error) { $('pahInstallStatus').textContent = `Installation review failed — ${error.message}`; }
    finally { installState.submitting = false; installState.busy = false; syncInstallControls(); }
  }
  async function startInstallationAction() {
    if (managerMutationBlocked() || !installState.review || $('pahInstallStart').disabled) return;
    const {request, plan} = installState.review;
    const allow_network = plan.network_required ?? (request.mode === 'online');
    clearInstallReview(); installState.busy = true; installState.submitting = true; syncInstallControls();
    $('pahInstallStatus').textContent = 'Submitting reviewed installation…';
    try {
      const result = await acquisitionPost('/api/components/installation-start', {request, plan_token:plan.plan_token, allow_network});
      if (result.schema !== 'pah-installation-job@1' || result.job?.key !== request.key) throw new Error('Unconfirmed installation submission');
    } catch (error) {
      $('pahInstallStatus').textContent = `Submission failed or uncertain — ${error.message}. Checking current job status.`;
    }
    installState.submitting = false;
    await checkInstallationStatus();
  }
  function bindInstallationPanel() {
    $('pahInstallReview').onclick = reviewInstallationAction;
    $('pahInstallStart').onclick = startInstallationAction;
    $('pahInstallCheck').onclick = () => { if (!installState.review && !installState.submitting) checkInstallationStatus(); };
    $('pahInstallMode').onchange = clearInstallReview;
    $('pahInstallSourceAction').onchange = clearInstallReview;
    $('pahInstallNetwork').onchange = syncInstallControls;
    $('pahInstallClose').onclick = closeManagerInstallation;
    $('pahEnvironmentDialog').addEventListener('close', clearInstallReview);
    $('pahEnvironmentSharedInstall').onclick = () => {
      openInstallationPanel('pah_shared','PAH_Shared');
      if (!installState.key || $('pahInstallPanel').hidden) return;
      $('pahInstallSourceAction').value = 'synchronize';
      reviewInstallationAction();
    };
    $('pahManagerSharedOpen').onclick = () => selectEnvironmentPanel('infrastructure', {focus:true});
    $('pahManagerJobOpen').onclick = () => {
      if (acquireState.busy || installState.submitting || managerWorkspaceBusy) return;
      closeManagerAcquisition(); clearInstallReview(); installState.key = null;
      $('pahInstallPanel').hidden = false;
      $('pahInstallTitle').textContent = 'Host installation diagnostics';
      installState.busy = true; syncInstallControls(); checkInstallationStatus();
    };
  }

  function renderEnvironmentModuleSummary(profile = null) {
    const list = $('pahEnvironmentModuleList');
    const scope = $('pahEnvironmentModuleScope');
    if (!list || !scope) return;
    list.replaceChildren();
    managerObservation = null;
    $('pahManagerShared').textContent = 'Source not checked.';
    $('pahManagerJob').textContent = 'Installation status not checked.';
    if (!profile) {
      scope.textContent = 'Application management status needs refresh.';
      return;
    }
    if (!environmentContextMatches(profile)) {
      scope.textContent = 'Application status belongs to another host context. Refresh after synchronizing the host editor.';
      return;
    }
    managerObservation = profile;
    showManagerJob(profile.installation_job, profile.restart_required);
    const sharedSource = profile.shared_source;
    $('pahManagerShared').textContent = sharedSource?.standalone_eligible ? 'Required source available. Inspect installed readiness separately.' : 'Required source not confirmed. Locate or acquire it before installing applications.';
    scope.textContent = `Host editor workspace: ${activeResearchWorkspace()?.name || 'none'} · repository: ${state.workspace || 'none'} · running host interpreter (staged environments are not checked)`;
    if (profile.staged_configuration_error) scope.textContent += ' · staged configuration unreadable';
    const modules = (profile.modules || []).filter(item =>
      !['pah_shared', 'pah-shared', 'pahshared'].includes(String(item.module_id || '').toLowerCase()));
    for (const item of modules) {
      const row = document.createElement('li');
      const label = document.createElement('strong');
      label.textContent = item.display_name || item.module_id;
      const source = document.createElement('span');
      const observation = item.source_observation || {};
      source.textContent = `Source: ${observation.standalone_eligible ? observation.source_kind + ' · valid' : observation.status || 'unknown'}${observation.diagnostic ? ' — ' + observation.diagnostic : ''}`;
      const status = document.createElement('span');
      const installation = item.installation_status === 'metadata_present' ? 'Package metadata present' :
        item.installation_status === 'missing' ? 'Not installed in host' : `Installation: ${item.installation_status || 'unknown'}`;
      status.textContent = `${installation} · ${!profile.workspace_id ? 'no workspace selected' : item.enabled ? 'workspace enabled' : 'workspace disabled'}${item.staged ? ' · independent environment staged (unverified)' : ''}`;
      const detail = document.createElement('span');
      const runtime = item.runtime;
      detail.textContent = runtime ?
        `${runtime.available ? 'Runtime available' : 'Runtime unavailable'}${runtime.message ? ` — ${runtime.message}` : ''}` :
        `Runtime not verified${item.installation_diagnostic ? ' — ' + item.installation_diagnostic : ''}`;
      detail.className = 'pah-environment-warning';
      const version = document.createElement('span');
      version.className = 'small-muted';
      version.textContent = `Installed host version: ${item.version || 'not reported'} · ${item.registered ? 'registered' : 'not registered'}`;
      row.append(label, source, status, detail, version);
      row.dataset.applicationKey = item.module_id;
      const actions = document.createElement('div');
      actions.className = 'pah-environment-actions';
      const action = (text, title, handler, mutation = true) => {
        const button = document.createElement('button');
        button.type = 'button'; button.textContent = text;
        button.setAttribute('aria-label', title);
        if (mutation) button.dataset.managerMutation = '';
        button.onclick = () => {
          if (managerObservation !== profile || !environmentContextMatches(profile) || (mutation && managerMutationBlocked())) return;
          handler();
        };
        actions.append(button);
      };
      if (item.module_id === 'code_analyzer' && profile.workspace_id && item.enabled && item.registered && runtime?.launchable) {
        action('Open in current PAH', 'Open Code Analyzer in current PAH', async () => {
          try {
            await launchRegisteredModule('code_analyzer');
            $('pahEnvironmentDialog').close();
          } catch (error) { toast(error.message, true); }
        });
      }
      if (item.installation_status !== 'unresolved' && item.module_id !== 'research_search') {
        action(observation.standalone_eligible ? 'Manage source' : 'Acquire / locate source',
          `Manage source for ${label.textContent}`, () => openAcquisitionPanel(item.module_id, label.textContent));
        action(item.installation_status === 'missing' ? 'Install' : 'Install / reconcile',
          `Install ${label.textContent}`, () => {
            openInstallationPanel(item.module_id, label.textContent);
            if (!observation.standalone_eligible || !sharedSource?.standalone_eligible) $('pahInstallSourceAction').value = 'acquire';
          });
        if (observation.standalone_eligible && observation.source_kind === 'git') {
          action('Repository updates', `Repository updates for ${label.textContent}`, async () => {
            closeManagerAcquisition(); closeManagerInstallation();
            $('pahEnvironmentDialog').close();
            await openComponentVersionsDialog(item.module_id);
          });
        }
        if (profile.workspace_id && item.registered && item.installation_status === 'metadata_present') {
          action(item.enabled ? 'Disable in workspace' : 'Enable in workspace',
            `${item.enabled ? 'Disable' : 'Enable'} ${label.textContent} in workspace`, async () => {
              if (item.enabled && !confirm(`Disable ${label.textContent} in this workspace? Its managed runtime may stop.`)) return;
              closeManagerAcquisition(); closeManagerInstallation();
              managerWorkspaceBusy = true; syncManagerActions();
              try { await saveWorkspaceModule(item.module_id, !item.enabled); }
              catch (error) { toast(error.message, true); }
              finally { managerWorkspaceBusy = false; await refreshEnvironmentModules(); }
            });
        }
      }
      row.append(actions);
      list.appendChild(row);
    }
    syncManagerActions();
    if (!modules.length) scope.textContent = 'No managed application declarations returned.';
  }

  async function refreshEnvironmentModules() {
    const request = ++environmentModuleRequest;
    managerObservation = null;
    $('pahManagerShared').textContent = 'Checking required source…';
    $('pahManagerJob').textContent = 'Checking installation status…';
    $('pahEnvironmentModuleList').replaceChildren();
    $('pahEnvironmentModuleScope').textContent = 'Checking local application status…';
    try {
      const profile = await api('/api/components/applications');
      if (request !== environmentModuleRequest) return;
      if (profile.schema !== 'pah-application-catalog@1') throw new Error('Unsupported application catalog response');
      renderEnvironmentModuleSummary(profile);
    } catch (error) {
      if (request !== environmentModuleRequest) return;
      $('pahManagerShared').textContent = 'Source status unavailable.';
      $('pahManagerJob').textContent = 'Status unavailable. Open installation diagnostics to check again.';
      $('pahEnvironmentModuleScope').textContent = `Application status unavailable — ${error.message}`;
    }
  }

  // Infrastructure is not an installed/enabled application and must not
  // contribute to the workspace's scientific-module count. Source presence
  // never implies a compatible installation in the PAH Python environment.
  async function refreshSharedInfrastructure() {
    const status = $('pahEnvironmentSharedStatus');
    const source = $('pahEnvironmentSharedSourceState');
    const assets = $('pahEnvironmentSharedAssets');
    if (!status || !source || !assets) return;
    const request = ++environmentSharedRequest;
    assets.textContent = '';
    source.textContent = 'Source location not checked';
    source.title = '';
    status.textContent = 'Checking local installation…';
    status.className = '';
    try {
      const data = await api('/api/infrastructure/shared');
      if (request !== environmentSharedRequest) return;
      const shared = data.shared || {};
      $('pahEnvironmentSharedInstall').dataset.sourceAvailable = String(!!shared.source_available);
      const labels = {
        ready: 'Ready', missing: 'Not installed', incompatible: 'Incompatible version',
        source_missing: 'Managed source missing', source_mismatch: 'Installation needs reconciliation', missing_assets: 'Installed assets or capabilities missing', interpreter_unavailable: 'PAH Python unavailable',
        check_failed: 'Readiness check failed', host_environment_mismatch: 'Restart with PAH environment', unavailable: 'Status unavailable',
      };
      const prefix = !shared.source_available ? 'Managed source missing' : (labels[shared.status] || 'Status unavailable');
      status.textContent = `${prefix}${shared.version ? ` · installed v${shared.version}` : ''}${shared.detail ? ` — ${shared.detail}` : ''}${shared.constraints?.length ? ` · requires ${shared.constraints.join(' and ')}` : ''}`;
      status.className = shared.ready ? 'pah-environment-ready' : 'pah-environment-warning';
      const sourceLabel = shared.source_available ? `Managed source${shared.source_version ? ' · v' + shared.source_version : ''}` : 'Managed source unavailable';
      source.textContent = `${sourceLabel}${shared.source_path ? ` — ${shared.source_path}` : ''}${shared.source_error ? ` — ${shared.source_error}` : ''}`;
      source.title = shared.source_path || '';
      assets.textContent = (shared.missing_assets || []).length ? `Missing or inaccessible shared assets/capabilities: ${shared.missing_assets.join(', ')}` : '';
    } catch (error) {
      if (request !== environmentSharedRequest) return;
      status.textContent = `Readiness unavailable — ${error.message}`;
      status.className = 'pah-environment-warning';
      source.textContent = 'Source location not checked';
    }
  }

  let environmentSourceRequest = 0;

  function renderEnvironmentSources(data) {
    const list = $('pahEnvironmentSourcesList');
    const status = $('pahEnvironmentSourcesStatus');
    list.replaceChildren();
    if (data?.schema !== 'pah-source-configuration@1' || !Array.isArray(data.components)) {
      throw new Error('Unexpected source configuration response.');
    }
    status.textContent = data.configuration_error || `Managed modules: ${data.config_path} — local observations only`;
    for (const item of data.components) {
      const row = document.createElement('li');
      const label = document.createElement('strong');
      label.textContent = item.label || item.component_id;
      row.append(label);
      const line = (text, className = 'small-muted') => {
        const span = document.createElement('span');
        span.className = className;
        span.textContent = text;
        row.append(span);
      };
      line(`${item.source_kind} · ${item.status}`, item.standalone_eligible ? 'pah-environment-ready' : 'pah-environment-warning');
      line(`Candidate (${item.origin}): ${item.candidate || 'None'}`);
      if (item.resolved_path && item.resolved_path !== item.candidate) line(`Resolved: ${item.resolved_path}`);
      line(item.diagnostic || '');
      list.append(row);
    }
  }

  async function refreshEnvironmentSources() {
    if (!$('pahEnvironmentSourcesList')) return;
    const request = ++environmentSourceRequest;
    $('pahEnvironmentSourcesList').replaceChildren();
    $('pahEnvironmentSourcesStatus').textContent = 'Checking canonical source configuration…';
    try {
      const data = await api('/api/components/source-configuration');
      if (request !== environmentSourceRequest) return;
      renderEnvironmentSources(data);
    } catch (error) {
      if (request !== environmentSourceRequest) return;
      $('pahEnvironmentSourcesStatus').textContent = `Source configuration unavailable — ${error.message}`;
    }
  }

  function selectEnvironmentPanel(key, {focus = false, refresh = true} = {}) {
    const tabs = [...document.querySelectorAll('[data-env-tab]')];
    const selected = tabs.find(tab => tab.dataset.envTab === key);
    if (!selected) return;
    if (key !== (acquireState.key === 'pah_shared' ? 'infrastructure' : 'applications') && !acquireState.busy) closeManagerAcquisition();
    if (key !== (installState.key === 'pah_shared' ? 'infrastructure' : 'applications')) closeManagerInstallation();
    for (const tab of tabs) {
      const active = tab === selected;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      $(tab.getAttribute('aria-controls')).hidden = !active;
    }
    if (focus) selected.focus();
    if (!refresh) return;
    if (key === 'workspace') document.dispatchEvent(new Event('pah:external-policy-open'));
    if (key === 'applications') refreshEnvironmentModules();
    if (key === 'infrastructure') refreshSharedInfrastructure();
    if (key === 'runtime') refreshEnvironment().catch(() => {});
    if (key === 'sources') refreshEnvironmentSources();
  }

  function openHostEnvironmentDialog(panel = null) {
    closeServiceMenus();
    refreshHostContextSummary();
    renderEnvironmentModuleSummary();
    if (!$('pahEnvironmentDialog').open) $('pahEnvironmentDialog').showModal();
    const selected = document.querySelector('[data-env-tab][aria-selected="true"]');
    selectEnvironmentPanel(panel || selected?.dataset.envTab || 'workspace', {focus: true});
  }

  function renderResearchWorkspaceSelectors() {
    const catalog = state.researchWorkspace.catalog || {workspaces: [], active_workspace_id: null};
    for (const id of ['researchWorkspaceSelect', 'workspaceDialogSelect']) {
      const select = $(id);
      if (!select) continue;
      const placeholder = id === 'researchWorkspaceSelect' ? 'Workspace…' : 'Choose workspace…';
      select.replaceChildren();
      const empty = document.createElement('option');
      empty.value = '';
      empty.textContent = placeholder;
      select.appendChild(empty);
      for (const workspace of catalog.workspaces || []) {
        const option = document.createElement('option');
        option.value = workspace.id;
        option.textContent = workspace.name;
        select.appendChild(option);
      }
      select.value = catalog.active_workspace_id || '';
    }
    refreshHostContextSummary();
  }

  function resetSharedRootEditor() {
    state.researchWorkspace.selectedRootId = null;
    for (const id of ['sharedRootId', 'sharedRootName', 'sharedRootPath', 'sharedRootTransport']) {
      if ($(id)) $(id).value = '';
    }
    if ($('sharedRootRole')) $('sharedRootRole').value = '';
    if ($('sharedRootSyncPolicy')) $('sharedRootSyncPolicy').value = 'externally_managed';
    document.querySelectorAll('.shared-root-chip').forEach(node => node.classList.remove('active'));
  }

  function editSharedRoot(root) {
    state.researchWorkspace.selectedRootId = root.id;
    $('sharedRootId').value = root.id || '';
    $('sharedRootName').value = root.name || '';
    $('sharedRootPath').value = root.local_path || '';
    $('sharedRootRole').value = root.role || '';
    $('sharedRootSyncPolicy').value = root.sync_policy || 'externally_managed';
    $('sharedRootTransport').value = root.transport_hint || '';
    document.querySelectorAll('.shared-root-chip').forEach(node => {
      node.classList.toggle('active', node.dataset.rootId === root.id);
    });
  }

  function renderSharedRoots() {
    const catalog = state.researchWorkspace.catalog || {shared_roots: [], resource_roles: [], sync_policies: []};
    const role = $('sharedRootRole');
    const priorRole = role.value;
    role.replaceChildren();
    const any = document.createElement('option');
    any.value = '';
    any.textContent = 'Any role';
    role.appendChild(any);
    for (const name of catalog.resource_roles || []) {
      const option = document.createElement('option');
      option.value = name;
      option.textContent = name;
      role.appendChild(option);
    }
    role.value = [...role.options].some(option => option.value === priorRole) ? priorRole : '';

    const policy = $('sharedRootSyncPolicy');
    const priorPolicy = policy.value || 'externally_managed';
    policy.replaceChildren();
    for (const name of catalog.sync_policies || []) {
      const option = document.createElement('option');
      option.value = name;
      option.textContent = name.replaceAll('_', ' ');
      policy.appendChild(option);
    }
    policy.value = [...policy.options].some(option => option.value === priorPolicy) ? priorPolicy : 'externally_managed';

    const holder = $('sharedRootsList');
    holder.replaceChildren();
    for (const root of catalog.shared_roots || []) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = `shared-root-chip${root.available ? '' : ' unavailable'}`;
      button.dataset.rootId = root.id;
      const name = document.createElement('span');
      name.textContent = root.name || root.id;
      const status = document.createElement('span');
      status.className = 'root-status';
      status.textContent = root.available ? 'available' : (root.local_path ? 'missing here' : 'unmapped here');
      button.append(name, status);
      button.addEventListener('click', () => editSharedRoot(root));
      holder.appendChild(button);
    }
    if (!(catalog.shared_roots || []).length) {
      const empty = document.createElement('span');
      empty.className = 'small-muted';
      empty.textContent = 'No registered roots yet.';
      holder.appendChild(empty);
    }
  }

  function renderWorkspaceResourceRows() {
    const catalog = state.researchWorkspace.catalog || {resource_roles: [], shared_roots: []};
    const workspace = activeResearchWorkspace();
    const holder = $('workspaceResourceRows');
    holder.replaceChildren();
    const status = $('workspaceDialogStatus');
    if (!workspace) {
      status.textContent = 'Create or activate a workspace to map resources.';
      return;
    }
    status.textContent = `Active: ${workspace.name}`;
    for (const role of catalog.resource_roles || []) {
      const current = workspace.resources?.[role] || null;
      const row = document.createElement('div');
      row.className = 'workspace-resource-row';
      row.dataset.role = role;

      const roleBox = document.createElement('div');
      roleBox.className = 'workspace-resource-role';
      roleBox.textContent = role;
      const roleStatus = document.createElement('small');
      if (!current) roleStatus.textContent = 'not assigned';
      else if (current.available) roleStatus.textContent = current.path || 'available';
      else roleStatus.textContent = current.path ? 'unavailable on this machine' : 'registered root not mapped here';
      roleBox.appendChild(roleStatus);

      const rootLabel = document.createElement('label');
      rootLabel.textContent = 'Registered root';
      const rootSelect = document.createElement('select');
      rootSelect.dataset.resourceRoot = role;
      const blank = document.createElement('option');
      blank.value = '';
      blank.textContent = 'Choose root…';
      rootSelect.appendChild(blank);
      for (const root of catalog.shared_roots || []) {
        const option = document.createElement('option');
        option.value = root.id;
        option.textContent = `${root.name || root.id}${root.available ? '' : ' (unavailable)'}`;
        rootSelect.appendChild(option);
      }
      rootSelect.value = current?.root_id || '';
      rootLabel.appendChild(rootSelect);

      const pathLabel = document.createElement('label');
      pathLabel.textContent = 'Subpath within root';
      const pathInput = document.createElement('input');
      pathInput.type = 'text';
      pathInput.placeholder = 'optional/relative/path';
      pathInput.spellcheck = false;
      pathInput.dataset.resourcePath = role;
      pathInput.value = current?.relative_path || '';
      pathLabel.appendChild(pathInput);

      const actions = document.createElement('div');
      actions.className = 'workspace-resource-actions';
      const save = document.createElement('button');
      save.type = 'button';
      save.textContent = 'Save';
      save.addEventListener('click', () => saveWorkspaceResource(role).catch(error => toast(error.message, true)));
      const clear = document.createElement('button');
      clear.type = 'button';
      clear.className = 'danger-lite';
      clear.textContent = 'Clear';
      clear.disabled = !current;
      clear.addEventListener('click', () => clearWorkspaceResource(role).catch(error => toast(error.message, true)));
      actions.append(save, clear);
      row.append(roleBox, rootLabel, pathLabel, actions);
      holder.appendChild(row);
    }
  }

  function renderResearchWorkspaceCatalog() {
    renderResearchWorkspaceSelectors();
    renderSharedRoots();
    renderWorkspaceResourceRows();
    renderWorkspaceModuleRows();
    renderModuleNavigation();
  }

  async function loadResearchWorkspaceCatalog() {
    const data = await api('/api/research-workspaces');
    state.researchWorkspace.catalog = data;
    renderResearchWorkspaceCatalog();
    return data;
  }

  async function activateResearchWorkspace(workspaceId) {
    if (!workspaceId) return;
    if (state.tabs.some(tab => tab.dirty) && !confirm('Activate another research workspace and discard unsaved editor changes?')) {
      renderResearchWorkspaceSelectors();
      return;
    }
    moduleNavigationRequest++;
    state.moduleProfile = {workspace_id: null, modules: [], categories: {}};
    renderModuleNavigation();
    try { await api(`/api/research-workspaces/${encodeURIComponent(workspaceId)}/activate`, {method: 'POST', body: '{}'}); }
    catch (error) { await loadResearchWorkspaceCatalog().catch(() => {}); await loadModuleProfile().catch(() => {}); throw error; }
    state.tabs = [];
    state.active = null;
    state.selectedTree = null;
    resetAnalyzerView();
    resetDocumentsView();
    resetReferencesView();
    renderTabs();
    showActive();
    await loadWorkspaceInfo();
    await loadResearchWorkspaceCatalog();
    await loadModuleProfile();
    const workspace = activeResearchWorkspace();
    toast(`Activated ${workspace?.name || workspaceId}`);
  }

  async function createResearchWorkspace() {
    await openWorkspaceInitialization();
  }

  async function saveSharedRoot() {
    const rootId = $('sharedRootId').value.trim();
    if (!rootId) return toast('Logical root ID is required.', true);
    const data = await api(`/api/shared-roots/${encodeURIComponent(rootId)}`, {
      method: 'PUT',
      body: JSON.stringify({
        name: $('sharedRootName').value.trim() || rootId,
        path: $('sharedRootPath').value.trim(),
        role: $('sharedRootRole').value || null,
        sync_policy: $('sharedRootSyncPolicy').value || 'externally_managed',
        transport_hint: $('sharedRootTransport').value.trim() || null,
      }),
    });
    state.researchWorkspace.catalog = data;
    renderResearchWorkspaceCatalog();
    const saved = (data.shared_roots || []).find(item => item.id === rootId) || data.shared_root;
    if (saved) editSharedRoot(saved);
    await loadWorkspaceInfo();
    toast(`Saved root ${rootId}`);
  }

  async function saveWorkspaceResource(role) {
    const workspace = activeResearchWorkspace();
    if (!workspace) return toast('Activate a research workspace first.', true);
    const rootId = document.querySelector(`[data-resource-root="${role}"]`)?.value || '';
    const relativePath = document.querySelector(`[data-resource-path="${role}"]`)?.value.trim() || '';
    if (!rootId) return toast(`Choose a registered root for ${role}.`, true);
    await api(`/api/research-workspaces/${encodeURIComponent(workspace.id)}/resources/${encodeURIComponent(role)}`, {
      method: 'PUT',
      body: JSON.stringify({root_id: rootId, relative_path: relativePath}),
    });
    await loadWorkspaceInfo();
    await loadResearchWorkspaceCatalog();
    toast(`Mapped ${role}`);
  }

  async function clearWorkspaceResource(role) {
    const workspace = activeResearchWorkspace();
    if (!workspace) return;
    await api(`/api/research-workspaces/${encodeURIComponent(workspace.id)}/resources/${encodeURIComponent(role)}`, {
      method: 'DELETE',
    });
    await loadWorkspaceInfo();
    await loadResearchWorkspaceCatalog();
    toast(`Cleared ${role}`);
  }

  async function openWorkspaceResourcesDialog() {
    await loadResearchWorkspaceCatalog();
    await loadModuleProfile();
    resetSharedRootEditor();
    $('workspaceResourcesDialog').showModal();
  }

  // ---------------------------------------------------------------------------
  // Workspace / files / editor
  // ---------------------------------------------------------------------------
  async function loadWorkspaceInfo() {
    const data = await api('/api/workspace');
    state.workspace = data.root;
    state.selectedWorkspaceId = data.workspace_id;
    state.selectedWorkspaceProject = data.workspace_project_id;
    if (data.git) state.git = data.git;
    state.overleaf.sync = null;
    if (state.researchWorkspace.catalog) {
      state.researchWorkspace.catalog.active_workspace_id = data.workspace_id || null;
      renderResearchWorkspaceSelectors();
      renderModuleNavigation();
    }
    if ($('overleafSyncMenuStatus')) $('overleafSyncMenuStatus').textContent = 'Manual';
    $('workspacePath').value = data.root || '';
    refreshHostContextSummary();

    const recent = $('recentWorkspaces');
    recent.innerHTML = '<option value="">Recent…</option>';
    for (const path of data.recent || []) {
      const option = document.createElement('option');
      option.value = path;
      option.textContent = path;
      recent.appendChild(option);
    }

    if (data.root) {
      await refreshTree();
      await refreshEnvironment().catch(() => {});
      await restartTerminal();
      $('emptyEditor').querySelector('h2').textContent = 'Open a file';
      $('emptyEditor').querySelector('p').textContent = 'Select a file from the project tree, or use Documents and References for research-focused work.';
    } else if (data.workspace_id) {
      $('tree').replaceChildren();
      $('emptyEditor').querySelector('h2').textContent = 'Repository Root not mapped';
      $('emptyEditor').querySelector('p').textContent = 'This research workspace is active. Map a repository resource to use the PAH code editor, or open Documents when a Document Root is mapped.';
    }
    await refreshAnalyzerStatus();
    await refreshDocumentStatus();
    await refreshReferenceStatus();
    await refreshMlLabStatus();
    await refreshFullTools({reloadActive: Boolean(data.root || data.resources?.documents?.available)});
    await refreshGitStatus();
  }

  async function openWorkspace(path) {
    if (state.tabs.some(tab => tab.dirty) && !confirm('Open another workspace and discard unsaved editor changes?')) return;
    moduleNavigationRequest++;
    state.moduleProfile = {workspace_id: null, modules: [], categories: {}};
    renderModuleNavigation();
    let data;
    try { data = await api('/api/workspace/open', {method: 'POST', body: JSON.stringify({path})}); }
    catch (error) { await loadResearchWorkspaceCatalog().catch(() => {}); await loadModuleProfile().catch(() => {}); throw error; }
    state.workspace = data.root;
    if (data.git) state.git = data.git;
    state.tabs = [];
    state.active = null;
    state.selectedTree = null;
    resetAnalyzerView();
    resetDocumentsView();
    resetReferencesView();
    renderTabs();
    showActive();
    await loadWorkspaceInfo();
    await loadResearchWorkspaceCatalog();
    await loadModuleProfile();
    toast(`Opened ${data.root}`);
  }

  function renderTreeNodes(nodes, container) {
    for (const node of nodes) {
      const wrap = document.createElement('div');
      const row = document.createElement('div');
      row.className = `tree-item ${node.type}`;
      row.dataset.path = node.path;
      row.dataset.type = node.type;

      const icon = document.createElement('span');
      icon.className = 'tree-icon';
      icon.textContent = node.type === 'dir' ? '▸' : '·';
      const name = document.createElement('span');
      name.textContent = node.name;
      row.append(icon, name);
      wrap.appendChild(row);

      if (node.type === 'dir') {
        const children = document.createElement('div');
        children.className = 'tree-children';
        children.hidden = true;
        wrap.appendChild(children);
        let loaded = false;

        row.addEventListener('dblclick', async () => {
          try {
            if (!loaded) {
              const data = await api(`/api/tree?path=${encodeURIComponent(node.path)}`);
              renderTreeNodes(data.tree || [], children);
              loaded = true;
            }
            children.hidden = !children.hidden;
            icon.textContent = children.hidden ? '▸' : '▾';
          } catch (error) {
            toast(error.message, true);
          }
        });
      } else {
        row.addEventListener('dblclick', () => openFile(node.path).catch(error => toast(error.message, true)));
      }

      row.addEventListener('click', event => {
        event.stopPropagation();
        document.querySelectorAll('.tree-item.selected').forEach(item => item.classList.remove('selected'));
        row.classList.add('selected');
        state.selectedTree = {path: node.path, type: node.type};
      });
      container.appendChild(wrap);
    }
  }

  async function refreshTree() {
    if (!state.workspace) return;
    const data = await api('/api/tree');
    const tree = $('tree');
    tree.innerHTML = '';
    renderTreeNodes(data.tree || [], tree);
  }

  async function openFile(path) {
    let tab = state.tabs.find(item => item.path === path);
    if (!tab) {
      const data = await api(`/api/file?path=${encodeURIComponent(path)}`);
      tab = {path: data.path, content: data.content, saved: data.content, language: data.language,
        sourceSha256: data.source_sha256, dirty: false};
      state.tabs.push(tab);
    }
    state.active = tab.path;
    renderTabs();
    showActive();
  }

  function renderTabs() {
    const tabs = $('tabs');
    tabs.innerHTML = '';
    for (const tab of state.tabs) {
      const el = document.createElement('div');
      el.className = `tab ${tab.path === state.active ? 'active' : ''}`;
      el.title = tab.path;
      el.innerHTML = `<span class="name"></span><span class="dirty">${tab.dirty ? '●' : ''}</span><span class="close">×</span>`;
      el.querySelector('.name').textContent = basename(tab.path);
      el.addEventListener('click', event => {
        if (event.target.classList.contains('close')) return;
        state.active = tab.path;
        renderTabs();
        showActive();
      });
      el.querySelector('.close').addEventListener('click', event => {
        event.stopPropagation();
        closeTab(tab.path);
      });
      tabs.appendChild(el);
    }
  }

  function closeTab(path) {
    const tab = state.tabs.find(item => item.path === path);
    if (tab?.dirty && !confirm(`Discard unsaved changes to ${path}?`)) return;
    const index = state.tabs.findIndex(item => item.path === path);
    if (tab?.editorSession) {
      tab.editorSession.destroy();
      tab.editorSession = null;
    }
    state.tabs.splice(index, 1);
    if (state.active === path) {
      state.active = state.tabs[Math.max(0, index - 1)]?.path || state.tabs[0]?.path || null;
    }
    renderTabs();
    showActive();
  }

  function showActive() {
    const tab = activeTab();
    const has = Boolean(tab);
    $('editorWrap').classList.toggle('hidden', !has);
    $('emptyEditor').style.display = has ? 'none' : 'grid';
    $('saveButton').disabled = !has;
    $('runButton').disabled = !has || !tab.path.toLowerCase().endsWith('.py');
    if (!has) {
      setText('fileStatus', 'No file open');
      setText('analysisFilePath', 'No file open');
      setText('documentFilePath', 'No file open');
      clearElement('fileEntities');
      refreshDocumentContext();
      refreshReferenceContext();
      return;
    }
    const session = ensureEditorSession(tab);
    if (editor && session && editor.session !== session) editor.setSession(session);
    if (editor) editor.resize(true);
    setText('fileStatus', `${tab.path}  •  ${tab.language}`);
    updateCursor();
    refreshAnalyzerFile().catch(error => toast(error.message, true));
    refreshDocumentContext();
    refreshReferenceContext();
  }

  function updateCursor() {
    if (!editor || !activeTab()) {
      setText('cursorStatus', '');
      return;
    }
    const position = editor.getCursorPosition();
    const range = editor.getSelectionRange();
    const selected = range && !range.isEmpty();
    const suffix = selected ? ' · Selection' : '';
    setText('cursorStatus', `Ln ${position.row + 1}, Col ${position.column + 1}${suffix}`);
  }

  async function saveActive() {
    const tab = activeTab();
    if (!tab) return;
    const data = await api('/api/file', {method: 'PUT', body: JSON.stringify({
      path: tab.path, content: tab.content, source_sha256: tab.sourceSha256,
    })});
    tab.saved = tab.content;
    tab.sourceSha256 = data.source_sha256;
    tab.dirty = false;
    if (data.analyzer_stale) markAnalyzerStaleLocal();
    renderTabs();
    await refreshArtifactUsage();
    toast(`Saved ${tab.path}`);
  }



  async function fsCreate(kind) {
    if (!state.workspace) return toast('Open a workspace first', true);
    const base = state.selectedTree
      ? (state.selectedTree.type === 'dir' ? state.selectedTree.path : parentPath(state.selectedTree.path))
      : '';
    const name = prompt(`${kind === 'dir' ? 'Folder' : 'File'} path relative to ${base || 'workspace root'}:`, '');
    if (!name) return;
    const path = [base, name].filter(Boolean).join('/');
    await api('/api/fs/create', {method: 'POST', body: JSON.stringify({path, kind})});
    if (kind === 'file' && path.toLowerCase().endsWith('.py')) markAnalyzerStaleLocal();
    await refreshTree();
    await refreshDocumentFiles();
    toast(`Created ${path}`);
  }

  async function fsRename() {
    const selected = state.selectedTree;
    if (!selected) return toast('Select an item first', true);
    const newName = prompt('New name:', basename(selected.path));
    if (!newName) return;
    const data = await api('/api/fs/rename', {method: 'POST', body: JSON.stringify({path: selected.path, new_name: newName})});
    remapOpenPath(selected.path, data.path, selected.type === 'dir');
    state.selectedTree = null;
    await refreshAnalyzerStatus();
    await refreshTree();
    await refreshDocumentFiles();
    toast(`Renamed to ${data.path}`);
  }

  async function fsMove() {
    const selected = state.selectedTree;
    if (!selected) return toast('Select an item first', true);
    const destination = prompt('Move to relative path or directory:', selected.path);
    if (!destination || destination === selected.path) return;
    const data = await api('/api/fs/move', {method: 'POST', body: JSON.stringify({path: selected.path, destination})});
    remapOpenPath(selected.path, data.path, selected.type === 'dir');
    state.selectedTree = null;
    await refreshAnalyzerStatus();
    await refreshTree();
    await refreshDocumentFiles();
    toast(`Moved to ${data.path}`);
  }

  function remapOpenPath(oldPath, newPath, isDir) {
    for (const tab of state.tabs) {
      if (tab.path === oldPath || (isDir && tab.path.startsWith(oldPath + '/'))) {
        const suffix = tab.path.slice(oldPath.length);
        if (state.active === tab.path) state.active = newPath + suffix;
        tab.path = newPath + suffix;
      }
    }
    renderTabs();
    showActive();
  }

  async function fsDelete() {
    const selected = state.selectedTree;
    if (!selected) return toast('Select an item first', true);
    if (!confirm(`Permanently delete ${selected.path}?`)) return;
    await api(`/api/fs?path=${encodeURIComponent(selected.path)}`, {method: 'DELETE'});
    for (const tab of [...state.tabs]) {
      if (tab.path === selected.path || (selected.type === 'dir' && tab.path.startsWith(selected.path + '/'))) {
        tab.dirty = false;
        closeTab(tab.path);
      }
    }
    state.selectedTree = null;
    await refreshAnalyzerStatus();
    await refreshTree();
    await refreshDocumentFiles();
    toast(`Deleted ${selected.path}`);
  }

  // ---------------------------------------------------------------------------
  // Managed component versions / dependency status
  function selectedComponentVersionKeys() {
    return Array.from(document.querySelectorAll('#componentVersionsRows input[data-component-key]:checked'))
      .map(input => input.dataset.componentKey)
      .filter(Boolean);
  }

  function componentVersionResult(message, kind = '') {
    const holder = $('componentVersionsResult');
    if (!holder) return;
    holder.textContent = String(message || '');
    holder.classList.toggle('error', kind === 'error');
    holder.classList.toggle('success', kind === 'success');
  }

  function componentVersionSelection() {
    const keys = selectedComponentVersionKeys();
    return keys.map(key => (state.componentVersions.snapshot?.components || []).find(item => item.key === key)).filter(Boolean);
  }

  function updateComponentVersionControls() {
    const {busy, stale, review, snapshot} = state.componentVersions;
    const locked = busy || Boolean(review);
    const items = componentVersionSelection();
    const eligible = !stale && items.length > 0 && items.every(item => item.local_update_candidate === true);
    const disabled = {
      componentVersionsRefresh: locked,
      componentVersionsFetch: locked || !eligible,
      componentVersionsAllowNetwork: locked || stale || snapshot?.network_refresh_permitted !== true,
      componentVersionsSelectAll: locked || stale,
      componentVersionsClear: locked,
      componentVersionsUpdateSelected: locked || !eligible || !items.some(item => item.behind > 0),
      componentVersionsSharedSource: locked,
      componentVersionsTest: locked || stale || !items.length || !items.every(item => item.source_available),
      componentVersionsApply: busy || stale || !review,
      componentVersionsCancelReview: busy,
      componentVersionsClose: busy,
    };
    for (const [id, value] of Object.entries(disabled)) {
      const element = $(id);
      if (!element) continue;
      element.disabled = Boolean(value);
      element.classList.toggle('busy', Boolean(busy));
    }
    if (disabled.componentVersionsAllowNetwork && $('componentVersionsAllowNetwork')) $('componentVersionsAllowNetwork').checked = false;
    for (const input of document.querySelectorAll('#componentVersionsRows input[data-component-key]')) {
      const item = snapshot?.components?.find(row => row.key === input.dataset.componentKey);
      input.disabled = locked || stale || !item?.source_available;
    }
    for (const button of document.querySelectorAll('#componentVersionsDialog [data-env-return]')) button.disabled = busy;
  }

  function setComponentVersionsBusy(busy) {
    state.componentVersions.busy = Boolean(busy);
    updateComponentVersionControls();
  }

  function clearComponentUpdateReview() {
    state.componentVersions.review = null;
    $('componentVersionsReview').hidden = true;
    $('componentVersionsReviewPlans').replaceChildren();
    updateComponentVersionControls();
  }

  function componentVersionDetail(item) {
    const details = [];
    if (item.dirty) details.push(`${(item.changes || []).length} working-tree change${(item.changes || []).length === 1 ? '' : 's'}`);
    if (Number(item.behind || 0) > 0) details.push(`${item.behind} behind cached upstream`);
    if (Number(item.ahead || 0) > 0) details.push(`${item.ahead} ahead of cached upstream`);
    if (item.source_available && !item.git_available) details.push('Git update unavailable for source-only repositories; installation and compatibility checks are separate');
    if (!item.source_available) details.push('Acquire its managed repository through Installation setup');
    if (item.detached) details.push('detached');
    else if (item.branch) details.push(item.branch);
    if (item.upstream_ref) details.push(`Tracking: ${item.upstream_ref}`);
    if (item.update_blockers?.length) details.push(`Blocked: ${item.update_blockers.join(', ').replaceAll('_', ' ')}`);
    if (item.diagnostic) details.push(item.diagnostic);
    return details.join(' · ');
  }

  function renderComponentVersions(snapshot, {preserveSelection = true} = {}) {
    state.componentVersions.snapshot = snapshot || null;
    state.componentVersions.stale = !snapshot;
    $('componentVersionsAllowNetwork').checked = false;
    const previous = preserveSelection ? new Set(selectedComponentVersionKeys()) : new Set();
    const rows = $('componentVersionsRows');
    if (!rows) return;
    rows.replaceChildren();

    const items = snapshot?.components || [];
    const actionable = Number(snapshot?.summary?.actionable || 0);
    const menuStatus = $('toolsComponentVersionsStatus');
    if (menuStatus) {
      if (!items.some(item => item.git_available)) menuStatus.textContent = 'No Git sources';
      else if (actionable) menuStatus.textContent = `${actionable} attention`;
      else menuStatus.textContent = 'Local status';
    }

    const compatibility = snapshot?.compatibility || {};
    const compatibilityText = compatibility.status && compatibility.status !== 'unknown'
      ? ` · compatibility ${compatibility.status}`
      : '';
    if ($('componentVersionsSummary')) {
      $('componentVersionsSummary').textContent = `${items.length} managed · ${actionable} need attention${compatibilityText}`;
    }
    if ($('componentVersionsFreshness')) {
      $('componentVersionsFreshness').textContent = snapshot?.last_fetch_at
        ? `Last successful selected refresh: ${new Date(snapshot.last_fetch_at).toLocaleString()} · other refs may be cached`
        : 'Local status · remote refs may be cached';
    }

    for (const item of items) {
      const row = document.createElement('tr');

      const selectCell = document.createElement('td');
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.dataset.componentKey = item.key;
      checkbox.checked = previous.has(item.key) && item.source_available;
      checkbox.disabled = !item.source_available;
      checkbox.addEventListener('change', () => {
        $('componentVersionsAllowNetwork').checked = false;
        updateComponentVersionControls();
      });
      checkbox.setAttribute('aria-label', `Select ${item.label}`);
      selectCell.appendChild(checkbox);
      row.appendChild(selectCell);

      const nameCell = document.createElement('td');
      const name = document.createElement('div');
      name.className = 'component-name-cell';
      const strong = document.createElement('strong');
      strong.textContent = item.label;
      const path = document.createElement('span');
      path.className = 'component-path';
      path.textContent = item.resolved_path || item.path;
      name.append(strong, path);
      nameCell.appendChild(name);
      row.appendChild(nameCell);

      for (const value of [item.checked_out_short, item.remote_head_short]) {
        const cell = document.createElement('td');
        const sha = document.createElement('span');
        sha.className = `component-sha${value ? '' : ' muted'}`;
        sha.textContent = value || '—';
        cell.appendChild(sha);
        row.appendChild(cell);
      }

      const statusCell = document.createElement('td');
      const pill = document.createElement('span');
      pill.className = `component-status-pill ${item.status || 'remote_unknown'}`;
      pill.textContent = item.status_label || item.status || 'Unknown';
      statusCell.appendChild(pill);
      const detailText = componentVersionDetail(item);
      if (detailText) {
        const detail = document.createElement('span');
        detail.className = 'component-version-detail';
        detail.textContent = detailText;
        statusCell.appendChild(detail);
      }
      row.appendChild(statusCell);
      rows.appendChild(row);
    }
    updateComponentVersionControls();
  }

  async function refreshComponentVersions({preserveSelection = true} = {}) {
    const data = await api('/api/components/status');
    renderComponentVersions(data, {preserveSelection});
    return data;
  }

  async function reloadComponentVersionStatus({preserveSelection = true} = {}) {
    if (state.componentVersions.busy || state.componentVersions.review) return;
    setComponentVersionsBusy(true);
    state.componentVersions.stale = true;
    componentVersionResult('Refreshing local component state…');
    try {
      await refreshComponentVersions({preserveSelection});
      componentVersionResult('Local status uses cached upstream refs. Select repositories to refresh, review or test. No network was contacted.');
    } catch (error) {
      componentVersionResult(`Local status unavailable: ${error.message}`, 'error');
    } finally {
      setComponentVersionsBusy(false);
    }
  }

  async function openComponentVersionsDialog(componentKey = null) {
    if (state.componentVersions.busy) return;
    closeServiceMenus();
    const dialog = $('componentVersionsDialog');
    if (!dialog || dialog.open) return;
    clearComponentUpdateReview();
    $('componentVersionsAllowNetwork').checked = false;
    dialog.showModal();
    await reloadComponentVersionStatus({preserveSelection: false});
    if (componentKey && dialog.open && !state.componentVersions.stale) {
      const input = [...document.querySelectorAll('#componentVersionsRows input[data-component-key]')].find(el => el.dataset.componentKey === componentKey);
      if (input && !input.disabled) { input.checked = true; updateComponentVersionControls(); }
      else componentVersionResult('Selected repository unavailable; inspect local status before proceeding.');
    }
  }

  function describeCompatibility(report) {
    if (!report) return '';
    const lines = [`Compatibility: ${report.ok ? 'PASS' : 'FAIL'}`];
    for (const item of report.results || []) {
      lines.push(`${item.status === 'passed' ? '✓' : item.status === 'skipped' ? '-' : '✗'} ${item.label}: ${item.status}`);
    }
    return lines.join('\n');
  }

  async function componentVersionAction(endpoint, payload, describe) {
    if (state.componentVersions.busy || state.componentVersions.stale) return;
    setComponentVersionsBusy(true);
    componentVersionResult('Working…');
    try {
      const data = await api(endpoint, {method: 'POST', body: JSON.stringify(payload)});
      renderComponentVersions(data);
      componentVersionResult(describe(data), data.compatibility_run?.ok === false ? 'error' : 'success');
      return data;
    } catch (error) {
      // A failed response can follow partial repository changes. Never retry a
      // mutation automatically, and require a fresh local observation first.
      state.componentVersions.stale = true;
      componentVersionResult(`${error.message}\nOutcome may be partial. Refresh Local before another action.`, 'error');
    } finally {
      setComponentVersionsBusy(false);
    }
  }

  async function fetchComponentRemoteStatus() {
    if ($('componentVersionsFetch').disabled) return;
    const keys = selectedComponentVersionKeys();
    const allow_network = false; // legacy wire field; host policy is authoritative
    $('componentVersionsAllowNetwork').checked = false;
    await componentVersionAction('/api/components/fetch', {keys, allow_network}, data =>
      `Refreshed ${(data.fetched || []).map(row => row.key).join(', ')}. No checked-out branch was advanced. Review cached commits separately.`);
  }

  async function reviewSelectedComponents() {
    if ($('componentVersionsUpdateSelected').disabled) return;
    const keys = selectedComponentVersionKeys();
    setComponentVersionsBusy(true);
    componentVersionResult('Preparing read-only update plans…');
    try {
      const data = await api('/api/components/update-plan', {method: 'POST', body: JSON.stringify({keys})});
      const plans = data.plans;
      const sha = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/;
      if (!Array.isArray(plans) || plans.length !== keys.length || plans.some((plan, i) =>
        plan.key !== keys[i] || plan.schema !== 'pah-repository-update-plan@1' ||
        !sha.test(plan.old) || !sha.test(plan.target) || !/^[0-9a-f]{64}$/.test(plan.plan_token) ||
        plan.remote_contacted !== false || plan.execution_authorized !== false || plan.package_installation !== false)) {
        throw new Error('Invalid or mismatched update plan response.');
      }
      const holder = $('componentVersionsReviewPlans');
      holder.replaceChildren();
      for (const plan of plans) {
        const entry = document.createElement('div');
        entry.className = 'component-review-plan';
        const label = document.createElement('strong');
        label.textContent = `${plan.key} · ${plan.branch}`;
        const details = document.createElement('pre');
        details.textContent = `${plan.path}\nTracking: ${plan.upstream_ref}\nCurrent: ${plan.old}\nTarget:  ${plan.target}\n${plan.old === plan.target ? 'No change' : `${plan.behind} commit(s) behind cached upstream`}`;
        entry.append(label, details);
        holder.appendChild(entry);
      }
      state.componentVersions.review = plans;
      $('componentVersionsReview').hidden = false;
      $('componentVersionsReviewTitle').focus();
      componentVersionResult('Review full commit IDs. Applying these plans is local-only and does not reinstall packages or run tests.');
    } catch (error) {
      clearComponentUpdateReview();
      state.componentVersions.stale = true;
      componentVersionResult(`${error.message} Refresh Local before reviewing again.`, 'error');
    } finally {
      setComponentVersionsBusy(false);
    }
  }

  async function applyReviewedComponents() {
    if ($('componentVersionsApply').disabled) return;
    const plans = state.componentVersions.review;
    const keys = plans.map(plan => plan.key);
    const plan_tokens = Object.fromEntries(plans.map(plan => [plan.key, plan.plan_token]));
    clearComponentUpdateReview(); // one use only, including failure
    await componentVersionAction('/api/components/update', {keys, plan_tokens}, data => {
      const updates = data.updated?.components || [];
      const lines = updates.map(item => `${item.key}: ${item.old} → ${item.new}${item.changed ? '' : ' (no change)'}`);
      return [...lines, 'Source update complete. Reconcile and verify installed packages separately before launching; restart PAH after host/shared changes.'].join('\n');
    });
  }

  async function testSelectedComponents() {
    if ($('componentVersionsTest').disabled) return;
    const keys = selectedComponentVersionKeys();
    await componentVersionAction('/api/components/test', {keys}, data => describeCompatibility(data.compatibility_run));
  }

  // Terminal / environment / execution
  // ---------------------------------------------------------------------------
  function xtermFitConstructor(scope = window) {
    return scope.FitAddon?.FitAddon || scope.FitAddon || null;
  }

  function appendTerminalHistory(data) {
    if (!data) return;
    state.terminalRawHistory += data;
    const max = 600_000;
    if (state.terminalRawHistory.length > max) {
      state.terminalRawHistory = state.terminalRawHistory.slice(-max);
    }
  }

  async function resizeTerminalPty(cols, rows) {
    if (!state.terminalId || !Number.isFinite(cols) || !Number.isFinite(rows)) return;
    try {
      await api('/api/terminal/resize', {
        method: 'POST',
        body: JSON.stringify({id: state.terminalId, cols: Math.max(2, Math.round(cols)), rows: Math.max(1, Math.round(rows))}),
      });
    } catch (_) {}
  }

  function fitDockedTerminal() {
    if (!terminal || !terminalFitAddon || state.panes.terminal.collapsed || isSurfaceDetached('terminal')) return;
    try {
      terminalFitAddon.fit();
      resizeTerminalPty(terminal.cols, terminal.rows);
    } catch (_) {}
  }

  function scheduleTerminalFit() {
    window.clearTimeout(scheduleTerminalFit._timer);
    scheduleTerminalFit._timer = window.setTimeout(fitDockedTerminal, 40);
  }

  function clearTerminalView({history = true} = {}) {
    if (history) state.terminalRawHistory = '';
    try { terminal?.clear(); } catch (_) {}
    const popup = surfaceWindow('terminal');
    try { popup?._pahTerminal?.clear?.(); } catch (_) {}
  }

  function replayDockedTerminal() {
    if (!terminal) return;
    try {
      terminal.reset();
      if (state.terminalRawHistory) terminal.write(state.terminalRawHistory);
    } catch (_) {}
  }

  function initTerminalEmulator() {
    const host = $('terminalEmulator');
    if (!host) return;
    if (!window.Terminal) {
      host.textContent = 'xterm.js is not vendored. Run: python3 scripts/vendor_xterm.py';
      host.classList.add('terminal-missing-runtime');
      return;
    }
    const FitCtor = xtermFitConstructor(window);
    terminal = new window.Terminal({
      cursorBlink: true,
      cursorStyle: 'block',
      convertEol: false,
      scrollback: 5000,
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace',
      fontSize: 12,
      lineHeight: 1.2,
      allowTransparency: false,
      theme: {
        background: '#0d0f13',
        foreground: '#d9e4d4',
        cursor: '#7ec8e3',
        cursorAccent: '#0d0f13',
        selectionBackground: '#285c75',
        black: '#14181d', red: '#e06c75', green: '#98c379', yellow: '#e5c07b', blue: '#61afef', magenta: '#c678dd', cyan: '#56b6c2', white: '#d7dae0',
        brightBlack: '#5c6370', brightRed: '#e88388', brightGreen: '#b1d196', brightYellow: '#ebcb8b', brightBlue: '#82bff5', brightMagenta: '#d19ae6', brightCyan: '#7bcad3', brightWhite: '#f0f3f6',
      },
    });
    if (FitCtor) {
      terminalFitAddon = new FitCtor();
      terminal.loadAddon(terminalFitAddon);
    }
    terminal.open(host);
    terminal.onData(data => terminalSend(data).catch(error => toast(error.message, true)));
    terminal.onResize(size => resizeTerminalPty(size.cols, size.rows));
    terminal.attachCustomKeyEventHandler(event => {
      // Preserve PAH's workspace shortcut while letting the shell receive normal
      // terminal keys (arrows, Tab, Ctrl+C, Ctrl+L, Ctrl+R, etc.).
      if (event.ctrlKey && event.altKey && event.key.toLowerCase() === 'k') return false;
      return true;
    });
    if ('ResizeObserver' in window) {
      terminalResizeObserver = new ResizeObserver(() => scheduleTerminalFit());
      terminalResizeObserver.observe(host);
    }
    scheduleTerminalFit();
  }

  async function startTerminal() {
    if (!state.workspace) return;
    if (state.terminalStartPromise) return state.terminalStartPromise;
    state.terminalStartPromise = (async () => {
      if (state.terminalId) {
        try { await api(`/api/terminal?id=${encodeURIComponent(state.terminalId)}`, {method: 'DELETE'}); } catch (_) {}
      }
      const data = await api('/api/terminal/start', {method: 'POST', body: '{}'});
      state.terminalId = data.id;
      state.terminalRawHistory = '';
      try { terminal?.reset(); } catch (_) {}
      clearInterval(state.terminalPoll);
      if (!isSurfaceDetached('terminal')) state.terminalPoll = setInterval(pollTerminal, 120);
      scheduleTerminalFit();
      return data.id;
    })();
    try {
      return await state.terminalStartPromise;
    } finally {
      state.terminalStartPromise = null;
    }
  }

  async function pollTerminal() {
    if (!state.terminalId || isSurfaceDetached('terminal')) return;
    try {
      const data = await api(`/api/terminal/read?id=${encodeURIComponent(state.terminalId)}`);
      if (data.output) {
        appendTerminalHistory(data.output);
        terminal?.write(data.output);
      }
      if (data.closed) {
        clearInterval(state.terminalPoll);
        state.terminalId = null;
      }
    } catch (_) {}
  }

  async function terminalSend(data) {
    if (!state.terminalId) await startTerminal();
    await api('/api/terminal/input', {method: 'POST', body: JSON.stringify({id: state.terminalId, data})});
  }

  async function pollDetachedTerminal() {
    if (!state.terminalId) return {output: '', closed: true};
    try {
      const data = await api(`/api/terminal/read?id=${encodeURIComponent(state.terminalId)}`);
      if (data.output) appendTerminalHistory(data.output);
      if (data.closed) state.terminalId = null;
      return data;
    } catch (_) {
      return {output: '', closed: false};
    }
  }

  function waitForPopupXterm(popup, timeoutMs = 2500) {
    return new Promise((resolve, reject) => {
      const started = Date.now();
      const check = () => {
        if (popup.closed) return reject(new Error('Detached terminal window was closed.'));
        if (popup.Terminal) return resolve();
        if (Date.now() - started > timeoutMs) return reject(new Error('xterm.js did not load in the detached terminal window.'));
        popup.setTimeout(check, 30);
      };
      check();
    });
  }

  async function writeDetachedTerminalShell(popup) {
    popup.document.open();
    popup.document.write(`<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>PAH — Terminal</title><link rel="stylesheet" href="/static/vendor/xterm/xterm.css"><style>html,body{margin:0;height:100%;background:#0d0f13;color:#d9dee7;font-family:Inter,system-ui,sans-serif}body{display:grid;grid-template-rows:36px minmax(0,1fr)}header{display:flex;align-items:center;gap:6px;padding:4px 8px;background:#171a21;border-bottom:1px solid #303642;font-size:12px}header strong{margin-right:auto}button{background:#252b35;color:#d9dee7;border:1px solid #303642;border-radius:3px;padding:4px 8px;cursor:pointer}button:hover{background:#303744}#terminal{min-width:0;min-height:0;overflow:hidden;padding:6px 8px 4px}.xterm{height:100%}</style><script src="/static/vendor/xterm/xterm.js"><\/script><script src="/static/vendor/xterm/addon-fit.js"><\/script></head><body><header><strong>PAH Terminal</strong><button id="interrupt">Ctrl+C</button><button id="clear">Clear</button><button id="restart">Restart</button><button id="reattach">Reattach</button></header><div id="terminal"></div></body></html>`);
    popup.document.close();
    await waitForPopupXterm(popup);
    const FitCtor = xtermFitConstructor(popup);
    const detached = new popup.Terminal({
      cursorBlink: true,
      scrollback: 5000,
      fontSize: 12,
      lineHeight: 1.2,
      fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace',
      theme: {background:'#0d0f13',foreground:'#d9e4d4',cursor:'#7ec8e3',selectionBackground:'#285c75'},
    });
    let fit = null;
    if (FitCtor) {
      fit = new FitCtor();
      detached.loadAddon(fit);
    }
    detached.open(popup.document.getElementById('terminal'));
    detached.onData(data => terminalSend(data).catch(error => toast(error.message, true)));
    detached.onResize(size => resizeTerminalPty(size.cols, size.rows));
    popup._pahTerminal = detached;
    popup._pahTerminalFit = fit;
    if (state.terminalRawHistory) detached.write(state.terminalRawHistory);
    const fitDetached = () => {
      try { fit?.fit(); resizeTerminalPty(detached.cols, detached.rows); } catch (_) {}
    };
    popup.addEventListener('resize', () => {
      popup.clearTimeout(popup._pahTerminalResize);
      popup._pahTerminalResize = popup.setTimeout(fitDetached, 50);
    });
    popup.document.getElementById('interrupt').onclick = () => terminalSend('\x03').catch(error => toast(error.message, true));
    popup.document.getElementById('clear').onclick = () => {
      state.terminalRawHistory = '';
      try { detached.clear(); terminal?.clear(); } catch (_) {}
    };
    popup.document.getElementById('restart').onclick = async () => {
      try { await restartTerminal(); detached.reset(); fitDetached(); } catch (error) { toast(error.message, true); }
    };
    popup.document.getElementById('reattach').onclick = () => reattachSurface('terminal', {activate: true, expand: true});
    popup._pahTerminalPoll = popup.setInterval(async () => {
      const data = await pollDetachedTerminal();
      if (data.output) detached.write(data.output);
    }, 120);
    fitDetached();
    detached.focus();
    popup.focus();
  }

  async function restartTerminal() {
    if (!state.workspace) return;
    await startTerminal();
  }

  async function refreshEnvironment() {
    const request = ++environmentPythonRequest;
    const summary = $('pahEnvironmentEditorPython');
    if (summary) summary.textContent = 'Checking editor Python…';
    const environmentStatus = $('toolsEnvironmentStatus');
    if (environmentStatus) environmentStatus.textContent = 'Checking';
    try {
      const data = await api('/api/environment');
      if (request !== environmentPythonRequest) return null;
      if (!environmentContextMatches(data)) throw new Error('Host editor context changed; refresh the host editor before editing its Python environment.');
      const unavailable = data.selected && data.selected_available === false;
      const selected = data.selected || 'system';
      if (environmentStatus) environmentStatus.textContent = unavailable ? 'Fallback' : data.is_venv ? basename(data.selected) : 'system';
      const text = `${data.version}\nInterpreter: ${data.interpreter}\nSelected environment: ${selected}${unavailable ? '\nSelected interpreter is missing; effective interpreter falls back to PAH process Python.' : ''}`;
      $('envStatus').textContent = text;
      if (summary) summary.textContent = text;
      return data;
    } catch (error) {
      if (request !== environmentPythonRequest) return null;
      if (environmentStatus) environmentStatus.textContent = 'Unavailable';
      if (summary) summary.textContent = `Editor Python unavailable — ${error.message}`;
      throw error;
    }
  }

  async function openEnvironmentDialog() {
    try {
      const data = await refreshEnvironment();
      if (!data) return;
      $('envPath').value = data.selected || '.venv';
      $('envDialog').showModal();
    } catch (error) {
      toast(error.message, true);
    }
  }

  async function changeEnvironment(action) {
    try {
      if (action === 'create') {
        await api('/api/environment/create', {method: 'POST', body: JSON.stringify({path: $('envPath').value || '.venv'})});
      } else if (action === 'select') {
        await api('/api/environment/select', {method: 'POST', body: JSON.stringify({path: $('envPath').value})});
      } else {
        await api('/api/environment/select', {method: 'POST', body: JSON.stringify({path: null})});
      }
      await refreshEnvironment();
      await restartTerminal();
      toast('Python environment updated');
    } catch (error) {
      toast(error.message, true);
    }
  }

  async function runActive() {
    const tab = activeTab();
    if (!tab) return;
    await saveActive();
    if (!state.terminalId) await startTerminal();
    const data = await api('/api/run', {
      method: 'POST',
      body: JSON.stringify({path: tab.path, terminal_id: state.terminalId, args: []}),
    });
    state.terminalId = data.terminal_id;
    if (isSurfaceDetached('terminal')) {
      surfaceWindow('terminal')?.focus();
    } else {
      setPaneCollapsed('terminal', false);
    }
    toast(`Running ${basename(tab.path)}`);
  }

  // ---------------------------------------------------------------------------
  // CodeAnalyzer integration
  // ---------------------------------------------------------------------------
  function resetAnalyzerView() {
    state.analyzer = {
      available: false,
      analyzed: false,
      stale: false,
      generation: 0,
      summary: null,
      overview: null,
      functions: [],
      selectedId: null,
      selectedEntity: null,
    };
    clearElement('fileEntities');
    setText('analysisFilePath', 'No file open');
    $('entityDetails').className = 'analysis-placeholder';
    $('entityDetails').textContent = 'Select an analyzed class, function, or method.';
    $('entityActions').classList.add('hidden');
    $('codeDocumentActions').classList.add('hidden');
    $('generateFileDocs').disabled = true;
    $('entityUsage').className = 'analysis-placeholder';
    $('entityUsage').textContent = 'Select an entity to inspect saved document links.';
    $('dependencyResults').className = 'analysis-placeholder';
    $('dependencyResults').textContent = 'Select an entity to inspect incoming and outgoing relationships.';
    $('similarityResults').className = 'analysis-placeholder';
    $('similarityResults').textContent = 'Similarity runs only when requested.';
    $('analysisOverview').className = 'analysis-placeholder';
    $('analysisOverview').textContent = 'Analyze the project to populate repository metrics.';
    $('matrixResults').className = 'analysis-placeholder';
    $('matrixResults').textContent = 'Not computed.';
    $('duplicateResults').className = 'analysis-placeholder';
    $('duplicateResults').textContent = 'Not computed.';
    $('clusterResults').className = 'analysis-placeholder';
    $('clusterResults').textContent = 'Not computed.';
    $('compareTarget').innerHTML = '<option value="">Compare with…</option>';
    $('compareButton').disabled = true;
    updateAnalyzerChrome();
  }

  function markAnalyzerStaleLocal() {
    if (!state.analyzer.analyzed) return;
    state.analyzer.stale = true;
    updateAnalyzerChrome();
  }

  function updateAnalyzerChrome() {
    const badge = $('analyzerBadge');
    badge.className = 'badge muted';
    const button = $('analyzeButton');
    const analyzerEnabled = workspaceModuleEnabled('code_analyzer');
    button.disabled = !state.workspace || !state.analyzer.available || !analyzerEnabled;
    button.textContent = state.analyzer.analyzed ? 'Re-analyze' : 'Analyze';
    $('generateProjectDocs').disabled = !state.analyzer.analyzed || state.analyzer.stale;

    if (!state.workspace) {
      badge.textContent = 'idle';
      setAnalyzerMessage('Open a workspace to use code analysis.');
      return;
    }
    if (!analyzerEnabled) {
      badge.className = 'badge muted';
      badge.textContent = 'disabled';
      setAnalyzerMessage('Code Analyzer is disabled for this research workspace. Enable it under Resources → Workspace modules.');
      return;
    }
    if (!state.analyzer.available) {
      badge.className = 'badge missing';
      badge.textContent = state.analyzer.importError ? 'import error' : 'module missing';
      setAnalyzerMessage(state.analyzer.importError
        ? `Code Analyzer import failed: ${state.analyzer.importError}`
        : 'Code Analyzer is unavailable in this PAH environment. Check its local installation with scripts/doctor.sh.', 'error');
      return;
    }
    if (!state.analyzer.analyzed) {
      badge.className = 'badge ready';
      badge.textContent = 'ready';
      setAnalyzerMessage('Analyzer available. Analysis runs only when you request it.');
      return;
    }
    if (state.analyzer.stale) {
      badge.className = 'badge stale';
      badge.textContent = 'stale';
      setAnalyzerMessage('Files changed after the last analysis. Existing results remain visible until you re-analyze.', 'warning');
      return;
    }
    badge.className = 'badge ready';
    badge.textContent = `current · ${state.analyzer.generation}`;
    setAnalyzerMessage('Analysis is current for the open workspace.');
  }

  function setAnalyzerMessage(message, kind = '') {
    const el = $('analyzerMessage');
    el.textContent = message;
    el.className = `analysis-message${kind ? ' ' + kind : ''}`;
  }

  async function refreshAnalyzerStatus() {
    const data = await api('/api/analyzer/status');
    state.analyzer.available = Boolean(data.available);
    state.analyzer.importError = typeof data.import_error === 'string' ? data.import_error : null;
    state.analyzer.analyzed = Boolean(data.analyzed);
    state.analyzer.stale = Boolean(data.stale);
    state.analyzer.generation = Number(data.generation || 0);
    state.analyzer.summary = data.summary || null;
    if (state.analyzer.analyzed && !state.analyzer.overview) {
      state.analyzer.overview = {summary: data.summary || {}, warnings: [], generation: data.generation, stale: data.stale};
    }
    updateAnalyzerChrome();
    if (state.analyzer.analyzed) {
      await loadAnalyzerFunctions();
      renderAnalyzerOverview();
      await refreshAnalyzerFile();
    }
  }

  async function analyzeProject() {
    const button = $('analyzeButton');
    button.disabled = true;
    button.classList.add('busy');
    button.textContent = 'Analyzing…';
    setAnalyzerMessage('Analyzing Python structure and relationships…');
    try {
      const data = await api('/api/analyzer/analyze', {method: 'POST', body: '{}'});
      state.analyzer.analyzed = true;
      state.analyzer.stale = false;
      state.analyzer.generation = Number(data.generation || state.analyzer.generation + 1);
      state.analyzer.summary = data.summary || {};
      state.analyzer.overview = data;
      state.analyzer.selectedId = null;
      state.analyzer.selectedEntity = null;
      await loadAnalyzerFunctions();
      renderAnalyzerOverview();
      clearRepositoryAnalysisResults();
      await refreshAnalyzerFile();
      updateAnalyzerChrome();
      toast(`Analyzed ${data.project_name || 'project'}`);
    } finally {
      button.classList.remove('busy');
      updateAnalyzerChrome();
    }
  }

  async function loadAnalyzerFunctions() {
    if (!state.analyzer.analyzed) return;
    const data = await api('/api/analyzer/functions');
    state.analyzer.functions = data.functions || [];
    populateCompareTargets();
  }

  function renderAnalyzerOverview() {
    const holder = $('analysisOverview');
    holder.className = '';
    holder.innerHTML = '';
    const summary = state.analyzer.overview?.summary || state.analyzer.summary || {};
    const keys = [
      ['python_files', 'Python files'],
      ['modules', 'Modules'],
      ['classes', 'Classes'],
      ['functions', 'Functions'],
      ['methods', 'Methods'],
      ['relationships', 'Relationships'],
      ['internal_imports', 'Internal imports'],
      ['external_imports', 'External imports'],
    ];
    const grid = document.createElement('div');
    grid.className = 'summary-grid';
    for (const [key, label] of keys) {
      const card = document.createElement('div');
      card.className = 'summary-card';
      card.innerHTML = '<div class="summary-value"></div><div class="summary-label"></div>';
      card.querySelector('.summary-value').textContent = summary[key] ?? 0;
      card.querySelector('.summary-label').textContent = label;
      grid.appendChild(card);
    }
    holder.appendChild(grid);

    const warnings = state.analyzer.overview?.warnings || [];
    if (warnings.length) {
      const list = document.createElement('ul');
      list.className = 'warning-list';
      for (const warning of warnings) {
        const li = document.createElement('li');
        li.textContent = warning;
        list.appendChild(li);
      }
      holder.appendChild(list);
    }
  }

  async function refreshAnalyzerFile() {
    const tab = activeTab();
    setText('analysisFilePath', tab ? tab.path : 'No file open');
    const holder = $('fileEntities');
    holder.replaceChildren();
    $('generateFileDocs').disabled = !tab || !state.analyzer.analyzed || state.analyzer.stale || !tab.path.toLowerCase().endsWith('.py');
    if (!tab || !state.analyzer.analyzed) return;

    const data = await api(`/api/analyzer/file?path=${encodeURIComponent(tab.path)}`);
    const entities = data.entities || [];
    if (!entities.length) {
      const empty = document.createElement('div');
      empty.className = 'analysis-placeholder';
      empty.textContent = tab.path.toLowerCase().endsWith('.py') ? 'No Python entities were extracted from this file.' : 'The active file is not part of the Python analysis catalog.';
      holder.appendChild(empty);
      return;
    }

    const currentStillVisible = entities.some(entity => entity.id === state.analyzer.selectedId);
    if (!currentStillVisible && state.analyzer.selectedEntity?.path !== tab.path) clearSelectedEntity();

    for (const entity of entities) {
      const row = document.createElement('button');
      row.className = `entity-item${entity.id === state.analyzer.selectedId ? ' selected' : ''}`;
      row.type = 'button';
      const line = entity.metadata?.line_start;
      row.innerHTML = '<div class="entity-main"><span class="entity-name"></span><span class="entity-type"></span></div><div class="entity-meta"></div>';
      row.querySelector('.entity-name').textContent = entity.qualified_name || entity.name;
      row.querySelector('.entity-type').textContent = entity.node_type;
      row.querySelector('.entity-meta').textContent = line ? `line ${line}` : (entity.metadata?.line_count ? `${entity.metadata.line_count} lines` : '');
      row.addEventListener('click', () => selectEntity(entity.id).catch(error => toast(error.message, true)));
      holder.appendChild(row);
    }
  }

  function clearSelectedEntity() {
    state.analyzer.selectedId = null;
    state.analyzer.selectedEntity = null;
    $('entityDetails').className = 'analysis-placeholder';
    $('entityDetails').textContent = 'Select an analyzed class, function, or method.';
    $('entityActions').classList.add('hidden');
    $('codeDocumentActions').classList.add('hidden');
    $('entityUsage').className = 'analysis-placeholder';
    $('entityUsage').textContent = 'Select an entity to inspect saved document links.';
    $('dependencyResults').className = 'analysis-placeholder';
    $('dependencyResults').textContent = 'Select an entity to inspect incoming and outgoing relationships.';
    $('similarityResults').className = 'analysis-placeholder';
    $('similarityResults').textContent = 'Similarity runs only when requested.';
    populateCompareTargets();
  }

  async function selectEntity(id) {
    const [entityData, dependencyData] = await Promise.all([
      api(`/api/analyzer/entity?id=${encodeURIComponent(id)}`),
      api(`/api/analyzer/dependencies?id=${encodeURIComponent(id)}`),
    ]);
    state.analyzer.selectedId = id;
    state.analyzer.selectedEntity = entityData.entity;
    renderEntity(entityData.entity);
    renderDependencies(dependencyData);
    populateCompareTargets();
    $('similarityResults').className = 'analysis-placeholder';
    $('similarityResults').textContent = 'Similarity runs only when requested.';
    await refreshAnalyzerFile();
    await refreshArtifactUsage();
  }

  function renderEntity(entity) {
    const holder = $('entityDetails');
    holder.className = 'entity-card';
    holder.innerHTML = '';
    const title = document.createElement('h4');
    title.textContent = entity.qualified_name || entity.name;
    holder.appendChild(title);

    const metadata = entity.metadata || {};
    const kv = document.createElement('div');
    kv.className = 'kv';
    const rows = [
      ['Type', entity.node_type],
      ['File', entity.path || '—'],
      ['Lines', metadata.line_start ? `${metadata.line_start}${metadata.line_end && metadata.line_end !== metadata.line_start ? '–' + metadata.line_end : ''}` : '—'],
      ['Signature', metadata.signature || '—'],
    ];
    for (const [key, value] of rows) {
      const k = document.createElement('div'); k.className = 'key'; k.textContent = key;
      const v = document.createElement('div'); v.textContent = value;
      kv.append(k, v);
    }
    holder.appendChild(kv);

    if (metadata.docstring) {
      const doc = document.createElement('div');
      doc.className = 'small-muted';
      doc.textContent = metadata.docstring;
      holder.appendChild(doc);
    }
    if (metadata.source_code) {
      const source = document.createElement('pre');
      source.textContent = metadata.source_code;
      holder.appendChild(source);
    }

    $('entityActions').classList.remove('hidden');
    $('codeDocumentActions').classList.toggle('hidden', !state.documents.available);
    populateDocumentTargets();
    const similarityAllowed = entity.node_type === 'function' || entity.node_type === 'method';
    $('similarButton').disabled = !similarityAllowed;
    $('generateDependencyDiagram').disabled = !state.documents.available || state.analyzer.stale;
    $('generateEntityDocs').disabled = state.analyzer.stale;
  }

  function renderDependencies(data) {
    const holder = $('dependencyResults');
    holder.className = '';
    holder.innerHTML = '';
    const groups = [
      ['Outgoing', data.outgoing || []],
      ['Incoming', data.incoming || []],
    ];
    for (const [title, rows] of groups) {
      const group = document.createElement('div');
      group.className = 'dep-group';
      const heading = document.createElement('div');
      heading.className = 'dep-title';
      heading.textContent = `${title} (${rows.length})`;
      group.appendChild(heading);
      if (!rows.length) {
        const empty = document.createElement('div');
        empty.className = 'small-muted';
        empty.textContent = 'None';
        group.appendChild(empty);
      } else {
        for (const row of rows) {
          const item = document.createElement('div');
          item.className = 'dep-row';
          const other = document.createElement('span');
          other.textContent = row.other?.qualified_name || row.other?.name || row.other?.id || 'unknown';
          const relation = document.createElement('span');
          relation.className = 'dep-rel';
          relation.textContent = row.relationship_type;
          item.append(other, relation);
          if (row.other?.id && !row.other.id.startsWith('external:')) {
            item.style.cursor = 'pointer';
            item.title = 'Inspect this entity';
            item.addEventListener('click', () => selectEntity(row.other.id).catch(error => toast(error.message, true)));
          }
          group.appendChild(item);
        }
      }
      holder.appendChild(group);
    }
  }

  function populateCompareTargets() {
    const select = $('compareTarget');
    const selected = state.analyzer.selectedId;
    const current = select.value;
    select.innerHTML = '<option value="">Compare with…</option>';
    for (const fn of state.analyzer.functions) {
      if (fn.id === selected) continue;
      const option = document.createElement('option');
      option.value = fn.id;
      option.textContent = fn.qualified_name || fn.name;
      select.appendChild(option);
    }
    if ([...select.options].some(option => option.value === current)) select.value = current;
    const entity = state.analyzer.selectedEntity;
    $('compareButton').disabled = !entity || !['function', 'method'].includes(entity.node_type) || !select.value;
  }

  async function openSelectedEntitySource() {
    const entity = state.analyzer.selectedEntity;
    if (!entity?.path) return;
    await openFile(entity.path);
    const startLine = Math.max(1, Number(entity.metadata?.line_start || 1));
    const endLine = Math.max(startLine, Number(entity.metadata?.line_end || startLine));
    if (!editor) return;
    const Range = window.ace.require('ace/range').Range;
    const lastRow = Math.min(endLine - 1, Math.max(0, editor.session.getLength() - 1));
    const firstRow = Math.min(startLine - 1, lastRow);
    const lastColumn = editor.session.getLine(lastRow).length;
    editor.focus();
    editor.selection.setRange(new Range(firstRow, 0, lastRow, lastColumn), false);
    editor.scrollToLine(firstRow, true, true);
    updateCursor();
  }

  async function computeSimilar() {
    const entity = state.analyzer.selectedEntity;
    if (!entity) return;
    const button = $('similarButton');
    button.disabled = true;
    const holder = $('similarityResults');
    holder.className = 'analysis-placeholder';
    holder.textContent = 'Computing global pairwise similarities…';
    try {
      const data = await api(`/api/analyzer/similar?id=${encodeURIComponent(entity.id)}&limit=8`);
      renderSimilarityNeighbors(data);
    } finally {
      button.disabled = false;
    }
  }

  function renderSimilarityNeighbors(data) {
    const holder = $('similarityResults');
    holder.className = '';
    holder.innerHTML = '';
    const list = document.createElement('div');
    list.className = 'result-list';
    for (const row of data.neighbors || []) {
      const button = document.createElement('button');
      button.className = 'result-row';
      button.type = 'button';
      button.innerHTML = '<div class="entity-main"><span class="entity-name"></span><span class="score"></span></div><div class="result-meta"></div>';
      button.querySelector('.entity-name').textContent = row.qualified_name || row.name;
      button.querySelector('.score').textContent = fmt(row.score, 3);
      button.querySelector('.result-meta').textContent = `${row.path || ''}${row.line_start ? ':' + row.line_start : ''}`;
      button.addEventListener('click', () => selectEntity(row.id).catch(error => toast(error.message, true)));
      list.appendChild(button);
    }
    holder.appendChild(list);
    const note = document.createElement('div');
    note.className = 'small-muted';
    note.textContent = `Mean repository pair similarity: ${fmt(data.summary?.mean_off_diagonal || 0, 3)}`;
    holder.appendChild(note);
  }

  async function compareSelected() {
    const left = state.analyzer.selectedId;
    const right = $('compareTarget').value;
    if (!left || !right) return;
    const holder = $('similarityResults');
    holder.className = 'analysis-placeholder';
    holder.textContent = 'Comparing selected functions…';
    const data = await api('/api/analyzer/compare', {
      method: 'POST',
      body: JSON.stringify({left_id: left, right_id: right}),
    });
    holder.className = '';
    holder.innerHTML = '';
    const top = document.createElement('div');
    top.className = 'analysis-row';
    top.innerHTML = '<div class="entity-main"><span class="entity-name"></span><span class="score"></span></div><div class="result-meta"></div>';
    top.querySelector('.entity-name').textContent = `${functionLabel(left)} ↔ ${functionLabel(right)}`;
    top.querySelector('.score').textContent = fmt(data.score, 3);
    top.querySelector('.result-meta').textContent = `context depth ${data.config?.context_depth ?? 1}`;
    holder.appendChild(top);
    for (const layer of data.layers || []) {
      const row = document.createElement('div');
      row.className = 'dep-row';
      row.innerHTML = `<span>distance ${layer.distance}</span><span class="dep-rel">combined ${fmt(layer.combined_similarity, 3)}</span>`;
      holder.appendChild(row);
    }
  }

  function clearRepositoryAnalysisResults() {
    $('matrixResults').className = 'analysis-placeholder';
    $('matrixResults').textContent = 'Not computed.';
    $('duplicateResults').className = 'analysis-placeholder';
    $('duplicateResults').textContent = 'Not computed.';
    $('clusterResults').className = 'analysis-placeholder';
    $('clusterResults').textContent = 'Not computed.';
  }

  function requireAnalysis() {
    if (!state.analyzer.analyzed) {
      toast('Analyze the project first.', true);
      return false;
    }
    return true;
  }

  async function computeMatrixSummary() {
    if (!requireAnalysis()) return;
    const button = $('matrixButton');
    button.disabled = true;
    setText('matrixResults', 'Computing pairwise matrix…');
    try {
      const data = await api('/api/analyzer/matrix', {method: 'POST', body: JSON.stringify({include_matrix: false})});
      renderMatrixSummary(data);
    } finally { button.disabled = false; }
  }

  function renderMatrixSummary(data) {
    const holder = $('matrixResults');
    holder.className = '';
    holder.innerHTML = '';
    const summary = data.summary || {};
    const rows = [
      ['Functions', summary.function_count ?? 0],
      ['Pairs computed', summary.computed_pair_count ?? 0],
      ['Mean', fmt(summary.mean_off_diagonal ?? 0, 3)],
      ['Maximum', fmt(summary.maximum_off_diagonal ?? 0, 3)],
      ['Minimum', fmt(summary.minimum_off_diagonal ?? 0, 3)],
    ];
    for (const [label, value] of rows) {
      const row = document.createElement('div');
      row.className = 'dep-row';
      row.innerHTML = '<span></span><span class="dep-rel"></span>';
      row.children[0].textContent = label;
      row.children[1].textContent = value;
      holder.appendChild(row);
    }
  }

  async function computeDuplicates() {
    if (!requireAnalysis()) return;
    const button = $('duplicatesButton');
    button.disabled = true;
    const holder = $('duplicateResults');
    holder.className = 'analysis-placeholder';
    holder.textContent = 'Computing duplicate candidates…';
    try {
      const threshold = Number($('duplicateThreshold').value || 0.65);
      const data = await api('/api/analyzer/duplicates', {
        method: 'POST',
        body: JSON.stringify({threshold, limit: 25, include_source: false}),
      });
      renderDuplicates(data);
    } finally { button.disabled = false; }
  }

  function renderDuplicates(data) {
    const holder = $('duplicateResults');
    holder.className = '';
    holder.innerHTML = '';
    const summary = data.summary || {};
    const summaryLine = document.createElement('div');
    summaryLine.className = 'small-muted';
    summaryLine.textContent = `${summary.matching_pair_count ?? 0} pairs ≥ ${fmt(summary.threshold ?? 0, 2)} · coverage ${fmt((summary.duplicate_function_coverage ?? 0) * 100, 1)}%`;
    holder.appendChild(summaryLine);
    const list = document.createElement('div');
    list.className = 'result-list';
    for (const candidate of data.candidates || []) {
      const row = document.createElement('div');
      row.className = 'analysis-row';
      row.innerHTML = '<div class="entity-main"><span class="entity-name"></span><span class="score"></span></div><div class="result-meta"></div>';
      row.querySelector('.entity-name').textContent = `${functionLabel(candidate.left_id)} ↔ ${functionLabel(candidate.right_id)}`;
      row.querySelector('.score').textContent = fmt(candidate.score, 3);
      row.querySelector('.result-meta').textContent = (candidate.explanation || []).slice(0, 2).join(' · ') || `${candidate.shared_factor_count || 0} shared factors`;
      list.appendChild(row);
    }
    holder.appendChild(list);
  }

  async function computeClusters() {
    if (!requireAnalysis()) return;
    const button = $('clustersButton');
    button.disabled = true;
    const holder = $('clusterResults');
    holder.className = 'analysis-placeholder';
    holder.textContent = 'Computing matrix and clusters…';
    try {
      const k = Number($('clusterK').value || 3);
      const data = await api('/api/analyzer/clusters', {method: 'POST', body: JSON.stringify({k})});
      renderClusters(data);
    } finally { button.disabled = false; }
  }

  function renderClusters(data) {
    const holder = $('clusterResults');
    holder.className = '';
    holder.innerHTML = '';
    const intro = document.createElement('div');
    intro.className = 'small-muted';
    intro.textContent = `${data.k} clusters · inertia ${fmt(data.inertia || 0, 3)} · ${data.iterations || 0} iterations`;
    holder.appendChild(intro);
    const list = document.createElement('div');
    list.className = 'result-list';
    for (const cluster of data.clusters || []) {
      const row = document.createElement('div');
      row.className = 'analysis-row';
      row.innerHTML = '<div class="entity-main"><span class="entity-name"></span><span class="score"></span></div><div class="result-meta"></div><div class="factor-list"></div>';
      row.querySelector('.entity-name').textContent = `Cluster ${cluster.cluster}`;
      row.querySelector('.score').textContent = String(cluster.size);
      row.querySelector('.result-meta').textContent = `Representative: ${functionLabel(cluster.representative_id)}`;
      row.querySelector('.factor-list').textContent = (cluster.common_factors || []).slice(0, 5).map(factor => factor.factor).join(' · ');
      list.appendChild(row);
    }
    holder.appendChild(list);
  }

  // ---------------------------------------------------------------------------
  // DocumentEngine integration + PAH-owned code → document bridge
  // ---------------------------------------------------------------------------
  function documentExtension(path) {
    const name = String(path || '').toLowerCase();
    if (name.endsWith('.markdown')) return '.markdown';
    const index = name.lastIndexOf('.');
    return index >= 0 ? name.slice(index) : '';
  }

  function quickDocumentRootMatchesRepository() {
    return Boolean(state.workspace && state.documents.projectRoot && state.workspace === state.documents.projectRoot);
  }

  function resetDocumentsView() {
    state.documents = {
      available: false,
      projectRoot: null,
      compilers: {latexmk: false, tectonic: false},
      files: [],
      normalizedDiagram: null,
    };
    setText('documentFilePath', 'No file open');
    setText('compilerStatus', 'Checking…');
    $('documentResults').className = 'analysis-placeholder';
    $('documentResults').textContent = 'Open Markdown, LaTeX, BibTeX, or .diagram content to use document-aware tools.';
    clearElement('documentFiles');
    $('documentActions').classList.add('hidden');
    $('parseDiagramButton').classList.add('hidden');
    $('normalizeDiagramButton').classList.add('hidden');
    $('compileLatexButton').classList.add('hidden');
    $('refreshCodeReferencesButton').classList.add('hidden');
    $('diagramInsertActions').classList.add('hidden');
    $('diagramDocumentTarget').innerHTML = '<option value="">Choose Markdown document…</option>';
    $('documentLinks').className = 'analysis-placeholder';
    $('documentLinks').textContent = 'Open Markdown or LaTeX to inspect PAH code/reference links.';
    $('documentTarget').innerHTML = '<option value="">Choose document…</option>';
    updateDocumentChrome();
  }

  function setDocumentMessage(message, kind = '') {
    const el = $('documentMessage');
    el.textContent = message;
    el.className = `analysis-message${kind ? ' ' + kind : ''}`;
  }

  function updateDocumentChrome() {
    const badge = $('documentBadge');
    badge.className = 'badge muted';
    if (!state.documents.projectRoot) {
      badge.textContent = 'docs idle';
      setDocumentMessage('Map an available Document Root (or Repository Root fallback) to use document tools.');
      return;
    }
    if (!state.documents.available) {
      badge.className = 'badge missing';
      badge.textContent = 'docs missing';
      setDocumentMessage('DocumentEngine is not installed. Install Research_Document_Workbench from its standalone repository and run scripts/setup.sh.', 'error');
      return;
    }
    badge.className = 'badge ready';
    badge.textContent = 'docs ready';
    if (quickDocumentRootMatchesRepository()) {
      setDocumentMessage('DocumentEngine available. Quick document actions use the repository-backed PAH editor.');
    } else {
      setDocumentMessage(`Document Workbench is bound to ${state.documents.projectRoot}. Open the full Documents workspace to edit that resource.`);
    }
  }

  async function refreshDocumentStatus() {
    const data = await api('/api/documents/status');
    state.documents.available = Boolean(data.available);
    state.documents.projectRoot = data.project_root || null;
    state.documents.compilers = data.compilers || {latexmk: false, tectonic: false};
    updateDocumentChrome();
    const enabled = Object.entries(state.documents.compilers).filter(([, value]) => value).map(([name]) => name);
    setText('compilerStatus', enabled.length ? `Available: ${enabled.join(', ')}` : 'No LaTeX compiler detected (latexmk or tectonic).');
    if (state.documents.available && state.documents.projectRoot) await refreshDocumentFiles();
    if (state.analyzer.selectedEntity) $('generateDependencyDiagram').disabled = !state.documents.available || state.analyzer.stale;
    refreshDocumentContext();
  }

  async function refreshDocumentFiles() {
    if (!state.documents.projectRoot || !state.documents.available) return;
    const data = await api('/api/documents/files');
    state.documents.files = data.files || [];
    const holder = $('documentFiles');
    holder.replaceChildren();
    if (!state.documents.files.length) {
      const empty = document.createElement('div');
      empty.className = 'analysis-placeholder';
      empty.textContent = 'No Markdown, LaTeX, BibTeX, or .diagram files found.';
      holder.appendChild(empty);
    } else {
      for (const item of state.documents.files) {
        const button = document.createElement('button');
        button.className = 'entity-item';
        button.type = 'button';
        button.innerHTML = '<div class="entity-main"><span class="entity-name"></span><span class="entity-type"></span></div><div class="entity-meta"></div>';
        button.querySelector('.entity-name').textContent = item.name;
        button.querySelector('.entity-type').textContent = item.extension.replace('.', '') || 'text';
        button.querySelector('.entity-meta').textContent = item.path;
        button.addEventListener('click', () => {
          if (quickDocumentRootMatchesRepository()) {
            openFile(item.path).catch(error => toast(error.message, true));
          } else {
            openWindowSurface('documents').catch(error => toast(error.message, true));
          }
        });
        holder.appendChild(button);
      }
    }
    populateDocumentTargets();
    populateReferenceDocumentTargets();
    populateDiagramTargets();
  }

  function populateDocumentTargets() {
    const select = $('documentTarget');
    const current = select.value;
    select.innerHTML = '<option value="">Choose document…</option>';
    if (!quickDocumentRootMatchesRepository()) {
      $('insertCodeReference').disabled = true;
      $('insertCodeSource').disabled = true;
      return;
    }
    for (const item of state.documents.files.filter(row => row.insert_target)) {
      const option = document.createElement('option');
      option.value = item.path;
      option.textContent = item.path;
      select.appendChild(option);
    }
    if ([...select.options].some(option => option.value === current)) select.value = current;
    const canInsert = Boolean(state.analyzer.selectedEntity && select.value && state.documents.available);
    $('insertCodeReference').disabled = !canInsert;
    $('insertCodeSource').disabled = !canInsert;
  }

  function populateDiagramTargets() {
    const select = $('diagramDocumentTarget');
    const current = select.value;
    select.innerHTML = '<option value="">Choose Markdown document…</option>';
    if (!quickDocumentRootMatchesRepository()) {
      $('insertDiagramDocument').disabled = true;
      return;
    }
    for (const item of state.documents.files.filter(row => ['.md', '.markdown'].includes(row.extension))) {
      const option = document.createElement('option');
      option.value = item.path;
      option.textContent = item.path;
      select.appendChild(option);
    }
    if ([...select.options].some(option => option.value === current)) select.value = current;
    const tab = activeTab();
    $('insertDiagramDocument').disabled = !tab || documentExtension(tab.path) !== '.diagram' || !select.value || !state.documents.available;
  }

  function refreshDocumentContext() {
    const tab = activeTab();
    state.documents.normalizedDiagram = null;
    setText('documentFilePath', tab ? tab.path : 'No file open');
    $('documentActions').classList.add('hidden');
    $('parseDiagramButton').classList.add('hidden');
    $('normalizeDiagramButton').classList.add('hidden');
    $('compileLatexButton').classList.add('hidden');
    $('refreshCodeReferencesButton').classList.add('hidden');
    $('diagramInsertActions').classList.add('hidden');
    renderDocumentLinks(null);

    if (!tab) {
      $('documentResults').className = 'analysis-placeholder';
      $('documentResults').textContent = 'Open a document file to use document-aware tools.';
      return;
    }
    if (!state.documents.available) {
      $('documentResults').className = 'analysis-placeholder';
      $('documentResults').textContent = 'The PAH editor remains available, but DocumentEngine-specific actions require the module.';
      return;
    }
    if (!quickDocumentRootMatchesRepository()) {
      $('documentResults').className = 'analysis-placeholder';
      $('documentResults').textContent = 'The PAH editor is repository-bound while Document Workbench is using a separate Document Root. Open the full Documents workspace for document editing and LaTeX compilation.';
      return;
    }

    const extension = documentExtension(tab.path);
    const recognized = ['.md', '.markdown', '.tex', '.bib', '.diagram'].includes(extension);
    if (!recognized) {
      $('documentResults').className = 'analysis-placeholder';
      $('documentResults').textContent = 'The active file is not a document type handled by DocumentEngine.';
      return;
    }

    $('documentActions').classList.remove('hidden');
    $('documentResults').className = 'analysis-placeholder';
    if (extension === '.diagram') {
      $('parseDiagramButton').classList.remove('hidden');
      $('diagramInsertActions').classList.remove('hidden');
      populateDiagramTargets();
      $('documentResults').textContent = 'Parse this .diagram source through DocumentEngine, normalize it, or insert its current Mermaid rendering into Markdown.';
    } else if (extension === '.tex') {
      $('compileLatexButton').classList.remove('hidden');
      $('refreshCodeReferencesButton').classList.remove('hidden');
      $('refreshCodeReferencesButton').disabled = !state.analyzer.analyzed || state.analyzer.stale;
      $('documentResults').textContent = 'Compile this LaTeX source in an isolated build workspace, or refresh bounded PAH code references from current analysis.';
    } else if (extension === '.bib') {
      $('documentResults').textContent = 'BibTeX is editable here; the Refs panel can import the current editor contents into the selected ReferenceManager library.';
    } else {
      $('refreshCodeReferencesButton').classList.remove('hidden');
      $('refreshCodeReferencesButton').disabled = !state.analyzer.analyzed || state.analyzer.stale;
      $('documentResults').textContent = 'Markdown is editable in PAH and can receive or refresh analyzer-backed code references and embedded source blocks.';
    }
    refreshArtifactUsage().catch(error => toast(error.message, true));
  }

  async function parseActiveDiagram() {
    const tab = activeTab();
    if (!tab || documentExtension(tab.path) !== '.diagram') return;
    const button = $('parseDiagramButton');
    button.disabled = true;
    try {
      const data = await api('/api/documents/diagram/parse', {
        method: 'POST',
        body: JSON.stringify({content: tab.content}),
      });
      state.documents.normalizedDiagram = data.normalized_source || null;
      $('normalizeDiagramButton').classList.toggle('hidden', !state.documents.normalizedDiagram);
      const holder = $('documentResults');
      holder.className = 'document-output';
      holder.replaceChildren();
      const kind = document.createElement('div');
      kind.className = 'document-kind';
      kind.textContent = `direction ${data.graph?.direction || '?'} · preset ${data.graph?.preset || '?'}`;
      const label = document.createElement('div');
      label.className = 'small-muted';
      label.textContent = 'Mermaid generated by DocumentEngine:';
      const pre = document.createElement('pre');
      pre.textContent = data.mermaid || '';
      holder.append(kind, label, pre);
    } finally {
      button.disabled = false;
    }
  }

  function useNormalizedDiagram() {
    const tab = activeTab();
    if (!tab || !state.documents.normalizedDiagram) return;
    setTabEditorContent(tab, state.documents.normalizedDiagram);
    tab.dirty = tab.content !== tab.saved;
    updateCursor();
    renderTabs();
    toast('Applied normalized .diagram source; save when ready.');
  }

  async function compileActiveLatex() {
    const tab = activeTab();
    if (!tab || documentExtension(tab.path) !== '.tex') return;
    await saveActive();
    const button = $('compileLatexButton');
    button.disabled = true;
    const holder = $('documentResults');
    holder.className = 'analysis-placeholder';
    holder.textContent = 'Compiling LaTeX in an isolated build workspace…';
    try {
      const data = await api('/api/documents/latex/compile', {
        method: 'POST',
        body: JSON.stringify({path: tab.path}),
      });
      holder.className = 'document-output';
      holder.replaceChildren();
      const status = document.createElement('div');
      status.className = data.success ? 'document-kind' : 'small-muted';
      status.textContent = data.success ? 'Compilation succeeded.' : (data.error || 'Compilation failed.');
      holder.appendChild(status);
      if (data.success && data.pdf_name) {
        const link = document.createElement('a');
        link.target = '_blank';
        link.rel = 'noopener';
        link.href = `/api/documents/build?build_id=${encodeURIComponent(data.build_id)}&filename=${encodeURIComponent(data.pdf_name)}`;
        link.textContent = `Open ${data.pdf_name}`;
        holder.appendChild(link);
      }
      if (data.log) {
        const pre = document.createElement('pre');
        pre.textContent = data.log;
        holder.appendChild(pre);
      }
    } finally {
      button.disabled = false;
    }
  }

  async function insertSelectedCode(includeSource) {
    const entity = state.analyzer.selectedEntity;
    const target = $('documentTarget').value;
    if (!entity || !target) return;
    const data = await api('/api/documents/code-snippet', {
      method: 'POST',
      body: JSON.stringify({entity_id: entity.id, target, include_source: includeSource}),
    });

    // Insert into PAH's editor buffer rather than silently writing the file. This
    // respects any unsaved target-document edits and gives the user final control.
    await openFile(target);
    const tab = activeTab();
    const separator = tab.content.trim().length ? '\n\n' : '';
    setTabEditorContent(tab, tab.content.replace(/\s*$/, '') + separator + data.snippet);
    tab.dirty = tab.content !== tab.saved;
    updateCursor();
    renderTabs();
    refreshDocumentContext();
    await refreshArtifactUsage();
    toast(includeSource ? 'Inserted refreshable code reference with source; save when ready.' : 'Inserted refreshable code reference; save when ready.');
  }

  // ---------------------------------------------------------------------------
  // PAH 0.5 cross-module workflows
  // ---------------------------------------------------------------------------
  function workflowSlug(value) {
    return String(value || 'artifact').replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^[._-]+|[._-]+$/g, '') || 'artifact';
  }

  async function generateDependencyDiagram() {
    const entity = state.analyzer.selectedEntity;
    if (!entity) return;
    if (state.analyzer.stale) return toast('Re-analyze before generating analyzer-backed artifacts.', true);
    if (!state.documents.available) return toast('DocumentEngine is required to validate generated .diagram files.', true);
    const defaultPath = `docs/diagrams/${workflowSlug(entity.qualified_name || entity.name)}_dependencies.diagram`;
    const target = prompt('Create editable dependency diagram at:', defaultPath);
    if (!target) return;
    const data = await api('/api/workflows/diagram/entity', {
      method: 'POST',
      body: JSON.stringify({entity_id: entity.id, target}),
    });
    await refreshTree();
    await refreshDocumentFiles();
    await openFile(data.path);
    toast(`Created ${data.path}`);
  }

  async function generateDocumentationScaffold(kind) {
    if (!state.analyzer.analyzed) return toast('Analyze the project first.', true);
    if (state.analyzer.stale) return toast('Re-analyze before generating analyzer-backed documentation.', true);
    const tab = activeTab();
    const entity = state.analyzer.selectedEntity;
    let defaultPath = 'docs/technical_overview.md';
    const payload = {kind};
    if (kind === 'entity') {
      if (!entity) return toast('Select an analyzed entity first.', true);
      payload.entity_id = entity.id;
      defaultPath = `docs/code/${workflowSlug(entity.qualified_name || entity.name)}.md`;
    } else if (kind === 'file') {
      if (!tab?.path?.toLowerCase().endsWith('.py')) return toast('Open an analyzed Python file first.', true);
      payload.path = tab.path;
      defaultPath = `docs/code/${workflowSlug(basename(tab.path).replace(/\.py$/i, ''))}.md`;
    }
    const target = prompt('Create documentation scaffold at:', defaultPath);
    if (!target) return;
    payload.target = target;
    const data = await api('/api/workflows/docs/scaffold', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    await refreshTree();
    if (state.documents.available) await refreshDocumentFiles();
    await openFile(data.path);
    toast(`Created ${kind} documentation scaffold.`);
  }

  async function insertActiveDiagramIntoDocument() {
    const diagramTab = activeTab();
    const target = $('diagramDocumentTarget').value;
    if (!diagramTab || documentExtension(diagramTab.path) !== '.diagram' || !target) return;
    const data = await api('/api/workflows/diagram/document-snippet', {
      method: 'POST',
      body: JSON.stringify({diagram_path: diagramTab.path, content: diagramTab.content, target}),
    });
    await openFile(target);
    const targetTab = activeTab();
    const separator = targetTab.content.trim().length ? '\n\n' : '';
    setTabEditorContent(targetTab, targetTab.content.replace(/\s*$/, '') + separator + data.snippet);
    targetTab.dirty = targetTab.content !== targetTab.saved;
    updateCursor();
    renderTabs();
    refreshDocumentContext();
    await refreshArtifactUsage();
    toast('Inserted linked Mermaid diagram; save when ready.');
  }

  async function refreshActiveCodeReferences() {
    const tab = activeTab();
    if (!tab || !['.md', '.markdown', '.tex'].includes(documentExtension(tab.path))) return;
    if (state.analyzer.stale) return toast('Re-analyze before refreshing code references.', true);
    const data = await api('/api/workflows/code/refresh', {
      method: 'POST',
      body: JSON.stringify({target: tab.path, content: tab.content}),
    });
    setTabEditorContent(tab, data.content);
    tab.dirty = tab.content !== tab.saved;
    updateCursor();
    renderTabs();
    await refreshArtifactUsage();
    const unresolved = (data.unresolved || []).length;
    const legacy = Number(data.legacy_count || 0);
    toast(`Refreshed ${data.refreshed || 0} code block(s)${unresolved ? ` · ${unresolved} unresolved` : ''}${legacy ? ` · ${legacy} legacy marker(s) unchanged` : ''}.`);
  }

  function renderUsageList(holderId, paths, emptyMessage) {
    const holder = $(holderId);
    holder.replaceChildren();
    if (!(paths || []).length) {
      holder.className = 'analysis-placeholder';
      holder.textContent = emptyMessage;
      return;
    }
    holder.className = 'result-list';
    for (const path of paths) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'result-row';
      button.textContent = path;
      button.addEventListener('click', () => openFile(path).catch(error => toast(error.message, true)));
      holder.appendChild(button);
    }
  }

  function renderDocumentLinks(documentData) {
    const holder = $('documentLinks');
    holder.replaceChildren();
    if (!documentData) {
      holder.className = 'analysis-placeholder';
      holder.textContent = 'Open Markdown or LaTeX to inspect PAH code/reference links.';
      return;
    }
    const code = documentData.code || [];
    const refs = documentData.references || [];
    const diagrams = documentData.diagrams || [];
    if (!code.length && !diagrams.length && !refs.length) {
      holder.className = 'analysis-placeholder';
      holder.textContent = 'No PAH code or reference markers in the current document buffer.';
      return;
    }
    holder.className = '';
    const codeTitle = document.createElement('div');
    codeTitle.className = 'dep-title';
    codeTitle.textContent = `Code links (${code.length})`;
    holder.appendChild(codeTitle);
    for (const row of code) {
      const item = document.createElement('div');
      item.className = 'dep-row';
      const name = document.createElement('span');
      name.textContent = row.entity || row.id || row.path || 'code entity';
      const mode = document.createElement('span');
      mode.className = 'dep-rel';
      mode.textContent = row.bounded ? (row.mode || 'reference') : 'legacy';
      item.append(name, mode);
      holder.appendChild(item);
    }
    const diagramTitle = document.createElement('div');
    diagramTitle.className = 'dep-title';
    diagramTitle.textContent = `Diagram links (${diagrams.length})`;
    holder.appendChild(diagramTitle);
    for (const row of diagrams) {
      const item = document.createElement('div');
      item.className = 'dep-row';
      const name = document.createElement('span');
      name.textContent = row.path || 'diagram';
      const kind = document.createElement('span');
      kind.className = 'dep-rel';
      kind.textContent = 'diagram';
      item.append(name, kind);
      item.style.cursor = row.path ? 'pointer' : '';
      if (row.path) item.addEventListener('click', () => openFile(row.path).catch(error => toast(error.message, true)));
      holder.appendChild(item);
    }
    const refTitle = document.createElement('div');
    refTitle.className = 'dep-title';
    refTitle.textContent = `Reference links (${refs.length})`;
    holder.appendChild(refTitle);
    for (const row of refs) {
      const item = document.createElement('div');
      item.className = 'dep-row';
      const name = document.createElement('span');
      name.textContent = row.bibkey || row.title || row.paper_id || 'paper';
      const kind = document.createElement('span');
      kind.className = 'dep-rel';
      kind.textContent = row.paper_id || 'reference';
      item.append(name, kind);
      holder.appendChild(item);
    }
  }

  async function refreshArtifactUsage() {
    if (!state.workspace) return;
    const tab = activeTab();
    const payload = {};
    if (state.analyzer.selectedEntity) payload.entity_id = state.analyzer.selectedEntity.id;
    if (state.references.selected) payload.paper_id = state.references.selected.PaperID;
    if (tab && ['.md', '.markdown', '.tex'].includes(documentExtension(tab.path))) {
      payload.document_path = tab.path;
      payload.document_content = tab.content;
    }
    if (!Object.keys(payload).length) {
      renderUsageList('entityUsage', [], 'Select an entity to inspect saved document links.');
      renderUsageList('referenceUsage', [], 'Select a paper to inspect saved document links.');
      renderDocumentLinks(null);
      return;
    }
    const data = await api('/api/workflows/links', {method: 'POST', body: JSON.stringify(payload)});
    if (payload.entity_id) {
      renderUsageList('entityUsage', data.entity_used_in || [], 'This entity is not referenced by any saved PAH document markers.');
    }
    if (payload.paper_id) {
      renderUsageList('referenceUsage', data.paper_used_in || [], 'This paper is not referenced by any saved PAH document markers.');
    }
    renderDocumentLinks(data.document || null);
  }

  // ---------------------------------------------------------------------------
  // ReferenceManager integration + PAH-owned reference → document bridge
  // ---------------------------------------------------------------------------
  function resetReferencesView() {
    state.references = {
      available: false,
      configured: false,
      libraryRoot: null,
      summary: null,
      papers: [],
      statuses: [],
      topics: [],
      selected: null,
    };
    $('referenceLibraryPath').value = '';
    $('referenceSearch').value = '';
    $('referenceStatusFilter').innerHTML = '<option value="">All statuses</option>';
    $('referenceTopicFilter').innerHTML = '<option value="">All topics</option>';
    clearElement('referencePapers');
    $('referenceDetails').className = 'analysis-placeholder';
    $('referenceDetails').textContent = 'Select a paper to inspect metadata.';
    $('referenceUsage').className = 'analysis-placeholder';
    $('referenceUsage').textContent = 'Select a paper to inspect saved document links.';
    $('referenceEditActions').classList.add('hidden');
    $('referenceToolsResult').className = 'analysis-placeholder';
    $('referenceToolsResult').textContent = 'Open a .bib file to import its current editor contents, or inspect duplicate groups.';
    $('referenceDocumentTarget').innerHTML = '<option value="">Choose Markdown/LaTeX document…</option>';
    updateReferenceChrome();
    refreshReferenceContext();
  }

  function setReferenceMessage(message, kind = '') {
    const el = $('referenceMessage');
    el.textContent = message;
    el.className = `analysis-message${kind ? ' ' + kind : ''}`;
  }

  function referenceSummaryText(summary) {
    if (!summary) return 'Library selected; sync or refresh to inspect papers.';
    const present = Number(summary.file_state_counts?.Present || 0);
    const cited = Number(summary.status_counts?.Cited || 0);
    return `${Number(summary.papers || 0)} papers · ${present} local PDFs · ${Number(summary.bibkey_count || 0)} BibKeys · ${cited} cited`;
  }

  function updateReferenceChrome() {
    const badge = $('referenceBadge');
    badge.className = 'badge muted';
    $('useWorkspaceLibrary').disabled = !state.workspace || !state.references.available;
    $('syncReferenceLibrary').disabled = !state.references.available || !state.references.configured;
    $('setReferenceLibrary').disabled = !state.references.available;
    if (!state.references.available) {
      badge.className = 'badge missing';
      badge.textContent = 'refs missing';
      setReferenceMessage('ReferenceManager is not installed. Install Research_Paper_Repository_Manager from its standalone repository and run scripts/setup.sh.', 'error');
      return;
    }
    if (!state.references.configured) {
      badge.textContent = 'refs idle';
      setReferenceMessage('ReferenceManager available. Choose a paper-library directory; it may be separate from the open code workspace.');
      return;
    }
    badge.className = 'badge ready';
    badge.textContent = 'refs ready';
    setReferenceMessage('Reference library connected. PAH can browse/edit lightweight metadata and insert existing BibKey citations into documents.');
  }

  async function refreshReferenceStatus() {
    const data = await api('/api/references/status');
    state.references.available = Boolean(data.available);
    state.references.configured = Boolean(data.configured);
    state.references.libraryRoot = data.library_root || null;
    state.references.summary = data.summary || null;
    $('referenceLibraryPath').value = state.references.libraryRoot || '';
    setText('referenceSummary', state.references.configured ? referenceSummaryText(state.references.summary) : 'No library selected.');
    updateReferenceChrome();
    if (state.references.available && state.references.configured) {
      await refreshReferencePapers();
    } else {
      clearElement('referencePapers');
    }
    populateReferenceDocumentTargets();
    refreshReferenceContext();
  }

  function replaceSelectOptions(select, values, emptyLabel) {
    const current = select.value;
    select.replaceChildren();
    const empty = document.createElement('option');
    empty.value = '';
    empty.textContent = emptyLabel;
    select.appendChild(empty);
    for (const value of values || []) {
      const option = document.createElement('option');
      option.value = value;
      option.textContent = value;
      select.appendChild(option);
    }
    if ([...select.options].some(option => option.value === current)) select.value = current;
  }

  async function refreshReferencePapers() {
    if (!state.references.available || !state.references.configured) return;
    const params = new URLSearchParams({
      q: $('referenceSearch').value || '',
      status: $('referenceStatusFilter').value || '',
      topic: $('referenceTopicFilter').value || '',
      limit: '500',
    });
    const data = await api(`/api/references/papers?${params.toString()}`);
    state.references.papers = data.papers || [];
    state.references.statuses = data.statuses || [];
    state.references.topics = data.topics || [];
    state.references.summary = data.summary || state.references.summary;
    replaceSelectOptions($('referenceStatusFilter'), state.references.statuses, 'All statuses');
    replaceSelectOptions($('referenceTopicFilter'), state.references.topics, 'All topics');
    setText('referenceSummary', `${referenceSummaryText(state.references.summary)} · showing ${Number(data.matched || 0)}${data.truncated ? '+' : ''}`);

    const holder = $('referencePapers');
    holder.replaceChildren();
    if (!state.references.papers.length) {
      const empty = document.createElement('div');
      empty.className = 'analysis-placeholder';
      empty.textContent = 'No references match the current filters.';
      holder.appendChild(empty);
      return;
    }
    for (const paper of state.references.papers) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = `entity-item${state.references.selected?.PaperID === paper.PaperID ? ' selected' : ''}`;
      const main = document.createElement('div');
      main.className = 'entity-main';
      const title = document.createElement('span');
      title.className = 'entity-name';
      title.textContent = paper.Title || paper.Filename || 'Untitled';
      const status = document.createElement('span');
      status.className = 'entity-type';
      status.textContent = paper.Status || '—';
      main.append(title, status);
      const meta = document.createElement('div');
      meta.className = 'entity-meta';
      const author = paper.Authors || '';
      const year = paper.Year || '';
      const topic = paper.Topic || '';
      meta.textContent = [author, year, topic].filter(Boolean).join(' · ');
      button.append(main, meta);
      button.addEventListener('click', () => selectReferencePaper(paper.PaperID).catch(error => toast(error.message, true)));
      holder.appendChild(button);
    }
  }

  async function selectReferencePaper(paperId) {
    const data = await api(`/api/references/paper?id=${encodeURIComponent(paperId)}`);
    state.references.selected = data.paper;
    renderReferenceDetails();
    await refreshReferencePapers();
    await refreshArtifactUsage();
  }

  function renderReferenceDetails() {
    const paper = state.references.selected;
    const holder = $('referenceDetails');
    holder.replaceChildren();
    if (!paper) {
      holder.className = 'analysis-placeholder';
      holder.textContent = 'Select a paper to inspect metadata.';
      $('referenceEditActions').classList.add('hidden');
      $('referenceUsage').className = 'analysis-placeholder';
      $('referenceUsage').textContent = 'Select a paper to inspect saved document links.';
      updateReferenceInsertButtons();
      return;
    }
    holder.className = 'entity-card';
    const title = document.createElement('h4');
    title.textContent = paper.Title || paper.Filename || 'Untitled';
    const kv = document.createElement('div');
    kv.className = 'kv';
    const entries = [
      ['Authors', paper.Authors || '—'],
      ['Year', paper.Year || '—'],
      ['Venue', paper.Venue || '—'],
      ['Topic', paper.Topic || '—'],
      ['BibKey', paper.BibKey || '—'],
      ['DOI', paper.DOI || '—'],
      ['File', paper.FileState || '—'],
    ];
    for (const [key, value] of entries) {
      const k = document.createElement('div'); k.className = 'key'; k.textContent = key;
      const v = document.createElement('div'); v.textContent = value;
      kv.append(k, v);
    }
    holder.append(title, kv);
    if (paper.Abstract) {
      const abstract = document.createElement('div');
      abstract.className = 'reference-abstract';
      abstract.textContent = paper.Abstract;
      holder.appendChild(abstract);
    }
    $('referenceEditActions').classList.remove('hidden');
    $('referenceStatusEdit').value = paper.Status || 'Needs Review';
    $('referenceNotesEdit').value = paper.Notes || '';
    const pdf = $('openReferencePdf');
    pdf.classList.toggle('hidden', !paper.pdf_available);
    if (paper.pdf_available) pdf.href = `/api/references/pdf?id=${encodeURIComponent(paper.PaperID)}`;
    updateReferenceInsertButtons();
  }

  function populateReferenceDocumentTargets() {
    const select = $('referenceDocumentTarget');
    const current = select.value;
    select.innerHTML = '<option value="">Choose Markdown/LaTeX document…</option>';
    if (!quickDocumentRootMatchesRepository()) {
      updateReferenceInsertButtons();
      return;
    }
    for (const item of (state.documents.files || []).filter(row => row.insert_target)) {
      const option = document.createElement('option');
      option.value = item.path;
      option.textContent = item.path;
      select.appendChild(option);
    }
    if ([...select.options].some(option => option.value === current)) select.value = current;
    updateReferenceInsertButtons();
  }

  function updateReferenceInsertButtons() {
    const paper = state.references.selected;
    const target = $('referenceDocumentTarget').value;
    const base = Boolean(paper && target && state.documents.available && state.workspace);
    $('insertReferenceCitation').disabled = !base || !String(paper?.BibKey || '').trim();
    $('insertReferenceNote').disabled = !base;
  }

  function refreshReferenceContext() {
    const tab = activeTab();
    const isBib = Boolean(tab && documentExtension(tab.path) === '.bib');
    $('importActiveBibtex').disabled = !isBib || !state.references.available || !state.references.configured;
    updateReferenceInsertButtons();
  }

  async function chooseReferenceLibrary(useWorkspace = false) {
    const url = useWorkspace ? '/api/references/library/use-workspace' : '/api/references/library';
    const options = {method: 'POST'};
    if (!useWorkspace) options.body = JSON.stringify({path: $('referenceLibraryPath').value});
    const data = await api(url, options);
    state.references.configured = Boolean(data.configured);
    state.references.libraryRoot = data.library_root || null;
    $('referenceLibraryPath').value = state.references.libraryRoot || '';
    state.references.selected = null;
    await refreshReferenceStatus();
    await refreshFullTools();
    if (isSurfaceDetached('references')) refreshDetachedSurface('references');
    else if (state.mode === 'references') loadToolFrame('references', true);
    toast(`Reference library: ${state.references.libraryRoot}`);
  }

  async function syncReferences() {
    const button = $('syncReferenceLibrary');
    button.disabled = true;
    try {
      const data = await api('/api/references/sync', {
        method: 'POST',
        body: JSON.stringify({detect_moves: true, extract_titles: false}),
      });
      await refreshReferenceStatus();
      toast(`Reference sync complete${data.added !== undefined ? ` · ${data.added} added` : ''}`);
    } finally {
      button.disabled = false;
      updateReferenceChrome();
    }
  }

  async function saveSelectedReference() {
    const paper = state.references.selected;
    if (!paper) return;
    const data = await api('/api/references/paper', {
      method: 'PUT',
      body: JSON.stringify({
        paper_id: paper.PaperID,
        status: $('referenceStatusEdit').value,
        notes: $('referenceNotesEdit').value,
      }),
    });
    state.references.selected = data.paper;
    state.references.summary = data.summary || state.references.summary;
    renderReferenceDetails();
    await refreshReferencePapers();
    toast('Reference metadata saved.');
  }

  async function insertSelectedReference(kind) {
    const paper = state.references.selected;
    const target = $('referenceDocumentTarget').value;
    if (!paper || !target) return;
    const data = await api('/api/references/document-snippet', {
      method: 'POST',
      body: JSON.stringify({paper_id: paper.PaperID, target, kind}),
    });
    await openFile(target);
    const tab = activeTab();
    const separator = tab.content.trim().length ? '\n\n' : '';
    setTabEditorContent(tab, tab.content.replace(/\s*$/, '') + separator + data.snippet);
    tab.dirty = tab.content !== tab.saved;
    updateCursor();
    renderTabs();
    refreshDocumentContext();
    refreshReferenceContext();
    await refreshArtifactUsage();
    toast(kind === 'citation' ? 'Inserted citation; save when ready.' : 'Inserted reference note; save when ready.');
  }

  async function importActiveBibtex() {
    const tab = activeTab();
    if (!tab || documentExtension(tab.path) !== '.bib') return toast('Open a .bib file first.', true);
    const button = $('importActiveBibtex');
    button.disabled = true;
    try {
      const data = await api('/api/references/bibtex/import', {
        method: 'POST',
        body: JSON.stringify({content: tab.content}),
      });
      const holder = $('referenceToolsResult');
      holder.className = 'document-output';
      holder.replaceChildren();
      const summary = document.createElement('div');
      summary.className = 'document-kind';
      summary.textContent = `${Number(data.entries || 0)} BibTeX entries · ${Number(data.matched || 0)} matched · ${Number(data.created || 0)} created`;
      holder.appendChild(summary);
      await refreshReferenceStatus();
    } finally {
      refreshReferenceContext();
    }
  }

  async function showReferenceDuplicates() {
    const holder = $('referenceToolsResult');
    holder.className = 'analysis-placeholder';
    holder.textContent = 'Checking duplicate groups…';
    const data = await api('/api/references/duplicates');
    holder.className = 'result-list';
    holder.replaceChildren();
    if (!(data.groups || []).length) {
      const empty = document.createElement('div');
      empty.className = 'analysis-placeholder';
      empty.textContent = 'No duplicate groups detected.';
      holder.appendChild(empty);
      return;
    }
    for (const [index, group] of data.groups.entries()) {
      const row = document.createElement('div');
      row.className = 'analysis-row';
      const names = group.map(paper => paper.Title || paper.Filename || paper.PaperID).join(' ↔ ');
      row.textContent = `Group ${index + 1}: ${names}`;
      holder.appendChild(row);
    }
  }

  // ---------------------------------------------------------------------------
  // Event wiring
  // ---------------------------------------------------------------------------
  // UCA-06.3: publish on explicit user action, never on unsaved cursor changes.
  $('ucaEditorShareSelection')?.addEventListener('click', () => {
    const status=$('ucaEditorShareStatus'), tab=activeTab();
    if(state.mode!=='uca' || !tab || tab.dirty || !editor || !state.workspace ||
        !globalThis.crypto?.subtle) {
      if(status)status.textContent='Save the active file before sharing its source selection.';
      return;
    }
    const range=editor.getSelectionRange();
    const begin=range.start.row+1, end=range.end.row+1;
    if(end-begin>79) {if(status)status.textContent='Select at most 80 source lines.';return;}
    window.dispatchEvent(new CustomEvent('pah:uca-source-selection-request',
      {detail:{producer:'editor',relative_path:tab.path,start_line:begin,end_line:end}}));
    if(status)status.textContent='Verifying selected source revision…';
  });
  window.addEventListener('pah:uca-navigation-status', event=>{
    if(event.detail?.producer==='editor' && $('ucaEditorShareStatus'))
      $('ucaEditorShareStatus').textContent=event.detail.ok
        ? `Verified source: ${event.detail.path}:${event.detail.line}`
        : `Navigation unavailable: ${event.detail.error}`;
  });
  // UCA-06: navigate the authoritative existing editor only after the loaded
  // disk revision matches the producer's server-verified source fingerprint.
  let ucaNavigationTicket = 0;
  let ucaSourceMarker = null;
  const clearUcaSourceMarker = () => {
    if (ucaSourceMarker) {
      try { ucaSourceMarker.session.removeMarker(ucaSourceMarker.id); } catch (_) { /* closed tab/session */ }
      ucaSourceMarker = null;
    }
  };
  window.addEventListener('pah:uca-navigate-editor', async event => {
    const selection = event.detail?.selection;
    if (state.mode !== 'uca' || !selection || selection.schema !== 'pah.source-selection@1' ||
        !['pypique', 'code_analyzer'].includes(selection.producer) ||
        selection.workspace_id !== selection.workspace ||
        selection.project_id !== selection.workspace_id ||
        !/^repo-[0-9a-f]{64}$/.test(selection.repository_id || '') ||
        $('researchWorkspaceSelect')?.value !== selection.workspace ||
        state.workspace !== selection.repository) return;
    const ticket = ++ucaNavigationTicket, workspaceRoot = state.workspace;
    const stillCurrent = () => ticket === ucaNavigationTicket && state.workspace === workspaceRoot &&
      state.mode === 'uca' && $('researchWorkspaceSelect')?.value === selection.workspace &&
      $('workspacePath')?.value === selection.repository && activeTab()?.path === selection.relative_path;
    try {
      // Open through PAH's existing authorized file API; never bypass its path checks.
      await openFile(selection.relative_path);
      if (!stillCurrent()) return;
      const tab = activeTab();
      if (!tab || tab.dirty || !globalThis.crypto?.subtle || !globalThis.TextEncoder)
        throw new Error('Source is unavailable, modified, or unsaved');
      // Prefer the exact byte hash issued with /api/file. Path.read_text() does
      // newline translation, so re-encoding tab.saved can disagree on CRLF.
      let hash = tab.sourceSha256;
      if (!/^[0-9a-f]{64}$/.test(hash || '')) {
        const bytes = new TextEncoder().encode(tab.saved);
        const digest = await crypto.subtle.digest('SHA-256', bytes);
        hash = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2,'0')).join('');
      }
      if (!stillCurrent()) return;
      if (hash !== selection.source_sha256) throw new Error('Editor source revision differs from current disk verification');
      if (!editor) throw new Error('Ace editor is unavailable');
      // The editor may have just been docked or resized. Reveal only after its
      // layout has had a frame to settle; stale asynchronous selections are discarded.
      const {revealAceSource} = await import('./uca-ace-source-target.mjs');
      await new Promise(resolve => window.requestAnimationFrame(resolve));
      if (!stillCurrent() || editor.session !== tab.editorSession || tab.dirty) return;
      ucaSourceMarker = revealAceSource(editor, window.ace, selection, ucaSourceMarker);
      const kind = selection.source_origin === 'current_location_only'
        ? 'Current-file location (scan revision unverified)' : 'Source location';
      toast(`${kind}: ${selection.relative_path}:${selection.start_line}`);
    } catch(error) { if(ticket===ucaNavigationTicket) toast(`UCA navigation blocked: ${error.message}`,true); }
  });
  $('researchWorkspaceSelect')?.addEventListener('change',()=>{ucaNavigationTicket++;clearUcaSourceMarker();});
  $('workspacePath')?.addEventListener('change',()=>{ucaNavigationTicket++;clearUcaSourceMarker();});
  $('openWorkspace')?.addEventListener('click',()=>{ucaNavigationTicket++;clearUcaSourceMarker();});
  window.addEventListener('pah:uca-mode', event => {
    if(!event.detail?.active){ucaNavigationTicket++;clearUcaSourceMarker();}
  });

  window.addEventListener('pah:uca-editor-layout', () => {
    if (state.mode === 'uca' && editor) window.requestAnimationFrame(() => editor.resize(true));
  });
  $('openCodeAnalysisLab')?.addEventListener('click', () => openCodeAnalysisLab().catch(error => toast(error.message, true)));
  $('openMlLab')?.addEventListener('click', () => openMlLab().catch(error => toast(error.message, true)));
  $('mlLabRefreshArtifacts')?.addEventListener('click', () => refreshMlLabStatus().catch(error => toast(error.message, true)));
  $('mlLabReload')?.addEventListener('click', () => reloadMlLab().catch(error => toast(error.message, true)));
  $('mlLabOpenWindow')?.addEventListener('click', () => { if (state.mlLab.url) window.open(state.mlLab.url, '_blank', 'noopener'); else openMlLab().catch(error => toast(error.message, true)); });
  $('mlLabBackWorkspace')?.addEventListener('click', () => setMode('workspace').catch(error => toast(error.message, true)));
  $('codeAnalysisBackWorkspace')?.addEventListener('click', () => setMode('workspace').catch(error => toast(error.message, true)));

  document.querySelectorAll('.mode-button[data-mode]').forEach(button => {
    button.addEventListener('click', () => (button.dataset.mode === 'analysis' ? launchRegisteredModule('code_analyzer') : openWindowSurface(button.dataset.mode)).catch(error => toast(error.message, true)));
  });
  document.querySelectorAll('[data-menu-toggle]').forEach(button => {
    button.addEventListener('click', event => {
      event.stopPropagation();
      toggleServiceMenu(button.dataset.menuToggle);
    });
  });
  document.querySelectorAll('[data-service-action="open"]').forEach(button => {
    button.addEventListener('click', () => openWindowSurface(button.dataset.serviceTool).catch(error => toast(error.message, true)));
  });
  document.querySelectorAll('[data-tool-reload]').forEach(button => {
    button.addEventListener('click', () => reloadTool(button.dataset.toolReload).catch(error => toast(error.message, true)));
  });
  document.querySelectorAll('[data-tool-detach]').forEach(button => {
    button.addEventListener('click', () => {
      closeServiceMenus();
      detachSurface(button.dataset.toolDetach).catch(error => toast(error.message, true));
    });
  });
  document.querySelectorAll('[data-pane-target]').forEach(button => {
    button.addEventListener('click', () => {
      const pane = button.dataset.paneTarget;
      closeServiceMenus();
      if (pane === 'terminal' && isSurfaceDetached('terminal')) {
        surfaceWindow('terminal')?.focus();
        return;
      }
      togglePane(pane);
    });
  });
  document.addEventListener('click', event => {
    if (!event.target.closest('.mode-launcher')) closeServiceMenus();
  });
  function handleWorkspaceSaveShortcut(event) {
    const modifier = event.ctrlKey || event.metaKey;
    if (!modifier || event.altKey || event.shiftKey || event.key.toLowerCase() !== 's') return false;
    if (event.defaultPrevented || !['workspace', 'uca'].includes(state.mode) || !activeTab()) return false;
    event.preventDefault();
    if (!event.repeat) saveActive().catch(error => toast(error.message, true));
    return true;
  }

  document.addEventListener('keydown', event => {
    if (handleWorkspaceSaveShortcut(event)) return;
    if (event.key === 'Escape') closeServiceMenus();
    if (!(event.ctrlKey && event.altKey) || event.metaKey) return;

    if (event.code === 'KeyP') {
      event.preventDefault();
      togglePane('project');
    } else if (event.code === 'KeyO') {
      event.preventDefault();
      togglePane('context');
    } else if (event.code === 'KeyK') {
      event.preventDefault();
      if (isSurfaceDetached('terminal')) surfaceWindow('terminal')?.focus();
      else togglePane('terminal');
    } else if (event.code === 'KeyE') {
      event.preventDefault();
      focusWorkspaceEditor().catch(error => toast(error.message, true));
    }
  });
  $('openFullAnalysis').onclick = () => launchRegisteredModule('code_analyzer').catch(error => toast(error.message, true));
  $('openFullDocuments').onclick = () => openWindowSurface('documents').catch(error => toast(error.message, true));
  $('openFullReferences').onclick = () => openWindowSurface('references').catch(error => toast(error.message, true));

  $('openWorkspace').onclick = () => openWorkspace($('workspacePath').value).catch(error => toast(error.message, true));
  $('workspacePath').addEventListener('keydown', event => { if (event.key === 'Enter') $('openWorkspace').click(); });
  $('recentWorkspaces').onchange = event => { if (event.target.value) openWorkspace(event.target.value).catch(error => toast(error.message, true)); };
  $('researchWorkspaceSelect').onchange = event => { if (event.target.value) activateResearchWorkspace(event.target.value).catch(error => toast(error.message, true)); };
  $('workspaceNewButton').onclick = () => openWorkspaceInitialization().catch(error => toast(error.message, true));
  $('workspaceResourcesButton').onclick = () => openWorkspaceResourcesDialog().catch(error => toast(error.message, true));
  $('workspaceResourcesClose').onclick = () => $('workspaceResourcesDialog').close();
  $('workspaceDialogSelect').onchange = event => { if (event.target.value) activateResearchWorkspace(event.target.value).catch(error => toast(error.message, true)); };
  $('workspaceCreateButton').onclick = () => createResearchWorkspace().catch(error => toast(error.message, true));
  $('workspaceCreateName').addEventListener('keydown', event => { if (event.key === 'Enter') createResearchWorkspace().catch(error => toast(error.message, true)); });
  $('workspaceInitCancel').onclick = () => $('workspaceInitializationDialog').close();
  $('workspaceInitPreset').onchange = event => {
    if (event.target.value === 'custom') {
      markWorkspaceInitializationCustom();
      validateWorkspaceInitialization();
      return;
    }
    applyWorkspaceInitializationPreset(event.target.value);
  };
  $('workspaceInitName').addEventListener('input', validateWorkspaceInitialization);
  $('workspaceInitCreate').onclick = () => submitWorkspaceInitialization().catch(error => toast(error.message, true));
  $('sharedRootNew').onclick = () => resetSharedRootEditor();
  $('sharedRootSave').onclick = () => saveSharedRoot().catch(error => toast(error.message, true));

  $('refreshTree').onclick = () => refreshTree().catch(error => toast(error.message, true));
  $('newFile').onclick = () => fsCreate('file').catch(error => toast(error.message, true));
  $('newFolder').onclick = () => fsCreate('dir').catch(error => toast(error.message, true));
  $('renameItem').onclick = () => fsRename().catch(error => toast(error.message, true));
  $('moveItem').onclick = () => fsMove().catch(error => toast(error.message, true));
  $('deleteItem').onclick = () => fsDelete().catch(error => toast(error.message, true));

  $('saveButton').onclick = () => saveActive().catch(error => toast(error.message, true));
  $('runButton').onclick = () => runActive().catch(error => toast(error.message, true));

  $('terminalInterrupt').onclick = () => terminalSend('\x03').catch(error => toast(error.message, true));
  $('terminalClear').onclick = () => clearTerminalView();
  $('terminalRestart').onclick = () => restartTerminal().catch(error => toast(error.message, true));
  $('terminalDetach').onclick = () => detachSurface('terminal').catch(error => toast(error.message, true));
  $('projectPaneToggle').onclick = () => togglePane('project');
  $('contextPaneToggle').onclick = () => togglePane('context');
  $('terminalToggle').onclick = () => togglePane('terminal');
  document.querySelectorAll('[data-resize-pane]').forEach(handle => {
    handle.addEventListener('pointerdown', event => beginPaneResize(handle.dataset.resizePane, event));
    handle.addEventListener('dblclick', () => {
      const name = handle.dataset.resizePane;
      const config = layoutSizeConfig[name];
      if (!config) return;
      setLayoutPaneSize(name, layoutDefaults[config.stateKey], {persist: true});
    });
  });

  $('documentsOverleafImport').onclick = () => openOverleafDialog().catch(error => toast(error.message, true));
  $('documentsOverleafSync').onclick = () => openOverleafSyncDialog().catch(error => toast(error.message, true));
  $('overleafDialogClose').onclick = () => $('overleafDialog')?.close();
  $('overleafImportZip').onclick = () => importOverleafZip();
  $('overleafEnableRemote').onclick = () => enableOverleafManualRemote().catch(error => toast(error.message, true));
  $('overleafCloneGit').onclick = () => cloneOverleafGit();
  $('overleafOpenProject').onclick = () => openImportedOverleafProject().catch(error => toast(error.message, true));
  $('overleafSyncClose').onclick = () => $('overleafSyncDialog')?.close();
  $('overleafSyncEnableRemote').onclick = () => enableOverleafManualRemote().then(() => refreshOverleafSync($('overleafSyncRemote')?.value || null)).catch(error => toast(error.message, true));
  $('overleafSyncRefresh').onclick = () => refreshOverleafSync($('overleafSyncRemote')?.value || null).catch(error => toast(error.message, true));
  $('overleafSyncRemote').onchange = () => refreshOverleafSync($('overleafSyncRemote').value).catch(error => toast(error.message, true));
  $('overleafSyncFetch').onclick = () => overleafSyncAction('fetch');
  $('overleafSyncPull').onclick = () => overleafSyncAction('pull');
  $('overleafSyncPush').onclick = () => overleafSyncAction('push');
  $('overleafSyncOpenGit').onclick = () => openWindowSurface('git').catch(error => toast(error.message, true));

  $('toolsEnvironment').onclick = () => openHostEnvironmentDialog();
  $('toolsAllWorkspaces')?.addEventListener('click', () => { closeServiceMenus(); window.open('/launcher', '_blank', 'noopener'); });
  $('toolsWorkspaceEditor')?.addEventListener('click', () => focusWorkspaceEditor().catch(error => toast(error.message, true)));
  function openHostNavigationPanel(panel) {
    openHostEnvironmentDialog('workspace');
    const heading = $(panel === 'policy' ? 'externalPolicyTitle' : 'pahEnvWorkspacesTitle');
    heading?.focus({preventScroll: true});
    heading?.scrollIntoView({block: 'nearest'});
  }
  for (const button of document.querySelectorAll('[data-pah-host-panel]')) {
    button.addEventListener('click', () => openHostNavigationPanel(button.dataset.pahHostPanel));
  }
  function followHostNavigationHash() {
    if (location.hash === '#external-source-management') openHostNavigationPanel('policy');
    else if (location.hash === '#workspaces-projects') openHostNavigationPanel('workspace');
  }
  window.addEventListener('hashchange', followHostNavigationHash);
  $('pahEnvironmentClose').onclick = () => $('pahEnvironmentDialog').close();
  $('pahEnvironmentSharedRefresh').onclick = () => refreshSharedInfrastructure().catch(() => {});
  $('pahEnvironmentModulesRefresh').onclick = refreshEnvironmentModules;
  $('pahEnvironmentSourcesRefresh').onclick = refreshEnvironmentSources;
  $('pahEnvironmentPythonRefresh').onclick = () => refreshEnvironment().catch(() => {});
  $('pahEnvironmentManageModules').onclick = () => $('workspaceResourcesButton').click();
  $('pahEnvironmentJobs').onclick = () => {
    $('pahEnvironmentDialog').close();
    if ($('toolsJobMonitor').getAttribute('aria-expanded') !== 'true') $('toolsJobMonitor').click();
  };
  const environmentTabs = [...document.querySelectorAll('[data-env-tab]')];
  for (const tab of environmentTabs) {
    tab.addEventListener('click', () => selectEnvironmentPanel(tab.dataset.envTab, {focus: true}));
    tab.addEventListener('keydown', event => {
      const index = environmentTabs.indexOf(tab);
      const next = {ArrowDown: (index + 1) % environmentTabs.length,
        ArrowUp: (index + environmentTabs.length - 1) % environmentTabs.length,
        Home: 0, End: environmentTabs.length - 1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      selectEnvironmentPanel(environmentTabs[next].dataset.envTab, {focus: true});
    });
  }
  for (const button of document.querySelectorAll('[data-env-return]')) {
    button.addEventListener('click', () => {
      button.closest('dialog').close();
      openHostEnvironmentDialog();
    });
  }

  bindAcquisitionPanel();
  bindInstallationPanel();
  $('pahEnvironmentSharedSource').onclick = () => openAcquisitionPanel('pah_shared', 'PAH_Shared');
  // Open existing tool dialogs without stacking two modal windows.
  for (const id of ['workspaceNewButton', 'workspaceResourcesButton', 'moduleInstancesToggle', 'toolsComponentVersions', 'toolsPythonEnvironment']) {
    $(id).addEventListener('click', () => $('pahEnvironmentDialog').close(), {capture: true});
  }
  $('toolsPythonEnvironment').onclick = () => {
    closeServiceMenus();
    openEnvironmentDialog();
  };
  $('toolsComponentVersions').onclick = () => openComponentVersionsDialog();
  $('componentVersionsClose').onclick = () => $('componentVersionsDialog')?.close();
  $('componentVersionsDialog').addEventListener('cancel', event => {
    if (state.componentVersions.busy) event.preventDefault();
  });
  $('componentVersionsDialog').addEventListener('close', clearComponentUpdateReview);
  $('componentVersionsRefresh').onclick = () => reloadComponentVersionStatus();
  $('componentVersionsFetch').onclick = fetchComponentRemoteStatus;
  $('componentVersionsSelectAll').onclick = () => {
    $('componentVersionsAllowNetwork').checked = false;
    for (const input of document.querySelectorAll('#componentVersionsRows input[data-component-key]')) {
      const item = state.componentVersions.snapshot?.components?.find(row => row.key === input.dataset.componentKey);
      input.checked = !input.disabled && item?.local_update_candidate === true && item.behind > 0;
    }
    updateComponentVersionControls();
  };
  $('componentVersionsClear').onclick = () => {
    $('componentVersionsAllowNetwork').checked = false;
    document.querySelectorAll('#componentVersionsRows input[data-component-key]').forEach(input => { input.checked = false; });
    updateComponentVersionControls();
  };
  $('componentVersionsSharedSource').onclick = () => { $('componentVersionsClose').click(); openAcquisitionPanel('pah_shared', 'PAH_Shared'); };
  $('componentVersionsUpdateSelected').onclick = reviewSelectedComponents;
  $('componentVersionsApply').onclick = applyReviewedComponents;
  $('componentVersionsCancelReview').onclick = clearComponentUpdateReview;
  $('componentVersionsTest').onclick = testSelectedComponents;
  $('toolsTerminalWindow').onclick = () => {
    closeServiceMenus();
    detachSurface('terminal').catch(error => toast(error.message, true));
  };
  $('toolsResetLayout').onclick = resetWorkspaceLayout;
  $('gitOpenSurface').onclick = () => {
    closeServiceMenus();
    openWindowSurface('git').catch(error => toast(error.message, true));
  };
  $('gitOpenWindow').onclick = () => {
    closeServiceMenus();
    detachSurface('git').catch(error => toast(error.message, true));
  };
  $('gitInitRepository').onclick = () => enableLocalGit().catch(error => toast(error.message, true));
  $('gitRefreshStatus').onclick = () => {
    closeServiceMenus();
    refreshGitStatus().catch(error => toast(error.message, true));
  };
  $('gitDialogDetach').onclick = () => detachSurface('git').catch(error => toast(error.message, true));
  $('gitDialogClose').onclick = () => {
    $('gitDialog')?.close();
    renderWindowSurfaceState();
  };
  $('gitDialog')?.addEventListener('close', renderWindowSurfaceState);
  $('createEnv').onclick = () => changeEnvironment('create');
  $('selectEnv').onclick = () => changeEnvironment('select');
  $('systemEnv').onclick = () => changeEnvironment('system');

  $('analyzeButton').onclick = () => analyzeProject().catch(error => toast(error.message, true));
  $('openEntitySource').onclick = () => openSelectedEntitySource().catch(error => toast(error.message, true));
  $('similarButton').onclick = () => computeSimilar().catch(error => toast(error.message, true));
  $('compareTarget').onchange = populateCompareTargets;
  $('compareButton').onclick = () => compareSelected().catch(error => toast(error.message, true));
  $('matrixButton').onclick = () => computeMatrixSummary().catch(error => toast(error.message, true));
  $('duplicatesButton').onclick = () => computeDuplicates().catch(error => toast(error.message, true));
  $('clustersButton').onclick = () => computeClusters().catch(error => toast(error.message, true));
  $('documentTarget').onchange = populateDocumentTargets;
  $('insertCodeReference').onclick = () => insertSelectedCode(false).catch(error => toast(error.message, true));
  $('insertCodeSource').onclick = () => insertSelectedCode(true).catch(error => toast(error.message, true));
  $('generateDependencyDiagram').onclick = () => generateDependencyDiagram().catch(error => toast(error.message, true));
  $('generateEntityDocs').onclick = () => generateDocumentationScaffold('entity').catch(error => toast(error.message, true));
  $('generateFileDocs').onclick = () => generateDocumentationScaffold('file').catch(error => toast(error.message, true));
  $('generateProjectDocs').onclick = () => generateDocumentationScaffold('project').catch(error => toast(error.message, true));
  $('parseDiagramButton').onclick = () => parseActiveDiagram().catch(error => toast(error.message, true));
  $('refreshCodeReferencesButton').onclick = () => refreshActiveCodeReferences().catch(error => toast(error.message, true));
  $('diagramDocumentTarget').onchange = populateDiagramTargets;
  $('insertDiagramDocument').onclick = () => insertActiveDiagramIntoDocument().catch(error => toast(error.message, true));
  $('normalizeDiagramButton').onclick = useNormalizedDiagram;
  $('compileLatexButton').onclick = () => compileActiveLatex().catch(error => toast(error.message, true));
  $('setReferenceLibrary').onclick = () => chooseReferenceLibrary(false).catch(error => toast(error.message, true));
  $('useWorkspaceLibrary').onclick = () => chooseReferenceLibrary(true).catch(error => toast(error.message, true));
  $('syncReferenceLibrary').onclick = () => syncReferences().catch(error => toast(error.message, true));
  $('saveReferencePaper').onclick = () => saveSelectedReference().catch(error => toast(error.message, true));
  $('referenceDocumentTarget').onchange = updateReferenceInsertButtons;
  $('insertReferenceCitation').onclick = () => insertSelectedReference('citation').catch(error => toast(error.message, true));
  $('insertReferenceNote').onclick = () => insertSelectedReference('note').catch(error => toast(error.message, true));
  $('importActiveBibtex').onclick = () => importActiveBibtex().catch(error => toast(error.message, true));
  $('referenceDuplicates').onclick = () => showReferenceDuplicates().catch(error => toast(error.message, true));
  $('referenceStatusFilter').onchange = () => refreshReferencePapers().catch(error => toast(error.message, true));
  $('referenceTopicFilter').onchange = () => refreshReferencePapers().catch(error => toast(error.message, true));
  let referenceSearchTimer = null;
  $('referenceSearch').addEventListener('input', () => {
    clearTimeout(referenceSearchTimer);
    referenceSearchTimer = setTimeout(() => refreshReferencePapers().catch(error => toast(error.message, true)), 180);
  });

  document.querySelectorAll('.analysis-tab').forEach(button => {
    button.addEventListener('click', () => {
      document.querySelectorAll('.analysis-tab').forEach(item => item.classList.toggle('active', item === button));
      const tab = button.dataset.analysisTab;
      $('analysisContext').classList.toggle('hidden', tab !== 'context');
      $('analysisRepository').classList.toggle('hidden', tab !== 'repository');
      $('analysisDocuments').classList.toggle('hidden', tab !== 'documents');
      $('analysisReferences').classList.toggle('hidden', tab !== 'references');
      $('analyzeButton').style.display = ['documents', 'references'].includes(tab) ? 'none' : '';
      if (tab === 'documents') {
        refreshDocumentStatus().catch(error => toast(error.message, true));
      } else if (tab === 'references') {
        refreshReferenceStatus().catch(error => toast(error.message, true));
      }
    });
  });

  window.addEventListener('beforeunload', event => {
    if (state.tabs.some(tab => tab.dirty)) {
      event.preventDefault();
      event.returnValue = '';
    }
  });
  window.addEventListener('unload', () => {
    terminalResizeObserver?.disconnect?.();
    try { terminal?.dispose?.(); } catch (_) {}
    for (const key of ['analysis', 'documents', 'references', 'git', 'terminal']) {
      const popup = surfaceWindow(key);
      if (popup) popup.close();
    }
  });

  initWorkspaceEditor();
  initTerminalEmulator();
  resetAnalyzerView();
  resetDocumentsView();
  resetReferencesView();
  loadLayoutPreferences();
  renderWorkspacePanes();
  renderGitLauncher();
  renderOverleafConnectivity();
  applyLayoutSizes();
  window.addEventListener('resize', applyLayoutSizes);
  followHostNavigationHash();
  (async () => {
    try {
      await Promise.all([loadWorkspaceInfo(), loadResearchWorkspaceCatalog(), loadModuleProfile(), refreshComponentVersions({preserveSelection: false}).catch(() => null)]);
      await restoreLastMode();
    } catch (error) {
      toast(error.message, true);
    }
  })();
})();
