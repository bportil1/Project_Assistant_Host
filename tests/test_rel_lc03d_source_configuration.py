"""Source configuration is now a read-only managed-source observation.

RESET-05 supersedes the historical portable pointer registry contract. Retain
negative coverage for unsafe input and verify that even valid old mappings
cannot alter acquisition or installation. Browser and HTTP retirement checks
live in test_pah_reset_05.py.
"""
import json

import pytest

from pah.component_versions import ComponentVersionManager, ComponentVersionError
from pah.source_locations import (SourceLocationError, config_file, configure_source,
    source_configuration, export_portable_sources, import_portable_sources,
    require_source)


def make_source(path, name):
    path.mkdir(parents=True)
    (path / 'pyproject.toml').write_text(f'[project]\nname="{name}"\n')
    return path


@pytest.fixture
def layout(tmp_path):
    host = make_source(tmp_path / 'host', 'project-assistant-host')
    base = tmp_path / 'sources'
    first = make_source(base / 'quality', 'pyPIQUE')
    second = make_source(base / 'data', 'ml_lab')
    return host, base, first, second


def row(report, key):
    return next(item for item in report['components'] if item['component_id'] == key)


def test_configuration_distinguishes_managed_source_from_retired_pointers(layout, monkeypatch):
    host, base, first, second = layout
    managed = make_source(host / 'modules/pyPIQUE', 'pyPIQUE')
    path = config_file(host)
    path.parent.mkdir()
    path.write_text(json.dumps({'version':1,'sources':{'pypique':str(first)}}))
    monkeypatch.setenv('PAH_SOURCE_PYPIQUE', str(second))
    before = path.read_bytes()
    report = source_configuration(host)
    item = row(report, 'pypique')
    assert item['saved_path'] is None and item['environment_override'] is None
    assert item['candidate'] == str(managed) and item['standalone_eligible']
    assert item['origin'] == 'default'
    assert all(not r['editable'] for r in report['components'])
    assert path.read_bytes() == before
    assert report['installation_verified'] is False
    assert require_source(host, 'pypique') == managed


def test_malformed_registry_ignored_and_not_overwritten(layout):
    host, base, first, second = layout
    path = config_file(host)
    path.parent.mkdir()
    path.write_text('{bad')
    report = source_configuration(host)
    assert report['configuration_error'] is None
    assert not row(report, 'pypique')['standalone_eligible']
    with pytest.raises(SourceLocationError,match='fixed'):
        configure_source(host, 'pypique', str(first))
    assert path.read_text() == '{bad'


@pytest.mark.parametrize('mapping', ['quality', '../quality', '/quality', 'C:/quality', 'a\\b', 'quality/../quality', 'quality//child', '.', '', 'link', 'loop'])
@pytest.mark.parametrize('apply',[False,True])
def test_retired_import_rejects_all_mappings(layout, mapping, apply):
    host, base, first, second = layout
    (base/'link').symlink_to(first, target_is_directory=True)
    (base/'loop').symlink_to('loop')
    with pytest.raises(SourceLocationError,match='retired'):
        import_portable_sources(host, {'schema':'pah-portable-sources@1','sources':{'pypique':mapping}}, base, apply=apply)
    assert not config_file(host).exists()
    assert not (host/'modules').exists()


def test_retired_export_never_reads_registry_symlink(layout):
    host, base, first, second = layout
    path = config_file(host)
    path.parent.mkdir()
    path.symlink_to('source_locations.json')
    with pytest.raises(SourceLocationError,match='retired'):
        export_portable_sources(host,base)
    assert path.is_symlink()


def test_manager_rejects_mutation_without_git_snapshot(layout, monkeypatch):
    host, base, first, second = layout
    manager = ComponentVersionManager(host)
    monkeypatch.setattr(manager,'snapshot',lambda: pytest.fail('Retired mutation must not inspect Git'))
    for candidate in (str(first), None, str(host/'modules/pyPIQUE')):
        with pytest.raises(ComponentVersionError,match='retired'):
            manager.configure_source_only('pypique',candidate)
    assert not config_file(host).exists()
