"""Managed module ownership and the stale Shared repair path; no network."""
from pathlib import Path
import json
import os
import subprocess
import sys
import zipfile

import pytest

from pah import lifecycle
from pah.acquisition_actions import review_acquisition, execute_acquisition
from pah.components import ECOSYSTEM
from pah.installation_actions import review_installation
from pah.setup_bootstrap import import_local_repositories
from pah.shared_bootstrap import bootstrap_pah_shared, _installed_version
from pah.shared_infrastructure import shared_infrastructure_snapshot
from pah.source_locations import resolve_source, require_source, configure_source, SourceLocationError
from pah.source_clone import acquire_git, plan_clone
from pah.source_acquisition import acquire_zip


def git(path, *args):
    return subprocess.check_output(['git', '-C', str(path), *args], text=True).strip()


def commit(path):
    git(path, 'add', '.')
    git(path, '-c', 'user.name=Local', '-c', 'user.email=local@example.invalid', 'commit', '-qm', 'fixture')


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file')
    monkeypatch.setenv('PIP_NO_INDEX', '1')
    root = tmp_path / 'PAH'
    root.mkdir()
    git(root, 'init', '-qb', 'main')
    (root / '.gitignore').write_text('/modules/\n/.pah/\n/.venv/\n')
    (root / 'pyproject.toml').write_text('[build-system]\nrequires=["setuptools>=68"]\nbuild-backend="setuptools.build_meta"\n[project]\nname="project-assistant-host"\nversion="1.0"\ndependencies=["pah-shared>=0.4.1,<0.5"]\n')
    commit(root)
    return root


def seed(base, key='pah_shared', version='0.4.1', *, name=None):
    owner = ECOSYSTEM.component(key)
    path = base / (name or owner.repository_name)
    path.mkdir(parents=True)
    git(path, 'init', '-qb', 'main')
    (path / '.gitignore').write_text('*.egg-info/\n__pycache__/\n/build/\n')
    (path / 'pyproject.toml').write_text(f'[build-system]\nrequires=["setuptools>=68"]\nbuild-backend="setuptools.build_meta"\n[project]\nname="{owner.package.distribution}"\nversion="{version}"\n[tool.setuptools.package-data]\npah_shared=["static/*"]\n')
    if key == 'pah_shared':
        package = path / 'src/pah_shared'
        (package / 'static').mkdir(parents=True)
        (package / '__init__.py').write_text(f'from pathlib import Path\n__version__={version!r}\ndef static_asset(name):\n    return Path(__file__).parent / "static" / name\n')
        # This deliberately small synthetic package exercises installation, not
        # the Shared policy implementation (covered by test_int01_policy_integration).
        # The current host requires the offline policy contract as well as assets.
        if version == '0.4.1':
            from pah.external_policy import SCHEMA, OPERATIONS
            (package / 'runtime_policy.py').write_text(
                f'SCHEMA={SCHEMA!r}\nOPERATIONS={OPERATIONS!r}\n'
                'RUNTIME_POLICY_CONTRACT_VERSION=1\n'
                'class ExternalPolicyError(PermissionError): pass\n'
                'def runtime_policy_snapshot(**kwargs):\n'
                '    return {"contract_version": 1, "base_external_permitted": False}\n'
                'def external_decision(*args, **kwargs): return {"permitted": False}\n'
                'def require_external(*args, **kwargs): raise ExternalPolicyError("fixture denies external access")\n'
            )
        for asset in ('interactive_graph_view.mjs', 'interactive_graph_view.css'):
            (package / 'static' / asset).write_text('fixture ' + version)
    commit(path)
    return path


def request(key, path):
    return {'key': key, 'method': 'locate', 'remote': None, 'branch': None,
            'path': str(path), 'destination': None}


def test_canonical_no_sibling_saved_environment_or_editable_fallback(host, monkeypatch):
    outside = seed(host.parent)
    (host / '.pah').mkdir()
    old = host / '.pah/source_locations.json'
    old.write_text(json.dumps({'version': 1, 'sources': {'pah_shared': str(outside)}}))
    monkeypatch.setenv('PAH_SHARED_SOURCE', str(outside))
    observation = resolve_source(host, 'pah_shared')
    assert observation.status == 'missing'
    assert observation.candidate == str(host / 'modules/PAH_Shared')
    assert not (host / 'modules').exists()
    with pytest.raises(SourceLocationError, match='fixed'):
        configure_source(host, 'pah_shared', str(outside))
    assert str(outside) in old.read_text()


def test_reviewed_import_is_independent_ignored_and_preserves_seed(host):
    outside = seed(host.parent)
    git(outside, 'remote', 'add', 'origin', 'git@example.invalid:owner/Shared.git')
    before = git(outside, 'rev-parse', 'HEAD')
    payload = request('pah_shared', outside)
    plan = review_acquisition(host, payload)
    assert not (host / 'modules').exists()
    assert not plan['network_required']
    result = execute_acquisition(host, {'request': payload, 'plan_token': plan['plan_token'], 'allow_network': False})
    target = require_source(host, 'pah_shared', git_only=True)
    assert target == host / 'modules/PAH_Shared'
    assert result['destination'] == str(target)
    assert (target / '.git').is_dir()
    assert git(target, 'rev-parse', 'HEAD') == before
    assert git(target, 'remote', 'get-url', 'origin') == 'git@example.invalid:owner/Shared.git'
    assert git(outside, 'rev-parse', 'HEAD') == before and not git(outside, 'status', '--porcelain')
    assert not git(host, 'ls-files', 'modules/')
    assert not git(host, 'status', '--porcelain')
    (target / 'local.txt').write_text('preserve')
    import_local_repositories(host, host.parent, ['pah_shared'], strict=True)
    assert (target / 'local.txt').read_text() == 'preserve'


def test_bulk_import_only_explicit_selected_clean_repos(host):
    for key in ('pah_shared', 'code_analyzer', 'ml_lab', 'pypique'):
        seed(host.parent, key)
    import_local_repositories(host, host.parent, ['pah', 'pah_shared', 'code_analyzer', 'ml_lab'], strict=True)
    assert {p.name for p in (host / 'modules').iterdir()} == {'PAH_Shared', 'Code_Repository_Cataloguer', 'ML_Lab'}
    assert not git(host, 'status', '--porcelain')


def test_dirty_seed_and_stale_review_do_not_publish(host):
    outside = seed(host.parent)
    payload = request('pah_shared', outside)
    plan = review_acquisition(host, payload)
    (outside / 'new.txt').write_text('uncommitted')
    with pytest.raises(SourceLocationError, match='uncommitted'):
        execute_acquisition(host, {'request': payload, 'plan_token': plan['plan_token'], 'allow_network': False})
    assert not (host / 'modules').exists()
    assert (outside / 'new.txt').read_text() == 'uncommitted'
    commit(outside)
    with pytest.raises(SourceLocationError, match='stale'):
        execute_acquisition(host, {'request': payload, 'plan_token': plan['plan_token'], 'allow_network': False})
    assert not (host / 'modules').exists()


def test_managed_destination_rejects_external_symlink_and_gitlink(host):
    outside = seed(host.parent)
    with pytest.raises(SourceLocationError, match='fixed'):
        plan_clone(host, 'pah_shared', remote=str(outside), destination=host.parent / 'wrong')
    (host / 'modules').symlink_to(host.parent, target_is_directory=True)
    assert not resolve_source(host, 'pah_shared').standalone_eligible
    with pytest.raises(SourceLocationError, match='real directory'):
        acquire_git(host, 'pah_shared', remote=str(outside))
    (host / 'modules').unlink()
    (host / 'modules').mkdir()
    git(host, 'update-index', '--add', '--cacheinfo', f"160000,{git(outside,'rev-parse','HEAD')},modules/PAH_Shared")
    assert not resolve_source(host, 'pah_shared').standalone_eligible
    with pytest.raises(SourceLocationError, match='Host index'):
        acquire_git(host, 'pah_shared', remote=str(outside))


def test_zip_snapshot_is_managed_but_not_a_git_clone(host):
    archive = host.parent / 'shared.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('Shared-main/pyproject.toml', '[project]\nname="pah-shared"\nversion="0.4.1"\n')
    target = host / 'modules/PAH_Shared'
    acquire_zip(host, 'pah_shared', archive, target, register=True)
    assert require_source(host, 'pah_shared') == target
    assert resolve_source(host, 'pah_shared').source_kind == 'extracted'
    assert not git(host, 'status', '--porcelain')
    with pytest.raises(SourceLocationError, match='Git checkout'):
        require_source(host, 'pah_shared', git_only=True)


def test_repair_review_accepts_managed_source_even_when_runtime_stale(host):
    outside = seed(host.parent)
    import_local_repositories(host, host.parent, ['pah_shared'], strict=True)
    (host / '.venv/bin').mkdir(parents=True)
    (host / '.venv/bin/python').touch()
    (host / '.venv/pyvenv.cfg').write_text('include-system-site-packages = false\n')
    plan = review_installation(host, {'key': 'pah_shared', 'mode': 'offline'})
    assert plan['profile'] == 'core'
    assert {x['key']: x['path'] for x in plan['sources']}['pah_shared'] == str(host / 'modules/PAH_Shared')
    assert outside.exists()


def local_test_python(host):
    # The fixture uses local build tooling already installed in the test runner.
    # No package indexes, network or real research repositories are involved.
    subprocess.run([sys.executable, '-m', 'venv', '--system-site-packages', str(host / '.venv')], check=True)
    python = host / '.venv/bin/python'
    # A venv created from an already isolated interpreter may not inherit its
    # local setuptools. Copy only installed build tooling into this fixture.
    from importlib import metadata
    import shutil
    site = Path(subprocess.check_output([str(python), '-c',
        'import sysconfig; print(sysconfig.get_path("purelib"))'], text=True).strip())
    for name in ('setuptools', 'wheel', 'packaging'):
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            if name == 'setuptools':
                pytest.skip('Local setuptools build tooling unavailable')
            continue
        for record in dist.files or ():
            if '..' in record.parts or record.is_absolute():
                continue
            source_file = Path(dist.locate_file(record))
            if source_file.is_file():
                target_file = site / record
                target_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_file, target_file)
    return python


def test_real_stale_editable_install_reconciles_from_managed_clone(host):
    python = local_test_python(host)
    old = seed(host.parent, version='0.4.0', name='old-shared')
    new = seed(host.parent, version='0.4.1')
    env = dict(os.environ, PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK='1', PIP_NO_CACHE_DIR='1')
    def run(args, *, cwd):
        return subprocess.run([str(a) for a in args], cwd=cwd, env=env, check=True, capture_output=True, text=True)
    run([python, '-m', 'pip', 'install', '--no-index', '--no-deps', '--no-build-isolation', '-e', old], cwd=host)
    assert _installed_version(python, host) == '0.4.0'
    import_local_repositories(host, host.parent, ['pah_shared'], strict=True)
    snapshot = shared_infrastructure_snapshot(host, python=python)
    assert snapshot['status'] == 'incompatible' and snapshot['source_version'] == '0.4.1'
    assert bootstrap_pah_shared(host, python, run=lifecycle._run) == '0.4.1'
    snapshot = shared_infrastructure_snapshot(host, python=python)
    assert snapshot['ready'] and snapshot['version'] == '0.4.1'
    assert snapshot['source_path'] == str(host / 'modules/PAH_Shared')
    policy = host / 'modules/PAH_Shared/src/pah_shared/runtime_policy.py'
    original_policy = policy.read_bytes()
    policy.unlink()
    missing = shared_infrastructure_snapshot(host, python=python)
    assert missing['status'] == 'missing_assets'
    assert 'runtime_policy_contract@1' in missing['missing_assets']
    policy.write_bytes(original_policy)
    assert shared_infrastructure_snapshot(host, python=python)['ready']
    # Reinstall a same-version outside checkout: version alone is not readiness.
    run([python, '-m', 'pip', 'install', '--no-index', '--no-deps', '--no-build-isolation', '-e', new], cwd=host)
    assert shared_infrastructure_snapshot(host, python=python)['status'] == 'source_mismatch'
    assert bootstrap_pah_shared(host, python, run=lifecycle._run) == '0.4.1'
    assert shared_infrastructure_snapshot(host, python=python)['ready']
    assert old.exists() and new.exists() and not git(host, 'status', '--porcelain')
