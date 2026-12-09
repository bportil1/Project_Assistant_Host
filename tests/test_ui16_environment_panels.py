"""Environment ownership, context-safe observations, and focused navigation."""
from pathlib import Path
import re
import shutil
import sys

import pytest

from pah.core.environments import EnvironmentManager
from pah.core.workspace import WorkspaceManager

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / 'pah/web/templates/index.html'
JS = ROOT / 'pah/web/static/pah.js'
CSS = ROOT / 'pah/web/static/pah-environment.css'


def test_panel_ownership_and_single_canonical_controls():
    html = HTML.read_text()
    env = html.split('<dialog id="pahEnvironmentDialog"', 1)[1].split('</dialog>', 1)[0]
    panels = dict((key, content) for key, content in re.findall(r'data-env-panel="(\w+)"[^>]*>(.*?)</section>', env, re.S))
    assert set(panels) == {'workspace', 'applications', 'infrastructure', 'sources', 'runtime'}
    for panel, ids in {
        'workspace': ['researchWorkspaceSelect', 'workspacePath', 'workspaceResourcesButton', 'recentWorkspaces'],
        'applications': ['pahEnvironmentModuleList'],
        'infrastructure': ['pahEnvironmentSharedStatus', 'pahEnvironmentSharedSource'],
        'sources': ['toolsComponentVersions'],
        'runtime': ['moduleInstancesToggle', 'toolsPythonEnvironment', 'pahEnvironmentJobs'],
    }.items():
        for id_ in ids:
            assert f'id="{id_}"' in panels[panel]
            assert html.count(f'id="{id_}"') == 1
    assert env.count('role="tab"') == 5
    assert env.count('aria-selected="true"') == 1
    assert html.count('id="toolsJobMonitor"') == 1
    assert 'workspaceResourcesButton\').click()' in JS.read_text()


def test_missing_selected_interpreter_reported_without_changing_selection(tmp_path):
    project = tmp_path / 'project'
    project.mkdir()
    manager = WorkspaceManager(tmp_path / 'state')
    manager.open(project)
    selected = project / '.venv'
    selected.mkdir()
    manager.set_environment(selected)
    status = EnvironmentManager(manager).status()
    assert status['selected'] == str(selected)
    assert status['selected_available'] is False
    assert status['interpreter'] == sys.executable
    assert manager.current_environment() == str(selected)


def test_environment_browser_fixture():
    """Exercise shipped panels and handlers against controlled local responses, not a live host."""
    playwright = pytest.importorskip('playwright.sync_api')
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    if not chromium:
        pytest.skip('Local Chromium unavailable')
    html = HTML.read_text()
    dialog = '<dialog id="pahEnvironmentDialog"' + html.split('<dialog id="pahEnvironmentDialog"', 1)[1].split('</dialog>', 1)[0] + '</dialog>'
    source = JS.read_text()
    # Extract unchanged production functions and navigation binding block; the
    # rest of the host (editor, terminal, adapters) is deliberately not started.
    functions = source[source.index('  let environmentModuleRequest ='):source.index('  function renderResearchWorkspaceSelectors()')]
    python_functions = source[source.index('  async function refreshEnvironment()'):source.index('  async function changeEnvironment(action)')]
    navigation = source[source.index('  const environmentTabs ='):source.index("  $('pahEnvironmentSharedSource').onclick")]
    label = source[source.index('  function moduleStateLabel('):source.index('  const WORKSPACE_RESOURCE_LABELS')]
    bootstrap = '''
    const $=id=>document.getElementById(id);
    const state={workspace:'/project',moduleProfile:{workspace_id:'w',host_project_id:'/project',modules:[]}};
    const activeResearchWorkspace=()=>({id:'w',name:'Current'});
    const closeServiceMenus=()=>{}; const refreshHostContextSummary=()=>{};
    const basename=value=>value.split('/').pop(); const toast=()=>{};
    window.requests=[];
    const api=path=>new Promise((resolve,reject)=>requests.push({path,resolve,reject}));
    '''
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, headless=True, args=['--no-sandbox'])
        try:
            page = browser.new_page(viewport={'width': 1000, 'height': 750})
            page.set_content(dialog + '<dialog id="envDialog"><div id="envStatus"></div><input id="envPath"></dialog>')
            page.add_style_tag(content=CSS.read_text())
            page.add_script_tag(content=bootstrap + label + functions + python_functions + navigation + '\nwindow.openEnvironment = openHostEnvironmentDialog; window.refreshModules=refreshEnvironmentModules; window.refreshShared=refreshSharedInfrastructure;')
            page.evaluate('openEnvironment()')
            assert page.locator('#pahEnvWorkspacePanel').is_visible()
            assert page.evaluate('requests.length') == 0
            page.keyboard.press('ArrowDown')
            assert page.locator('#pahEnvApplicationsPanel').is_visible()
            assert not page.locator('#pahEnvWorkspacePanel').is_visible()
            assert page.evaluate('document.activeElement.id') == 'pahEnvApplicationsTab'
            page.evaluate('() => { refreshModules(); }')
            page.evaluate("requests[1].resolve({schema:'pah-application-catalog@1',workspace_id:'w',host_project_id:'/project',modules:[{module_id:'pypique',installed:true,enabled:true,installation_status:'metadata_present',runtime:{available:false,message:'Missing runtime'}},{module_id:'ml_lab',installation_status:'missing',source_observation:{status:'missing'}},{module_id:'pah_shared',installed:true,enabled:true}]})")
            page.locator('#pahEnvironmentModuleList').get_by_text('Runtime unavailable — Missing runtime').wait_for()
            assert 'ml_lab' in page.locator('#pahEnvironmentModuleList').inner_text()
            assert 'Not installed in host' in page.locator('#pahEnvironmentModuleList').inner_text()
            page.evaluate("requests[0].resolve({workspace_id:'w',host_project_id:'/project',modules:[{module_id:'old'}]})")
            assert 'old' not in page.locator('#pahEnvironmentModuleList').inner_text()
            assert 'pah_shared' not in page.locator('#pahEnvironmentModuleList').inner_text()
            page.evaluate('() => { refreshModules(); }')
            page.evaluate("requests[2].resolve({schema:'pah-application-catalog@1',workspace_id:'other',host_project_id:'/project',modules:[{module_id:'foreign'}]})")
            page.get_by_text('Application status belongs to another host context.',exact=False).wait_for()
            assert 'foreign' not in page.locator('#pahEnvironmentModuleList').inner_text()
            page.keyboard.press('ArrowDown')
            page.evaluate('() => { refreshShared(); }')
            page.evaluate("requests[4].resolve({shared:{status:'missing_assets',ready:false,missing_assets:['interactive_graph_view.mjs'],source_available:true,source_path:'/shared'}})")
            page.locator('#pahEnvironmentSharedAssets').get_by_text('interactive_graph_view.mjs',exact=False).wait_for()
            page.evaluate("requests[3].resolve({shared:{status:'ready',ready:true}})")
            assert 'missing' in page.locator('#pahEnvironmentSharedStatus').inner_text().lower()
            page.keyboard.press('End')
            page.evaluate("requests[5].resolve({workspace_id:'w',host_project_id:'/project',selected:'/missing',selected_available:false,is_venv:true,interpreter:'/system/python',version:'Python 3'})")
            page.locator('#pahEnvironmentEditorPython').get_by_text('falls back',exact=False).wait_for()
            assert page.locator('#toolsEnvironmentStatus').inner_text() == 'Fallback'
            assert page.evaluate('requests.every(r => ["/api/components/applications","/api/infrastructure/shared","/api/environment"].includes(r.path))')
        finally:
            browser.close()
