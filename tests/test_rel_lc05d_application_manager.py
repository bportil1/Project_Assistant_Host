"""Consolidated manager observes existing owners and routes explicit actions."""
from pathlib import Path
import shutil
import pytest

from pah.application_catalog import application_catalog
from pah.installation_actions import InstallationJobs, InstallationActionError

ROOT = Path(__file__).resolve().parents[1]


def test_shared_prerequisite_observed_without_installation(tmp_path):
    host = tmp_path / 'Project_Assistant_Host'
    host.mkdir()
    snapshot = application_catalog(host, distributions=[])
    assert not snapshot['shared_source']['standalone_eligible']
    shared = tmp_path / 'PAH_Shared'
    shared.mkdir()
    (shared / 'pyproject.toml').write_text('[project]\nname="pah-shared"\n')
    assert application_catalog(host, distributions=[])['shared_source']['standalone_eligible']
    assert not (host / '.pah').exists()


def test_restart_pending_blocks_new_installation(tmp_path):
    jobs = InstallationJobs()
    jobs._restart_pending = True
    with pytest.raises(InstallationActionError, match='Restart PAH'):
        jobs.start(tmp_path, {'request': {}, 'plan_token': 'old', 'allow_network': False})
    assert jobs.status()['job'] is None


def test_manager_contextual_actions_and_diagnostics():
    pw = pytest.importorskip('playwright.sync_api')
    chromium = shutil.which('chromium')
    if not chromium:
        pytest.skip('Local Chromium unavailable')
    html = (ROOT / 'pah/web/templates/index.html').read_text()
    dialog = '<dialog id="pahEnvironmentDialog"' + html.split('<dialog id="pahEnvironmentDialog"', 1)[1].split('</dialog>', 1)[0] + '</dialog>'
    js = (ROOT / 'pah/web/static/pah.js').read_text()
    functions = js[js.index('  let environmentModuleRequest ='):js.index('  function renderResearchWorkspaceSelectors()')]
    bootstrap = '''const $=id=>document.getElementById(id); const state={workspace:'/project'};
    let workspace={id:'w',name:'Current'}; const activeResearchWorkspace=()=>workspace;
    window.requests=[]; window.actions=[];
    const api=(path,opts={})=>new Promise((resolve,reject)=>requests.push({path,resolve,reject}));
    const openComponentVersionsDialog=async key=>actions.push(['updates',key]);
    const saveWorkspaceModule=async(key,enabled)=>actions.push(['workspace',key,enabled]);
    const toast=()=>{};'''
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, headless=True, args=['--no-sandbox'])
        try:
            page = browser.new_page(viewport={'width':1000,'height':850})
            page.set_content(dialog)
            page.add_style_tag(content=(ROOT / 'pah/web/static/pah-environment.css').read_text())
            page.add_script_tag(content=bootstrap+functions+'''\nbindAcquisitionPanel(); bindInstallationPanel(); $('pahEnvironmentDialog').showModal(); selectEnvironmentPanel('applications',{refresh:false}); window.render=renderEnvironmentModuleSummary;''')
            missing = {'module_id':'ml_lab','display_name':'ML Lab','installation_status':'missing','source_observation':{'status':'missing'}}
            valid = {**missing, 'source_observation':{'standalone_eligible':True,'source_kind':'git'}}
            ready = {**valid,'installed':True,'registered':True,'installation_status':'metadata_present','enabled':False}
            pending = {'module_id':'research_search','installation_status':'unresolved'}
            base = {'workspace_id':'w','host_project_id':'/project','modules':[missing,pending], 'shared_source':{'standalone_eligible':False}}
            page.evaluate('data=>render(data)',base)
            assert page.get_by_role('button',name='Manage source for ML Lab').is_visible()
            assert page.get_by_role('button',name='Install ML Lab',exact=True).count()==0
            assert page.locator('[data-application-key="research_search"] button').count()==0
            page.evaluate('data=>render(data)',{**base,'modules':[valid]})
            assert page.get_by_role('button',name='Resolve infrastructure for ML Lab').is_visible()
            full = {**base,'modules':[ready],'shared_source':{'standalone_eligible':True}}
            page.evaluate('data=>render(data)',full)
            page.get_by_role('button',name='Repository updates for ML Lab').click()
            assert page.evaluate('actions')==[['updates','ml_lab']]
            page.evaluate("$('pahEnvironmentDialog').showModal()")
            page.get_by_role('button',name='Enable ML Lab in workspace').click()
            page.wait_for_function('actions.length===2')
            assert page.evaluate('actions[1]')==['workspace','ml_lab',True]
            page.wait_for_function('requests.length===1')
            page.evaluate('data=>requests[0].resolve({schema:"pah-application-catalog@1",...data})',full)
            page.get_by_role('button',name='Manage source for ML Lab').click()
            page.evaluate("requests[1].resolve({schema:'pah-acquisition-settings@1',components:[{component_id:'ml_lab',source:{source_kind:'git',candidate:'/project/ML_Lab'},reuse_existing:true}]})")
            page.locator('#pahAcquireMethod').select_option('git')
            page.locator('#pahAcquireRemote').fill('https://example.invalid/ml')
            page.locator('#pahAcquireReview').click()
            page.evaluate("requests[2].resolve({schema:'pah-acquisition-review@1',component_id:'ml_lab',method:'git',destination:'/demo/ML_Lab',plan_token:'old',network_required:true,clone:{remote:'https://example.invalid/ml'}})")
            page.locator('#pahAcquirePlan').wait_for(); assert page.locator('#pahAcquireNetworkLabel').is_hidden()
            page.get_by_role('button',name='Install ML Lab',exact=True).click()
            assert page.locator('#pahAcquirePanel').is_hidden()
            assert not page.locator('#pahAcquireNetwork').is_checked()
            page.evaluate("requests[3].resolve({schema:'pah-installation-job@1',job:null})")
            page.locator('#pahInstallReview').wait_for()
            job={'id':'job','key':'profile:core','state':'completed','message':'Done','restart_required':True,'log':'/local/log'}
            page.evaluate('data=>render(data)',{**full,'installation_job':job,'restart_required':True})
            assert page.get_by_role('button',name='Install ML Lab',exact=True).is_disabled()
            assert 'Restart PAH' in page.locator('#pahManagerJob').inner_text()
            page.locator('#pahManagerJobOpen').click()
            page.evaluate('job=>requests[4].resolve({schema:"pah-installation-job@1",job})',job)
            page.locator('#pahInstallStatus').get_by_text('Restart required',exact=False).wait_for()
            assert page.locator('#pahInstallReview').is_disabled()
            page.evaluate('data=>{workspace=null; state.workspace=null; render(data)}',{**full,'workspace_id':None,'host_project_id':None})
            assert 'no workspace selected' in page.locator('#pahEnvironmentModuleList').inner_text()
            assert page.get_by_role('button',name='Enable ML Lab in workspace').count()==0
        finally:
            browser.close()
