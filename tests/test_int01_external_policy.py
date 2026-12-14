"""Host-wide policy foundation; no external network access in these tests."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from pah import external_policy as policy


@pytest.fixture
def root(tmp_path, monkeypatch):
    host = tmp_path / 'host'
    host.mkdir()
    for key in ('PAH_LOCAL_ONLY', 'PIP_NO_INDEX', 'GIT_ALLOW_PROTOCOL'):
        monkeypatch.delenv(key, raising=False)
    return host


def allow(root, revision=None):
    return policy.configure_policy(root, allow_external=True, acknowledge_risk=True,
                                   expected_revision=revision or policy.policy_snapshot(root)['revision'])


def deny(root, revision=None):
    return policy.configure_policy(root, allow_external=False,
                                   expected_revision=revision or policy.policy_snapshot(root)['revision'])


def test_fresh_policy_is_read_only_and_local_only(root):
    view = policy.policy_snapshot(root)
    assert view['valid'] and view['revision'] == policy.DEFAULT_REVISION
    assert view['configured_allow_external'] is False and not view['base_external_permitted']
    assert view['scope'] == 'host_installation' and not view['execution_authorized']
    assert view['enforcement_phase'] == 'managed_lifecycle_and_runtime_boundary'
    assert all(not row['permitted'] for row in view['decisions'])
    with pytest.raises(policy.ExternalPolicyError, match='disabled'):
        policy.require_external(root, 'git_refresh', transport='https')
    assert not (root / '.pah').exists()


@pytest.mark.parametrize('value,ack', [(True, False), (True, 1), ('true', True), (1, True), (False, 'false')])
def test_strict_confirmation_and_types(root, value, ack):
    with pytest.raises(policy.ExternalPolicyError):
        policy.configure_policy(root, allow_external=value, acknowledge_risk=ack,
                                expected_revision=policy.DEFAULT_REVISION)
    assert not (root / '.pah').exists()


def test_persisted_selection_rechecked_without_process_restart(root):
    saved = allow(root)
    assert saved['configured_allow_external'] and saved['base_external_permitted']
    assert all(row['permitted'] for row in saved['decisions'])
    assert not saved['execution_authorized']
    assert policy.require_external(root, 'git_acquisition', transport='ssh')['revision'] == saved['revision']
    raw = json.loads(policy.policy_path(root).read_text())
    assert raw == {'schema': policy.SCHEMA, 'allow_external': True, 'revision': saved['revision']}
    if os.name != 'nt':
        assert policy.policy_path(root).stat().st_mode & 0o777 == 0o600
    denied = deny(root)
    assert denied['revision'] != saved['revision']
    with pytest.raises(policy.ExternalPolicyError, match='disabled'):
        policy.require_external(root, 'git_acquisition', transport='ssh')
    assert not policy.policy_snapshot(root)['base_external_permitted']
    assert not list(policy.policy_path(root).parent.glob('.external-policy-*'))


@pytest.mark.parametrize('key,value', [('PAH_LOCAL_ONLY','1'), ('PAH_LOCAL_ONLY','YES'), ('PIP_NO_INDEX','true'), ('PIP_NO_INDEX','unexpected')])
def test_hard_override_never_cleared_by_setting(root, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    view = allow(root)
    assert view['configured_allow_external'] is True
    assert not view['base_external_permitted'] and view['hard_offline_overrides'] == [key]
    assert all(not row['permitted'] for row in view['decisions'])
    assert os.environ[key] == value
    with pytest.raises(policy.ExternalPolicyError, match=key):
        policy.require_external(root, 'dependency_download')
    monkeypatch.setenv(key, 'false')
    assert policy.require_external(root, 'dependency_download')['permitted']


def test_git_protocols_are_separate_transport_restriction(root, monkeypatch):
    allow(root)
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file:ssh')
    view = policy.policy_snapshot(root)
    assert view['base_external_permitted'] and view['git_transport_restriction_present']
    assert policy.require_external(root, 'git_refresh', transport='ssh')['permitted']
    with pytest.raises(policy.ExternalPolicyError, match='GIT_ALLOW_PROTOCOL'):
        policy.require_external(root, 'git_refresh', transport='https')
    assert policy.require_external(root, 'dependency_download')['permitted']
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', '')
    assert not policy.external_decision(root, 'git_acquisition', transport='ssh')['permitted']


@pytest.mark.parametrize('operation,transport', [('unknown',None),('git_refresh',None),('git_refresh','file'),('git_refresh','ext'),('dependency_download','https')])
def test_unknown_external_operation_fails_closed(root, operation, transport):
    allow(root)
    with pytest.raises(policy.ExternalPolicyError, match='Unknown'):
        policy.require_external(root, operation, transport=transport)


@pytest.mark.parametrize('data', ['not JSON', '{"schema":"pah-external-policy@1","allow_external":true,"allow_external":false,"revision":"'+'a'*32+'"}', json.dumps({'schema':policy.SCHEMA,'allow_external':'true','revision':'a'*32}), json.dumps({'schema':'wrong','allow_external':True,'revision':'a'*32}), json.dumps({'schema':policy.SCHEMA,'allow_external':True,'revision':'unconfigured'}), json.dumps({'schema':policy.SCHEMA,'allow_external':True,'revision':'a'*32,'other':True})])
def test_malformed_policy_denies_and_is_not_overwritten(root, data):
    path = policy.policy_path(root)
    path.parent.mkdir()
    path.write_text(data)
    view = policy.policy_snapshot(root)
    assert not view['valid'] and view['configured_allow_external'] is None and view['revision'] is None
    assert all(not row['permitted'] for row in view['decisions'])
    if data == 'not JSON':
        assert data not in json.dumps(view)
    with pytest.raises(policy.ExternalPolicyError):
        allow(root, policy.DEFAULT_REVISION)
    assert path.read_text() == data


def test_symlink_file_and_directory_are_refused(root, tmp_path):
    external = tmp_path / 'outside'; external.mkdir()
    other = external / 'external_communication.json'; other.write_text('keep')
    path = policy.policy_path(root)
    path.parent.symlink_to(external, target_is_directory=True)
    assert not policy.policy_snapshot(root)['valid']
    with pytest.raises(policy.ExternalPolicyError):
        allow(root, policy.DEFAULT_REVISION)
    path.parent.unlink(); path.parent.mkdir()
    path.symlink_to(other)
    assert not policy.policy_snapshot(root)['valid']
    with pytest.raises(policy.ExternalPolicyError):
        allow(root, policy.DEFAULT_REVISION)
    assert other.read_text() == 'keep'


def test_symlink_lock_refused(root, tmp_path):
    path = policy.policy_path(root); path.parent.mkdir()
    other = tmp_path / 'other'; other.write_text('keep')
    path.with_suffix('.lock').symlink_to(other)
    with pytest.raises(policy.ExternalPolicyError):
        allow(root)
    assert other.read_text() == 'keep' and not path.exists()


def test_stale_revision_and_aba_rejected(root):
    first = allow(root)
    second = deny(root)
    third = allow(root)
    assert len({first['revision'], second['revision'], third['revision']}) == 3
    with pytest.raises(policy.ExternalPolicyError, match='refresh'):
        deny(root, first['revision'])
    assert allow(root)['revision'] == third['revision']


def test_concurrent_sessions_cannot_overwrite_same_review(root):
    def change(choice):
        try:
            return policy.configure_policy(root, allow_external=choice, acknowledge_risk=choice,
                                           expected_revision=policy.DEFAULT_REVISION)
        except policy.ExternalPolicyError:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(change, (True, False)))
    successful = [r for r in results if r is not None]
    assert len(successful) == 1
    assert policy.policy_snapshot(root)['revision'] == successful[0]['revision']


def test_scope_is_host_checkout_not_workspace_or_global_user(root, tmp_path):
    other = tmp_path / 'other-host'; other.mkdir()
    allow(root)
    assert not policy.policy_snapshot(other)['base_external_permitted']
    assert policy.policy_snapshot(root / '.')['base_external_permitted']
    assert not (other / '.pah').exists()


def test_cli_confirmation_and_cross_process_policy_refresh(root):
    def cli(*args):
        return subprocess.run([sys.executable, '-m', 'pah.external_policy', '--root', str(root), *args],
                              cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    status = cli('status')
    assert status.returncode == 0
    revision = json.loads(status.stdout)['revision']
    rejected = cli('allow', '--expected-revision', revision)
    assert rejected.returncode == 2 and not policy.policy_path(root).exists()
    enabled = cli('allow', '--expected-revision', revision, '--acknowledge-risk')
    assert enabled.returncode == 0
    assert policy.require_external(root, 'research_service')['permitted']
    changed = cli('deny', '--expected-revision', json.loads(enabled.stdout)['revision'])
    assert changed.returncode == 0 and not policy.policy_snapshot(root)['base_external_permitted']


def test_missing_host_root_is_not_created(root):
    absent = root / 'absent-host'
    assert not policy.policy_snapshot(absent)['valid']
    with pytest.raises(policy.ExternalPolicyError):
        allow(absent, policy.DEFAULT_REVISION)
    assert not absent.exists()
