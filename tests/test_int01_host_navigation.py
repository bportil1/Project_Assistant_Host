"""Tools survives all workspace states; optional navigation is scoped."""
from pathlib import Path
import re
import shutil
import pytest

WEB = Path(__file__).resolve().parents[1] / 'pah/web'
TEMPLATES = WEB / 'templates'
STATIC = WEB / 'static'


def render(name, **context):
    jinja = pytest.importorskip('jinja2')
    env = jinja.Environment(loader=jinja.FileSystemLoader(str(TEMPLATES)), autoescape=True)
    return env.get_template(name).render(url_for=lambda *args, **kw: '', **context)


def host_header():
    html = render('index.html')
    return html[html.index('<header class="topbar"'):html.index('</header>') + len('</header>')]


@pytest.fixture
def page():
    playwright = pytest.importorskip('playwright.sync_api')
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    if not chromium:
        pytest.skip('Local Chromium unavailable')
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, headless=True, args=['--no-sandbox'])
        try:
            page = browser.new_page(viewport={'width':1500,'height':850})
            page.route('**/*', lambda route: route.abort())
            yield page
        finally:
            browser.close()


def test_single_read_only_status_and_tools():
    header = host_header()
    assert header.count('id="toolsMenuToggle"') == 1
    assert header.count('data-pah-policy-indicator') == 1
    assert '<input' not in header and '<select' not in header
    for control in ('toolsAllWorkspaces','toolsWorkspaceProjects','toolsExternalPolicy','toolsWorkspaceEditor'):
        assert f'id="{control}"' in header
    assert 'data-mode="analysis" hidden' in header
    assert 'class="mode-launcher labs-launcher" hidden' in header
    for name in ('documents','references'):
        assert f'data-tool-launcher="{name}" hidden' in header
    for surface in ('launcher','workspace','setup','git'):
        nav = render('host_navigation.html', navigation_surface=surface)
        assert nav.count('<summary>Tools ▾</summary>') == 1
        assert nav.count('data-pah-policy-indicator') == 1
        assert '<input' not in nav and '<form' not in nav
        assert ('id="workspaceBackToLauncher"' in nav) == (surface == 'workspace')
        assert ('data-pah-projects-link' in nav) == (surface == 'workspace')
        assert 'href="/host#external-source-management"' in nav
        assert 'href="/host#workspaces-projects"' in nav
    for name in ('index','launcher','workspace_overview','setup','git'):
        html = (TEMPLATES / f'{name}.html').read_text()
        assert html.count('pah-host-navigation.js') == 1
        assert html.count('pah-host-navigation.css') == 1
        assert html.count('{% include "external_policy_panel.html" %}') == (name == 'index')
    assert 'host_navigation.html' not in (TEMPLATES/'welcome.html').read_text()


def test_browser_only_tools_until_matching_selected_installed_modules(page):
    source = (STATIC/'pah.js').read_text()
    navigation = source[source.index('  function navigationModuleSelected('):source.index('  function moduleStateLabel(')]
    restore = source[source.index('  async function restoreLastMode('):source.index('  // ---------------------------------------------------------------------------\n  // Flexible workspace pane state')]
    page.set_content(host_header())
    for name in ('pah.css','pah-identity.css','pah-environment.css','pah-host-navigation.css'):
        page.add_style_tag(content=(STATIC/name).read_text())
    def visible_entries():
        return page.locator('.mode-nav > :visible').evaluate_all('(els)=>els.map(e=>e.querySelector(".mode-button")?.textContent.trim()||e.textContent.trim())')
    assert visible_entries() == ['Tools ▾']
    page.add_script_tag(content='''
      const $=id=>document.getElementById(id);
      const state={researchWorkspace:{catalog:null},moduleProfile:{workspace_id:null,modules:[]},mode:'workspace',layout:{lastMode:'workspace'}};
      const activeResearchWorkspace=()=>state.researchWorkspace.catalog?.workspaces.find(w=>w.id===state.researchWorkspace.catalog.active_workspace_id)||null;
      const workspaceModule=id=>state.moduleProfile.modules.find(m=>m.module_id===id)||null;
      const surfaceModuleIds={analysis:'code_analyzer',documents:'tech_documents',references:'reference_manager',ml_lab:'ml_lab',research_search:'research_search'};
      const setServiceMenuOpen=(id,open)=>$(id).classList.toggle('hidden',!open);
      const toast=()=>{};window.modes=[];const setMode=async mode=>{modes.push(mode);state.mode=mode;};
      window.project=(id,enabled)=>{state.researchWorkspace.catalog={active_workspace_id:id,workspaces:id?[{id,enabled_modules:enabled}]:[]};renderModuleNavigation();};
      window.profile=(id,modules)=>{state.moduleProfile={workspace_id:id,modules};renderModuleNavigation();};
      window.module=(id,enabled=true,installed=true,collections=[])=>({module_id:id,enabled,installed,collections});
      window.restore=async mode=>{state.layout.lastMode=mode;await restoreLastMode();};
    '''+navigation+restore)
    page.evaluate("profile(null,[module('tech_documents'),module('reference_manager'),module('ml_lab')])")
    assert visible_entries() == ['Tools ▾']
    page.evaluate("project('blank',[]);profile('blank',[module('tech_documents'),module('ml_lab')])")
    assert visible_entries() == ['Tools ▾']
    page.evaluate("project('a',['tech_documents','ml_lab','pypique']);profile('a',[module('tech_documents'),module('ml_lab'),module('pypique'),module('reference_manager')])")
    assert visible_entries() == ['Tools ▾','Labs ▾','Documents']
    assert page.locator('#openCodeAnalysisLab').get_attribute('hidden') is not None
    assert page.locator('#openMlLab').get_attribute('hidden') is None
    page.evaluate("project('b',['reference_manager','code_analyzer'])")
    assert visible_entries() == ['Tools ▾']
    page.evaluate("profile('b',[module('reference_manager'),module('code_analyzer',true,true,['code_analysis_lab']),module('research_search'),module('ml_lab')])")
    assert visible_entries() == ['Tools ▾','Code Analyzer','References']
    assert page.locator('#openCodeAnalysisLab').get_attribute('hidden') is not None
    assert page.locator('#openMlLab').get_attribute('hidden') is not None
    assert page.locator('#referencesResearchSearch').get_attribute('hidden') is not None
    page.evaluate("project('b',['reference_manager','research_search']);profile('b',[module('reference_manager'),module('research_search')])")
    assert visible_entries() == ['Tools ▾','References']
    assert page.locator('#referencesResearchSearch').get_attribute('hidden') is None
    page.evaluate("restore('references')")
    assert page.evaluate('modes.at(-1)') == 'references'
    page.evaluate("project('b',[])")
    assert visible_entries() == ['Tools ▾']
    assert page.evaluate('modes.at(-1)') == 'workspace'
    page.evaluate("restore('documents')")
    assert page.evaluate('modes.at(-1)') == 'workspace'
    page.evaluate("project('c',['tech_documents','ml_lab']);profile('c',[module('tech_documents',true,false),module('ml_lab',false,true)])")
    assert visible_entries() == ['Tools ▾']
    page.evaluate("profile('c',[])")
    assert visible_entries() == ['Tools ▾']


def test_uca_optional_panes_follow_workspace_selection_without_rewriting_layout(page):
    source = '\n'.join(re.sub(r'^export ', '', (STATIC/name).read_text(), flags=re.M) for name in ('uca-layout-state.mjs','uca-editor-dock.mjs'))
    layout = re.sub(r'^import .*?;\n', '', (STATIC/'uca-layout.mjs').read_text(), flags=re.M)
    html = re.sub(r'<script\b[^>]*>.*?</script>', '', render('index.html'), flags=re.S)
    page.set_content(html)
    page.add_script_tag(content='''
      window.saved=[];
      Object.defineProperty(window,'localStorage',{value:{getItem:()=>JSON.stringify({visible:['pypique'],widths:{}}),setItem:(k,v)=>saved.push(v)}});
      document.getElementById('researchWorkspaceSelect').innerHTML='<option value="w">w</option>';
      document.getElementById('workspacePath').value='/project';
      window.selectPanes=(pypique,analyzer)=>{document.documentElement.dataset.pahUcaPypique=String(pypique);document.documentElement.dataset.pahUcaAnalyzer=String(analyzer);window.dispatchEvent(new Event('pah:workspace-navigation'));};
    '''+source+layout)
    def panes():
        return page.locator('[data-uca-pane]:not([hidden])').evaluate_all('(els)=>els.map(e=>e.dataset.ucaPane)')
    assert panes() == ['editor']
    page.evaluate('selectPanes(true,false)')
    assert panes() == ['pypique']
    page.evaluate('selectPanes(false,true)')
    assert panes() == ['editor']
    page.evaluate('selectPanes(true,false)')
    assert panes() == ['pypique']
    assert page.evaluate('saved.length') == 0
    # Explicit in-host launch makes a previously hidden analyzer visible.
    page.evaluate("selectPanes(true,true);window.dispatchEvent(new Event('pah:uca-open-analyzer'))")
    assert panes() == ['pypique','analyzer']
    assert page.evaluate('JSON.parse(saved.at(-1)).visible') == ['pypique','analyzer']
    page.evaluate("selectPanes(true,false);window.dispatchEvent(new Event('pah:uca-open-analyzer'))")
    assert panes() == ['pypique']
    assert page.evaluate('saved.length') == 1


def test_indicator_live_observations_and_race_protection(page):
    page.set_content(host_header())
    page.add_script_tag(content='''
      window.calls=[];window.snapshot=(configured,effective,valid=true)=>({ok:true,schema:'pah-external-policy@1',scope:'host_installation',valid,configured_allow_external:configured,base_external_permitted:effective});
      window.fetch=(path,options)=>new Promise(resolve=>calls.push({path,options,resolve}));
      window.respond=(i,data,ok=true)=>calls[i].resolve({ok,json:async()=>data});
      window.observe=data=>document.dispatchEvent(new CustomEvent('pah:external-policy-observed',{detail:data}));
    '''+(STATIC/'pah-host-navigation.js').read_text())
    status=page.locator('[data-pah-policy-summary]');indicator=page.locator('[data-pah-policy-indicator]')
    assert status.inner_text()=='Not confirmed'
    page.evaluate('respond(0,snapshot(false,false))')
    status.get_by_text('Local only',exact=True).wait_for()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function('calls.length===2')
    page.evaluate('observe(snapshot(true,true))')
    assert indicator.get_attribute('data-policy-state')=='allowed'
    page.evaluate('respond(1,snapshot(false,false))')
    assert indicator.get_attribute('data-policy-state')=='allowed'
    page.evaluate('observe(snapshot(true,false))')
    assert indicator.get_attribute('data-policy-state')=='override'
    page.evaluate('observe(snapshot(null,false,false))')
    assert indicator.get_attribute('data-policy-state')=='invalid'
    page.evaluate('observe(snapshot(false,true))')
    assert status.inner_text()=='Not confirmed'
    assert page.evaluate("calls.every(c=>c.path==='/api/external-policy'&&!c.options.method&&c.options.cache==='no-store')")


def test_tools_open_existing_policy_and_workspace_panel(page):
    source=(STATIC/'pah.js').read_text()
    dialog=source[source.index('  function openHostEnvironmentDialog('):source.index('  function renderResearchWorkspaceSelectors()')]
    bindings=source[source.index('  function openHostNavigationPanel('):source.index("  $('pahEnvironmentClose').onclick")]
    page.set_content(host_header()+'''<dialog id="pahEnvironmentDialog"><button data-env-tab="applications" aria-selected="true">Applications</button><h3 id="pahEnvWorkspacesTitle" tabindex="-1">Projects</h3><h3 id="externalPolicyTitle" tabindex="-1">External Source Management</h3></dialog>''')
    page.add_script_tag(content='''const $=id=>document.getElementById(id);const closeServiceMenus=()=>{};const refreshHostContextSummary=()=>{};const renderEnvironmentModuleSummary=()=>{};window.selections=[];const selectEnvironmentPanel=(panel,opts)=>selections.push(panel);'''+dialog+bindings)
    page.locator('#toolsExternalPolicy').click()
    assert page.locator('#pahEnvironmentDialog').is_visible()
    assert page.evaluate('document.activeElement.id')=='externalPolicyTitle'
    page.evaluate("document.getElementById('pahEnvironmentDialog').close()")
    page.locator('#toolsWorkspaceProjects').click()
    assert page.evaluate('document.activeElement.id')=='pahEnvWorkspacesTitle'
    page.evaluate("document.getElementById('pahEnvironmentDialog').close()")
    page.evaluate("location.hash='#external-source-management'")
    page.wait_for_function("document.activeElement.id==='externalPolicyTitle'")
    assert page.evaluate('selections')==['workspace','workspace','workspace']
