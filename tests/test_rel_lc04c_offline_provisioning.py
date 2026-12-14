"""Actual local wheel installations with fixture metadata; no external transport."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

from pah import offline_provisioning as op
from pah import component_environments as ce


def wheel(directory, name, version='1.0', *, extras=(), requires=(), entry_points=''):
    stem = name.replace('-', '_') + '-' + version
    dist = stem + '.dist-info'
    metadata = ['Metadata-Version: 2.1', f'Name: {name}', f'Version: {version}']
    metadata += [f'Provides-Extra: {x}' for x in extras]
    metadata += [f'Requires-Dist: {x}' for x in requires]
    files = {f'{dist}/METADATA': '\n'.join(metadata) + '\n\n',
             f'{dist}/WHEEL': 'Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n'}
    if entry_points:
        files[f'{dist}/entry_points.txt'] = entry_points
    rows = []
    for path, data in files.items():
        encoded = data.encode()
        digest = base64.urlsafe_b64encode(hashlib.sha256(encoded).digest()).decode().rstrip('=')
        rows.append(f'{path},sha256={digest},{len(encoded)}')
    files[f'{dist}/RECORD'] = '\n'.join(rows + [f'{dist}/RECORD,,']) + '\n'
    target = directory / f'{stem}-py3-none-any.whl'
    with zipfile.ZipFile(target, 'w') as z:
        for path, data in files.items():
            z.writestr(path, data)
    return target


ML_EP = '[pah.modules]\nml_lab = fake:manifest\n[pah.runtimes]\nml_lab = fake:runtime\n'


@pytest.fixture
def local(tmp_path):
    root = tmp_path / 'host'
    root.mkdir()
    house = tmp_path / 'wheelhouse with spaces'
    house.mkdir()
    dest = tmp_path / 'candidate environment'
    wheel(house, 'ml-lab', extras=('ui', 'neural'), entry_points=ML_EP,
          requires=("ui-support; extra == 'ui'", "never-install; python_version < '2'", "torch>=2; extra == 'neural'"))
    wheel(house, 'ui-support')
    wheel(house, 'pah-shared', '0.4.1')
    return root, house, dest


def test_read_only_plan(local):
    root, house, dest = local
    result = op.plan(root, 'ml_lab', [house], dest, stage=True)
    assert result['requirements'] == ['ml-lab[ui]', 'pah-shared>=0.4,<0.5,>=0.4.1,<0.5']
    assert result['dependency_resolution_performed'] is False
    assert not dest.exists() and not ce.registry_path(root).exists()


def test_reject_direct_reference_even_in_inactive_extra(local):
    root, house, dest = local
    wheel(house, 'foreign', requires=("foreign-dep @ https://invalid.example/no.whl ; python_version < '2'",))
    with pytest.raises(op.ProvisioningError, match='Direct-reference'):
        op.plan(root, 'ml_lab', [house], dest)
    assert not dest.exists()


def test_unknown_extra_rejected(local):
    root, house, dest = local
    with pytest.raises(op.ProvisioningError, match='declare the requested extras'):
        op.plan(root, 'ml_lab', [house], dest, extras=['unknown'])


def test_torch_exact_variant(local):
    root, house, dest = local
    wheel(house, 'torch', '2.5.0+cpu')
    wheel(house, 'torch', '2.5.0+cu124')
    with pytest.raises(op.ProvisioningError, match='exact --torch-version'):
        op.plan(root, 'ml_lab', [house], dest, extras=['neural'])
    assert 'torch===2.5.0+cpu' in op.plan(root, 'ml_lab', [house], dest, extras=['neural'], torch_version='2.5.0+cpu')['requirements']
    with pytest.raises(op.ProvisioningError, match='not found'):
        op.plan(root, 'ml_lab', [house], dest, extras=['neural'], torch_version='2.5.0')


def test_existing_destination_untouched(local):
    root, house, dest = local
    dest.mkdir()
    sentinel = dest / 'sentinel'
    sentinel.write_text('preserve')
    with pytest.raises(op.ProvisioningError, match='already exists'):
        op.provision(root, 'ml_lab', [house], dest)
    assert sentinel.read_text() == 'preserve'


def test_embedded_destination_rejected(local):
    root, house, _ = local
    (root / 'modules').mkdir()
    with pytest.raises(op.ProvisioningError, match='embedded'):
        op.plan(root, 'ml_lab', [house], root / 'modules' / 'env')


def test_duplicate_filename_and_symlink(local, tmp_path):
    root, house, dest = local
    other = tmp_path / 'other'
    other.mkdir()
    wheel(other, 'pah-shared', '0.4.1')
    with pytest.raises(op.ProvisioningError, match='Duplicate wheel filename'):
        op.plan(root, 'ml_lab', [house, other], dest)
    (house / 'alias-1.0-py3-none-any.whl').symlink_to(other / 'pah_shared-0.4.1-py3-none-any.whl')
    with pytest.raises(op.ProvisioningError, match='non-symlink'):
        op.plan(root, 'ml_lab', [house], dest)


def test_workbench_shared_policy(local):
    root, house, dest = local
    wheel(house, 'research-document-workbench', extras=('web',))
    assert 'pah-shared>=0.4.1,<0.5' in op.plan(root, 'tech_documents', [house], dest)['requirements']
    wheel(house, 'research-paper-repository-manager', extras=('web',))
    assert op.plan(root, 'reference_manager', [house], dest)['requirements'] == ['research-paper-repository-manager[web]', 'pah-shared>=0.4.1,<0.5']


def test_pip_environment_scrub(monkeypatch):
    for name in ('PIP_INDEX_URL', 'PIP_FIND_LINKS', 'PIP_REQUIREMENT', 'PIP_CONSTRAINT', 'PIP_TARGET', 'PYTHONPATH', 'PAH_JOB_MONITOR_DIR', 'VIRTUAL_ENV'):
        monkeypatch.setenv(name, 'ignored')
    env = op._offline_env()
    assert env['PIP_CONFIG_FILE'] == os.devnull and env['PIP_NO_INDEX'] == '1'
    assert 'PIP_FIND_LINKS' not in env and 'PIP_TARGET' not in env and 'PYTHONPATH' not in env


def test_real_install_marker_extra_exact_version_and_staging(local, monkeypatch):
    root, house, dest = local
    wheel(house, 'torch', '2.5.0+cpu')
    wheel(house, 'torch', '2.5.0+cu124')
    # A poisoned pip configuration and non-wheel HTML must never influence pip.
    monkeypatch.setenv('PIP_INDEX_URL', 'https://invalid.example/simple')
    monkeypatch.setenv('PIP_TARGET', str(root / 'wrong'))
    (house / 'index.html').write_text('<a href="https://invalid.example/wheel.whl">wheel</a>')
    result = op.provision(root, 'ml_lab', [house], dest, extras=['neural'], torch_version='2.5.0+cpu', stage=True)
    assert result['pip_check_passed'] and result['staged'] and not result['activation_enabled']
    assert not result['installation_verified'] and not (root / 'wrong').exists()
    assert ce.inspect_environment(root, 'ml_lab')['prefix'] == str(dest)
    versions = subprocess.check_output([result['interpreter'], '-I', '-c',
        'from importlib.metadata import version; print(version("torch"),version("ui-support"))'], text=True)
    assert versions.strip() == '2.5.0+cpu 1.0'


def test_failed_resolution_retains_diagnostics_no_stage(local):
    root, house, dest = local
    (house / 'ui_support-1.0-py3-none-any.whl').unlink()
    with pytest.raises(op.ProvisioningError, match='new directory retained'):
        op.provision(root, 'ml_lab', [house], dest, stage=True)
    assert (dest / 'pah-provisioning.log').is_file()
    assert 'ui-support' in (dest / 'pah-provisioning.log').read_text()
    assert not ce.registry_path(root).exists()


def test_existing_binding_not_overwritten(local, monkeypatch):
    root, house, dest = local
    ce._write(root, {'ml_lab': {'interpreter': str(root / 'old/bin/python'), 'prefix': str(root / 'old')}})
    before = ce.registry_path(root).read_bytes()
    with pytest.raises(op.ProvisioningError, match='existing staged binding'):
        op.provision(root, 'ml_lab', [house], dest, stage=True)
    assert not dest.exists() and ce.registry_path(root).read_bytes() == before
    monkeypatch.setattr(ce, '_probe', lambda *_: {'prefix':str(dest), 'interpreter':str(dest/'bin/python')})
    with pytest.raises(ce.ComponentEnvironmentError, match='Existing staged binding preserved'):
        ce.stage_environment(root, 'ml_lab', dest / 'bin/python', replace_existing=False)
    assert ce.registry_path(root).read_bytes() == before


def test_excludes_host_and_unselected_torch(local):
    root, house, dest = local
    host = wheel(house, 'project-assistant-host')
    cpu = wheel(house, 'torch', '2.5.0+cpu')
    gpu = wheel(house, 'torch', '2.5.0+cu124')
    ordinary = op.plan(root, 'ml_lab', [house], dest)
    assert set(ordinary['excluded_wheel_files']) == {host.name, cpu.name, gpu.name}
    neural = op.plan(root, 'ml_lab', [house], dest, extras=['neural'], torch_version='2.5.0+cpu')
    assert set(neural['excluded_wheel_files']) == {host.name, gpu.name}
    assert cpu.name in neural['wheel_files']


def test_old_shared_wheel_cannot_prepare_managed_research_runtime(local):
    root, house, dest = local
    next(house.glob('pah_shared-0.4.1-*.whl')).unlink()
    wheel(house, 'pah-shared', '0.4.0')
    wheel(house, 'research-paper-repository-manager', extras=('web',))
    with pytest.raises(op.ProvisioningError, match='No compatible PAH_Shared wheel'):
        op.plan(root, 'reference_manager', [house], dest)
    assert not dest.exists()
