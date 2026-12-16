"""Reviewed GUI installation actions use the same local lifecycle owners as CLI."""
from pathlib import Path
from types import SimpleNamespace
import shutil

import pytest

from pah import installation_actions as actions, setup_wizard as wizard
from pah.acquisition_settings import configure_remote
from pah.setup_bootstrap import acquire_selected_sources
from pah.source_locations import require_source
from pah.repository_updates import refresh_upstream
from test_pah_reset_01 import host, git
from test_pah_reset_03 import configured, advance


def venv_placeholder(host):
    python = actions._venv_python(host)
    python.parent.mkdir(parents=True)
    python.touch()
    (host / '.venv/pyvenv.cfg').write_text('include-system-site-packages = false\n')
    return python


def req(action='reconcile', *, key='pah_shared'):
    return {'key': key, 'mode': 'offline', 'source_action': action}


def fake_installer(monkeypatch, python):
    """Only replace the final Python subprocess; real Git and review logic."""
    calls = []
    original = actions.subprocess.run
    def run(cmd, **kwargs):
        if str(cmd[0]) != str(python):
            return original(cmd, **kwargs)
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(actions.subprocess, 'run', run)
    monkeypatch.setattr(actions, 'verify_local_requirements', lambda *a, **kw: None)
    return calls


def test_review_acquire_and_install_selected_only(host, monkeypatch, tmp_path):
    python = venv_placeholder(host)
    for key in ('pah_shared', 'ml_lab', 'pypique'):
        configured(host, key)
    request = req('acquire', key='ml_lab')
    plan = actions.review_installation(host, request)
    assert not (host/'modules').exists()
    assert [a['request']['key'] for a in plan['acquisitions']] == ['pah_shared', 'ml_lab']
    assert not plan['network_required'] and not plan['network_blocked']
    calls = fake_installer(monkeypatch, python)
    assert actions._install(host, plan, tmp_path/'log') == 0
    assert require_source(host, 'pah_shared').parent == host/'modules'
    assert require_source(host, 'ml_lab').parent == host/'modules'
    assert not (host/'modules/pyPIQUE').exists()
    assert '--no-shared-acquisition' in calls[0][0]
    assert calls[0][0][-2:] == ['--component', 'ml_lab']
    assert len(calls) == 2 and not git(host, 'ls-files', 'modules/')


@pytest.mark.parametrize('action', ['update_cached', 'update_refresh'])
def test_reviewed_update_then_install(host, monkeypatch, tmp_path, action):
    python = venv_placeholder(host)
    upstream = configured(host, 'pah_shared', '0.4.0')
    acquire_selected_sources(host, ['pah_shared'])
    managed = require_source(host, 'pah_shared')
    old = git(managed, 'rev-parse', 'HEAD')
    new = advance(upstream, 'new revision')
    if action == 'update_cached':
        refresh_upstream(host, 'pah_shared')
    plan = actions.review_installation(host, req(action))
    assert plan['updates'][0]['update']['old'] == old
    assert git(managed, 'rev-parse', 'HEAD') == old
    assert not plan['network_required']
    calls = fake_installer(monkeypatch, python)
    assert actions._install(host, plan, tmp_path/'log') == 0
    assert git(managed, 'rev-parse', 'HEAD') == new
    assert len(calls) == 2


def test_blocked_and_changed_source_reviews(host, monkeypatch):
    venv_placeholder(host)
    configure_remote(host, 'pah_shared', 'https://example.invalid/Shared.git', 'main')
    plan = actions.review_installation(host, req('acquire'))
    assert plan['network_required'] and plan['network_blocked']
    with pytest.raises(actions.InstallationActionError, match='policy'):
        actions.InstallationJobs().start(host, {'request': req('acquire'), 'plan_token': plan['plan_token'], 'allow_network': True})
    assert not (host/'modules').exists()
    configured(host, 'pah_shared')
    plan = actions.review_installation(host, req('acquire'))
    configure_remote(host, 'pah_shared', 'https://example.invalid/other.git', 'main')
    with pytest.raises(actions.InstallationActionError, match='stale'):
        actions.InstallationJobs().start(host, {'request': req('acquire'), 'plan_token': plan['plan_token'], 'allow_network': False})
    assert not (host/'modules').exists()


def test_dirty_source_can_reinstall_but_not_update(host):
    venv_placeholder(host)
    configured(host, 'pah_shared')
    acquire_selected_sources(host, ['pah_shared'])
    managed = require_source(host, 'pah_shared')
    (managed/'local.txt').write_text('preserve')
    assert actions.review_installation(host, req())['source_action'] == 'reconcile'
    with pytest.raises(actions.InstallationActionError, match='dirty_worktree'):
        actions.review_installation(host, req('update_refresh'))
    assert (managed/'local.txt').read_text() == 'preserve'


def test_wizard_shared_repair_even_when_other_sources_missing(host, monkeypatch):
    venv_placeholder(host)
    configured(host, 'pah_shared')
    acquire_selected_sources(host, ['pah_shared'])
    wizard.save_selection(host, {'profile':'code_data_lab', 'components':[]})
    monkeypatch.setattr(wizard, 'shared_infrastructure_snapshot', lambda root: {'ready':False,'status':'incompatible','detail':'Installed version does not satisfy requirements'})
    state = wizard.setup_snapshot(host)
    assert state['selection_saved'] and not state['shared_ready']
    assert set(state['missing_sources']) == {'code_analyzer','ml_lab'}
    plan = actions.review_installation(host, req())
    assert plan['profile'] == 'core'
    assert [s['key'] for s in plan['sources']] == ['pah_shared', 'pah']
    assert not plan['acquisitions'] and not plan['updates']


def test_browser_shared_repair_available_before_profile_is_ready(host, monkeypatch):
    playwright = pytest.importorskip('playwright.sync_api')
    chromium = shutil.which('chromium')
    if not chromium:
        pytest.skip('No local Chromium')
    venv_placeholder(host)
    configured(host, 'pah_shared')
    acquire_selected_sources(host, ['pah_shared'])
    wizard.save_selection(host, {'profile':'code_data_lab','components':[]})
    monkeypatch.setattr(wizard, 'shared_infrastructure_snapshot', lambda root: {
        'ready':False, 'status':'incompatible', 'version':'0.4.0', 'source_version':'0.4.1',
        'detail':'Installed version does not satisfy declared requirements'})
    repo = Path(__file__).resolve().parents[1]
    html = (repo/'pah/web/templates/setup.html').read_text().split('<script src=',1)[0]+'</body></html>'
    js = (repo/'pah/web/static/pah-setup.js').read_text()
    requests = []
    state = {'job':None}
    def route(path, body):
        requests.append((path,body))
        if path == '/api/setup/status':
            return wizard.setup_snapshot(host, job=state['job'])
        if path == '/api/components/installation-review':
            return actions.review_installation(host, body)
        if path == '/api/components/installation-start':
            plan = actions.review_installation(host, body['request'])
            assert plan['plan_token'] == body['plan_token']
            state['job'] = {'key':plan['key'], 'id':'repair-job', 'state':'running'}
            return {'schema':'pah-installation-job@1', 'job':state['job']}
        if path == '/api/components/installation-status':
            return {'schema':'pah-installation-job@1', 'job':state['job']}
        raise AssertionError(path)
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium,headless=True,args=['--no-sandbox'])
        try:
            page=browser.new_page(); page.set_default_timeout(5000)
            page.expose_function('fixtureRequest',route); page.set_content(html)
            page.add_script_tag(content="window.fetch=async(path,options={})=>({ok:true,json:async()=>fixtureRequest(path,options.body?JSON.parse(options.body):null)});"+js)
            page.locator('#setupSharedRepair').wait_for()
            assert page.locator('#setupSharedRepair').is_enabled()
            assert 'v0.4.1' in page.locator('#setupSources').inner_text()
            assert page.locator('#setupSourceAction').input_value() == 'acquire'
            page.locator('#setupSharedRepair').click()
            page.locator('#setupReview').wait_for()
            assert requests[-1][1] == {'key':'pah_shared','mode':'offline'}
            assert 'Profile: core' in page.locator('#setupReviewText').inner_text()
            assert 'v0.4.1' in page.locator('#setupReviewText').inner_text()
            assert 'ml_lab:' not in page.locator('#setupReviewText').inner_text()
            assert not any(path.endswith('installation-start') for path,_ in requests)
            page.locator('#setupExecute').click()
            page.locator('#setupJob').get_by_text('running',exact=False).wait_for()
            assert page.locator('#setupSharedRepair').is_disabled()
            assert sum(path.endswith('installation-start') for path,_ in requests)==1
        finally: browser.close()
