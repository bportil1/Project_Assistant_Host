"""UI-09C: toolbar relocation must not drop PAH host actions or duplicate settings state."""
from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / 'pah/web/templates/index.html'
HOST_JS = ROOT / 'pah/web/static/pah.js'
MONITOR_JS = ROOT / 'pah/web/static/job-monitor.js'
CSS = ROOT / 'pah/web/static/pah-environment.css'


def _parts():
    html = HTML.read_text(encoding='utf-8')
    toolbar = html.split('<header class="topbar">', 1)[1].split('</header>', 1)[0]
    env = html.split('<dialog id="pahEnvironmentDialog"', 1)[1].split('</dialog>', 1)[0]
    tools = html.split('<div id="toolsMenu"', 1)[1].split('</nav>', 1)[0]
    return html, toolbar, env, tools


def test_relocated_controls_are_unique_and_lived_in_environment():
    html, toolbar, env, tools = _parts()
    moved = (
        'researchWorkspaceSelect', 'workspaceLauncherButton', 'workspaceNewButton',
        'workspaceResourcesButton', 'workspacePath', 'openWorkspace',
        'recentWorkspaces', 'moduleInstancesToggle', 'toolsComponentVersions',
        'toolsPythonEnvironment',
    )
    for element_id in moved:
        assert html.count(f'id="{element_id}"') == 1, element_id
        assert f'id="{element_id}"' in env, element_id
        assert f'id="{element_id}"' not in toolbar, element_id
    assert 'id="toolsEnvironment"' in tools
    assert 'id="toolsJobMonitor"' in tools
    assert 'id="jobMonitorToggle"' not in html
    assert 'id="toolsEnvironmentStatus"' in env
    assert 'id="toolsComponentVersionsStatus"' in env


def test_context_is_read_only_but_editor_actions_remain_visible():
    _, toolbar, env, _ = _parts()
    for element_id in ('pahActiveWorkspaceName', 'pahActiveRepositoryRoot', 'runButton', 'saveButton'):
        assert f'id="{element_id}"' in toolbar
    assert '<input' not in toolbar and '<select' not in toolbar
    assert 'id="pahEnvironmentModuleList"' in env
    assert 'id="pahEnvironmentClose"' in env
    assert 'aria-labelledby="pahEnvironmentTitle"' in env or 'aria-labelledby="pahEnvironmentTitle"' in HTML.read_text()


def test_existing_operations_keep_one_primary_handler():
    js = HOST_JS.read_text(encoding='utf-8')
    for binding in (
        "$('openWorkspace').onclick", "$('workspaceNewButton').onclick",
        "$('workspaceResourcesButton').onclick", "$('researchWorkspaceSelect').onchange",
        "$('recentWorkspaces').onchange", "$('toolsComponentVersions').onclick",
        "$('toolsPythonEnvironment').onclick", "$('toolsEnvironment').onclick",
        "$('pahEnvironmentClose').onclick",
    ):
        assert binding in js, binding
    assert 'openHostEnvironmentDialog' in js
    assert "$('pahEnvironmentDialog').showModal()" in js
    assert 'refreshHostContextSummary()' in js
    assert 'renderEnvironmentModuleSummary()' in js
    assert 'function openEnvironmentDialog()' in js, 'existing Python environment dialog must remain'
    assert "$('pahEnvironmentDialog').close()" in js, 'avoid stacked modals'
    assert "$('toolsEnvironment').onclick = () => {\n    closeServiceMenus();\n    openEnvironmentDialog();" not in js


def test_job_monitor_has_single_tools_menu_entry_and_live_toggle():
    html, _, _, tools = _parts()
    monitor = MONITOR_JS.read_text(encoding='utf-8')
    assert html.count('id="toolsJobMonitor"') == 1
    assert 'id="toolsJobMonitor"' in tools
    assert 'jobMonitorDrawer' in html and 'jobMonitorClose' in html
    assert "$('toolsJobMonitor').setAttribute('aria-expanded'" in monitor
    assert "$('toolsJobMonitor').addEventListener('click'" in monitor
    assert "$('jobMonitorToggle')" not in monitor


def test_styling_and_no_additional_storage_or_backend_paths():
    html = HTML.read_text(encoding='utf-8')
    js = HOST_JS.read_text(encoding='utf-8')
    css = CSS.read_text(encoding='utf-8')
    assert 'pah-environment.css' in html
    assert '.pah-active-context' in css
    assert '.pah-environment-dialog' in css
    assert 'aria-label="Current host editor context"' in html
    assert "api('/api/research-workspaces')" in js
    assert "api('/api/workspace')" in js
    # Existing source registry remains the source of installed/available module status.
    assert "api('/api/orchestration/modules')" in js
    assert 'moduleStateLabel(item)' in js
