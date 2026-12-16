"""In-app installation review and real worker state; no remote package calls."""
from pathlib import Path
import json
import threading
import time
from types import SimpleNamespace
import shutil

import pytest

from pah import installation_actions as actions
from pah.components import ECOSYSTEM


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setenv('PIP_NO_INDEX', '1')
    monkeypatch.delenv('PAH_SHARED_SOURCE', raising=False)
    root = tmp_path / 'Project_Assistant_Host'
    for key in ('pah', 'pah_shared', 'ml_lab'):
        monkeypatch.delenv('PAH_SOURCE_' + key.upper(), raising=False)
        c = ECOSYSTEM.component(key)
        path = root if key == 'pah' else root / "modules" / c.repository_name
        path.mkdir(parents=True, exist_ok=True)
        (path / 'pyproject.toml').write_text('[build-system]\nrequires=["setuptools>=68"]\nbuild-backend="setuptools.build_meta"\n[project]\nname="'+c.package.distribution+'"\nversion="0.4.0"\n')
    python = actions._venv_python(root)
    python.parent.mkdir(parents=True)
    python.touch()
    (root / '.venv/pyvenv.cfg').write_text('include-system-site-packages = false\n')
    return root


def request(key='ml_lab', mode='offline'):
    return {'key': key, 'mode': mode}


def submit(root, req=None):
    req = req or request()
    return {'request': req, 'plan_token': actions.review_installation(root, req)['plan_token'], 'allow_network': req['mode'] == 'online'}


def terminal(jobs):
    for _ in range(300):
        job = jobs.status()['job']
        if job and job['state'] in ('completed','failed'):
            return job
        time.sleep(.01)
    pytest.fail('worker did not complete')


def test_review_is_read_only_and_scoped(host):
    plan = actions.review_installation(host, request())
    assert [s['key'] for s in plan['sources']] == ['pah_shared','pah','ml_lab']
    assert plan['sources'][-1]['extra'] == 'ui'
    assert not plan['execution_authorized'] and not (host / '.pah').exists()
    assert actions.review_installation(host, request('pah_shared'))['components'] == []


@pytest.mark.parametrize('req',[None,{},request('research_search'),request('pah'),request(mode='unknown'),request()|{'command':'x'}])
def test_invalid_review(host,req):
    with pytest.raises(actions.InstallationActionError): actions.review_installation(host, req)


def test_missing_shared_blocks_installation(host):
    shutil.rmtree(host / 'modules/PAH_Shared')
    with pytest.raises(actions.InstallationActionError,match='pah_shared'): actions.review_installation(host, request())


def test_missing_venv_and_direct_reference_block(host):
    cfg=host/'.venv/pyvenv.cfg'; cfg.unlink()
    with pytest.raises(actions.InstallationActionError,match='venv'): actions.review_installation(host,request())
    cfg.write_text("include-system-site-packages = false\n")
    p=host/'modules/ML_Lab/pyproject.toml'; p.write_text(p.read_text()+'dependencies=["bad @ https://invalid.example/w.whl"]\n')
    with pytest.raises(actions.InstallationActionError,match='Direct-reference'): actions.review_installation(host,request())


def test_stale_review_and_active_instances(host):
    payload=submit(host); p=host/'modules/ML_Lab/pyproject.toml'; p.write_text(p.read_text()+'# changed\n')
    jobs=actions.InstallationJobs()
    with pytest.raises(actions.InstallationActionError,match='stale'): jobs.start(host,payload)
    with pytest.raises(actions.InstallationActionError,match='Stop all'): jobs.start(host,submit(host),active_instances=lambda: True)
    assert jobs.status()['job'] is None


def test_network_policy_and_explicit_authorization(host,monkeypatch):
    jobs=actions.InstallationJobs()
    with pytest.raises(actions.InstallationActionError,match='disabled'): jobs.start(host,submit(host,request(mode='online')))
    monkeypatch.delenv('PIP_NO_INDEX'); monkeypatch.delenv('PAH_LOCAL_ONLY')
    with pytest.raises(actions.InstallationActionError,match='disabled'): jobs.start(host,submit(host,request(mode='online'))|{'allow_network':False})
    assert not actions.review_installation(host,request())['network_blocked']


def test_worker_progress_duplicate_prevention_and_result(host,monkeypatch):
    started=threading.Event(); release=threading.Event()
    def fake(root,plan,log):
        log.write_text('installing fixture\n'); started.set(); assert release.wait(4); return 0
    monkeypatch.setattr(actions,'_install',fake)
    jobs=actions.InstallationJobs(); payload=submit(host)
    jobs.start(host,payload)
    try:
        assert started.wait(3)
        state=jobs.status()['job']; assert state['state']=='running' and state['log_bytes']>0
        with pytest.raises(actions.InstallationActionError,match='already'): jobs.start(host,payload)
    finally: release.set()
    job=terminal(jobs); assert job['state']=='completed' and job['restart_required']
    assert json.loads(Path(job['log']).with_name('result.json').read_text())['id']==job['id']
    with pytest.raises(actions.InstallationActionError,match='Restart PAH'): jobs.start(host,payload)


@pytest.mark.parametrize('exit_code',[1,17])
def test_failed_install_retains_log_and_does_not_claim_readiness(host,monkeypatch,exit_code):
    def fake(root,plan,log):
        log.write_text('fixture failure\n'); return exit_code
    monkeypatch.setattr(actions,'_install',fake)
    jobs=actions.InstallationJobs(); jobs.start(host,submit(host)); job=terminal(jobs)
    assert job['state']=='failed' and job['exit_code']==exit_code and job['restart_required']
    assert Path(job['log']).read_text()=='fixture failure\n'


def test_installer_invokes_only_selected_setup_and_pip_check(host,monkeypatch,tmp_path):
    plan=actions.review_installation(host,request()); calls=[]
    monkeypatch.setenv('PIP_TARGET','/bad'); monkeypatch.setenv('PIP_INDEX_URL','https://invalid.example/'); monkeypatch.setenv('PYTHONPATH','/bad')
    original_run = actions.subprocess.run
    def run(cmd,**kw):
        if str(cmd[0]) != plan['interpreter']:
            return original_run(cmd, **kw)
        calls.append((cmd,kw)); return SimpleNamespace(returncode=0)
    monkeypatch.setattr(actions.subprocess,'run',run)
    checked=[]
    monkeypatch.setattr(actions,'verify_local_requirements',lambda python, requirements, **kw: checked.extend(requirements))
    assert actions._install(host,plan,tmp_path/'log')==0
    assert calls[0][0][-6:]==['setup','--no-shared-acquisition','--profile','custom','--component','ml_lab']
    assert calls[1][0][-3:]==['-m','pip','check']
    assert checked==['pah-shared','project-assistant-host','ml-lab[ui]']
    for _,kw in calls:
        assert kw['env']['PIP_NO_INDEX']=='1' and kw['env']['GIT_ALLOW_PROTOCOL']=='file'
        assert 'PIP_TARGET' not in kw['env'] and 'PIP_INDEX_URL' not in kw['env'] and 'PYTHONPATH' not in kw['env']
        assert 'PAH_SOURCE_ML_LAB' not in kw['env']


def test_http_review(host,tmp_path):
    pytest.importorskip('flask')
    from pah import create_app
    app=create_app(state_dir=tmp_path/'state'); app.extensions['pah_component_versions'].root=host
    with app.test_client() as client:
        result=client.post('/api/components/installation-review',json=request())
        assert result.status_code==200 and result.get_json()['key']=='ml_lab'
        assert client.get('/api/components/installation-status').get_json()['job'] is None


def test_browser_review_then_start_and_poll():
    playwright=pytest.importorskip('playwright.sync_api'); chromium=shutil.which('chromium')
    if not chromium: pytest.skip('No local Chromium')
    root=Path(__file__).resolve().parents[1]
    html=(root/'pah/web/templates/index.html').read_text(); dialog='<dialog id="pahEnvironmentDialog"'+html.split('<dialog id="pahEnvironmentDialog"',1)[1].split('</dialog>',1)[0]+'</dialog>'
    js=(root/'pah/web/static/pah.js').read_text(); functions=js[js.index('  let environmentModuleRequest ='):js.index('  function renderResearchWorkspaceSelectors()')]
    bootstrap='''const $=id=>document.getElementById(id); const state={workspace:'/project'}; const activeResearchWorkspace=()=>({id:'w',name:'Current'}); window.requests=[]; const api=(path,opts={})=>new Promise((resolve,reject)=>requests.push({path,body:opts.body?JSON.parse(opts.body):null,resolve,reject}));'''
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(executable_path=chromium,headless=True,args=['--no-sandbox'])
        try:
            page=browser.new_page(); page.set_content(dialog); page.add_script_tag(content=bootstrap+functions+'''\nbindInstallationPanel(); $('pahEnvironmentDialog').showModal(); window.openInstall=openInstallationPanel;''')
            page.evaluate("openInstall('ml_lab','ML Lab')")
            page.evaluate("requests[0].resolve({schema:'pah-installation-job@1',job:null})")
            page.locator('#pahInstallMode').select_option('online'); page.locator('#pahInstallReview').click()
            page.evaluate("requests[1].resolve({schema:'pah-installation-review@1',key:'ml_lab',mode:'online',plan_token:'token',interpreter:'/demo/.venv/bin/python',sources:[{key:'ml_lab',path:'/demo/ML_Lab',extra:'ui'}],network_blocked:false})")
            page.locator('#pahInstallPlan').wait_for(); assert page.locator('#pahInstallStart').is_enabled()
            assert page.locator('#pahInstallNetworkLabel').is_hidden()
            assert page.evaluate('requests.length')==2
            page.locator('#pahInstallStart').click()
            assert page.evaluate('requests[2].body')=={'request':request(mode='online'),'plan_token':'token','allow_network':True}
            page.evaluate("requests[2].resolve({schema:'pah-installation-job@1',job:{key:'ml_lab',id:'job'}})")
            page.wait_for_function('requests.length===4')
            page.evaluate("requests[3].resolve({schema:'pah-installation-job@1',job:{key:'ml_lab',id:'job',state:'running',message:'Installing',log:'/log',log_bytes:42}})")
            page.locator('#pahInstallStatus').get_by_text('running',exact=False).wait_for()
            assert page.locator('#pahInstallReview').is_disabled() and not page.locator('#pahInstallNetwork').is_checked()
            page.wait_for_function('requests.length===5')
            page.evaluate("requests[4].resolve({schema:'pah-installation-job@1',job:{key:'ml_lab',id:'job',state:'completed',message:'Restart PAH',log:'/log',restart_required:true}})")
            page.locator('#pahInstallStatus').get_by_text('Restart required',exact=False).wait_for()
        finally: browser.close()


def test_actual_worker_subprocess_and_dependency_probe(host):
    # Real isolated Python and pip check, synthetic installed metadata and
    # lifecycle child. No application build or external package acquisition.
    import venv
    import subprocess
    python=actions._venv_python(host); python.unlink()
    venv.EnvBuilder(with_pip=True, clear=True).create(host/'.venv')
    site=Path(subprocess.check_output([str(python),'-I','-c','import sysconfig; print(sysconfig.get_path("purelib"))'],text=True).strip())
    for key in ('pah','pah_shared','ml_lab'):
        pkg=ECOSYSTEM.component(key).package
        dist=site/(pkg.distribution.replace('-','_')+'-0.4.0.dist-info'); dist.mkdir()
        (dist/'METADATA').write_text('Metadata-Version: 2.1\nName: '+pkg.distribution+'\nVersion: 0.4.0\n'+('Provides-Extra: ui\n' if key=='ml_lab' else '')+'\n')
    module=host/'pah'; module.mkdir(); (module/'__init__.py').touch()
    (module/'lifecycle.py').write_text('import os,sys\nassert os.environ["PIP_NO_INDEX"]=="1"\nassert sys.argv[-6:]==["setup","--no-shared-acquisition","--profile","custom","--component","ml_lab"]\nprint("Local lifecycle fixture executed")\n')
    jobs=actions.InstallationJobs(); jobs.start(host,submit(host))
    for _ in range(1000):
        job=jobs.status()['job']
        if job['state'] in ('completed','failed'): break
        time.sleep(.02)
    assert job['state']=='completed', Path(job['log']).read_text()
    assert jobs.restart_pending()
    assert 'Local lifecycle fixture executed' in Path(job['log']).read_text()
    assert 'Selected installed dependency closure verified' in Path(job['log']).read_text()
