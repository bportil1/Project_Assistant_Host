"""Canonical resolver, read-only snapshots and fail-closed selection."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from importlib import metadata

import pytest

from pah import source_locations as sl
from pah.components import ECOSYSTEM


def source(path, distribution='pyPIQUE'):
    path.mkdir(parents=True)
    (path / 'pyproject.toml').write_text(f'[project]\nname="{distribution}"\n')
    return path


@pytest.fixture
def host(tmp_path, monkeypatch):
    for key in sl.KNOWN_KEYS:
        monkeypatch.delenv('PAH_SOURCE_' + key.upper(), raising=False)
    monkeypatch.delenv('PAH_SHARED_SOURCE', raising=False)
    monkeypatch.setattr(metadata, 'distribution', lambda *_: (_ for _ in ()).throw(metadata.PackageNotFoundError()))
    return source(tmp_path / 'host', 'project-assistant-host')


def editable(monkeypatch, path):
    class Dist:
        def read_text(self, name):
            return json.dumps({'url': path.as_uri(), 'dir_info': {'editable': True}})
    monkeypatch.setattr(metadata, 'distribution', lambda *_: Dist())


def test_require_source_and_git_requirement(host):
    path = source(host / 'modules' / 'pyPIQUE')
    assert sl.require_source(host, 'pypique') == path
    with pytest.raises(sl.SourceLocationError, match='independent Git checkout required'):
        sl.require_source(host, 'pypique', git_only=True)
    subprocess.run(['git', 'init', str(path)], check=True, capture_output=True)
    assert sl.require_source(host, 'pypique', git_only=True) == path


@pytest.mark.parametrize('kind', ['file', 'dangling', 'wrong_identity'])
def test_invalid_default_never_hides_behind_editable(host, monkeypatch, kind):
    path = host / 'modules' / 'pyPIQUE'
    path.parent.mkdir(parents=True)
    if kind == 'file':
        path.touch()
    elif kind == 'dangling':
        path.symlink_to(host.parent / 'missing')
    else:
        source(path, 'wrong')
    editable(monkeypatch, source(host.parent / 'good'))
    result = sl.resolve_source(host, 'pypique')
    assert result.origin == 'default' and not result.standalone_eligible
    with pytest.raises(sl.SourceLocationError):
        sl.require_source(host, 'pypique')


@pytest.mark.parametrize('kind', ['wrong_identity', 'missing', 'embedded', 'nested'])
def test_editable_candidate_classified_not_silently_discarded(host, monkeypatch, kind):
    if kind == 'wrong_identity':
        path = source(host.parent / 'other', 'wrong')
    elif kind == 'missing':
        path = host.parent / 'missing'
    elif kind == 'embedded':
        path = source(host / 'nested' / 'pyPIQUE')
    else:
        parent = host.parent / 'other'
        parent.mkdir()
        subprocess.run(['git', 'init', str(parent)], check=True, capture_output=True)
        path = source(parent / 'nested')
    editable(monkeypatch, path)
    obs = sl.resolve_source(host, 'pypique')
    assert obs.origin == 'default'
    assert obs.candidate == str(host / 'modules' / 'pyPIQUE')
    assert not obs.standalone_eligible


def test_stale_saved_mapping_is_ignored(host):
    path = source(host.parent / 'selected')
    config = sl.config_file(host)
    config.parent.mkdir()
    config.write_text(json.dumps({'version': 1, 'sources': {'pypique': str(path)}}))
    path.rename(host.parent / 'renamed')
    canonical = source(host / 'modules' / 'pyPIQUE')
    obs = sl.resolve_source(host, 'pypique')
    assert obs.origin == 'default' and obs.standalone_eligible
    assert sl.require_source(host, 'pypique') == canonical
    assert str(path) in config.read_text()


def test_canonical_source_revalidated_after_changes(host, monkeypatch):
    path = source(host / 'modules' / 'pyPIQUE')
    other = source(host.parent / 'override')
    monkeypatch.setenv('PAH_SOURCE_PYPIQUE', str(other))
    assert sl.require_source(host, 'pypique') == path
    (path / 'pyproject.toml').write_text('[project]\nname="other"\n')
    with pytest.raises(sl.SourceLocationError, match='invalid'):
        sl.require_source(host, 'pypique')


def test_host_lexical_symlink_to_external_source_is_prohibited(host, monkeypatch):
    path = source(host.parent / 'outside')
    alias = host / 'modules' / 'pyPIQUE'
    alias.parent.mkdir()
    alias.symlink_to(path, target_is_directory=True)
    assert sl.resolve_source(host, 'pypique').source_kind == 'prohibited'


@pytest.mark.parametrize('raw', ['{bad', '{"version":1,"sources":{"pypique":"/a","pypique":"/b"}}'])
def test_corrupt_legacy_config_ignored_and_preserved(host, raw):
    config = sl.config_file(host)
    config.parent.mkdir()
    config.write_text(raw)
    canonical = source(host / 'modules' / 'pyPIQUE')
    obs = sl.resolve_source(host, 'pypique')
    assert obs.origin == 'default' and obs.standalone_eligible
    assert config.read_text() == raw
    assert sl.require_source(host, 'pypique') == canonical


def test_snapshot_and_cli_are_read_only(host, capsys):
    path = source(host / 'modules' / 'pyPIQUE')
    before = sorted(host.parent.rglob('*'))
    assert sl.main(['--root', str(host), 'snapshot']) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['schema'] == 'pah-source-snapshot@1'
    assert {c['component_id'] for c in result['components']} == set(ECOSYSTEM.components)
    assert not result['installation_verified'] and not result['execution_authorized']
    assert sl.main(['--root', str(host), 'require', 'pypique']) == 0
    assert capsys.readouterr().out.strip() == str(path)
    assert sl.main(['--root', str(host), 'require', 'pypique', '--git-only']) == 2
    assert 'independent Git checkout required' in capsys.readouterr().err
    assert sorted(host.parent.rglob('*')) == before


def test_unknown_and_companion_fail_closed(host):
    with pytest.raises(sl.SourceLocationError, match='Unknown component'):
        sl.resolve_source(host, 'not_a_component')
    assert sl.resolve_source(host, 'paper_searcher').source_kind == 'unresolved'
    with pytest.raises(sl.SourceLocationError, match='research_search'):
        sl.require_source(host, 'paper_searcher')


def test_stale_editable_metadata_not_legacy_install_path_or_clone_destination(host, monkeypatch):
    from pah.source_clone import plan_clone
    stale = host.parent / 'old-source'
    editable(monkeypatch, stale)
    assert sl.resolve_source(host, 'pypique').status == 'missing'
    canonical = host / 'modules' / 'pyPIQUE'
    assert sl.source_path(host, 'pypique') == canonical
    remote = host.parent / 'local-repository'
    result = plan_clone(host, 'pypique', remote=str(remote))
    assert result['destination'] == str(canonical)
    with pytest.raises(sl.SourceLocationError, match='fixed'):
        plan_clone(host, 'pypique', remote=str(remote), destination=host.parent / 'explicit')
    assert not canonical.exists()
