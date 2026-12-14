"""Reviewed updater UI/manager acceptance. Only local Git and mocked HTTP."""
from pathlib import Path
import shutil

import pytest

from pah.component_versions import ComponentVersionError, ComponentVersionManager, repository_request, _test_targets
from pah.components import ECOSYSTEM
from pah import repository_updates
from test_rel_lc05b_repository_updates import repositories, git, commit

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('operation,payload', [
    ('plan', None), ('plan', []), ('plan', {'keys': []}), ('plan', {'keys': 'pah'}),
    ('plan', {'keys': ['pah', 'pah']}), ('plan', {'keys': [None]}),
    ('fetch', {'keys': ['pah']}), ('fetch', {'keys': ['pah'], 'allow_network': 'true'}),
    ('fetch', {'keys': ['pah'], 'allow_network': 1}),
    ('apply', {'keys': ['pah']}), ('apply', {'keys': ['pah'], 'plan_tokens': {'pah': 'x'}}),
    ('apply', {'keys': ['pah'], 'plan_tokens': {'pah': 'a'*64, 'pah_shared': 'b'*64}}),
    ('apply', {'keys': ['pah'], 'plan_tokens': {'pah': 'a'*64}, 'run_tests': True}),
])
def test_bad_request_rejected(operation, payload):
    with pytest.raises(ComponentVersionError):
        repository_request(operation, payload)


def test_exact_request_contract():
    for operation, data in [('plan', {'keys': ['pah']}), ('fetch', {'keys': ['pah'], 'allow_network': False}),
                            ('apply', {'keys': ['pah'], 'plan_tokens': {'pah': 'a'*64}})]:
        assert repository_request(operation, data) == data


@pytest.mark.parametrize('key,dirname', [('pah', 'host'), ('pah_shared', 'PAH_Shared')])
def test_manager_infrastructure_update(repositories, key, dirname):
    host, _, seed, _, _ = repositories
    target = host.parent / dirname
    distribution = ECOSYSTEM.component(key).package.distribution
    old = commit(seed, 'pyproject.toml', f'[project]\nname="{distribution}"\n')
    git(seed, 'push', 'origin', 'research/main')
    git(host.parent, 'clone', str(host.parent / 'upstream.git'), str(target))
    new = commit(seed, 'next.txt', 'new infrastructure revision')
    git(seed, 'push', 'origin', 'research/main')
    manager = ComponentVersionManager(host)
    before = manager.snapshot()
    assert before['network_refresh_permitted'] is False
    row = next(row for row in before['components'] if row['key'] == key)
    assert row['head'] == old
    manager.fetch([key], allow_network=False)
    plan = manager.plan_update([key])['plans'][0]
    assert plan['target'] == new and git(target, 'rev-parse', 'HEAD') == old
    result = manager.update([key], plan_tokens={key: plan['plan_token']})
    assert result['updated']['components'][0]['changed']
    assert result['installs'] == [] and result['compatibility_run'] is None
    assert git(target, 'rev-parse', 'HEAD') == new
    with pytest.raises(ComponentVersionError):
        manager.configure_source_only('pah', str(target))
    if key == 'pah_shared':
        assert target in [path for _, path in _test_targets(host, manager._select([key]))]


def test_partial_batch_invalidates_compatibility(tmp_path, monkeypatch):
    manager = ComponentVersionManager(tmp_path)
    manager._compatibility = {'status': 'passed', 'results': []}
    monkeypatch.setattr(repository_updates, 'plan_update', lambda root, key: {'plan_token': key})
    def apply(root, key, **kwargs):
        if key == 'pah_shared':
            raise repository_updates.RepositoryUpdateError('fixture failed')
        return {'key': key, 'changed': True}
    monkeypatch.setattr(repository_updates, 'apply_update', apply)
    with pytest.raises(ComponentVersionError, match='completed: pah'):
        manager.update(['pah', 'pah_shared'], plan_tokens={'pah': 'pah', 'pah_shared': 'pah_shared'})
    assert manager.snapshot()['compatibility']['status'] == 'unknown'


def test_browser_review_workflow():
    pw = pytest.importorskip('playwright.sync_api')
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    if not chromium:
        pytest.skip('Local Chromium unavailable')
    html = (ROOT / 'pah/web/templates/index.html').read_text()
    dialog = '<dialog id="componentVersionsDialog"' + html.split('<dialog id="componentVersionsDialog"', 1)[1].split('</dialog>', 1)[0] + '</dialog>'
    js = (ROOT / 'pah/web/static/pah.js').read_text()
    functions = js[js.index('  function selectedComponentVersionKeys()'):js.index('  // Terminal / environment / execution')]
    handlers = js[js.index("  $('componentVersionsClose').onclick"):js.index("  $('toolsTerminalWindow').onclick")]
    bootstrap = '''const $=id=>document.getElementById(id);
    const state={componentVersions:{snapshot:null,busy:false,review:null,stale:true}};
    const closeServiceMenus=()=>{}; const toast=()=>{};
    window.requests=[];
    const api=(path,options)=>new Promise((resolve,reject)=>requests.push({path,options,resolve,reject}));
    '''
    old, new, token = 'a'*40, 'b'*40, 'c'*64
    def row(key, **kwargs):
        return {'key':key,'label':key,'resolved_path':'/local/'+key,'source_available':True,
                'git_available':True,'local_update_candidate':True,'behind':1,'ahead':0,
                'branch':'topic','upstream_ref':'refs/remotes/remote/topic','status':'update_available', **kwargs}
    snapshot = {'components':[row('pah'),row('pah_shared'),row('pypique', local_update_candidate=False, update_blockers=['dirty_worktree']),
                              row('ml_lab', git_available=False, local_update_candidate=False, update_blockers=['git_checkout_required'])],
                'summary':{'actionable':4},'network_refresh_permitted':True}
    plan = {'schema':'pah-repository-update-plan@1','key':'pah','path':'/local/pah','branch':'topic',
            'upstream_ref':'refs/remotes/remote/topic','old':old,'target':new,'behind':1,'plan_token':token,
            'remote_contacted':False,'execution_authorized':False,'package_installation':False}
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium, headless=True, args=['--no-sandbox'])
        try:
            page = browser.new_page(viewport={'width':1100,'height':800})
            page.set_content(dialog)
            page.add_style_tag(content=(ROOT / 'pah/web/static/pah-tools.css').read_text())
            page.add_script_tag(content=bootstrap+functions+handlers+'\nwindow.openVersions=openComponentVersionsDialog;')
            def resolve(index, result):
                page.evaluate('([i,data])=>requests[i].resolve(data)', [index,result])
            def request(index):
                return page.evaluate('(i)=>({path:requests[i].path,body:JSON.parse(requests[i].options?.body||"null")})',index)
            page.evaluate('()=>{openVersions();}')
            resolve(0,snapshot)
            page.locator('#componentVersionsResult').get_by_text('Local status uses cached',exact=False).wait_for()
            review = page.locator('#componentVersionsUpdateSelected')
            fetch = page.locator('#componentVersionsFetch')
            assert review.is_disabled() and fetch.is_disabled()
            assert 'dirty worktree' in page.locator('#componentVersionsRows').inner_text()
            assert page.locator('#componentVersionsRows tr').first.get_by_text('Locate source').count() == 0
            page.locator('[data-component-key="ml_lab"]').check()
            assert review.is_disabled() and fetch.is_disabled()
            assert page.locator('#componentVersionsTest').is_enabled()
            page.locator('#componentVersionsSelectAll').click()
            assert page.locator('#componentVersionsRows input:checked').count() == 2
            page.locator('[data-component-key="pah_shared"]').uncheck()
            fetch.click()
            assert request(1) == {'path':'/api/components/fetch','body':{'keys':['pah'],'allow_network':False}}
            resolve(1,{**snapshot,'fetched':[{'key':'pah'}]})
            page.locator('#componentVersionsResult').get_by_text('Refreshed pah',exact=False).wait_for()
            assert page.locator('#componentVersionsAllowNetwork').is_hidden()
            fetch.click()
            assert request(2)['body']['allow_network'] is False
            resolve(2,{**snapshot,'fetched':[{'key':'pah'}]})
            page.locator('#componentVersionsResult').get_by_text('Refreshed pah',exact=False).wait_for()
            assert not page.locator('#componentVersionsAllowNetwork').is_checked()
            review.click()
            assert request(3) == {'path':'/api/components/update-plan','body':{'keys':['pah']}}
            assert page.locator('#componentVersionsClose').is_disabled()
            page.keyboard.press('Escape')
            assert page.locator('#componentVersionsDialog').is_visible()
            resolve(3,{'plans':[plan]})
            page.locator('#componentVersionsReview').wait_for()
            assert old in page.locator('#componentVersionsReview').inner_text()
            assert new in page.locator('#componentVersionsReview').inner_text()
            assert page.locator('[data-component-key="pah_shared"]').is_disabled()
            page.locator('#componentVersionsCancelReview').click()
            assert page.evaluate('requests.length') == 4
            review.click()
            resolve(4,{'plans':[plan]})
            page.locator('#componentVersionsApply').click()
            assert request(5) == {'path':'/api/components/update','body':{'keys':['pah'],'plan_tokens':{'pah':token}}}
            page.evaluate('requests[5].reject(new Error("Update stopped; completed: none. stale plan"))')
            page.locator('#componentVersionsResult').get_by_text('Refresh Local',exact=False).wait_for()
            assert review.is_disabled() and fetch.is_disabled()
            assert not page.locator('#componentVersionsReview').is_visible()
            page.locator('#componentVersionsRefresh').click()
            resolve(6,{**snapshot,'network_refresh_permitted':False})
            page.locator('#componentVersionsResult').get_by_text('Local status uses cached',exact=False).wait_for()
            assert page.locator('#componentVersionsAllowNetwork').is_disabled()
            review.click()
            resolve(7,{'plans':[plan]})
            page.locator('#componentVersionsApply').click()
            resolve(8,{**snapshot,'updated':{'components':[{'key':'pah','old':old,'new':new,'changed':True}]}})
            page.locator('#componentVersionsResult').get_by_text('Reconcile and verify',exact=False).wait_for()
            assert not page.locator('#componentVersionsReview').is_visible()
            page.locator('#componentVersionsClose').click()
            page.evaluate("()=>{openVersions('ml_lab');}")
            resolve(9,snapshot)
            page.locator('[data-component-key="ml_lab"]').wait_for()
            page.wait_for_function("document.querySelector('[data-component-key=ml_lab]').checked")
            assert page.locator('#componentVersionsRows input:checked').count() == 1
            assert request(9)['path'] == '/api/components/status'
            assert page.evaluate('requests.length') == 10
        finally:
            browser.close()
