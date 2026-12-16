"""Managed setup orchestration with real local clones and fast-forwards.

Installer doubles isolate source orchestration; test_pah_reset_01 exercises
actual local pip and Shared runtime verification independently.
"""
from pathlib import Path

import pytest

from pah import lifecycle
from pah.acquisition_settings import configure_remote
from pah.repository_updates import refresh_upstream
from pah.source_locations import require_source
from test_pah_reset_01 import host, seed, git, commit, local_test_python


def configured(host, key, version='0.4.1'):
    upstream = seed(host.parent, key, version)
    configure_remote(host, key, str(upstream), 'main')
    return upstream


@pytest.fixture
def installation(monkeypatch):
    calls = []
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda root: root / '.venv/bin/python')
    def install(root, python, *, selection):
        calls.append({key: (path, git(path, 'rev-parse', 'HEAD'))
                      for key, path in selection.paths.items()})
        return {'pip_completed': list(selection.paths), 'failures': [], 'shared_ready': True}
    monkeypatch.setattr(lifecycle, 'install_python_components', install)
    monkeypatch.setattr(lifecycle, 'doctor_report', lambda *a, **k: {'ok': True, 'shared': {'ok': True}})
    monkeypatch.setattr(lifecycle, 'print_doctor', lambda report: None)
    return calls


def test_explicit_profile_acquires_and_reuses_only_selected(host, installation):
    upstream = {key: configured(host, key) for key in ('pah_shared', 'ml_lab', 'pypique')}
    args = dict(profile='custom', components=['ml_lab'])
    assert lifecycle.setup(host, **args) == 0
    assert set(installation[-1]) == {'pah', 'pah_shared', 'ml_lab'}
    for key in ('pah_shared', 'ml_lab'):
        path, revision = installation[-1][key]
        assert path.parent == host / 'modules'
        assert revision == git(upstream[key], 'rev-parse', 'HEAD')
        assert git(path, 'remote', 'get-url', 'origin') == str(upstream[key])
    assert not (host / 'modules/pyPIQUE').exists()
    shared = require_source(host, 'pah_shared')
    (shared / 'local.txt').write_text('keep local modifications')
    assert lifecycle.setup(host, **args) == 0
    assert (shared / 'local.txt').read_text() == 'keep local modifications'
    assert not git(host, 'status', '--porcelain')
    assert all(not git(repo, 'status', '--porcelain') for repo in upstream.values())


def test_missing_or_blocked_acquisition_preflights_before_any_clone(host, installation):
    configured(host, 'pah_shared')
    args = dict(profile='custom', components=['ml_lab'])
    with pytest.raises(lifecycle.LifecycleError, match='ml_lab.*no explicit remote'):
        lifecycle.setup(host, **args)
    assert not (host / 'modules').exists() and not installation
    configure_remote(host, 'ml_lab', 'https://example.invalid/private/ML_Lab.git')
    with pytest.raises(lifecycle.LifecycleError, match='Host external communication policy'):
        lifecycle.setup(host, **args)
    assert not (host / 'modules').exists() and not installation


def test_reviewed_install_path_never_acquires(host, installation):
    configured(host, 'pah_shared')
    with pytest.raises(lifecycle.LifecycleError, match='Invalid standalone source'):
        lifecycle.setup(host, profile='core', shared_acquisition=False)
    assert not (host / 'modules').exists() and not installation


def advance(upstream, text):
    (upstream / 'new.txt').write_text(text)
    commit(upstream)
    return git(upstream, 'rev-parse', 'HEAD')


def test_explicit_update_reconciles_cached_or_refreshed_managed_source(host, installation):
    upstream = configured(host, 'pah_shared', '0.4.0')
    assert lifecycle.setup(host, profile='core') == 0
    path, old = installation[-1]['pah_shared']
    # Update metadata and runtime package, then publish to local upstream.
    for rel in ('pyproject.toml', 'src/pah_shared/__init__.py'):
        file = upstream / rel
        file.write_text(file.read_text().replace('0.4.0', '0.4.1'))
    new = advance(upstream, 'new revision')
    assert lifecycle.setup(host, profile='core') == 0
    assert installation[-1]['pah_shared'] == (path, old)
    # Cached-only update does not fetch an unknown remote revision.
    assert lifecycle.setup(host, profile='core', update_modules=True) == 0
    assert installation[-1]['pah_shared'] == (path, old)
    refresh_upstream(host, 'pah_shared')
    assert lifecycle.setup(host, profile='core', update_modules=True) == 0
    assert installation[-1]['pah_shared'] == (path, new)
    latest = advance(upstream, 'another revision')
    assert lifecycle.setup(host, profile='core', update_modules=True, refresh_modules=True) == 0
    assert installation[-1]['pah_shared'] == (path, latest)
    assert '0.4.1' in (path / 'pyproject.toml').read_text()
    assert not git(host, 'status', '--porcelain')


def test_dirty_selected_clone_blocks_all_branch_advances_and_install(host, installation):
    shared = configured(host, 'pah_shared')
    configured(host, 'ml_lab')
    args = dict(profile='custom', components=['ml_lab'])
    lifecycle.setup(host, **args)
    before = installation[-1]['pah_shared'][1]
    advance(shared, 'pending update')
    refresh_upstream(host, 'pah_shared')
    dirty = require_source(host, 'ml_lab') / 'local.txt'
    dirty.write_text('do not overwrite')
    with pytest.raises(lifecycle.LifecycleError, match='dirty_worktree'):
        lifecycle.setup(host, **args, update_modules=True)
    assert len(installation) == 1
    assert git(require_source(host, 'pah_shared'), 'rev-parse', 'HEAD') == before
    assert dirty.read_text() == 'do not overwrite'


def test_refresh_requires_explicit_update(host, installation):
    with pytest.raises(lifecycle.LifecycleError, match='requires --update-modules'):
        lifecycle.setup(host, profile='core', refresh_modules=True)
    assert not installation


def test_cli_routes_explicit_update_flags(host, monkeypatch):
    calls = []
    monkeypatch.setattr(lifecycle, 'setup', lambda root, **kw: calls.append(kw) or 0)
    assert lifecycle.main(['--root', str(host), 'setup', '--profile', 'core',
                           '--update-modules', '--refresh-modules']) == 0
    assert calls[-1]['update_modules'] and calls[-1]['refresh_modules']


def test_real_combined_setup_updates_and_reinstalls_stale_shared(host):
    """Real pip, local Git, and target-interpreter probes; synthetic packages."""
    from pah.setup_bootstrap import acquire_selected_sources
    from pah.shared_bootstrap import _installed_version
    from pah.shared_infrastructure import shared_infrastructure_snapshot
    python = local_test_python(host)
    # Supply a minimal installable host fixture; Flask is intentionally not
    # fabricated. The actual doctor may report its absence after Shared repair.
    (host / 'src/pah').mkdir(parents=True)
    (host / 'src/pah/__init__.py').write_text('')
    commit(host)
    upstream = configured(host, 'pah_shared', '0.4.0')
    acquire_selected_sources(host, ['pah_shared'])
    managed = require_source(host, 'pah_shared')
    lifecycle._run([python, '-m', 'pip', 'install', '--no-index', '--no-deps',
                    '--no-build-isolation', '-e', managed], cwd=host)
    assert _installed_version(python, host) == '0.4.0'
    assert shared_infrastructure_snapshot(host, python=python)['status'] == 'incompatible'
    # Copy the newer synthetic release (including runtime policy and assets)
    # into the local upstream and commit it as a fast-forward.
    import shutil
    replacement = seed(host.parent, version='0.4.1', name='new-release')
    shutil.copytree(replacement / 'src', upstream / 'src', dirs_exist_ok=True)
    shutil.copy2(replacement / 'pyproject.toml', upstream / 'pyproject.toml')
    commit(upstream)
    result = lifecycle.setup(host, profile='core', update_modules=True, refresh_modules=True)
    selection = lifecycle.preflight_standalone_sources(host, profile='core')
    report = lifecycle.doctor_report(host, selection=selection)
    assert result == (0 if report['ok'] else 1)
    assert report['shared']['ok'] and shared_infrastructure_snapshot(host, python=python)['ready']
    assert _installed_version(python, host) == '0.4.1'
    assert git(managed, 'rev-parse', 'HEAD') == git(upstream, 'rev-parse', 'HEAD')
    assert not git(host, 'ls-files', 'modules/')
