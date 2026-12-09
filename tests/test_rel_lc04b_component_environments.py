"""Real isolated Python processes; no owner package imports or downloads."""
import json
import os
from pathlib import Path
import subprocess
import sys
import venv

import pytest

from pah import component_environments as ce
from pah.source_locations import configure_source


@pytest.fixture
def host(tmp_path):
    path = tmp_path / 'Project_Assistant_Host'
    path.mkdir()
    return path


def make_venv(path, *, system_site_packages=False):
    venv.EnvBuilder(with_pip=False, system_site_packages=system_site_packages).create(path)
    return path / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def site_dir(python):
    result = subprocess.check_output([str(python), '-I', '-c', 'import sysconfig; print(sysconfig.get_path("purelib"))'], text=True)
    return Path(result.strip())


def add_dist(python, name, version='1.0', *, entry_points='', direct_url=None, tag=None):
    path = site_dir(python) / f'{name.replace("-", "_")}-{tag or version}.dist-info'
    path.mkdir()
    (path / 'METADATA').write_text(f'Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n')
    (path / 'entry_points.txt').write_text(entry_points)
    if direct_url is not None:
        (path / 'direct_url.json').write_text(json.dumps(direct_url))
    return path


@pytest.fixture
def candidate(tmp_path):
    return make_venv(tmp_path / 'independent environment')


ML_EP = '[pah.modules]\nml_lab = forbidden_import:manifest\n[pah.runtimes]\nml_lab = forbidden_import:runtime\n'


def test_list_is_read_only(host, monkeypatch):
    monkeypatch.setattr(ce.subprocess, 'run', lambda *a, **k: pytest.fail('no interpreter execution'))
    report = ce.configuration(host)
    assert len(report['components']) == 6
    assert not report['activation_enabled']
    assert all(c['staged'] is None and not c['installation_verified'] for c in report['components'])
    assert not (host / '.pah').exists()


def test_stage_empty_venv_preserves_symlink_and_does_not_activate(host, candidate):
    result = ce.stage_environment(host, 'ml_lab', candidate)
    assert result['interpreter'] == str(candidate)
    assert result['prefix'] == str(candidate.parent.parent.resolve())
    assert result['metadata_status'] == 'incomplete'
    assert not result['activation_enabled'] and not result['installation_verified']
    assert ce.inspect_environment(host, 'ml_lab') == result
    assert ce.configuration(host)['components'][3]['staged']['interpreter'] == str(candidate)
    ce.clear_environment(host, 'ml_lab')
    assert candidate.is_file()
    assert ce._read(host) == {}


def test_two_real_venvs_observe_different_distributions(host, candidate, tmp_path):
    second = make_venv(tmp_path / 'code environment')
    add_dist(candidate, 'ml-lab', '0.32.0', entry_points=ML_EP)
    add_dist(candidate, 'pah-shared', '0.4.0')
    add_dist(second, 'code-repository-cataloguer', '0.1.0', entry_points='[pah.runtimes]\ncode_analyzer = forbidden_import:runtime\n')
    add_dist(second, 'pah-shared', '0.4.0')
    first_observation = ce.stage_environment(host, 'ml_lab', candidate)
    second_observation = ce.stage_environment(host, 'code_analyzer', second)
    assert first_observation['metadata_status'] == second_observation['metadata_status'] == 'observed'
    assert first_observation['distributions']['ml-lab']['version'] == '0.32.0'
    assert second_observation['distributions']['code-repository-cataloguer']['version'] == '0.1.0'
    assert not first_observation['telemetry_verified']
    assert 'owner_distribution_missing_ambiguous_or_editable_unverified' in ce.inspect_environment(host, 'code_analyzer', candidate)['diagnostics']
    assert len(ce._read(host)) == 2


def test_same_prefix_cannot_be_staged_twice(host, candidate):
    ce.stage_environment(host, 'ml_lab', candidate)
    with pytest.raises(ce.ComponentEnvironmentError, match='another application'):
        ce.stage_environment(host, 'pypique', candidate)
    assert set(ce._read(host)) == {'ml_lab'}


def test_system_python_rejected(host):
    with pytest.raises(ce.ComponentEnvironmentError, match='independent virtual environment'):
        ce.stage_environment(host, 'ml_lab', sys.executable)
    assert not ce.registry_path(host).exists()


def test_host_venv_rejected(host):
    python = make_venv(host / '.venv')
    with pytest.raises(ce.ComponentEnvironmentError, match='host environment'):
        ce.stage_environment(host, 'ml_lab', python)


def test_system_site_venv_rejected(host, tmp_path):
    python = make_venv(tmp_path / 'shared', system_site_packages=True)
    with pytest.raises(ce.ComponentEnvironmentError, match='system site-packages'):
        ce.stage_environment(host, 'ml_lab', python)


@pytest.mark.parametrize('key', ['pah', 'pah_shared', 'research_search', 'paper_searcher', 'unknown'])
def test_not_primary_application(host, candidate, key):
    with pytest.raises(ce.ComponentEnvironmentError):
        ce.stage_environment(host, key, candidate)
    assert not ce.registry_path(host).exists()


def test_missing_interpreter_no_fallback(host, candidate):
    ce.stage_environment(host, 'ml_lab', candidate)
    candidate.unlink()
    with pytest.raises(ce.ComponentEnvironmentError, match='not an executable'):
        ce.inspect_environment(host, 'ml_lab')
    assert 'ml_lab' in ce._read(host)


def test_metadata_only_no_entry_point_import_and_no_pythonpath(host, candidate, tmp_path, monkeypatch):
    add_dist(candidate, 'ml-lab', entry_points=ML_EP)
    add_dist(candidate, 'pah-shared')
    # Import would fail, and a hostile PYTHONPATH must not supply an extra dist.
    foreign = tmp_path / 'foreign'
    foreign.mkdir()
    (foreign / 'project_assistant_host-9.dist-info').mkdir()
    (foreign / 'project_assistant_host-9.dist-info' / 'METADATA').write_text('Name: project-assistant-host\nVersion: 9\n')
    monkeypatch.setenv('PYTHONPATH', str(foreign))
    observation = ce.inspect_environment(host, 'ml_lab', candidate)
    assert observation['metadata_status'] == 'observed'
    assert observation['distributions']['project-assistant-host']['status'] == 'missing'
    assert not observation['dependency_compatibility_verified']
    assert not ce.registry_path(host).exists()


def test_ambiguous_distribution_detected(host, candidate):
    add_dist(candidate, 'ml-lab', entry_points=ML_EP)
    add_dist(candidate, 'ml-lab', version='2.0', entry_points=ML_EP)
    observation = ce.inspect_environment(host, 'ml_lab', candidate)
    assert observation['distributions']['ml-lab']['status'] == 'ambiguous'
    assert observation['metadata_status'] == 'incomplete'


def test_wrong_entry_point_detected(host, candidate):
    add_dist(candidate, 'ml-lab', entry_points='[pah.runtimes]\npypique = nope:runtime\n')
    add_dist(candidate, 'pah-shared')
    assert 'owner_entry_points_missing_or_ambiguous' in ce.inspect_environment(host, 'ml_lab', candidate)['diagnostics']


def test_editable_source_mismatch(host, candidate, tmp_path):
    selected = tmp_path / 'selected'
    installed = tmp_path / 'installed'
    for path in (selected, installed):
        path.mkdir()
        (path / 'pyproject.toml').write_text('[project]\nname="ml-lab"\nversion="1.0"\n')
    configure_source(host, 'ml_lab', str(selected))
    add_dist(candidate, 'ml-lab', entry_points=ML_EP, direct_url={'url': installed.as_uri(), 'dir_info': {'editable': True}})
    obs = ce.inspect_environment(host, 'ml_lab', candidate)
    assert obs['distributions']['ml-lab']['status'] == 'editable_source_unverified'
    configure_source(host, 'ml_lab', str(installed))
    obs = ce.inspect_environment(host, 'ml_lab', candidate)
    assert obs['distributions']['ml-lab']['status'] == 'metadata_present'


def test_malformed_registry_preserved(host, candidate):
    path = ce.registry_path(host)
    path.parent.mkdir()
    raw = '{"schema":"pah-component-environments@1","bindings":{},"bindings":{}}'
    path.write_text(raw)
    with pytest.raises(ce.ComponentEnvironmentError, match='Duplicate registry key'):
        ce.stage_environment(host, 'ml_lab', candidate)
    assert path.read_text() == raw


def test_cli_explicit_staging(host, candidate, capsys):
    assert ce.main(['--root', str(host), 'stage', 'ml_lab', str(candidate)]) == 0
    assert json.loads(capsys.readouterr().out)['activation_enabled'] is False
    assert ce.main(['--root', str(host), 'inspect', 'pypique']) == 1
    assert 'no staged interpreter' in capsys.readouterr().err
    assert ce.main(['--root', str(host), 'list']) == 0
    assert json.loads(capsys.readouterr().out)['activation_enabled'] is False


def test_concurrent_stage_preserves_both_bindings(host, candidate, tmp_path):
    second = make_venv(tmp_path / 'second candidate')
    processes = [subprocess.Popen([sys.executable, '-m', 'pah.component_environments', '--root', str(host),
                                   'stage', key, str(python)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                 for key, python in [('ml_lab', candidate), ('pypique', second)]]
    for proc in processes:
        stdout, stderr = proc.communicate(timeout=30)
        assert proc.returncode == 0, stderr
        assert json.loads(stdout)['activation_enabled'] is False
    assert set(ce._read(host)) == {'ml_lab', 'pypique'}


def test_doctor_reports_staged_binding_without_probing_it(host, candidate, monkeypatch, capsys):
    from pah import lifecycle
    (host / 'pyproject.toml').write_text('[project]\nname="project-assistant-host"\nversion="0.9.15"\n')
    ce.stage_environment(host, 'ml_lab', candidate)
    monkeypatch.setattr(ce, '_probe', lambda *a, **k: pytest.fail('implicit staged environment execution'))
    report = lifecycle.doctor_report(host)
    assert not report['component_environments']['activation_enabled']
    item = next(x for x in report['component_environments']['components'] if x['component_id'] == 'ml_lab')
    assert item['staged']['interpreter'] == str(candidate)
    lifecycle.print_doctor(report)
    assert 'STAGED APPLICATION ENVIRONMENTS (not active)' in capsys.readouterr().out
