"""Profile-scoped setup uses canonical source observations before any mutations.

All package installs and runtime probes are controlled test doubles; Git
ownership checks run locally against fixture paths.
"""
from pathlib import Path
from types import SimpleNamespace
import subprocess

import pytest

from pah import lifecycle
from pah.components import ECOSYSTEM
from pah.shared_bootstrap import declared_constraints


def write_source(root: Path, key: str, *, name=None, metadata='') -> Path:
    c = ECOSYSTEM.component(key)
    path = root if key == 'pah' else root.parent / c.repository_name
    path.mkdir(parents=True, exist_ok=True)
    (path / 'pyproject.toml').write_text(
        f'[project]\nname="{name or c.package.distribution}"\nversion="0.4.0"\n{metadata}')
    return path


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setenv('PIP_NO_INDEX', '1')
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file')
    return write_source(tmp_path / 'PAH', 'pah')


def fake_installer(monkeypatch, events, *, fail_key=None):
    monkeypatch.setattr(lifecycle, 'ensure_build_tools', lambda *_: events.append('build'))
    def bootstrap(root, python, *, run, source, constraints):
        events.append(('shared', source, constraints))
        return '0.4.1'
    monkeypatch.setattr(lifecycle, 'bootstrap_pah_shared', bootstrap)
    def run(args, **kw):
        spec = str(args[-1])
        events.append(spec)
        if fail_key and fail_key in spec:
            raise subprocess.CalledProcessError(1, args)
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(lifecycle, '_run', run)
    monkeypatch.setattr(lifecycle, '_code_analyzer_api_status', lambda *_a, **_k: (True, None))


def test_explicit_profile_does_not_consult_or_install_unselected_source(host, monkeypatch):
    shared = write_source(host, 'pah_shared')
    ml = write_source(host, 'ml_lab')
    write_source(host, 'pypique', name='unrelated-package')
    write_source(host, 'hsqa_dbn', metadata='dependencies=["pah-shared<0.3"]\n')
    selection = lifecycle.preflight_standalone_sources(host, profile='custom', components=['ml_lab'])
    assert selection.order == ('pah_shared', 'pah', 'ml_lab')
    assert selection.paths == {'pah': host, 'pah_shared': shared, 'ml_lab': ml}
    events = []
    fake_installer(monkeypatch, events)
    outcome = lifecycle.install_python_components(host, Path('/fake/python'), selection=selection)
    assert events == ['build', ('shared', shared, ('>=0.4.1,<0.5',)), '.', str(ml) + '[ui]']
    assert outcome['pip_completed'] == ['pah_shared', 'pah', 'ml_lab']
    assert outcome['failures'] == [] and not outcome['installation_verified']
    assert not (host / '.pah').exists()


@pytest.mark.parametrize('case', ['missing_shared', 'missing_app', 'wrong_app', 'missing_research_sources', 'wrong_host'])
def test_invalid_selection_blocks_before_venv_or_acquisition(host, monkeypatch, case):
    if case != 'missing_shared':
        write_source(host, 'pah_shared')
    if case == 'wrong_app':
        write_source(host, 'ml_lab', name='other-package')
    if case == 'wrong_host':
        write_source(host, 'pah', name='wrong-host')
    profile = 'research_workbench' if case == 'missing_research_sources' else 'custom'
    components = [] if case == 'missing_research_sources' else ['ml_lab']
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: pytest.fail('must not create venv'))
    monkeypatch.setattr(lifecycle, '_run', lambda *_a, **_k: pytest.fail('must not install'))
    with pytest.raises(lifecycle.LifecycleError):
        lifecycle.setup(host, profile=profile, components=components)
    assert not (host / '.venv').exists()


def test_legacy_missing_optional_allowed_but_present_wrong_identity_rejected(host):
    write_source(host, 'pah_shared')
    result = lifecycle.preflight_standalone_sources(host)
    assert set(result.paths) == {'pah', 'pah_shared'}
    write_source(host, 'ml_lab', name='wrong')
    with pytest.raises(lifecycle.LifecycleError, match='ml_lab.*not expected'):
        lifecycle.preflight_standalone_sources(host)


def test_selected_source_change_after_preflight_fails_before_build(host, monkeypatch):
    write_source(host, 'pah_shared')
    original = write_source(host, 'ml_lab')
    selection = lifecycle.preflight_standalone_sources(host, profile='custom', components=['ml_lab'])
    other = host.parent / 'other-source'
    other.mkdir()
    (other / 'pyproject.toml').write_bytes((original / 'pyproject.toml').read_bytes())
    monkeypatch.setenv('PAH_SOURCE_ML_LAB', str(other))
    monkeypatch.setattr(lifecycle, 'ensure_build_tools', lambda *_: pytest.fail('must revalidate first'))
    with pytest.raises(lifecycle.LifecycleError, match='changed after preflight'):
        lifecycle.install_python_components(host, Path('/fake/python'), selection=selection)


def test_legacy_shared_absent_installs_diagnostic_core_only_and_reports_incomplete(host, monkeypatch, capsys):
    write_source(host, 'ml_lab')
    events = []
    fake_installer(monkeypatch, events)
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: Path('/fake/python'))
    monkeypatch.setattr(lifecycle, 'doctor_report', lambda *_a, **_k: {'ok': True, 'shared': {'ok': True}})
    monkeypatch.setattr(lifecycle, 'print_doctor', lambda *_: None)
    assert lifecycle.setup(host) == 1
    assert events == ['build', '.']
    assert 'Setup incomplete' in capsys.readouterr().out


def test_explicit_profile_install_failure_is_not_optional(host, monkeypatch):
    write_source(host, 'pah_shared')
    write_source(host, 'ml_lab')
    selection = lifecycle.preflight_standalone_sources(host, profile='custom', components=['ml_lab'])
    events = []
    fake_installer(monkeypatch, events, fail_key='ML_Lab')
    with pytest.raises(subprocess.CalledProcessError):
        lifecycle.install_python_components(host, Path('/fake/python'), selection=selection)


def test_legacy_failed_pip_cannot_report_setup_success(host, monkeypatch):
    write_source(host, 'pah_shared')
    write_source(host, 'ml_lab')
    fake_installer(monkeypatch, [], fail_key='ML_Lab')
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: Path('/fake/python'))
    monkeypatch.setattr(lifecycle, 'doctor_report', lambda *_a, **_k: {'ok': True, 'shared': {'ok': True}})
    monkeypatch.setattr(lifecycle, 'print_doctor', lambda *_: None)
    assert lifecycle.setup(host) == 1


def test_scope_applies_to_clone_preview_and_owner_blocker(host, monkeypatch):
    monkeypatch.setenv('PAH_CLONE_DRY_RUN', '1')
    calls = []
    monkeypatch.setattr(lifecycle, 'clone_missing_sources', lambda root, **kw: calls.append(kw) or [])
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: pytest.fail('preview cannot create venv'))
    assert lifecycle.setup(host, clone_missing=True, profile='core') == 0
    assert calls == [{'allow_network': False, 'keys': ('pah_shared',)}]
    # Primary research owners are now verified at declaration level.
    assert lifecycle.setup(host, clone_missing=True, profile='full') == 0
    assert set(calls[-1]['keys']) == {'pah_shared', 'pypique', 'hsqa_dbn', 'ml_lab', 'code_analyzer', 'tech_documents', 'reference_manager'}
    with pytest.raises(lifecycle.LifecycleError, match='unresolved owner contracts'):
        lifecycle.setup(host, clone_missing=True, profile='custom', components=['research_search'])
    assert len(calls) == 2


def test_cli_explicit_profile_and_optional_provisioning_flags(host, monkeypatch):
    calls = []
    monkeypatch.setattr(lifecycle, 'setup', lambda root, **kw: calls.append(kw) or 0)
    base = ['--root', str(host), 'setup', '--profile', 'custom', '--component', 'ml_lab']
    assert lifecycle.main(base) == 0
    assert calls[-1]['profile'] == 'custom' and calls[-1]['components'] == ['ml_lab']
    assert calls[-1]['skip_assets'] and calls[-1]['skip_system_tools']
    assert lifecycle.main(base + ['--with-assets', '--with-system-tools']) == 0
    assert not calls[-1]['skip_assets'] and not calls[-1]['skip_system_tools']


@pytest.mark.parametrize('flag', ['skip_assets', 'skip_system_tools'])
def test_offline_setup_blocks_network_provisioning(host, monkeypatch, flag):
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: pytest.fail('offline provisioning blocked'))
    with pytest.raises(lifecycle.LifecycleError, match='Offline setup cannot provision'):
        lifecycle.setup(host, **{flag: False})


def test_setup_doctor_does_not_inspect_unselected_workbench_or_import_other_apps(host, monkeypatch):
    write_source(host, 'pah_shared')
    write_source(host, 'tech_documents', name='wrong-workbench')
    selection = lifecycle.preflight_standalone_sources(host, profile='core')
    venv = host / '.venv/bin/python'
    venv.parent.mkdir(parents=True)
    venv.touch()
    monkeypatch.setattr(lifecycle, '_installed_version', lambda *_: '0.4.1')
    monkeypatch.setattr(lifecycle, '_installed_missing_graph_assets', lambda *_: ())
    imports = []
    monkeypatch.setattr(lifecycle, '_import_status', lambda python, names, **kw: imports.append(names) or (True, []))
    monkeypatch.setattr(lifecycle, '_entry_point_status', lambda *_a, **_k: (True, []))
    report = lifecycle.doctor_report(host, selection=selection)
    assert report['ok'] and report['shared']['required']
    assert [c['key'] for c in report['components']] == ['pah']
    assert imports == [('pah', 'flask')]
    assert all(not a['key'].startswith('workbench_') for a in report['assets'])


def test_constraints_read_only_selected_source_paths(host):
    ml = write_source(host, 'ml_lab', metadata='dependencies=["pah-shared>=0.4,<0.5"]\n')
    write_source(host, 'pypique', metadata='dependencies=["pah-shared<0.3"]\n')
    assert declared_constraints(host, source_paths={'pah': host, 'ml_lab': ml}) == ('>=0.4,<0.5',)


def test_legacy_missing_explicit_override_is_not_silently_skipped(host, monkeypatch):
    monkeypatch.setenv('PAH_SOURCE_ML_LAB', str(host.parent / 'absent-ml'))
    with pytest.raises(lifecycle.LifecycleError, match='ml_lab: missing .*environment'):
        lifecycle.preflight_standalone_sources(host)


def test_profile_setup_can_acquire_missing_shared_from_local_git(host, monkeypatch):
    from test_setup_force_download import _local_source_remote
    source = _local_source_remote(host.parent, 'pah_shared')
    monkeypatch.setenv('PAH_CLONE_URL_PAH_SHARED', str(source))
    events = []
    fake_installer(monkeypatch, events)
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: Path('/fake/python'))
    monkeypatch.setattr(lifecycle, 'doctor_report', lambda *_a, **_k: {'ok': True, 'shared': {'ok': True}})
    monkeypatch.setattr(lifecycle, 'print_doctor', lambda *_: None)
    assert lifecycle.setup(host, profile='core', clone_missing=True) == 0
    assert (host.parent / 'PAH_Shared/.git').exists()
    assert events[0] == 'build' and events[-1] == '.'
    assert not (host.parent / 'ML_Lab').exists()
