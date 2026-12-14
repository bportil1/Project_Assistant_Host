"""Acquisition configuration does not authorize network or change source mappings."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from pah import acquisition_settings as settings, source_clone
from pah.source_locations import KNOWN_KEYS, SOURCE_NAMES, config_file, configure_source, SourceLocationError
from test_setup_force_download import _local_source_remote


@pytest.fixture
def host(tmp_path, monkeypatch):
    root = tmp_path / 'Project_Assistant_Host'
    root.mkdir()
    for key in KNOWN_KEYS:
        for prefix in ('PAH_CLONE_URL_', 'PAH_CLONE_BRANCH_', 'PAH_SOURCE_'):
            monkeypatch.delenv(prefix + key.upper(), raising=False)
    monkeypatch.delenv('PAH_SHARED_SOURCE', raising=False)
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setenv('PIP_NO_INDEX', '1')
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file')
    return root


def row(root, key='ml_lab'):
    return next(r for r in settings.acquisition_configuration(root)['components'] if r['component_id'] == key)


def test_fresh_catalog_has_no_inferred_remotes_or_side_effects(host):
    result = settings.acquisition_configuration(host)
    assert {r['component_id'] for r in result['components']} == KNOWN_KEYS
    assert all(r['effective'] is None and r['plan'] is None for r in result['components'])
    assert not result['execution_authorized'] and not (host / '.pah').exists()


def test_saved_remote_preview_and_precedence(host, monkeypatch):
    url = 'ssh://git@example.invalid/team/ml.git'
    settings.configure_remote(host, 'ml_lab', url, 'topic')
    plan = row(host)['plan']
    assert plan['remote'] == url and plan['requested_branch_or_tag'] == 'topic'
    assert plan['remote_origin'] == 'saved acquisition settings'
    assert plan['network_required'] and not plan['execution_authorized']
    assert plan['destination'] == str(host.parent / 'ML_Lab')
    assert not Path(plan['destination']).exists() and not config_file(host).exists()
    monkeypatch.setenv('PAH_CLONE_URL_ML_LAB', 'https://example.invalid/other.git')
    override = row(host)
    assert override['saved']['branch'] == 'topic' and override['effective']['remote_origin'] == 'explicit URL override'
    assert override['plan']['requested_branch_or_tag'] is None
    monkeypatch.setenv('PAH_CLONE_BRANCH_ML_LAB', 'override-branch')
    assert row(host)['plan']['requested_branch_or_tag'] == 'override-branch'
    explicit = source_clone.plan_clone(host, 'ml_lab', remote='https://example.invalid/explicit.git', branch='chosen')
    assert explicit['remote'].endswith('/explicit.git') and explicit['requested_branch_or_tag'] == 'chosen'


@pytest.mark.parametrize('remote,branch', [('https://secret@example.invalid/repo',None),('ssh://git:secret@example.invalid/repo',None),('ext::unsafe',None),('https://example.invalid/repo?token=x',None),('relative/path',None),('https://example.invalid/repo','-bad'),('https://example.invalid/repo','line\nbreak')])
def test_bad_settings_never_written(host, remote, branch):
    with pytest.raises(SourceLocationError):
        settings.configure_remote(host,'ml_lab',remote,branch)
    assert not settings.settings_path(host).exists()


def test_saved_network_remote_does_not_authorize_clone(host):
    settings.configure_remote(host,'ml_lab','https://example.invalid/repo')
    with pytest.raises(source_clone.CloneError,match='local-only'):
        source_clone.acquire_git(host,'ml_lab',allow_network=True)
    assert not (host.parent/'ML_Lab').exists()


def test_actual_local_clone_uses_saved_remote_and_branch(host):
    seed = _local_source_remote(host.parent,'ml_lab')
    settings.configure_remote(host,'ml_lab',str(seed),'main')
    assert source_clone.clone_missing_sources(host,keys=('ml_lab',),dry_run=True) == []
    assert not (host.parent/'ML_Lab').exists()
    assert source_clone.clone_missing_sources(host,keys=('ml_lab',)) == []
    assert row(host)['reuse_existing'] and row(host)['plan'] is None
    assert not config_file(host).exists()
    (host.parent/'ML_Lab'/'keep.txt').write_text('keep')
    assert source_clone.clone_missing_sources(host,keys=('ml_lab',)) == []
    assert (host.parent/'ML_Lab'/'keep.txt').read_text() == 'keep'


def test_existing_source_invalid_not_a_clone_candidate(host):
    path = host.parent/'ML_Lab'; path.mkdir()
    (path/'keep.txt').write_text('keep')
    settings.configure_remote(host,'ml_lab','https://example.invalid/repo')
    assert not row(host)['reuse_existing'] and row(host)['plan'] is None
    assert (path/'keep.txt').read_text() == 'keep'


def test_discovery_only_checks_explicit_base_and_does_not_register(host):
    base = host.parent/'other'; base.mkdir()
    path = base/'ML_Lab'; path.mkdir()
    (path/'pyproject.toml').write_text('[project]\nname="ml-lab"\n')
    outside = host.parent/'outside'; outside.mkdir()
    (base/'PAH_Shared').symlink_to(outside, target_is_directory=True)
    rows = {r['component_id']:r for r in settings.discover_at(host,base)['components']}
    assert rows['ml_lab']['standalone_eligible']
    assert rows['pah_shared']['status'] == 'invalid'
    assert row(host)['source']['status'] == 'missing'
    assert not config_file(host).exists()
    configure_source(host,'ml_lab',str(path))
    assert row(host)['reuse_existing']


def test_missing_override_blocks_registration_preview(host, monkeypatch):
    settings.configure_remote(host,'ml_lab','https://example.invalid/repo')
    monkeypatch.setenv('PAH_SOURCE_ML_LAB',str(host.parent/'custom'))
    result = row(host)
    assert result['source']['origin'] == 'environment' and result['plan'] is None
    assert 'override' in result['diagnostic']


def test_bad_registry_preserved_without_fallback(host):
    path = settings.settings_path(host); path.parent.mkdir()
    content = '{"schema":"pah-acquisition-settings@1","remotes":{},"remotes":{}}'
    path.write_text(content)
    with pytest.raises(SourceLocationError,match='Invalid acquisition settings'):
        settings.configure_remote(host,'ml_lab','https://example.invalid/repo')
    with pytest.raises(SourceLocationError,match='Invalid acquisition settings'):
        source_clone.plan_clone(host,'ml_lab')
    assert path.read_text() == content


def test_save_clear_and_parallel_updates(host):
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda key: settings.configure_remote(host,key,f'https://example.invalid/{key}'),sorted(KNOWN_KEYS)))
    assert set(settings.read_settings(host)) == KNOWN_KEYS
    settings.configure_remote(host,'ml_lab',None)
    assert set(settings.read_settings(host)) == KNOWN_KEYS - {'ml_lab'}
    assert not config_file(host).exists()


@pytest.mark.parametrize('key',['pah','research_search','invented'])
def test_unmanaged_keys_rejected(host,key):
    with pytest.raises(SourceLocationError):
        settings.configure_remote(host,key,'https://example.invalid/repo')


def test_cli_roundtrip(host,capsys):
    common = ['--root',str(host)]
    assert settings.main(common+['set','ml_lab','https://example.invalid/repo','--branch','topic']) == 0
    capsys.readouterr()
    assert settings.main(common+['list']) == 0
    data = json.loads(capsys.readouterr().out)
    assert next(r for r in data['components'] if r['component_id']=='ml_lab')['plan']['requested_branch_or_tag']=='topic'
    assert settings.main(common+['clear','ml_lab']) == 0
    assert settings.read_settings(host)=={}


@pytest.mark.parametrize('payload',[None,{}, {'key':'ml_lab','remote':None,'branch':None,'destination':None,'allow_network':True}, {'key':'ml_lab','remote':5,'branch':None,'destination':None}])
def test_preview_request_is_strict(host,payload):
    with pytest.raises(SourceLocationError):
        settings.preview_clone(host,payload)


def test_custom_destination_preview_never_creates_or_registers(host):
    target = host.parent/'custom'
    payload = {'key':'ml_lab','remote':'https://example.invalid/ml','branch':None,'destination':str(target)}
    result = settings.preview_clone(host,payload)
    assert result['destination'] == str(target) and not result['execution_authorized']
    assert not target.exists() and not (host/'.pah').exists()
    target.mkdir()
    with pytest.raises(SourceLocationError,match='already exists'):
        settings.preview_clone(host,payload)
    assert target.is_dir()


def test_preview_reuses_existing_valid_source(host):
    path = host.parent/'ML_Lab'; path.mkdir()
    (path/'pyproject.toml').write_text('[project]\nname="ml-lab"\n')
    with pytest.raises(SourceLocationError,match='reuse'):
        settings.preview_clone(host,{'key':'ml_lab','remote':'https://example.invalid/repo','branch':None,'destination':str(host.parent/'other')})


def test_stale_editable_not_implicit_destination(host,monkeypatch):
    from pah import source_locations
    monkeypatch.setattr(source_locations,'_editable_install_path',lambda root,key: host.parent/'old' if key=='ml_lab' else None)
    settings.configure_remote(host,'ml_lab','https://example.invalid/ml')
    assert row(host)['plan'] is None and 'Editable-install' in row(host)['diagnostic']
    result = settings.preview_clone(host,{'key':'ml_lab','remote':None,'branch':None,'destination':str(host.parent/'new')})
    assert result['destination'] == str(host.parent/'new')


def test_http_contract_when_flask_available(host,tmp_path):
    pytest.importorskip('flask')
    from pah import create_app
    app = create_app(state_dir=tmp_path/'state')
    app.extensions['pah_component_versions'].root = host
    app.config['TESTING'] = True
    with app.test_client() as client:
        endpoint = '/api/components/acquisition-configuration'
        assert client.get(endpoint).get_json()['schema'] == settings.SCHEMA
        payload = {'key':'ml_lab','remote':'https://example.invalid/ml','branch':'topic'}
        assert client.post(endpoint,json=payload).status_code == 200
        before = settings.settings_path(host).read_bytes()
        assert client.post(endpoint,json={**payload,'allow_network':True}).status_code >= 400
        assert settings.settings_path(host).read_bytes() == before
        result = client.post('/api/components/acquisition-plan',json={'key':'ml_lab','remote':None,'branch':None,'destination':None})
        assert result.status_code == 200 and not result.get_json()['execution_authorized']
        result = client.post('/api/components/acquisition-discovery',json={'base':str(host.parent)})
        assert result.status_code == 200 and not result.get_json()['execution_authorized']
        assert not (host.parent/'ML_Lab').exists() and not config_file(host).exists()
