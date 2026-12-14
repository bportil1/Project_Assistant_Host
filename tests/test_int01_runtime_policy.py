"""03D host boundary tests; only local processes, file Git and loopback HTTP."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
import urllib.error
import urllib.request
import venv

import pytest

from pah import external_policy as policy
from pah.core.git import GitError, LocalGitService
from pah.instance_runtime import InstanceRuntime
from pah.module_processes import ModuleProcessLauncher
from pah.research_policy import ResearchLaunchGate, open_research_launch
from pah.runtime_policy import bind_runtime_policy


@pytest.fixture
def root(tmp_path, monkeypatch):
    for key in ('PAH_LOCAL_ONLY', 'PIP_NO_INDEX', 'GIT_ALLOW_PROTOCOL'):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / 'host'
    path.mkdir()
    return path


def set_policy(root, enabled):
    return policy.configure_policy(root, allow_external=enabled, acknowledge_risk=enabled,
                                   expected_revision=policy.policy_snapshot(root)['revision'])


def test_launch_binding_overwrites_forged_policy_and_preserves_parent_restrictions(root, monkeypatch):
    set_policy(root, True)
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', '')
    env = {'PAH_LOCAL_ONLY': '0', 'PIP_NO_INDEX': '0', 'GIT_ALLOW_PROTOCOL': 'file:ssh',
           'PAH_EXTERNAL_POLICY_FILE': '/wrong', 'PAH_EXTERNAL_POLICY_REVISION': 'wrong',
           'PAH_EXTERNAL_POLICY_ALLOW': '1'}
    observed = bind_runtime_policy(root, env, isolated=False)
    assert not observed['launch_external_permitted']
    assert env['PAH_LOCAL_ONLY'] == env['PIP_NO_INDEX'] == '1'
    assert env['GIT_ALLOW_PROTOCOL'] == ''
    assert env['PAH_EXTERNAL_POLICY_FILE'] == str(policy.policy_path(root))
    assert env['PAH_EXTERNAL_POLICY_REVISION'] == policy.policy_snapshot(root)['revision']
    assert env['PAH_EXTERNAL_POLICY_ALLOW'] == '0'
    assert os.environ['PAH_LOCAL_ONLY'] == '1' and os.environ['GIT_ALLOW_PROTOCOL'] == ''


def test_isolated_recipe_remains_offline_even_with_host_permission(root, monkeypatch):
    set_policy(root, True)
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file:ssh')
    env = {}
    observed = bind_runtime_policy(root, env, isolated=True)
    assert observed['isolated_offline'] and not observed['launch_external_permitted']
    assert env['PAH_LOCAL_ONLY'] == env['PIP_NO_INDEX'] == '1'
    assert env['GIT_ALLOW_PROTOCOL'] == 'file'
    assert env['PAH_EXTERNAL_POLICY_ALLOW'] == '0'
    env = {'PIP_NO_INDEX': 'true'}
    assert not bind_runtime_policy(root, env, isolated=False)['launch_external_permitted']


def test_missing_and_corrupt_policy_fail_closed_at_launch(root):
    for malformed in (False, True):
        if malformed:
            path = policy.policy_path(root)
            path.parent.mkdir()
            path.write_text('bad')
        env = {}
        view = bind_runtime_policy(root, env, isolated=False)
        assert not view['launch_external_permitted']
        assert env['PAH_EXTERNAL_POLICY_ALLOW'] == '0'
        assert env['PAH_EXTERNAL_POLICY_REVISION'] == ('invalid' if malformed else 'unconfigured')
        assert env['GIT_ALLOW_PROTOCOL'] == 'file'


def wait_json(path):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            time.sleep(.025)
    pytest.fail('Child did not publish local fixture data')


def test_real_children_refresh_diagnostics_and_read_live_canonical_path(root, tmp_path):
    first_policy = set_policy(root, True)
    host = InstanceRuntime(state_dir=tmp_path / 'state')
    launcher = ModuleProcessLauncher(host, policy_root=root)
    # A cooperative test child can observe the new file itself. This is not an
    # assertion that any installed scientific owner implements the contract.
    code = """import os, pathlib, time, json
p=pathlib.Path('observed.json')
f=pathlib.Path(os.environ['PAH_EXTERNAL_POLICY_FILE'])
keys=['PAH_EXTERNAL_POLICY_FILE','PAH_EXTERNAL_POLICY_REVISION','PAH_EXTERNAL_POLICY_ALLOW','GIT_ALLOW_PROTOCOL','PAH_LOCAL_ONLY','PIP_NO_INDEX']
while True:
    temp=p.with_suffix('.tmp')
    temp.write_text(json.dumps({'env':{k:os.environ.get(k) for k in keys}, 'live':json.loads(f.read_text())}))
    temp.replace(p)
    time.sleep(.03)
"""
    try:
        first = launcher.launch('fixture', [sys.executable, '-c', code], requested_port=None,
                                env={'PAH_EXTERNAL_POLICY_FILE': '/forged', 'PAH_EXTERNAL_POLICY_ALLOW': '0'})
        marker = Path(first['metadata']['runtime_dir']) / 'observed.json'
        before = wait_json(marker)
        assert before['env']['PAH_EXTERNAL_POLICY_ALLOW'] == '1'
        assert before['env']['PAH_EXTERNAL_POLICY_REVISION'] == first_policy['revision']
        assert before['env']['GIT_ALLOW_PROTOCOL'] == 'file:https:ssh'
        assert before['live']['allow_external'] is True
        assert not launcher.external_policy_status()[0]['policy_changed_since_launch']
        new_policy = set_policy(root, False)
        view = launcher.external_policy_status()[0]
        assert view['policy_changed_since_launch'] and view['restart_required_to_refresh_launch_environment']
        assert not view['current_host_external_permitted'] and not view['live_owner_enforcement_verified']
        assert launcher.owns(first['module_instance_id'])  # no automatic termination
        end = time.monotonic() + 5
        while time.monotonic() < end:
            after = wait_json(marker)
            if after['live']['revision'] == new_policy['revision']:
                break
            time.sleep(.025)
        assert after['live']['allow_external'] is False
        assert after['env']['PAH_EXTERNAL_POLICY_ALLOW'] == '1'  # static environment cannot change
        second = launcher.launch('fixture', [sys.executable, '-c', code], requested_port=None)
        second_env = wait_json(Path(second['metadata']['runtime_dir']) / 'observed.json')['env']
        assert second_env['PAH_EXTERNAL_POLICY_ALLOW'] == '0'
        assert second_env['PAH_LOCAL_ONLY'] == second_env['PIP_NO_INDEX'] == '1'
        assert second_env['GIT_ALLOW_PROTOCOL'] == 'file'
        launcher.stop(first['module_instance_id'])
        assert [row['module_instance_id'] for row in launcher.external_policy_status()] == [second['module_instance_id']]
    finally:
        launcher.stop_all()
        host.stop()


@pytest.mark.skipif(shutil.which('git') is None, reason='local Git required')
def test_workspace_git_denial_blocks_external_transport_even_in_manual_remote(root, tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    svc = LocalGitService(repo, policy_root=root)
    svc.init()
    svc.add_remote('origin', 'https://example.invalid/test.git')
    svc.set_connectivity('manual_remote')
    # Actual Git refuses the HTTPS transport before DNS or an HTTP connection.
    with pytest.raises(GitError, match='transport.*blocked|transport.*not allowed|transport blocked'):
        svc.fetch('origin')
    with pytest.raises(GitError, match='transport.*blocked|transport.*not allowed|transport blocked'):
        svc.clone('https://example.invalid/test.git', tmp_path / 'clone')


def test_git_workspace_allowlist_rechecked_and_hard_limits_preserved(root, tmp_path, monkeypatch):
    repo = tmp_path / 'repo'
    repo.mkdir()
    svc = LocalGitService(repo, policy_root=root)
    monkeypatch.setattr(shutil, 'which', lambda _: '/usr/bin/git')
    seen = []
    def fake_run(argv, **kw):
        seen.append(kw['env'])
        return subprocess.CompletedProcess(argv, 0, '', '')
    monkeypatch.setattr(subprocess, 'run', fake_run)
    svc._run(['fetch', 'origin'])
    assert seen[-1]['GIT_ALLOW_PROTOCOL'] == 'file'
    set_policy(root, True)
    svc._run(['push', 'origin'])
    assert seen[-1]['GIT_ALLOW_PROTOCOL'] == 'file:https:ssh'
    svc._run(['status'])
    assert seen[-1]['GIT_ALLOW_PROTOCOL'] == 'file' and seen[-1]['GIT_NO_LAZY_FETCH'] == '1'
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'ssh')
    svc._run(['submodule', 'update'])
    assert seen[-1]['GIT_ALLOW_PROTOCOL'] == 'ssh'
    set_policy(root, False)
    svc._run(['pull', 'origin'])
    assert seen[-1]['GIT_ALLOW_PROTOCOL'] == ''


def test_hosted_companion_gate_rechecks_and_leaves_local_routes_available(root):
    calls = []
    def app(environ, start_response):
        calls.append(environ['PATH_INFO'])
        start_response('200 OK', [])
        return [b'ok']
    gate = ResearchLaunchGate(app, root)
    statuses = []
    def dispatch(path):
        statuses.clear()
        return b''.join(gate({'PATH_INFO': path}, lambda status, _: statuses.append(status)))
    assert dispatch('/api/local') == b'ok'
    assert b'disabled' in dispatch('/api/research-search/launch') and statuses == ['403 Forbidden']
    set_policy(root, True)
    assert dispatch('/api/research-search/launch') == b'ok'
    set_policy(root, False)
    assert b'disabled' in dispatch('/api/research-search/launch/')
    assert calls == ['/api/local', '/api/research-search/launch']


def test_research_dispatch_loopback_only_no_proxy_or_redirect(root, monkeypatch):
    seen = []
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(self.path)
            self.send_response(307 if len(seen) > 1 else 200)
            if len(seen) > 1:
                self.send_header('Location', f'http://127.0.0.1:{self.server.server_port}/must-not-follow')
            self.end_headers()
            self.wfile.write(b'{}')
        def log_message(self, *args):
            pass
    server = HTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f'http://127.0.0.1:{server.server_port}/api/research-search/launch'
        request = urllib.request.Request(url, data=b'{}', method='POST')
        with pytest.raises(policy.ExternalPolicyError):
            open_research_launch(root, request)
        assert seen == []
        set_policy(root, True)
        monkeypatch.setenv('http_proxy', 'http://127.0.0.1:1')
        monkeypatch.setenv('no_proxy', '')
        with open_research_launch(root, request) as response:
            assert response.status == 200
        with pytest.raises(urllib.error.HTTPError) as exc:
            open_research_launch(root, request)
        assert exc.value.code == 307 and len(seen) == 2
        with pytest.raises(policy.ExternalPolicyError, match='loopback'):
            open_research_launch(root, urllib.request.Request('https://example.invalid/api/research-search/launch', data=b'{}', method='POST'))
        set_policy(root, False)
        with pytest.raises(policy.ExternalPolicyError):
            open_research_launch(root, request)
        assert len(seen) == 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_actual_isolated_interpreter_receives_policy_and_offline_flags(root, tmp_path):
    saved = set_policy(root, True)
    prefix = tmp_path / 'venv'
    venv.EnvBuilder(with_pip=False).create(prefix)
    python = prefix / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    site = Path(subprocess.check_output([str(python), '-I', '-c',
        'import sysconfig; print(sysconfig.get_path("purelib"))'], text=True).strip())
    (site / 'policy_fixture.py').write_text("""import os,json,pathlib,time
keys=['PAH_EXTERNAL_POLICY_FILE','PAH_EXTERNAL_POLICY_ALLOW','PAH_EXTERNAL_POLICY_REVISION','PAH_LOCAL_ONLY','PIP_NO_INDEX','GIT_ALLOW_PROTOCOL']
pathlib.Path('observed.json').write_text(json.dumps({k:os.environ[k] for k in keys}))
time.sleep(30)
""")
    runtime = InstanceRuntime(state_dir=tmp_path / 'state')
    launcher = ModuleProcessLauncher(runtime, policy_root=root)
    try:
        child = launcher.launch('fixture', [str(python), '-I', '-m', 'policy_fixture'],
                                isolated_prefix=str(prefix), requested_port=None)
        env = wait_json(Path(child['metadata']['runtime_dir']) / 'observed.json')
        assert env['PAH_EXTERNAL_POLICY_FILE'] == str(policy.policy_path(root))
        assert env['PAH_EXTERNAL_POLICY_REVISION'] == saved['revision']
        assert env['PAH_EXTERNAL_POLICY_ALLOW'] == '0'
        assert env['PAH_LOCAL_ONLY'] == env['PIP_NO_INDEX'] == '1'
        assert env['GIT_ALLOW_PROTOCOL'] == 'file'
        assert launcher.external_policy_status()[0]['isolated_offline']
    finally:
        launcher.stop_all()
        runtime.stop()


def test_hosted_research_binder_is_request_local_and_rechecks(root, monkeypatch):
    set_policy(root, True)
    before = os.environ.copy()
    captured = {}
    def app(environ, start_response):
        captured.update(environ)
        start_response('200 OK', [])
        return [b'ok']
    gate = ResearchLaunchGate(app, root)
    original = {'PATH_INFO': '/api/research-search/launch',
                'HTTP_PAH_RESEARCH_POLICY_BIND_CHILD': 'forged'}
    assert b''.join(gate(original, lambda *_: None)) == b'ok'
    key = 'pah.research_policy.bind_child'
    assert key not in original
    binder = captured[key]
    env = binder()
    assert env['PAH_EXTERNAL_POLICY_ALLOW'] == '1'
    assert env['PAH_EXTERNAL_POLICY_FILE'] == str(policy.policy_path(root))
    assert env['PAH_EXTERNAL_POLICY_REVISION'] == policy.policy_snapshot(root)['revision']
    assert os.environ.copy() == before
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    with pytest.raises(PermissionError):
        binder()
    monkeypatch.delenv('PAH_LOCAL_ONLY')
    set_policy(root, False)
    with pytest.raises(PermissionError):
        binder()
    captured.clear()
    assert b''.join(gate({'PATH_INFO': '/api/library'}, lambda *_: None)) == b'ok'
    assert key not in captured
