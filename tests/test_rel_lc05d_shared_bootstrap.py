"""Fresh Core-only bootstrap: actual local acquisition, controlled package installs."""
from pathlib import Path
import sys
import zipfile

import pytest

from pah import lifecycle, setup_bootstrap
from pah.acquisition_settings import configure_remote
from pah.source_locations import resolve_source
from test_rel_lc03b_setup_selection import write_source, fake_installer
from test_setup_force_download import _local_source_remote


@pytest.fixture
def host(tmp_path, monkeypatch):
    for key in ('PAH_SOURCE_PAH_SHARED', 'PAH_SHARED_SOURCE', 'PAH_CLONE_URL_PAH_SHARED',
                'PAH_CLONE_BRANCH_PAH_SHARED', 'PAH_CLONE_DRY_RUN'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setenv('PIP_NO_INDEX', '1')
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file')
    return write_source(tmp_path / 'PAH', 'pah')


def simulate_install(monkeypatch):
    events = []
    fake_installer(monkeypatch, events)
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: Path('/fake/python'))
    monkeypatch.setattr(lifecycle, 'doctor_report', lambda root, **_kw: {
        'ok': resolve_source(root, 'pah_shared').standalone_eligible,
        'shared': {'ok': resolve_source(root, 'pah_shared').standalone_eligible}})
    monkeypatch.setattr(lifecycle, 'print_doctor', lambda *_: None)
    return events


def test_default_setup_acquires_configured_local_shared_only(host, monkeypatch):
    remote = _local_source_remote(host.parent, 'pah_shared')
    configure_remote(host, 'pah_shared', str(remote), 'main')
    events = simulate_install(monkeypatch)
    assert lifecycle.setup(host) == 0
    shared = host.parent / 'PAH_Shared'
    assert (shared / '.git').is_dir()
    assert events == ['build', ('shared', shared, ('>=0.4,<0.5',)), '.']
    assert not (host.parent / 'ML_Lab').exists()
    # Re-running does not touch an already selected dirty source.
    (shared / 'keep.txt').write_text('preserve')
    configure_remote(host, 'pah_shared', str(host.parent / 'missing'))
    assert lifecycle.setup(host) == 0
    assert (shared / 'keep.txt').read_text() == 'preserve'


def test_explicit_core_profile_can_acquire_shared_without_bulk_clone(host, monkeypatch):
    remote = _local_source_remote(host.parent, 'pah_shared')
    simulate_install(monkeypatch)
    assert lifecycle.setup(host, profile='core', shared_remote=str(remote)) == 0


def test_zip_source_bootstrap(host, monkeypatch):
    archive = host.parent / 'shared.zip'
    with zipfile.ZipFile(archive, 'w') as zf:
        zf.writestr('PAH_Shared-main/pyproject.toml', '[project]\nname="pah-shared"\nversion="0.4.0"\n')
    simulate_install(monkeypatch)
    assert lifecycle.setup(host, shared_zip=str(archive)) == 0
    assert resolve_source(host, 'pah_shared').source_kind == 'extracted'
    assert archive.exists()


def test_register_existing_outside_default(host, monkeypatch):
    source = write_source(host, 'pah_shared')
    other = source.with_name('other-shared'); source.rename(other)
    simulate_install(monkeypatch)
    assert lifecycle.setup(host, shared_source=str(other)) == 0
    assert resolve_source(host, 'pah_shared').resolved_path == str(other)
    assert not source.exists()


def test_failed_configured_clone_retains_diagnostic_core(host, monkeypatch, capsys):
    configure_remote(host, 'pah_shared', str(host.parent / 'missing'))
    events = simulate_install(monkeypatch)
    assert lifecycle.setup(host) == 1
    assert events == ['build', '.']
    assert not (host.parent / 'PAH_Shared').exists()
    assert 'acquisition incomplete' in capsys.readouterr().out


def test_no_configuration_gives_repair_guidance(host, monkeypatch, capsys):
    events = simulate_install(monkeypatch)
    assert lifecycle.setup(host) == 1
    assert events == ['build', '.']
    assert 'Core-only diagnostic mode' in capsys.readouterr().out


def test_no_shared_acquisition_preserves_configured_remote(host, monkeypatch):
    remote = _local_source_remote(host.parent, 'pah_shared')
    configure_remote(host, 'pah_shared', str(remote))
    events = simulate_install(monkeypatch)
    assert lifecycle.setup(host, shared_acquisition=False) == 1
    assert events == ['build', '.']
    assert not (host.parent / 'PAH_Shared').exists()


def test_interactive_local_clone_confirmed(host, monkeypatch):
    remote = _local_source_remote(host.parent, 'pah_shared')
    responses = iter(['g', str(remote), 'main', '', 'y'])
    monkeypatch.setattr(setup_bootstrap, '_ask', lambda _: next(responses))
    assert setup_bootstrap.bootstrap_shared_source(host, interactive=True) is None
    assert resolve_source(host, 'pah_shared').standalone_eligible


def test_interactive_defer_no_mutation(host, monkeypatch):
    monkeypatch.setattr(setup_bootstrap, '_ask', lambda _: 'd')
    assert 'deferred' in setup_bootstrap.bootstrap_shared_source(host, interactive=True)
    assert not (host / '.pah').exists()


@pytest.mark.parametrize('offline', [True, False])
def test_unapproved_network_never_executes(host, monkeypatch, offline):
    if not offline:
        monkeypatch.delenv('PAH_LOCAL_ONLY'); monkeypatch.delenv('PIP_NO_INDEX')
    monkeypatch.setattr(setup_bootstrap, 'execute_acquisition', lambda *_: pytest.fail('network execution forbidden'))
    failure = setup_bootstrap.bootstrap_shared_source(host, remote='https://example.invalid/shared.git', allow_network=offline)
    assert ('offline policy' if offline else 'not authorized') in failure
    assert not (host.parent / 'PAH_Shared').exists()


def test_invalid_candidate_not_overwritten(host, monkeypatch):
    source = write_source(host, 'pah_shared', name='wrong-package')
    remote = _local_source_remote(host.parent, 'pah_shared')
    configure_remote(host, 'pah_shared', str(remote))
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: pytest.fail('invalid source must block'))
    with pytest.raises(lifecycle.LifecycleError):
        lifecycle.setup(host)
    assert 'wrong-package' in (source/'pyproject.toml').read_text()


def test_dry_run_without_bulk_flag_never_mutates(host, monkeypatch):
    monkeypatch.setenv('PAH_CLONE_DRY_RUN', '1')
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: pytest.fail('dry-run must not install'))
    assert lifecycle.setup(host) == 0
    assert not (host / '.pah').exists()


def test_constraint_fallback_uses_prepared_interpreter(monkeypatch):
    root = Path(lifecycle.__file__).resolve().parents[1]
    def unavailable(*_a, **_kw):
        raise ModuleNotFoundError('packaging unavailable', name='packaging')
    monkeypatch.setattr(lifecycle, 'declared_constraints', unavailable)
    assert lifecycle._selected_constraints(root, Path(sys.executable), {'pah': root}) == ()


def test_explicit_failed_clone_in_default_setup_is_repairable(host, monkeypatch):
    events = simulate_install(monkeypatch)
    assert lifecycle.setup(host, shared_remote=str(host.parent / 'absent')) == 1
    assert events == ['build', '.']
    assert not (host.parent / 'PAH_Shared').exists()


def test_explicit_profile_fails_before_install_on_missing_shared(host, monkeypatch):
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: pytest.fail('strict profile must not install'))
    with pytest.raises(lifecycle.LifecycleError, match='acquisition incomplete'):
        lifecycle.setup(host, profile='core', shared_remote=str(host.parent / 'absent'))
