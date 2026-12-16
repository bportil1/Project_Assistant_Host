"""Reviewed application acquisition using local fixtures only."""
from pathlib import Path
import shutil
import zipfile

import pytest

from pah import acquisition_actions as actions
from pah.acquisition_settings import configure_remote
from pah.source_locations import config_file, resolve_source, SourceLocationError
from test_setup_force_download import _local_source_remote


@pytest.fixture
def host(tmp_path, monkeypatch):
    from pah.source_locations import KNOWN_KEYS
    for key in KNOWN_KEYS:
        for prefix in ('PAH_CLONE_URL_', 'PAH_CLONE_BRANCH_', 'PAH_SOURCE_'):
            monkeypatch.delenv(prefix + key.upper(), raising=False)
    monkeypatch.delenv('PAH_SHARED_SOURCE', raising=False)
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setenv('PIP_NO_INDEX', '1')
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file')
    root = tmp_path/'Project_Assistant_Host'; root.mkdir()
    return root


def request(method='git', **kwargs):
    return dict(key='ml_lab', method=method, remote=None, branch=None, destination=None, path=None) | kwargs


def run(root, req, plan=None, allow=False):
    plan = plan or actions.review_acquisition(root, req)
    return actions.execute_acquisition(root, {'request':req, 'plan_token':plan['plan_token'], 'allow_network':allow})


def test_real_local_clone_and_saved_remote(host):
    seed = _local_source_remote(host.parent, 'ml_lab')
    configure_remote(host,'ml_lab',str(seed),'main')
    req = request()
    plan = actions.review_acquisition(host,req)
    assert plan['clone']['requested_branch_or_tag']=='main'
    assert not plan['network_required'] and not plan['execution_authorized']
    assert not config_file(host).exists() and not (host/'modules/ML_Lab').exists()
    result = run(host,req,plan)
    assert result['registered'] and result['observed_commit'] and not result['installation_verified']
    assert resolve_source(host,'ml_lab').standalone_eligible
    with pytest.raises(SourceLocationError): run(host,req,plan)


def test_changed_remote_invalidates_review(host):
    configure_remote(host,'ml_lab','https://example.invalid/first')
    req=request(); plan=actions.review_acquisition(host,req)
    configure_remote(host,'ml_lab','https://example.invalid/second')
    with pytest.raises(SourceLocationError,match='stale'): run(host,req,plan,True)
    assert not config_file(host).exists()


def test_network_requires_explicit_permission_and_offline_wins(host):
    req=request(remote='https://example.invalid/repo')
    plan=actions.review_acquisition(host,req)
    assert plan['network_required']
    with pytest.raises(SourceLocationError,match='disabled'): run(host,req,plan)
    with pytest.raises(SourceLocationError,match='local-only'): run(host,req,plan,True)
    assert not (host/'modules/ML_Lab').exists()


def archive(host, name='ml-lab'):
    path=host.parent/'archive.zip'
    with zipfile.ZipFile(path,'w') as zf: zf.writestr('wrapper/pyproject.toml',f'[project]\nname="{name}"\n')
    return path


def test_zip_review_import_and_registration(host):
    path=archive(host); req=request('zip',path=str(path))
    plan=actions.review_acquisition(host,req)
    assert len(plan['archive_sha256'])==64 and not config_file(host).exists()
    result=run(host,req,plan)
    assert result['registered'] and resolve_source(host,'ml_lab').source_kind=='extracted'
    assert path.exists()


def test_archive_change_and_wrong_identity(host):
    path=archive(host); req=request('zip',path=str(path)); plan=actions.review_acquisition(host,req)
    archive(host,'wrong-owner')
    with pytest.raises(SourceLocationError,match='stale'): run(host,req,plan)
    with pytest.raises(SourceLocationError): run(host,req)
    assert not (host/'modules/ML_Lab').exists() and not config_file(host).exists()


def test_bad_archive_path_is_rejected_during_review(host):
    path=archive(host)
    with zipfile.ZipFile(path,'a') as zf: zf.writestr('../escape','bad')
    with pytest.raises(SourceLocationError,match='Unsafe ZIP'): actions.review_acquisition(host,request('zip',path=str(path)))


def test_locate_shared_without_installing(host):
    source = _local_source_remote(host.parent, 'pah_shared')
    req=request('locate',key='pah_shared',path=str(source)); plan=actions.review_acquisition(host,req)
    assert not config_file(host).exists()
    assert run(host,req,plan)['registered']
    target = host/'modules/PAH_Shared'
    assert resolve_source(host,'pah_shared').resolved_path==str(target)
    assert (target/'.git').is_dir() and source.exists()


def test_existing_source_preservation_and_override(host,monkeypatch):
    seed = _local_source_remote(host.parent, 'ml_lab')
    run(host, request(remote=str(seed)))
    path = host/'modules/ML_Lab'
    with pytest.raises(SourceLocationError,match='reuse'): actions.review_acquisition(host,request(remote='https://example.invalid/repo'))
    with pytest.raises(SourceLocationError): actions.review_acquisition(host,request('zip',path=str(archive(host))))
    monkeypatch.setenv('PAH_SOURCE_ML_LAB',str(seed))
    assert resolve_source(host,'ml_lab').resolved_path == str(path)
    with pytest.raises(SourceLocationError): actions.review_acquisition(host,request('locate',path=str(seed)))
    assert (path/'.git').is_dir()


@pytest.mark.parametrize('req',[None,{},request(key='research_search'),request('locate',path='/somewhere',remote='https://example.invalid'),request('zip',path='relative.zip'),request()|{'allow_network':True}])
def test_invalid_requests(host,req):
    with pytest.raises(SourceLocationError): actions.review_acquisition(host,req)


def test_http_contract(host,tmp_path):
    pytest.importorskip('flask')
    from pah import create_app
    app=create_app(state_dir=tmp_path/'state'); app.extensions['pah_component_versions'].root=host; app.config['TESTING']=True
    path=archive(host); req=request('zip',path=str(path))
    with app.test_client() as client:
        result=client.post('/api/components/acquisition-review',json=req)
        assert result.status_code==200 and not config_file(host).exists()
        result=client.post('/api/components/acquisition-execute',json={'request':req,'plan_token':result.get_json()['plan_token'],'allow_network':False})
        assert result.status_code==200 and result.get_json()['registered']


def test_browser_review_network_and_uncertain_outcome():
    playwright=pytest.importorskip('playwright.sync_api'); chromium=shutil.which('chromium')
    if not chromium: pytest.skip('No local Chromium')
    root=Path(__file__).resolve().parents[1]
    html=(root/'pah/web/templates/index.html').read_text(); dialog='<dialog id="pahEnvironmentDialog"'+html.split('<dialog id="pahEnvironmentDialog"',1)[1].split('</dialog>',1)[0]+'</dialog>'
    js=(root/'pah/web/static/pah.js').read_text(); functions=js[js.index('  let environmentModuleRequest ='):js.index('  function renderResearchWorkspaceSelectors()')]
    bootstrap='''const $=id=>document.getElementById(id); const state={workspace:'/project'}; const activeResearchWorkspace=()=>({id:'w',name:'Current'}); window.requests=[]; const api=(path,opts={})=>new Promise((resolve,reject)=>requests.push({path,body:opts.body?JSON.parse(opts.body):null,resolve,reject}));'''
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(executable_path=chromium,headless=True,args=['--no-sandbox'])
        try:
            page=browser.new_page(); page.set_content(dialog); page.add_style_tag(content=(root/'pah/web/static/pah-environment.css').read_text()); page.add_script_tag(content=bootstrap+functions+'''\nbindAcquisitionPanel(); $('pahEnvironmentDialog').showModal(); window.openAcquire=openAcquisitionPanel;''')
            page.evaluate("() => {openAcquire('ml_lab','ML Lab');}")
            page.evaluate("requests[0].resolve({schema:'pah-acquisition-settings@1',components:[{component_id:'ml_lab',source:{source_kind:'missing',candidate:'/demo/ML_Lab'}}]})")
            page.locator('#pahAcquireRemote').fill('https://example.invalid/ml')
            page.locator('#pahAcquireReview').click()
            page.evaluate("requests[1].resolve({schema:'pah-acquisition-review@1',component_id:'ml_lab',method:'git',destination:'/demo/ML_Lab',plan_token:'token',network_required:true,clone:{remote:'https://example.invalid/ml'}})")
            page.locator('#pahAcquirePlan').wait_for(); assert page.locator('#pahAcquireExecute').is_enabled()
            assert page.locator('#pahAcquireNetworkLabel').is_hidden()
            page.locator('#pahAcquireBranch').fill('main'); assert page.locator('#pahAcquireExecute').is_hidden()
            assert page.evaluate('requests.length')==2
            page.locator('#pahAcquireReview').click()
            page.evaluate("requests[2].resolve({schema:'pah-acquisition-review@1',component_id:'ml_lab',method:'git',destination:'/demo/ML_Lab',plan_token:'new',network_required:true,clone:{remote:'https://example.invalid/ml',requested_branch_or_tag:'main'}})")
            page.locator('#pahAcquireExecute').click()
            assert page.evaluate('requests[3].body')=={'request':request(remote='https://example.invalid/ml',branch='main'),'plan_token':'new','allow_network':True}
            page.evaluate("requests[3].reject(new Error('connection lost'))")
            page.locator('#pahAcquireStatus').get_by_text('outcome uncertain',exact=False).wait_for()
            assert page.locator('#pahAcquireExecute').is_hidden() and not page.locator('#pahAcquireNetwork').is_checked()
        finally: browser.close()


def test_acquisition_service_rechecks_expected_git_plan(host):
    from pah.source_clone import acquire_git, plan_clone
    seed=_local_source_remote(host.parent,'ml_lab')
    configure_remote(host,'ml_lab',str(seed),'main')
    plan=plan_clone(host,'ml_lab')
    configure_remote(host,'ml_lab',str(seed),'another')
    with pytest.raises(SourceLocationError,match='plan changed'):
        acquire_git(host,'ml_lab',register=True,expected_plan=plan)
    assert not (host/'modules/ML_Lab').exists()


def test_concurrent_review_execution_never_duplicates_checkout(host):
    from concurrent.futures import ThreadPoolExecutor
    seed=_local_source_remote(host.parent,'ml_lab')
    req=request(remote=str(seed)); plan=actions.review_acquisition(host,req)
    def attempt(_):
        try: return run(host,req,plan)['registered']
        except SourceLocationError: return False
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(attempt,range(2)))==[False,True]
    assert resolve_source(host,'ml_lab').standalone_eligible
