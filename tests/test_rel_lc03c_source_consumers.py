"""Canonical source consumers never execute wrong or embedded source candidates."""
from pathlib import Path
from types import SimpleNamespace
import json

import pytest

from pah import lifecycle, component_versions, shared_bootstrap
from pah.components import ECOSYSTEM, GIT_COMPONENTS, BROWSER_ASSETS
from pah.source_locations import configure_source, validate_editable_entry_point, SourceLocationError
from pah.shared_infrastructure import shared_infrastructure_snapshot
from pah.runtime import RuntimeRegistry
from pah.labs.registry import ModuleRegistry
from pah.contracts import ModuleManifest


def source(root, key, *, path=None, name=None, extra=''):
    c = ECOSYSTEM.component(key)
    path = path or (root if key == 'pah' else root.parent / c.repository_name)
    path.mkdir(parents=True, exist_ok=True)
    (path / 'pyproject.toml').write_text(f'[project]\nname="{name or c.package.distribution}"\nversion="0.4.0"\n{extra}')
    return path


@pytest.fixture
def host(tmp_path, monkeypatch):
    for key in ECOSYSTEM.components:
        monkeypatch.delenv('PAH_SOURCE_' + key.upper(), raising=False)
    monkeypatch.delenv('PAH_SHARED_SOURCE', raising=False)
    monkeypatch.setattr('pah.source_locations._editable_install_path', lambda *_: None)
    return source(tmp_path / 'host', 'pah')


def test_doctor_reports_bad_source_without_importing_it(host, monkeypatch):
    source(host, 'pypique', name='wrong')
    py = lifecycle._venv_python(host)
    py.parent.mkdir(parents=True)
    py.touch()
    monkeypatch.setattr(lifecycle, '_installed_version', lambda *_: None)
    imports = []
    monkeypatch.setattr(lifecycle, '_import_status', lambda py, names, **kw: imports.append(names) or (True, []))
    monkeypatch.setattr(lifecycle, '_entry_point_status', lambda *_a, **_k: (True, []))
    report = lifecycle.doctor_report(host)
    item = next(x for x in report['components'] if x['key'] == 'pypique')
    assert not item['source_present'] and item['source_observation']['status'] == 'invalid'
    assert imports == [('pah', 'flask')]
    assert not report['ok']
    assert next(x for x in report['component_versions'] if x['key'] == 'pypique')['status'] == 'invalid'


def test_shared_constraints_ignore_wrong_identity(host):
    source(host, 'ml_lab', name='wrong', extra='dependencies=["pah-shared<0.3"]')
    source(host, 'pypique', extra='dependencies=["pah-shared>=0.4,<0.5"]')
    assert shared_bootstrap.declared_constraints(host) == ('>=0.4,<0.5',)


def test_shared_explicit_constraint_paths_are_revalidated(host):
    bad = source(host, 'ml_lab', name='wrong')
    with pytest.raises(shared_bootstrap.SharedBootstrapError, match='ml_lab'):
        shared_bootstrap.declared_constraints(host, source_paths={'ml_lab': bad})


def test_shared_snapshot_invalid_source_not_available(host):
    source(host, 'pah_shared', name='wrong')
    report = shared_infrastructure_snapshot(host)
    assert report['source_observation']['status'] == 'invalid'
    assert not report['source_available']
    assert report['source_error']
    assert report['enforced_by_setup']


def test_shared_bootstrap_blocks_embedded_source(host, monkeypatch):
    nested = source(host, 'pah_shared', path=host / 'modules' / 'PAH_Shared')
    monkeypatch.setenv('PAH_SHARED_SOURCE', str(nested))
    monkeypatch.setattr(shared_bootstrap, '_installed_version', lambda *_: None)
    with pytest.raises(shared_bootstrap.SharedBootstrapError, match='prohibited'):
        shared_bootstrap.bootstrap_pah_shared(host, Path('/fake/python'), constraints=('>=0.4,<0.5',), run=lambda *_a, **_k: pytest.fail('pip called'))


def test_workbench_asset_owner_is_configured_source(host, monkeypatch):
    workbench = source(host, 'tech_documents', path=host.parent / 'renamed-workbench')
    configure_source(host, 'tech_documents', str(workbench))
    asset = next(a for a in BROWSER_ASSETS if a.key == 'workbench_ace')
    script = workbench / 'scripts/vendor_ace.py'
    script.parent.mkdir()
    script.touch()
    assert lifecycle._asset_path(host, asset, asset.script) == script
    outside = host.parent / 'outside-script.py'
    outside.touch()
    script.unlink()
    script.symlink_to(outside)
    monkeypatch.setattr(lifecycle, 'BROWSER_ASSETS', (asset,))
    monkeypatch.setattr(lifecycle, '_run', lambda *_a, **_k: pytest.fail('asset executed'))
    failures = lifecycle.provision_assets(host, Path('/fake/python'), force=True)
    assert len(failures) == 1 and 'escapes' in failures[0]


def test_wrong_workbench_identity_blocks_asset_script(host, monkeypatch):
    workbench = source(host, 'tech_documents', name='wrong')
    script = workbench / 'scripts/vendor_ace.py'
    script.parent.mkdir()
    script.touch()
    asset = next(a for a in BROWSER_ASSETS if a.key == 'workbench_ace')
    monkeypatch.setattr(lifecycle, 'BROWSER_ASSETS', (asset,))
    monkeypatch.setattr(lifecycle, '_run', lambda *_a, **_k: pytest.fail('asset executed'))
    assert 'tech_documents' in lifecycle.provision_assets(host, Path('/fake/python'), force=True)[0]


def test_offline_direct_provisioning_never_runs_script(host, monkeypatch):
    asset = next(a for a in BROWSER_ASSETS if a.key == 'pah_ace')
    script = host / asset.script
    script.parent.mkdir()
    script.touch()
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setattr(lifecycle, 'BROWSER_ASSETS', (asset,))
    monkeypatch.setattr(lifecycle, '_run', lambda *_a, **_k: pytest.fail('asset executed'))
    assert 'offline' in lifecycle.provision_assets(host, Path('/fake/python'), force=True)[0]


def test_compatibility_runner_blocks_invalid_and_symlink_targets(host, monkeypatch):
    wrong = source(host, 'ml_lab', name='wrong')
    (wrong / 'tests').mkdir()
    pypique = source(host, 'pypique')
    (pypique / 'tests').mkdir()
    outside = host.parent / 'outside.py'
    outside.touch()
    (pypique / 'tests/test_pah_integration.py').symlink_to(outside)
    monkeypatch.setattr(lifecycle, 'ensure_compatibility_test_dependencies', lambda *_: None)
    monkeypatch.setattr(lifecycle, '_run', lambda *_a, **_k: pytest.fail('invalid test executed'))
    report = lifecycle.run_component_tests(host, Path('/fake/python'))
    assert not report['ok']
    assert {x['label'] for x in report['results'] if x['status'] == 'blocked'} == {'ML Lab', 'pyPIQUE'}


def test_ui_compatibility_and_reinstall_reject_wrong_source(host, monkeypatch):
    source(host, 'pypique', name='wrong')
    component = next(c for c in GIT_COMPONENTS if c.key == 'pypique')
    py = lifecycle._venv_python(host)
    py.parent.mkdir(parents=True)
    py.touch()
    monkeypatch.setattr(component_versions, '_run', lambda *_a, **_k: pytest.fail('command executed'))
    with pytest.raises(component_versions.ComponentVersionError, match='pypique'):
        component_versions.run_selected_compatibility_tests(host, (component,))
    with pytest.raises(component_versions.ComponentVersionError, match='pypique'):
        component_versions._install_selected(host, (component,))


class Distribution:
    metadata = {'Name': 'pyPIQUE'}
    def __init__(self, raw):
        self.raw = raw
    def read_text(self, name):
        assert name == 'direct_url.json'
        return self.raw


def entry(path=None, *, raw=None, load=lambda: pytest.fail('unexpected load')):
    if path is not None:
        raw = json.dumps({'url': path.as_uri(), 'dir_info': {'editable': True}})
    return SimpleNamespace(name='pypique', dist=Distribution(raw), load=load)


def test_known_editable_entry_requires_selected_source(host):
    selected = source(host, 'pypique')
    other = source(host, 'pypique', path=host.parent / 'alternate')
    validate_editable_entry_point(host, entry(selected))
    with pytest.raises(SourceLocationError, match='differs from selected'):
        validate_editable_entry_point(host, entry(other))
    validate_editable_entry_point(host, entry())  # wheel has no source obligation


@pytest.mark.parametrize('raw', ['{', '{"dir_info": {"editable": "yes"}}', '{"url":"https://invalid.invalid/repo","dir_info":{"editable":true}}'])
def test_malformed_editable_metadata_rejected(host, raw):
    with pytest.raises(SourceLocationError, match='editable entry point blocked'):
        validate_editable_entry_point(host, entry(raw=raw))


def test_discovery_checks_before_loading_in_both_registries(host, monkeypatch):
    wrong = source(host, 'pypique', name='wrong')
    rejected = entry(wrong)
    monkeypatch.setattr('importlib.metadata.entry_points', lambda: {'pah.runtimes': [rejected], 'pah.modules': [rejected]})
    runtime, catalog = RuntimeRegistry(), ModuleRegistry()
    assert runtime.discover_entry_points(source_root=host) == ()
    assert catalog.discover_entry_points(source_root=host) == ()
    assert 'editable entry point blocked' in runtime.snapshot()['discovery_errors'][0]['error']
    assert 'editable entry point blocked' in catalog.snapshot()['discovery_errors'][0]['error']


def test_wheel_manifest_loads_without_checkout(host, monkeypatch):
    ep = entry(load=lambda: ModuleManifest('pypique', 'pyPIQUE'))
    monkeypatch.setattr('importlib.metadata.entry_points', lambda: {'pah.modules': [ep]})
    assert ModuleRegistry().discover_entry_points(source_root=host)[0].module_id == 'pypique'
