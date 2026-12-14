"""UI-10: source and optional real-browser acceptance for UI-05 through UI-09C.

The browser cases run the SHIPPED HTML and JS against fixture responses locally.
They are not equivalent to a Flask/live-module integration acceptance test.
No external requests, repository changes or scientific jobs are performed.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "pah" / "web" / "templates"
STATIC = ROOT / "pah" / "web" / "static"


class ElementIds(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if attributes.get("id"):
            self.ids.append(attributes["id"])


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _static_html(name: str) -> str:
    # Strip only template-managed asset references. Actual application scripts
    # are injected unmodified below, against this document, in Chromium.
    return re.sub(r'<script\s+src="\{\{[^>]+\}\}"></script>', "",
                  (TEMPLATES / name).read_text(encoding="utf-8"))


def test_each_entry_point_is_unique_and_welcome_is_mandatory():
    app = _read("pah/app.py")
    entry = _read("run.py")
    welcome = _read("pah/web/templates/welcome.html")
    launcher = _read("pah/web/templates/launcher.html")
    workspace = _read("pah/web/templates/workspace_overview.html")
    assert '@app.get("/")\n    def welcome_home()' in app
    assert 'render_template("welcome.html")' in app
    assert '@app.get("/host")\n    def index()' in app
    assert '@app.get("/launcher")' in app
    assert '@app.get("/workspaces/<workspace_id>")' in app
    assert 'landing_path = "/"' in entry
    for required in ("Create New Workspace", "Load Existing Workspace", "Create PAH Handoff Package"):
        assert required in welcome
    assert 'inert' in welcome and 'id="pahWelcome"' in welcome
    assert 'not implemented yet' in welcome
    assert 'id="launcherWorkspaces"' in launcher
    assert 'id="workspaceSessionPanel"' in workspace
    assert 'id="workspaceArtifactsPanel"' in workspace
    assert 'id="workspaceInstancesPanel"' in workspace
    # A read-only workspace visit must not activate the global editor target.
    routes = app[app.index('@app.get("/workspaces/<workspace_id>")'):]
    routes = routes[:routes.index('\n    @app.', 1)]
    assert "activate_workspace(" not in routes


def test_main_header_is_not_an_editable_workspace_form():
    html = _read("pah/web/templates/index.html")
    parser = ElementIds(); parser.feed(html)
    assert len(parser.ids) == len(set(parser.ids)), "Duplicate element ID in PAH host page"
    toolbar = html.split('<header class="topbar" data-pah-host-navigation>', 1)[1].split('</header>', 1)[0]
    environment = html.split('<dialog id="pahEnvironmentDialog"', 1)[1].split('</dialog>', 1)[0]
    tools = html.split('id="toolsMenu"', 1)[1].split('</nav>', 1)[0]
    assert '<input' not in toolbar and '<select' not in toolbar
    for moved in ("researchWorkspaceSelect", "workspaceLauncherButton", "workspaceNewButton",
                  "workspaceResourcesButton", "workspacePath", "openWorkspace", "recentWorkspaces",
                  "moduleInstancesToggle", "toolsComponentVersions", "toolsPythonEnvironment"):
        assert f'id="{moved}"' not in toolbar
        assert f'id="{moved}"' in environment, moved
    assert 'id="pahActiveWorkspaceName"' in toolbar
    assert 'id="pahActiveRepositoryRoot"' in toolbar
    assert 'id="runButton"' in toolbar and 'id="saveButton"' in toolbar
    assert 'id="toolsEnvironment"' in tools
    assert 'id="toolsJobMonitor"' in tools
    assert 'id="jobMonitorToggle"' not in html
    assert 'id="pahEnvironmentModuleList"' in environment
    assert 'PAH_Shared is shared infrastructure' in environment


def test_job_session_artifact_and_module_boundaries_remain_distinct():
    html = _read("pah/web/templates/workspace_overview.html")
    js = _read("pah/web/static/pah-workspace-overview.js")
    job_js = _read("pah/web/static/job-monitor.js")
    for item in ("workspaceSessionHistoryPanel", "workspaceCloseDialog", "workspaceInstancesPanel",
                 "workspaceArtifactsPanel"):
        assert f'id="{item}"' in html
    assert 'id="workspaceBackToLauncher"' in _read("pah/web/templates/host_navigation.html")
    assert '{% include "host_navigation.html" %}' in html
    assert "body:JSON.stringify({policy:'keep_background'})" in js
    assert "interactiveSessionId = null" in js
    assert "pagehide" not in js and "beforeunload" not in js
    assert 'instance-activity' in js and 'published-artifacts' in js
    assert not re.search(r"fetch\(\s*[\'\"`]\/api\/jobs", js), "Workspace page must not query the global job registry"
    assert "job.activity_group === 'reported_active'" in js
    assert "Other recorded outcomes" in js
    assert "toolsJobMonitor" in job_js
    assert "Unknown outcomes are under Unresolved, not Active" in job_js
    assert "/api/jobs" in job_js, "Host-wide history remains discoverable"


def test_javascript_syntax_for_all_changed_surfaces():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is not installed")
    for file in ("pah-welcome.js", "pah-launcher.js", "pah-workspace-overview.js",
                 "pah.js", "job-monitor.js"):
        result = subprocess.run([node, "--check", str(STATIC / file)], capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, f"{file}: {result.stderr}"


def _chromium():
    sync = pytest.importorskip("playwright.sync_api", reason="Optional browser acceptance requires playwright")
    binary = next((shutil.which(name) for name in ("chromium", "chromium-browser", "google-chrome")
                   if shutil.which(name)), None)
    if not binary:
        pytest.skip("Chromium is not available")
    with sync.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=binary, headless=True, args=["--no-sandbox"])
        except Exception as error:
            pytest.skip(f"Chromium launch unavailable: {error}")
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def browser():
    yield from _chromium()


def _page(browser, template: str, script: str, *, variables: dict[str, str] | None = None):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    html = _static_html(template)
    for key, val in (variables or {}).items():
        html = html.replace('{{ ' + key + ' }}', val)
    page.set_content(html)
    return page


def test_browser_welcome_requires_choice_and_has_no_automatic_restore(browser):
    page = _page(browser, "welcome.html", "pah-welcome.js")
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.evaluate("""() => {
      window.ui10Calls=[];
      window.fetch=async (url, opts={}) => {
        window.ui10Calls.push([url,opts.method||'GET', opts.body||null]);
        if (opts.method==='POST') return {ok:true,status:201,json:async()=>({ok:true,workspace:{id:'new-ws'}})};
        return {ok:true,status:200,json:async()=>({ok:true,workspaces:[{id:'alpha',name:'Alpha',projects:[{id:'p1'}]},{id:'beta',name:'Beta'}]})};
      };
    }""")
    page.add_script_tag(content=(STATIC / "pah-welcome.js").read_text(encoding="utf-8"))
    assert page.locator("#pahWelcome").evaluate("e=>e.matches(':modal')")
    assert page.locator(".welcome-shell").get_attribute("inert") is not None
    assert page.evaluate("window.ui10Calls.length") == 0
    page.locator('[data-choice="handoff"]').click()
    assert "not implemented yet" in page.locator("#welcomeHandoff").inner_text()
    assert page.evaluate("window.ui10Calls.length") == 0
    page.locator("#welcomeHandoff [data-back]").click()
    page.locator('[data-choice="load"]').click()
    page.locator('.welcome-workspace-link').first.wait_for()
    assert page.locator('.welcome-workspace-link').count() == 2
    assert page.locator('.welcome-workspace-link').first.get_attribute('href') == '/workspaces/alpha'
    assert page.locator('.welcome-workspace-link').last.get_attribute('href') == '/workspaces/beta'
    assert page.evaluate("window.ui10Calls.every(x => !x[0].includes('/activate'))")
    page.locator("#welcomeLoad [data-back]").click()
    page.locator('[data-choice="create"]').click()
    page.locator("#welcomeWorkspaceName").fill("New research")
    page.locator('#welcomeCreateForm button[type="submit"]').click()
    page.wait_for_function("window.ui10Calls.some(x => x[1]==='POST')")
    posted = page.evaluate("window.ui10Calls.find(x => x[1]==='POST')")
    import json
    assert posted[0] == '/api/research-workspaces'
    assert json.loads(posted[2]) == {'name':'New research','activate':False,'enabled_modules':[]}
    assert not errors, errors
    page.close()


def test_browser_launcher_preserves_collapsible_sections_and_warnings(browser):
    page = _page(browser, "launcher.html", "pah-launcher.js")
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.evaluate("""() => {
      window.ui10Calls=[];
      window.fetch=async(url,opts={}) => {
        window.ui10Calls.push(url);
        return {ok:true,status:200,json:async()=>({ok:true,current_instance_id:'host1',running_count:0,workspaces:[
          {id:'w1',name:'Workspace One',projects:[{id:'p1'}],modules:[
            {module_id:'pypique',display_name:'pyPIQUE',installed:true},
            {module_id:'not-installed',display_name:'Uninstalled App',installed:false}],
            warnings:['Uninstalled App needs attention'],capability_labels:['Quality assessment'],instances:[],running_count:0},
          {id:'w2',name:'Workspace Two',projects:[],modules:[],warnings:[],capability_labels:[],instances:[],running_count:0}
        ]})};
      };
    }""")
    page.add_script_tag(content=(STATIC / "pah-launcher.js").read_text(encoding="utf-8"))
    page.locator('.launcher-card').first.wait_for()
    assert page.locator('.launcher-card').count() == 2
    assert page.locator('.launcher-primary-link').first.get_attribute('href') == '/workspaces/w1'
    assert page.locator('.launcher-warning').count() == 1
    assert page.locator('details.launcher-details[open]').count() == 0
    page.locator('.launcher-card').first.locator('details[data-section="applications"] summary').click()
    assert page.locator('.launcher-application-list li').first.inner_text() == 'pyPIQUE'
    assert 'Uninstalled App' not in page.locator('.launcher-application-list').first.inner_text()
    page.locator('#launcherRefresh').click()
    assert page.locator('.launcher-card').first.locator('details[data-section="applications"]').evaluate('e=>e.open')
    assert page.locator('.launcher-card').last.locator('details[data-section="applications"]').evaluate('e=>!e.open')
    assert not errors, errors
    page.close()


def test_browser_workspace_session_stays_distinct_from_old_activity(browser):
    page = _page(browser, 'workspace_overview.html', 'pah-workspace-overview.js',
                 variables={'workspace.id':'w1','workspace.name':'Workspace One','host_id':'host1'})
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.evaluate("""() => {
      window.ui10Calls=[];
      window.fetch=async (url,opts={})=>{
        const method=opts.method||'GET';window.ui10Calls.push([url,method]);
        let payload={};
        if (url==='/api/research-workspaces/w1/sessions' && method==='POST') payload={session:{session_id:'0123456789abcdef',workspace_id:'w1',host_instance_id:'host1',state:'open'}};
        else if(url.endsWith('/sessions') && method==='GET')payload={sessions:[{session_id:'old-session',unconfirmed_open:false,host_instance_id:'host1',opened_at:'before',closed_at:'before',observed_job_count:0}]};
        else if(url.includes('/instance-activity'))payload={workspace_id:'w1',host_instance_id:'host1',launch_session_id:url.includes('?')?'0123456789abcdef':null,instances:[],instance_count:0};
        else if(url.endsWith('/published-artifacts'))payload={workspace_id:'w1',host_instance_id:'host1',count:0,artifacts:[]};
        else if(url==='/api/research-workspaces')payload={shared_roots:[]};
        return {ok:true,status:200,json:async()=>payload};
      };
    }""")
    page.add_script_tag(content=(STATIC / 'pah-workspace-overview.js').read_text(encoding='utf-8'))
    page.wait_for_function("window.ui10Calls.some(x=>x[0].endsWith('/sessions') && x[1]==='POST')")
    assert '0123456789ab' in page.locator('#workspaceSessionStatus').inner_text()
    assert page.evaluate("!window.ui10Calls.some(x=>x[0].includes('/instance-activity') || x[0].includes('/published-artifacts'))")
    page.locator('#workspaceSessionHistoryPanel summary').click()
    page.wait_for_function("document.querySelector('#workspaceSessionHistory').textContent.includes('old-session')")
    assert 'old-session' in page.locator('#workspaceSessionHistory').inner_text()
    page.locator('#workspaceCloseSession').click()
    assert page.locator('#workspaceCloseDialog').evaluate("e=>e.matches(':modal')")
    page.locator('#workspaceStayOpen').click()
    assert not page.locator('#workspaceCloseDialog').evaluate("e=>e.open")
    page.locator('#workspaceArtifactsPanel summary').click()
    page.wait_for_function("document.querySelector('#workspaceArtifacts').textContent.includes('No explicitly published artifacts')")
    assert 'No explicitly published artifacts' in page.locator('#workspaceArtifacts').inner_text()
    page.locator('#workspaceInstancesPanel summary').click()
    page.wait_for_function("document.querySelector('#workspaceInstances').textContent.includes('No registered application instances')")
    assert 'No registered application instances' in page.locator('#workspaceInstances').inner_text()
    assert page.evaluate("window.ui10Calls.every(x=>!x[0].includes('/api/jobs') && !x[0].includes('/activate'))")
    assert page.evaluate("window.ui10Calls.every(x=>!x[0].includes('/w2/'))")
    assert not errors, errors
    page.close()


def test_browser_ui13_welcome_focus_and_recovery(browser):
    """Native focus/modal behavior; HTTP responses are deliberately controlled."""
    page = _page(browser, 'welcome.html', 'pah-welcome.js')
    try:
        assert page.locator('[data-choice]:disabled').count() == 3
        page.evaluate("""() => {
          window.ui13Calls = [];
          window.fetch = (url, opts={}) => new Promise((resolve, reject) => {
            window.ui13Calls.push({url,opts,resolve,reject});
          });
        }""")
        page.add_script_tag(content=(STATIC / 'pah-welcome.js').read_text(encoding='utf-8'))
        assert page.locator('#welcomeTitle').evaluate('e=>document.activeElement===e')
        page.keyboard.press('Escape')
        assert page.locator('#pahWelcome').evaluate("e=>e.matches(':modal')")
        page.locator('[data-choice="handoff"]').focus()
        page.keyboard.press('Enter')
        assert page.locator('#handoffTitle').evaluate('e=>document.activeElement===e')
        page.locator('#welcomeHandoff [data-back]').click()
        assert page.locator('[data-choice="handoff"]').evaluate('e=>document.activeElement===e')
        page.locator('[data-choice="load"]').click()
        page.locator('#welcomeLoad [data-back]').click()
        page.locator('[data-choice="create"]').click()
        page.evaluate("window.ui13Calls[0].reject(new Error('stale'))")
        assert page.locator('#welcomeError').is_hidden()
        page.locator('#welcomeWorkspaceName').fill('Example')
        page.locator('#welcomeCreateForm [type="submit"]').click()
        assert page.locator('#welcomeCreateForm [data-back]').is_disabled()
        assert page.locator('#welcomeWorkspaceName').get_attribute('readonly') is not None
        page.evaluate("document.querySelector('#welcomeCreateForm').dispatchEvent(new Event('submit',{cancelable:true}))")
        assert page.evaluate('window.ui13Calls.length') == 2
        page.evaluate("window.ui13Calls[1].reject(new Error('lost response'))")
        page.locator('#welcomeReviewSaved').wait_for()
        assert page.locator('#welcomeReviewSaved').evaluate('e=>document.activeElement===e')
        assert page.locator('#welcomeCreateForm [type="submit"]').is_disabled()
        page.locator('#welcomeReviewSaved').click()
        page.evaluate("window.ui13Calls[2].resolve({ok:true,status:200,json:async()=>({ok:true,workspaces:[{id:'example'}]})})")
        page.locator('.welcome-workspace-link').wait_for()
        assert page.locator('.welcome-workspace-link').get_attribute('href') == '/workspaces/example'
        assert page.evaluate('window.ui13Calls.filter(c=>c.opts.method==="POST").length') == 1
    finally:
        page.close()


def test_browser_ui14_configured_creation_and_handoff_plan(browser):
    """Actual template and script; all requests are intercepted locally."""
    import json
    page = _page(browser, 'welcome.html', 'pah-welcome.js')
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.evaluate('''() => {
      window.ui14Calls=[];
      window.fetch=async (url, opts={}) => {
        window.ui14Calls.push([url,opts.method||'GET',opts.body||null]);
        if (opts.method==='POST') return {ok:true,json:async()=>({ok:true,workspace:{id:'new-ws'}})};
        if (url.endsWith('/initialization')) return {ok:true,json:async()=>({ok:true,
          shared_roots:[{id:'local',name:'Local',available:true,local_path:'/local'},{id:'missing',available:false}],
          modules:[{module_id:'ml_lab',display_name:'ML Lab',installed:true},{module_id:'pah_shared',installed:true},{module_id:'absent',installed:false}]
        })};
        return {ok:true,json:async()=>({ok:true,workspaces:[{id:'old',name:'Saved',projects:[{id:'p',available:false}],resources:{datasets:{available:true}},enabled_modules:['ml_lab']}]})};
      };
    }''')
    page.add_script_tag(content=(STATIC / 'pah-welcome.js').read_text())
    page.locator('[data-choice="handoff"]').click()
    assert page.locator('#welcomeHandoffComponents article').count() == 4
    page.locator('#welcomeHandoffProfile').select_option('code_data')
    titles = page.locator('#welcomeHandoffComponents h3').all_text_contents()
    assert titles == ['Project_Assistant_Host','PAH_Shared','Code_Repository_Cataloguer','ML_Lab']
    for i, row in enumerate(page.locator('#welcomeHandoffComponents article').all()):
        row.locator('input').nth(0).fill(f'/local/component{i}')
        row.locator('input').nth(1).fill('requested-ref')
        row.locator('input').nth(2).fill('Local attribution notes')
    page.locator('#welcomeHandoffDestination').fill('/local/distribution')
    page.locator('#welcomeHandoffForm button[type="submit"]').click()
    plan = json.loads(page.locator('#welcomeHandoffPreview').input_value())
    assert plan['schema'] == 'pah-handoff-plan@1' and plan['verification'] == 'not_performed'
    assert plan['assembly'] == 'not_performed' and len(plan['components']) == 4
    assert page.evaluate('window.ui14Calls.length') == 0
    page.locator('#welcomeHandoffDestination').fill('/local/changed')
    assert page.locator('#welcomeHandoffPreview').input_value() == ''
    page.locator('#welcomeHandoff [data-back]').click()
    page.locator('[data-choice="load"]').click()
    page.locator('.welcome-workspace-link').wait_for()
    assert '1 unavailable project/resource bindings' in page.locator('.welcome-workspace-link').inner_text()
    page.locator('#welcomeLoad [data-back]').click()
    page.locator('[data-choice="create"]').click()
    page.locator('#welcomeWorkspaceName').fill('New research')
    page.locator('#welcomeConfigure').click()
    page.locator('#welcomeInitialConfig').wait_for()
    assert page.locator('#welcomeInitialModules input').count() == 1
    page.locator('#welcomeInitialModules input').check()
    for name in ('one','two'):
        page.locator('#welcomeAddProject').click()
        row = page.locator('.welcome-project-row').last
        row.locator('input').nth(0).fill(name)
        assert row.locator('select option').count() == 2
        row.locator('select').select_option('local')
        row.locator('input').nth(1).fill(name)
    page.locator('#welcomeCreateForm button[type="submit"]').click()
    page.wait_for_function("window.ui14Calls.some(x => x[1]==='POST')")
    posted = page.evaluate("window.ui14Calls.find(x => x[1]==='POST')")
    assert posted[0] == '/api/research-workspaces/initialize'
    payload = json.loads(posted[2])
    assert payload['activate'] is False and payload['resources'] == {}
    assert payload['enabled_modules'] == ['ml_lab']
    assert [p['relative_path'] for p in payload['projects']] == ['one','two']
    assert not errors, errors
    page.close()


def test_browser_ui15_home_scoped_disclosure_and_project_update(browser):
    """Render the actual Jinja template and run the real script with fixture responses."""
    from jinja2 import Environment, FileSystemLoader, select_autoescape
    from pah.contracts import ModuleManifest
    from pah.workspace_home import workspace_home_inventory
    workspace = {"id": "w1", "name": "Fixture Home", "enabled_modules": ["pypique", "missing"],
                 "projects": [], "resources": {}}
    manifests = {"pypique": ModuleManifest("pypique", "pyPIQUE"), "ml_lab": ModuleManifest("ml_lab", "ML Lab")}
    routes = [{"workspace_id": "w1", "owner_instance_id": "h1", "module_id": "pypique", "module_instance_id": "i1",
               "lifecycle": "running", "managed_process": True, "port": 8123, "url": "http://localhost:8123/ui"}]
    home = workspace_home_inventory(workspace, manifests, routes, host_id="h1", adapter_ids=["pypique"])
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=select_autoescape(default_for_string=True))
    def url_for(endpoint, **kwargs):
        return '' if endpoint == 'static' else f'/workspaces/{kwargs["workspace_id"]}/instances/{kwargs["instance_id"]}/open'
    html = env.from_string(_static_html('workspace_overview.html')).render(
        workspace=workspace, home=home, host_id='h1', artifact_count=0, url_for=url_for)
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.set_content(html)
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.evaluate('''() => {
      window.calls=[]; window.saved={};
      Object.defineProperty(window,'sessionStorage',{configurable:true,value:{getItem:k=>window.saved[k]||null,setItem:(k,v)=>window.saved[k]=v}});
      window.saved[JSON.stringify(['pah.workspace.home.v1','h1','w2'])]=JSON.stringify({artifacts:true});
      window.saved[JSON.stringify(['pah.workspace.home.v1','h1','w1'])]=JSON.stringify({projects:true,'project-form':true});
      window.fetch=async (url,opts={})=>{
        window.calls.push([url,opts.method||'GET']);
        let payload={};
        if(url.endsWith('/sessions')) payload={session:{session_id:'fixture-session-001',workspace_id:'w1',host_instance_id:'h1',state:'open'}};
        else if(url==='/api/research-workspaces') payload={shared_roots:[{id:'r1',name:'Root',available:true}]};
        else if(url.endsWith('/projects')) payload={ok:true,workspace:{id:'w1',projects:[{id:'p1',name:'New Project',available:true,path:'/fixture'}]}};
        else if(url.endsWith('/published-artifacts')) payload={workspace_id:'w1',host_instance_id:'h1',count:0,artifacts:[]};
        else if(url.includes('/instance-activity')) payload={workspace_id:'other',host_instance_id:'h1',instances:[{module_id:'must not show'}],instance_count:1};
        return {ok:true,status:200,json:async()=>payload};
      };
    }''')
    page.add_script_tag(content=(STATIC / 'pah-workspace-overview.js').read_text(encoding='utf-8'))
    assert page.locator('.workspace-app-card').count() == 1
    assert page.locator('.workspace-app-card h3').inner_text() == 'pyPIQUE'
    assert 'missing' in page.locator('.workspace-warning').first.inner_text()
    assert page.locator('.workspace-app-instances a').get_attribute('href') == '/workspaces/w1/instances/i1/open'
    assert page.locator('#workspaceLegacyPanel').count() == 0
    assert page.locator('#workspaceProjectsPanel').evaluate('e=>e.open')
    assert not page.locator('#workspaceArtifactsPanel').evaluate('e=>e.open')
    page.locator('#workspaceProjectsPanel > summary').click()
    assert not page.locator('#workspaceProjectsPanel').evaluate('e=>e.open')
    page.locator('.pah-host-tools > summary').click()
    page.locator('[data-pah-projects-link]').click()
    assert page.locator('#workspaceProjectsPanel').evaluate('e=>e.open')
    page.locator('#workspaceBackToLauncher').click()
    assert page.locator('#workspaceCloseDialog').is_visible()
    page.locator('#workspaceStayOpen').click()
    assert not page.locator('#workspaceCloseDialog').is_visible()
    page.locator('#addProjectForm input[name="name"]').fill('New Project')
    page.locator('#addProjectForm select').select_option('r1')
    page.locator('#addProjectForm button').click()
    page.wait_for_function("document.querySelector('#workspaceProjectList').textContent.includes('New Project')")
    assert page.locator('#workspaceProjectCount').inner_text() == '1 associated'
    assert page.evaluate("window.calls.filter(x=>x[0].endsWith('/sessions')&&x[1]==='POST').length") == 1
    page.locator('#workspaceArtifactsPanel summary').click()
    page.wait_for_function("document.querySelector('#workspaceArtifacts').textContent.includes('No explicitly published artifacts')")
    page.locator('#workspaceArtifactsRefresh').click()
    page.wait_for_function("window.calls.filter(x=>x[0].endsWith('/published-artifacts')).length===2")
    page.locator('#workspaceInstancesPanel summary').click()
    page.wait_for_function("document.querySelector('#workspaceInstances').textContent.includes('scope mismatch')")
    assert 'must not show' not in page.locator('#workspaceInstances').inner_text()
    assert page.evaluate("JSON.parse(window.saved[JSON.stringify(['pah.workspace.home.v1','h1','w1'])]).artifacts")
    assert not errors, errors
    page.close()


def test_browser_ui17b_session_bound_launch_and_activity_scope(browser):
    from jinja2 import Environment, FileSystemLoader, select_autoescape
    from pah.contracts import ModuleManifest
    from pah.workspace_home import workspace_home_inventory
    workspace = {'id':'w1','name':'Test','enabled_modules':['ml_lab'], 'resources':{},
                 'projects':[{'id':'p1','name':'One','available':True,'path':'/fixture'}]}
    home = workspace_home_inventory(workspace, {'ml_lab':ModuleManifest('ml_lab','ML Lab')}, [], host_id='h1', adapter_ids=['ml_lab'])
    html = Environment(loader=FileSystemLoader(str(TEMPLATES)), autoescape=select_autoescape(default_for_string=True)).from_string(_static_html('workspace_overview.html')).render(
        workspace=workspace,home=home,host_id='h1',artifact_count=0,launch_modules=['ml_lab'],url_for=lambda *a,**kw:'')
    page = browser.new_page()
    page.set_content(html)
    errors=[]
    page.on('pageerror',lambda err:errors.append(str(err)))
    try:
        page.evaluate('''() => {
          window.calls=[];
          window.fetch=async (url,opts={})=>{
            window.calls.push([url,opts.method||'GET',opts.body||null]);
            let payload={};
            if(url.endsWith('/sessions')) payload={session:{session_id:'abc',workspace_id:'w1',host_instance_id:'h1',state:'open'}};
            else if(url.endsWith('/modules/ml_lab/instances')) payload={ok:true,instance:{module_instance_id:'child',module_id:'ml_lab',owner_instance_id:'h1',workspace_id:'w1',workspace_project_id:'p1',launch_session_id:'abc'}};
            else if(url.includes('/instance-activity')) {
              const current=url.includes('launch_session_id=abc');
              payload={workspace_id:'w1',host_instance_id:'h1',launch_session_id:current?'abc':null,instance_count:current?1:2,instances:[{module_instance_id:'child',module_id:'ml_lab',launch_session_id:'abc',jobs:[]},...(!current?[{module_instance_id:'old-child',module_id:'ml_lab',launch_session_id:'old',jobs:[]}]:[])]};
            }
            else if(url==='/api/research-workspaces') payload={shared_roots:[]};
            return {ok:true,status:200,json:async()=>payload};
          };
        }''')
        assert page.locator('.workspace-project-launch button').is_disabled()
        page.add_script_tag(content=(STATIC/'pah-workspace-overview.js').read_text())
        page.locator('.workspace-project-launch select').select_option('p1')
        page.wait_for_function("!document.querySelector('.workspace-project-launch button').disabled")
        page.locator('.workspace-project-launch button').click()
        page.locator('.launch-status a').wait_for()
        assert page.evaluate("JSON.parse(window.calls.find(x=>x[0].endsWith('/modules/ml_lab/instances'))[2]).session_id") == 'abc'
        page.locator('#workspaceInstancesPanel summary').click()
        page.wait_for_function("document.querySelector('#workspaceInstances').textContent.includes('ml_lab · child')")
        assert 'old-child' not in page.locator('#workspaceInstances').inner_text()
        page.locator('#workspaceActivityScope').select_option('all')
        page.wait_for_function("document.querySelector('#workspaceInstances').textContent.includes('old-child')")
        page.locator('#workspaceActivityScope').select_option('session')
        page.wait_for_function("!document.querySelector('#workspaceActivityScope').disabled && !document.querySelector('#workspaceInstances').textContent.includes('old-child')")
        assert not errors, errors
    finally:
        page.close()
