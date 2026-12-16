"""Retired source pointers cannot reappear; managed source and asset paths only."""
from pathlib import Path
import shutil

import pytest

from pah import lifecycle
from pah.components import BROWSER_ASSETS
from pah.component_versions import ComponentVersionManager, ComponentVersionError
from pah.source_locations import (config_file, source_configuration, require_source,
    export_portable_sources, import_portable_sources, main, SourceLocationError)
from pah.acquisition_actions import review_acquisition, execute_acquisition
from test_pah_reset_01 import host, seed, request, git

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('old_content', [b'not even json', b'{"version":1,"sources":{"pah_shared":"/old/shared"}}'])
def test_retired_pointer_commands_leave_old_registry_untouched(host, old_content, monkeypatch, capsys):
    legacy = config_file(host)
    legacy.parent.mkdir()
    legacy.write_bytes(old_content)
    outside = seed(host.parent)
    monkeypatch.setenv('PAH_SHARED_SOURCE', str(outside))
    doc = host.parent / 'pointer.json'
    # Even a missing portable input must not be opened by the retired command.
    for args in (['set', 'pah_shared', str(outside)], ['reset', 'pah_shared'],
                 ['export-portable', '--base', str(host.parent)],
                 ['import-portable', str(doc), '--base', str(host.parent), '--apply']):
        assert main(['--root', str(host), *args]) == 2
        assert 'retired' in capsys.readouterr().err
    for fn, args in ((export_portable_sources, (host, host.parent)),
                     (import_portable_sources, (host, {}, host.parent))):
        with pytest.raises(SourceLocationError, match='retired'):
            fn(*args)
    manager = ComponentVersionManager(host)
    with pytest.raises(ComponentVersionError, match='retired'):
        manager.set_source_location('pah_shared', str(outside))
    snapshot = source_configuration(host)
    row = next(r for r in snapshot['components'] if r['component_id']=='pah_shared')
    assert row['candidate'] == str(host/'modules/PAH_Shared')
    assert not row['standalone_eligible'] and not row['editable']
    plan = review_acquisition(host, request('pah_shared', outside))
    result = execute_acquisition(host, {'request':request('pah_shared', outside), 'plan_token':plan['plan_token'], 'allow_network':False})
    assert result['destination'] == str(require_source(host,'pah_shared'))
    assert legacy.read_bytes() == old_content
    assert not git(host,'ls-files','modules/')


def test_workbench_asset_observations_never_use_external_checkout(host, monkeypatch):
    outside = seed(host.parent,'tech_documents')
    monkeypatch.setenv('PAH_SOURCE_TECH_DOCUMENTS', str(outside))
    assets = [a for a in BROWSER_ASSETS if a.key.startswith('workbench_')]
    assert assets
    for a in assets:
        assert a.script.startswith('modules/Research_Document_Workbench/')
        for relative in (a.script, *a.markers):
            assert relative.startswith('modules/Research_Document_Workbench/')
            with pytest.raises(SourceLocationError):
                lifecycle._asset_path(host,a,relative)
    req = request('tech_documents', outside)
    plan = review_acquisition(host,req)
    execute_acquisition(host, {'request':req,'plan_token':plan['plan_token'],'allow_network':False})
    managed = require_source(host,'tech_documents')
    for a in assets:
        for relative in (a.script,*a.markers):
            assert lifecycle._asset_path(host,a,relative).is_relative_to(managed)
        with pytest.raises(lifecycle.LifecycleError,match='Unexpected'):
            lifecycle._asset_path(host,a,'../Research_Document_Workbench/scripts/vendor_preview.py')
        with pytest.raises(lifecycle.LifecycleError,match='escapes'):
            lifecycle._asset_path(host,a,'modules/Research_Document_Workbench/../../../outside.py')


def test_browser_source_observation_is_read_only_and_ignores_stale_response():
    pw = pytest.importorskip('playwright.sync_api')
    chromium = shutil.which('chromium') or shutil.which('chromium-browser')
    if not chromium:
        pytest.skip('Local Chromium unavailable')
    source = (ROOT/'pah/web/static/pah.js').read_text()
    functions = source[source.index('  let environmentSourceRequest ='):source.index('  function selectEnvironmentPanel(')]
    html = '<button id="pahEnvironmentSourcesRefresh">Refresh</button><p id="pahEnvironmentSourcesStatus"></p><ul id="pahEnvironmentSourcesList"></ul>'
    bootstrap = '''const $=id=>document.getElementById(id); window.requests=[];
    const api=(path,options)=>new Promise(resolve=>requests.push({path,options,resolve}));
    window.refreshSources=()=>refreshEnvironmentSources();'''
    row = {'component_id':'pah_shared','label':'PAH_Shared','source_kind':'git','status':'valid',
        'candidate':'/host/modules/PAH_Shared','origin':'default','standalone_eligible':True,
        'editable':True,'saved_path':'/old/shared'} # even an old API response must not expose pointer editing
    record = {'schema':'pah-source-configuration@1','config_path':'/host/modules','components':[row]}
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium,headless=True,args=['--no-sandbox'])
        try:
            page = browser.new_page()
            page.set_content(html)
            page.add_script_tag(content=bootstrap+functions)
            page.evaluate('()=>{refreshSources();refreshSources()}')
            page.evaluate('(r)=>requests[1].resolve(r)',record)
            page.get_by_text('Candidate (default): /host/modules/PAH_Shared').wait_for()
            page.evaluate('()=>requests[0].resolve({schema:"pah-source-configuration@1",config_path:"stale",components:[]})')
            assert page.get_by_text('Candidate (default): /host/modules/PAH_Shared').count()==1
            assert page.locator('#pahEnvironmentSourcesList button').count()==0
            assert page.evaluate('requests.every(r=>r.path==="/api/components/source-configuration" && !r.options)')
        finally:
            browser.close()


def test_http_legacy_pointer_routes_gone(host,tmp_path):
    pytest.importorskip('flask')
    from pah import create_app
    app = create_app(state_dir=tmp_path/'state')
    app.extensions['pah_component_versions'].root = host
    with app.test_client() as client:
        assert client.get('/api/components/source-configuration').status_code == 200
        for path in ('/api/components/source','/api/components/source-configuration'):
            res = client.post(path,json={'key':'pah_shared','path':'/old/shared'})
            assert res.status_code == 410
            assert 'retired' in res.get_json()['error']
        assert not config_file(host).exists()
