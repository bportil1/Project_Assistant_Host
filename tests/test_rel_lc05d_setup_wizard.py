"""Setup intent, actual local acquisition, profile worker and browser resume."""
import json
from pathlib import Path
import shutil
import time

import pytest

from pah import setup_wizard as wizard, installation_actions as install, acquisition_actions as acquire
from pah.components import ECOSYSTEM
from pah.installation_profiles import ProfileError
from test_setup_force_download import _local_source_remote
from test_rel_lc05d_application_catalog import Distribution


@pytest.fixture
def root(tmp_path, monkeypatch):
    from pah.source_locations import KNOWN_KEYS
    for key in KNOWN_KEYS:
        for prefix in ('PAH_SOURCE_', 'PAH_CLONE_URL_', 'PAH_CLONE_BRANCH_'):
            monkeypatch.delenv(prefix + key.upper(), raising=False)
    monkeypatch.delenv('PAH_SHARED_SOURCE', raising=False)
    monkeypatch.setenv('PAH_LOCAL_ONLY','1'); monkeypatch.setenv('PIP_NO_INDEX','1'); monkeypatch.setenv('GIT_ALLOW_PROTOCOL','file')
    root = tmp_path/'Project_Assistant_Host'; root.mkdir()
    write_source(root,'pah')
    python=install._venv_python(root); python.parent.mkdir(parents=True); python.touch()
    (root/'.venv/pyvenv.cfg').write_text('include-system-site-packages = false\n')
    monkeypatch.setattr(wizard,'shared_infrastructure_snapshot',lambda root: {'ready':False,'status':'missing','detail':'Not installed'})
    from pah.application_catalog import application_catalog
    monkeypatch.setattr(wizard,'application_catalog',lambda root,**kw: application_catalog(root, distributions=[], **kw))
    return root


def write_source(path,key):
    path.mkdir(parents=True, exist_ok=True)
    (path/'pyproject.toml').write_text('[build-system]\nrequires=["setuptools>=68"]\nbuild-backend="setuptools.build_meta"\n[project]\nname="'+ECOSYSTEM.component(key).package.distribution+'"\nversion="0.4.0"\n')


def test_core_only_observation_is_read_only(root):
    data=wizard.setup_snapshot(root,registered=['code_analyzer','tech_documents'])
    assert data['step']=='select_profile' and data['host_state']=='infrastructure_incomplete'
    assert data['missing_sources']==['pah_shared'] and not data['selection_saved']
    assert not data['installation_verified'] and not data['execution_authorized']
    assert not (root/'.pah').exists()
    assert len(data['profiles'])==5 and len(data['applications'])==6


def test_persist_selection_and_resume_actual_local_acquisition(root):
    choice={'profile':'code_data_lab','components':[]}
    assert wizard.save_selection(root,choice)==choice
    assert wizard.setup_snapshot(root)['missing_sources']==['pah_shared','code_analyzer','ml_lab']
    seed=_local_source_remote(root.parent,'ml_lab')
    req={'key':'ml_lab','method':'git','remote':str(seed),'branch':'main','destination':None,'path':None}
    plan=acquire.review_acquisition(root,req)
    assert acquire.execute_acquisition(root,{'request':req,'plan_token':plan['plan_token'],'allow_network':False})['registered']
    resumed=wizard.setup_snapshot(root)
    assert resumed['selection']==choice and resumed['step']=='acquire_sources'
    assert resumed['missing_sources']==['pah_shared','code_analyzer']
    assert json.loads((root/'.pah/setup_selection.json').read_text())=={'schema':wizard.SCHEMA,'selection':choice}
    for key in ('pah_shared','code_analyzer'):
        write_source(root/"modules"/ECOSYSTEM.component(key).repository_name,key)
    assert wizard.setup_snapshot(root)['step']=='review_installation'


@pytest.mark.parametrize('value',[None,{}, {'profile':'full','components':['ml_lab']}, {'profile':'custom','components':['research_search']}, {'profile':'custom','components':['pah_shared']}, {'profile':'custom','components':'ml_lab'}, {'profile':'bogus','components':[]}, {'profile':'core','components':[],'allow_network':True}])
def test_invalid_selection(root,value):
    with pytest.raises(ProfileError): wizard.save_selection(root,value)
    assert not (root/'.pah').exists()


def test_invalid_saved_selection_explicit_repair(root):
    path=root/'.pah/setup_selection.json'; path.parent.mkdir(); path.write_text('{bad')
    data=wizard.setup_snapshot(root)
    assert data['selection_diagnostic'] and not data['selection_saved'] and path.read_text()=='{bad'
    wizard.save_selection(root,{'profile':'custom','components':['ml_lab','ml_lab']})
    assert wizard.read_selection(root)=={'profile':'custom','components':['ml_lab']}


def test_existing_metadata_is_not_runtime_acceptance(root,monkeypatch):
    from pah.application_catalog import application_catalog
    monkeypatch.setattr(wizard,'shared_infrastructure_snapshot',lambda root: {'ready':True,'status':'ready'})
    monkeypatch.setattr(wizard,'application_catalog',lambda root,**kw: application_catalog(root, distributions=[Distribution()], **kw))
    wizard.save_selection(root,{'profile':'custom','components':['ml_lab']})
    data=wizard.setup_snapshot(root,registered=['ml_lab'])
    assert data['host_state']=='applications_present' and data['step']=='acquire_sources'
    assert not data['selected_metadata_and_registration_observed'] and not data['installation_verified']
    assert data['missing_sources'] # managed sources are required even if wheels exist
    for key in ('pah_shared','ml_lab'):
        write_source(root/'modules'/ECOSYSTEM.component(key).repository_name,key)
    observed=wizard.setup_snapshot(root,registered=['ml_lab'])
    assert observed['step']=='observed_available' and not observed['installation_verified']
    assert wizard.setup_snapshot(root)['step']=='review_installation'
    assert wizard.setup_snapshot(root,registered=['ml_lab'],restart_required=True)['step']=='restart_required'
    assert wizard.setup_snapshot(root,job={'state':'running'})['step']=='installing'


def test_profile_installation_reuses_single_worker(root,monkeypatch):
    for key in ('pah_shared','code_analyzer','ml_lab'):
        write_source(root/"modules"/ECOSYSTEM.component(key).repository_name,key)
    req={'profile':'code_data_lab','components':[],'mode':'offline'}
    plan=install.review_installation(root,req)
    assert plan['profile']=='code_data_lab' and plan['key']=='profile:code_data_lab' and plan['components']==[]
    assert [s['key'] for s in plan['sources']]==['pah_shared','pah','code_analyzer','ml_lab']
    assert not plan['execution_authorized']
    calls=[]
    def worker(root,plan,log): calls.append(plan); return 0
    monkeypatch.setattr(install,'_install',worker)
    jobs=install.InstallationJobs()
    jobs.start(root,{'request':req,'plan_token':plan['plan_token'],'allow_network':False})
    for _ in range(300):
        if jobs.status()['job']['state'] in ('completed','failed'): break
        time.sleep(.01)
    assert jobs.status()['job']['state']=='completed' and jobs.restart_pending() and calls==[plan]
    assert wizard.setup_snapshot(root,job=jobs.status()['job'],restart_required=True)['step']=='restart_required'


def test_profile_review_blocks_missing_and_changed_sources(root):
    req={'profile':'code_data_lab','components':[],'mode':'offline'}
    with pytest.raises(install.InstallationActionError,match='pah_shared'): install.review_installation(root,req)
    for key in ('pah_shared','code_analyzer','ml_lab'):
        write_source(root/"modules"/ECOSYSTEM.component(key).repository_name,key)
    plan=install.review_installation(root,req)
    with (root/'modules/ML_Lab/pyproject.toml').open('a') as stream: stream.write('\n# changed\n')
    with pytest.raises(install.InstallationActionError,match='stale'):
        install.InstallationJobs().start(root,{'request':req,'plan_token':plan['plan_token'],'allow_network':False})


def test_http_setup_status_and_selection(root,tmp_path):
    pytest.importorskip('flask')
    from pah import create_app
    app=create_app(state_dir=tmp_path/'state'); app.extensions['pah_component_versions'].root=root
    with app.test_client() as c:
        assert c.get('/setup').status_code==200
        assert c.get('/api/setup/status').get_json()['step']=='select_profile'
        assert c.post('/api/setup/selection',json={'profile':'custom','components':['ml_lab']}).status_code==200
        assert c.get('/api/setup/status').get_json()['selection']['components']==['ml_lab']
        assert c.post('/api/setup/selection',json={'profile':'bad','components':[]}).status_code==400


def test_native_browser_profile_review_resume(root,monkeypatch):
    playwright=pytest.importorskip('playwright.sync_api'); chromium=shutil.which('chromium')
    if not chromium: pytest.skip('No local Chromium')
    repo=Path(__file__).resolve().parents[1]
    html=(repo/'pah/web/templates/setup.html').read_text()
    html=html[:html.index('<script src=')]+ '</body></html>'
    js=(repo/'pah/web/static/pah-setup.js').read_text()
    calls=[]; state={'job':None,'restart':False}
    def route(path,body):
        calls.append((path,body))
        if path=='/api/setup/status': data=wizard.setup_snapshot(root,job=state['job'],restart_required=state['restart'])
        elif path=='/api/setup/selection': data={'selection':wizard.save_selection(root,body)}
        elif path=='/api/components/acquisition-review': data=acquire.review_acquisition(root,body)
        elif path=='/api/components/acquisition-execute': data=acquire.execute_acquisition(root,body)
        elif path=='/api/components/installation-review': data=install.review_installation(root,body)
        elif path=='/api/components/installation-start':
            assert body['plan_token']==install.review_installation(root,body['request'])['plan_token']
            state['job']={'key':'profile:custom','id':'job','state':'running','log':'/local/install.log'}; data={'schema':'pah-installation-job@1','job':state['job']}
        elif path=='/api/components/installation-status': data={'schema':'pah-installation-job@1','job':state['job']}
        else: raise AssertionError(path)
        return data
    from test_pah_reset_01 import seed
    shared=seed(root.parent, 'pah_shared', name='shared-source')
    ml=seed(root.parent, 'ml_lab', name='ml-source')
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(executable_path=chromium,headless=True,args=['--no-sandbox'])
        try:
            page=None
            def load():
                nonlocal page
                if page is not None: page.close()
                page=browser.new_page(); page.expose_function('fixtureRequest',route); page.set_content(html)
                page.add_script_tag(content="window.fetch=async (path,options={})=>({ok:true,json:async()=>fixtureRequest(path,options.body?JSON.parse(options.body):null)});"+js)
                page.locator('#setupProfile option').last.wait_for(state='attached')
            load(); page.locator('#setupProfile').select_option('custom'); page.locator('#setupApplicationChoices input[value="ml_lab"]').check(); page.locator('#setupSave').click()
            page.get_by_role('button',name='Manage source for PAH_Shared').click(); page.locator('#setupMethod').select_option('locate'); page.locator('#setupPath').fill(str(shared)); page.locator('#setupSourceReview').click()
            page.locator('#setupReview').wait_for(); assert not any(path.endswith('acquisition-execute') for path,_ in calls)
            page.locator('#setupExecute').click(); page.get_by_role('button',name='Manage source for PAH_Shared').wait_for(state='detached')
            load(); assert page.locator('#setupProfile').input_value()=='custom'; assert page.locator('#setupApplicationChoices input[value="ml_lab"]').is_checked()
            page.get_by_role('button',name='Manage source for ML Lab').click(); page.locator('#setupMethod').select_option('locate'); page.locator('#setupPath').fill(str(ml)); page.locator('#setupSourceReview').click(); page.locator('#setupExecute').click()
            page.get_by_role('button',name='Manage source for ML Lab').wait_for(state='detached')
            page.locator('#setupMode').select_option('online'); page.locator('#setupInstallReview').click(); page.locator('#setupReview').wait_for(); assert page.locator('#setupExecute').is_disabled(); assert 'External communication blocked' in page.locator('#setupReviewText').inner_text()
            page.locator('#setupCancelReview').click()
            monkeypatch.delenv('PAH_LOCAL_ONLY'); monkeypatch.delenv('PIP_NO_INDEX')
            from pah.external_policy import configure_policy
            configure_policy(root, allow_external=True, expected_revision='unconfigured', acknowledge_risk=True)
            page.locator('#setupInstallReview').click(); page.locator('#setupReview').wait_for(); assert page.locator('#setupExecute').is_enabled()
            assert page.locator('#setupNetworkLabel').is_hidden()
            page.locator('#setupCancelReview').click(); assert not page.locator('#setupNetwork').is_checked()
            monkeypatch.setenv('PAH_LOCAL_ONLY','1'); monkeypatch.setenv('PIP_NO_INDEX','1')
            page.locator('#setupMode').select_option('offline'); page.locator('#setupInstallReview').click(); page.locator('#setupReview').wait_for(); assert not any(path.endswith('installation-start') for path,_ in calls)
            page.locator('#setupExecute').click(); page.locator('#setupJob').get_by_text('running',exact=False).wait_for()
            load(); assert page.locator('#setupInstallReview').is_disabled()
            state['job']={**state['job'],'state':'completed','restart_required':True}; state['restart']=True
            page.locator('#setupFinish').get_by_text('Restart PAH',exact=False).wait_for()
            assert page.locator('#setupInstallReview').is_disabled()
            state.update(job=None,restart=False); load()
            assert page.locator('#setupProfile').input_value()=='custom' and not page.locator('#setupJob').is_visible()
            assert sum(path.endswith('installation-start') for path,_ in calls)==1
        finally: browser.close()
