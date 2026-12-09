"""Explicit producer check with real independent Python processes."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from pah import component_environments as ce
from pah.telemetry_preflight import inspect_telemetry, main
from test_rel_lc04b_component_environments import make_venv, site_dir, add_dist


@pytest.fixture
def staged(tmp_path):
    root = tmp_path/'host'; root.mkdir()
    python = make_venv(tmp_path/'app env')
    add_dist(python,'ml-lab',entry_points='[pah.modules]\nml_lab = fixture:manifest\n[pah.runtimes]\nml_lab = fixture:Adapter\n')
    add_dist(python,'pah-shared','0.4.0')
    ce.stage_environment(root,'ml_lab',python)
    return root, python


def test_stale_shared_package_cannot_pass(staged):
    root, _ = staged
    report = inspect_telemetry(root,'ml_lab')
    assert not report['producer_protocol_verified']
    assert report['diagnostics'] and not report['activation_enabled']
    assert main(['--root',str(root),'ml_lab']) == 1


def test_host_installation_blocks_independence(staged):
    root, python = staged
    add_dist(python,'project-assistant-host','0.9.15')
    result = inspect_telemetry(root,'ml_lab')
    assert result['diagnostics'] == ['host_distribution_present_or_ambiguous']
    assert not result['producer_protocol_verified']


def test_real_shared_producer_roundtrip(staged, tmp_path, monkeypatch):
    # Use actual owner-built local package, if explicitly supplied. No downloads.
    source = os.environ.get('PAH_SHARED_TELEMETRY_SOURCE')
    if not source:
        pytest.skip('set PAH_SHARED_TELEMETRY_SOURCE to patched PAH_Shared/src/pah_shared')
    root, python = staged
    shutil.copytree(Path(source),site_dir(python)/'pah_shared')
    existing = tmp_path/'existing-monitor'; existing.mkdir()
    monkeypatch.setenv('PAH_JOB_MONITOR_DIR',str(existing))
    monkeypatch.setenv('PYTHONPATH','/unrelated/host')
    result = inspect_telemetry(root,'ml_lab')
    assert result['producer_protocol_verified'], result
    assert result['diagnostics'] == []
    assert not result['owner_telemetry_verified'] and not result['activation_enabled']
    assert result['activation_blockers']
    assert list(existing.iterdir()) == []
    assert ce.configuration(root)['activation_enabled'] is False


def test_legacy_host_and_shared_exchange_use_same_scope(tmp_path):
    if importlib.util.find_spec('pah_shared') is None:
        pytest.skip('patched PAH_Shared not available')
    try:
        from pah_shared.job_telemetry import exchange as shared
    except ImportError:
        pytest.skip('patched PAH_Shared not available')
    from pah_jobs import exchange as host
    assert host.publisher is shared.publisher
    with host.monitor_directory(tmp_path):
        with shared.job_scope('ml_lab','compatibility') as job:
            host.note('ml_lab', job, 'same publisher')
    reader = host.WorkspaceJobReader(tmp_path,'ml_lab')
    assert reader.job(job)['state']=='succeeded'
    assert reader.outputs(job)[0]['text']=='same publisher'


def test_uninstrumented_owner_not_claimed(tmp_path, monkeypatch):
    monkeypatch.setattr('pah.telemetry_preflight.inspect_environment',lambda *_: {'component_id':'reference_manager','interpreter':sys.executable})
    result = inspect_telemetry(tmp_path,'reference_manager')
    assert result['diagnostics']==['no_audited_owner_publisher']
    assert not result['producer_protocol_verified'] and not result['activation_enabled']
