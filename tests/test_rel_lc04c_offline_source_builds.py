"""Local-only source builds and explicit legacy acquisition guards."""
from pathlib import Path
import importlib.metadata
import json
import os
import subprocess
import sys
import zipfile

import pytest

from pah import lifecycle
from pah import offline_source_builds as builds
from pah import offline_provisioning as op
from test_rel_lc04c_offline_provisioning import wheel


@pytest.fixture
def source(tmp_path, monkeypatch):
    root = tmp_path / 'host'
    root.mkdir()
    owner = tmp_path / 'PAH_Shared'
    owner.mkdir()
    (owner / 'pyproject.toml').write_text('''[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"
[project]
name = "pah-shared"
version = "0.4.0"
[tool.setuptools.packages.find]
where = ["src"]
''')
    package = owner / 'src/pah_shared'
    package.mkdir(parents=True)
    (package / '__init__.py').write_text('VALUE = 7\n')
    house = tmp_path / 'wheelhouse'
    house.mkdir()
    monkeypatch.setenv('PAH_SOURCE_PAH_SHARED', str(owner))
    monkeypatch.delenv('PAH_SHARED_SOURCE', raising=False)
    return root, owner, house


def test_direct_references_rejected_before_build(source):
    root, owner, house = source
    file = owner / 'pyproject.toml'
    file.write_text(file.read_text().replace('version = "0.4.0"', 'version = "0.4.0"\ndependencies=["bad @ https://invalid.example/bad.whl"]'))
    with pytest.raises(builds.OfflineSourceError, match='Direct-reference'):
        builds.build_wheel(root, 'pah_shared', house, sys.executable)
    assert not list(house.iterdir())


def test_missing_build_dependency_preflight(source):
    root, owner, house = source
    file = owner / 'pyproject.toml'
    file.write_text(file.read_text().replace('setuptools>=68', 'nonexistent-pah-test-backend>=99'))
    with pytest.raises(builds.OfflineSourceError, match='unavailable'):
        builds.build_wheel(root, 'pah_shared', house, sys.executable)
    assert not list(house.iterdir())


def test_build_actual_wheel_no_source_changes(source, monkeypatch):
    from packaging.version import Version
    if Version(importlib.metadata.version('setuptools')) < Version('68'):
        pytest.skip('prepared setuptools>=68 unavailable')
    root, owner, house = source
    monkeypatch.setenv('PIP_FIND_LINKS', 'https://invalid.example/')
    monkeypatch.setenv('PIP_INDEX_URL', 'https://invalid.example/')
    monkeypatch.setenv('PIP_TARGET', str(root / 'wrong'))
    before = {str(p.relative_to(owner)): p.read_bytes() for p in owner.rglob('*') if p.is_file()}
    result = builds.build_wheel(root, 'pah_shared', house, sys.executable)
    target = Path(result['wheel'])
    assert builds._sha256(target) == result['sha256']
    assert result['source_fingerprint'] == builds.source_fingerprint(owner)
    assert result['git_head'] is None
    with zipfile.ZipFile(target) as archive:
        assert archive.read('pah_shared/__init__.py') == b'VALUE = 7\n'
    assert before == {str(p.relative_to(owner)): p.read_bytes() for p in owner.rglob('*') if p.is_file()}
    assert not (root / 'wrong').exists()
    with pytest.raises(builds.OfflineSourceError, match='already exists'):
        builds.build_wheel(root, 'pah_shared', house, sys.executable)
    assert builds._sha256(target) == result['sha256']


def test_snapshot_git_current_edits_excludes_ignored(source):
    root, owner, house = source
    subprocess.run(['git', 'init', '-q', str(owner)], check=True)
    (owner / '.gitignore').write_text('ignored.txt\n')
    subprocess.run(['git', '-C', str(owner), 'add', '.'], check=True)
    (owner / 'ignored.txt').write_text('not source')
    (owner / 'new.py').write_text('print(1)')
    files = set(builds._source_files(owner))
    assert Path('new.py') in files and Path('ignored.txt') not in files
    assert Path('src/pah_shared/__init__.py') in files


def test_snapshot_symlink_rejected(source):
    root, owner, house = source
    (owner / 'escape').symlink_to(root)
    with pytest.raises(builds.OfflineSourceError, match='Symbolic link'):
        list(builds._source_files(owner))


def test_build_output_must_be_outside_source(source):
    root, owner, house = source
    with pytest.raises(builds.OfflineSourceError, match='outside'):
        builds.build_wheel(root, 'pah_shared', owner, sys.executable)


def test_prepare_builder_actual_local_backend_metadata(source):
    root, owner, house = source
    file = owner / 'pyproject.toml'
    file.write_text(file.read_text().replace('setuptools>=68', 'fixture-backend>=1'))
    wheel(house, 'fixture-backend')
    target = root / 'builder'
    result = builds.prepare_builder(root, 'pah_shared', [house], target)
    assert not result['staged']
    assert subprocess.check_output([result['interpreter'], '-I', '-c', 'from importlib.metadata import version; print(version("fixture-backend"))'], text=True).strip() == '1.0'
    with pytest.raises(op.ProvisioningError, match='already exists'):
        builds.prepare_builder(root, 'pah_shared', [house], target)


def test_legacy_pip_no_deps_and_sanitized_environment(tmp_path, monkeypatch):
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setenv('PIP_REQUIREMENT', 'https://invalid.example/req.txt')
    monkeypatch.setenv('PIP_INDEX_URL', 'https://invalid.example/')
    monkeypatch.setattr(builds, 'legacy_editable_preflight', lambda *a, **k: ('fixture[ui]', str(tmp_path) + '[ui]'))
    verified = []
    monkeypatch.setattr(builds, 'verify_local_requirements', lambda *a, **k: verified.append(a[1]))
    calls = []
    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0)
    monkeypatch.setattr(lifecycle.subprocess, 'run', fake_run)
    lifecycle._run(['/fake/python', '-m', 'pip', 'install', '--no-build-isolation', '-e', '.[ui]'], cwd=tmp_path)
    args, kwargs = calls[0]
    assert '--no-deps' in args and '--no-index' in args and '-I' in args
    assert kwargs['env']['PIP_CONFIG_FILE'] == os.devnull and 'PIP_REQUIREMENT' not in kwargs['env']
    assert verified == [['fixture[ui]']]


def test_legacy_pip_refuses_missing_tool_acquisition(tmp_path, monkeypatch):
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setattr(lifecycle.subprocess, 'run', lambda *a, **k: pytest.fail('pip executed'))
    with pytest.raises(lifecycle.LifecycleError, match='cannot acquire'):
        lifecycle._run(['/fake/python', '-m', 'pip', 'install', '--upgrade', 'wheel'], cwd=tmp_path)


def test_selected_extra_missing_before_editable_install(source):
    root, owner, house = source
    path = owner / 'pyproject.toml'
    path.write_text(path.read_text().replace('[tool.setuptools.packages.find]', '[project.optional-dependencies]\nui=["missing-pah-test-dependency"]\n[tool.setuptools.packages.find]'))
    with pytest.raises(builds.OfflineSourceError, match='unavailable'):
        builds.legacy_editable_preflight(sys.executable, str(owner) + '[ui]', cwd=root)


def test_target_markers_skip_inactive_dependency(source):
    root, owner, house = source
    builds.verify_local_requirements(sys.executable, ['no-such-pah-package; python_version < "2"'], cwd=root)


def test_offline_update_and_system_tools_refuse_before_execution(tmp_path, monkeypatch):
    (tmp_path / '.git').mkdir()
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setattr(lifecycle, '_run', lambda *a, **k: pytest.fail('unexpected subprocess'))
    with pytest.raises(lifecycle.LifecycleError, match='prohibits repository'):
        lifecycle.update(tmp_path)
    with pytest.raises(lifecycle.LifecycleError, match='prohibits automatic'):
        lifecycle.provision_system_tools(tmp_path)


def test_selected_shared_constraints_exclude_unselected_extras_and_inactive_markers(source):
    root, owner, house = source
    (root / 'pyproject.toml').write_text('[project]\nname="project-assistant-host"\n')
    app = root.parent / 'ML_Lab'
    app.mkdir()
    (app / 'pyproject.toml').write_text('''[project]
name="ml-lab"
dependencies=["pah-shared<0.3; python_version < '2'"]
[project.optional-dependencies]
ui=["pah-shared>=0.4,<0.5"]
experimental=["pah-shared<0.2"]
''')
    from pah.shared_bootstrap import declared_constraints
    assert declared_constraints(root, source_paths={'pah': root, 'ml_lab': app}) == ('>=0.4,<0.5',)
