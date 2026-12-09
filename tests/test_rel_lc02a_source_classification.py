from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

from pah.source_classification import inspect_source
from pah.source_locations import configure_source, inspect_resolved_source, main, source_path


def source(path: Path, name: str = 'pyPIQUE') -> Path:
    path.mkdir(parents=True)
    (path / 'pyproject.toml').write_text(f'[project]\nname = "{name}" # comment\n', encoding='utf-8')
    return path


def git_init(path: Path) -> None:
    subprocess.run(['git', 'init', str(path)], check=True, capture_output=True)


@pytest.fixture
def host(tmp_path):
    return source(tmp_path / 'host', 'project-assistant-host')


def test_static_source_and_git_source(host, tmp_path):
    path = source(tmp_path / 'renamed')
    result = inspect_source(host, 'pypique', path)
    assert (result.source_kind, result.status, result.standalone_eligible) == ('extracted', 'valid', True)
    assert result.observed_distribution == 'pyPIQUE'
    assert result.to_dict()['execution_authorized'] is False
    git_init(path)
    result = inspect_source(host, 'pypique', path)
    assert (result.source_kind, result.status, result.git_root) == ('git', 'valid', str(path))


def test_normalization(host, tmp_path):
    path = source(tmp_path / 'ml', 'ML_Lab')
    assert inspect_source(host, 'ml_lab', path).standalone_eligible


def test_wrong_identity(host, tmp_path):
    result = inspect_source(host, 'pypique', source(tmp_path / 'wrong', 'other-package'))
    assert result.status == 'invalid' and not result.standalone_eligible
    assert result.observed_distribution == 'other-package'


def test_toml_parser_does_not_confuse_other_sections(host, tmp_path):
    path = source(tmp_path / 'wrong')
    (path / 'pyproject.toml').write_text('[tool.fixture]\nname="pyPIQUE"\n[project]\nname="wrong"\n')
    assert inspect_source(host, 'pypique', path).status == 'invalid'


def test_legacy_setup_never_executed(host, tmp_path):
    path = tmp_path / 'legacy'
    path.mkdir()
    (path / 'setup.py').write_text('from pathlib import Path\nPath("executed").touch()\n')
    result = inspect_source(host, 'pypique', path)
    assert result.status == 'unverified' and not result.standalone_eligible
    assert not (path / 'executed').exists()


def test_malformed_toml(host, tmp_path):
    path = source(tmp_path / 'bad')
    (path / 'pyproject.toml').write_text('[project\nname="pyPIQUE"')
    assert inspect_source(host, 'pypique', path).status == 'unverified'


def test_missing_archive_and_invalid_file(host, tmp_path):
    assert inspect_source(host, 'pypique', tmp_path / 'missing').status == 'missing'
    archive = tmp_path / 'source.zip'
    archive.write_text('not yet validated')
    result = inspect_source(host, 'pypique', archive)
    assert (result.source_kind, result.status, result.standalone_eligible) == ('archive', 'pending_extraction', False)
    other = tmp_path / 'file.txt'
    other.touch()
    assert inspect_source(host, 'pypique', other).status == 'invalid'


def test_prohibited_embedded_and_alias(host, tmp_path):
    path = source(host / 'modules' / 'pyPIQUE')
    assert inspect_source(host, 'pypique', path).source_kind == 'prohibited'
    assert inspect_source(host, 'pypique', path, bundle_root=host).source_kind == 'prohibited'
    standalone = source(tmp_path / 'real')
    alias = host / 'modules' / 'alias'
    alias.symlink_to(standalone, target_is_directory=True)
    assert inspect_source(host, 'pypique', alias).source_kind == 'prohibited'
    external_alias = tmp_path / 'alias'
    external_alias.symlink_to(path, target_is_directory=True)
    assert inspect_source(host, 'pypique', external_alias).source_kind == 'prohibited'
    assert inspect_source(host, 'pypique', source(host / 'embedded')).source_kind == 'prohibited'


def test_nested_checkout_and_proposed_bundle(host, tmp_path):
    bundle = tmp_path / 'bundle'
    bundle.mkdir()
    git_init(bundle)
    path = source(bundle / 'components' / 'pyPIQUE')
    assert inspect_source(host, 'pypique', path).source_kind == 'nested'
    result = inspect_source(host, 'pypique', path, bundle_root=bundle)
    assert (result.source_kind, result.status, result.standalone_eligible) == ('bundled', 'unverified', False)
    assert inspect_source(host, 'pypique', path, bundle_root=host).status == 'invalid'


def test_invalid_git_marker_not_static(host, tmp_path):
    path = source(tmp_path / 'broken')
    (path / '.git').mkdir()
    assert inspect_source(host, 'pypique', path).status == 'unverified'


def test_git_failure_is_not_static(host, tmp_path, monkeypatch):
    path = source(tmp_path / 'valid')
    def unavailable(*args, **kwargs):
        raise FileNotFoundError('git missing')
    monkeypatch.setattr(subprocess, 'run', unavailable)
    assert inspect_source(host, 'pypique', path).status == 'unverified'


def test_git_environment_cannot_retarget_ownership(host, tmp_path, monkeypatch):
    git_init(host)
    path = source(tmp_path / 'valid')
    monkeypatch.setenv('GIT_DIR', str(host / '.git'))
    monkeypatch.setenv('GIT_WORK_TREE', str(host))
    assert inspect_source(host, 'pypique', path).source_kind == 'extracted'


def test_resolver_origins_and_no_silent_fallback(host, tmp_path, monkeypatch):
    default = source(tmp_path / 'pyPIQUE')
    assert inspect_resolved_source(host, 'pypique').origin == 'default'
    saved = source(tmp_path / 'saved')
    configure_source(host, 'pypique', str(saved))
    assert inspect_resolved_source(host, 'pypique').origin == 'saved'
    assert source_path(host, 'pypique') == saved
    wrong = source(tmp_path / 'wrong', 'other')
    monkeypatch.setenv('PAH_SOURCE_PYPIQUE', str(wrong))
    result = inspect_resolved_source(host, 'pypique')
    assert (result.origin, result.status, result.resolved_path) == ('environment', 'invalid', str(wrong))
    monkeypatch.setenv('PAH_SOURCE_PYPIQUE', 'relative')
    assert inspect_resolved_source(host, 'pypique').status == 'invalid'
    assert default.exists()


def test_editable_source_origin(host, tmp_path, monkeypatch):
    import pah.source_locations as locations
    path = source(tmp_path / 'editable')
    monkeypatch.setattr(locations, '_editable_install_path', lambda *_: path)
    assert inspect_resolved_source(host, 'pypique').origin == 'editable_metadata'


def test_companion_and_host(host):
    assert inspect_resolved_source(host, 'paper_searcher').source_kind == 'unresolved'
    assert inspect_resolved_source(host, 'pah').standalone_eligible


def test_cli_read_only(host, tmp_path, capsys):
    path = source(tmp_path / 'valid')
    before = sorted(tmp_path.rglob('*'))
    assert main(['--root', str(host), 'inspect', 'pypique', '--path', str(path)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['schema'] == 'pah-source-observation@1' and result['standalone_eligible']
    assert sorted(tmp_path.rglob('*')) == before
    assert not (host / '.pah').exists()


def test_external_metadata_symlink_not_verified(host, tmp_path):
    path = source(tmp_path / 'valid')
    other = source(tmp_path / 'external')
    (path / 'pyproject.toml').unlink()
    (path / 'pyproject.toml').symlink_to(other / 'pyproject.toml')
    assert inspect_source(host, 'pypique', path).status == 'unverified'
