from pathlib import Path
from types import SimpleNamespace
import json

import pytest

from pah.contracts import ModuleContext
from pah.runtime import RuntimeRegistryError, ModuleInstanceNotFound
from pah.code_analysis_launch import launch_code_analyzer_step, code_analyzer_readiness


class Registry:
    def __init__(self):
        self.calls = []
        self.stops = []
        self.contexts = {}
        self.supported = True
        self.overrides = {}

    def can_launch_instance(self, module):
        assert module == 'code_analyzer'
        return self.supported

    def launch_instance(self, module, *, context):
        assert module == 'code_analyzer'
        self.calls.append(context)
        identity = f'child-{len(self.calls)}'
        self.contexts[identity] = context
        return {'module_instance_id': identity}

    def route_instance(self, identity, *, module_id):
        assert module_id == 'code_analyzer'
        if identity not in self.contexts:
            raise ModuleInstanceNotFound(identity)
        context = self.contexts[identity]
        return {'module_id': module_id, 'module_instance_id': identity,
                'owner_instance_id': 'host', 'workspace_id': context.workspace_id,
                'workspace_project_id': context.workspace_project_id,
                'host_project_id': context.host_project_id, 'managed_process': True,
                'lifecycle': 'running', 'port': 12345, 'url': 'http://127.0.0.1:12345/', **self.overrides}

    def instance_context(self, identity):
        return self.contexts[identity]

    def stop_process(self, identity):
        self.stops.append(identity)
        del self.contexts[identity]

    def launch(self, *args, **kwargs):
        pytest.fail('Legacy launch must not be used')


def scope(tmp_path):
    root = tmp_path / 'repo'; root.mkdir()
    other = tmp_path / 'other'; other.mkdir()
    context = ModuleContext(project_root=root, resources={'repository': root}, workspace_id='alpha',
                            runtime={'instance_id': 'host', 'input_artifacts': {}}).for_module('code_analyzer')
    workspace = {'id': 'alpha', 'projects': [{'id': 'other', 'path': str(other), 'available': True},
                                           {'id': 'selected', 'path': str(root), 'available': True}]}
    return context, workspace


def test_managed_detached_launch_binds_exact_repository_and_project(tmp_path):
    context, workspace = scope(tmp_path)
    registry = Registry()
    one = launch_code_analyzer_step(registry, context, workspace, detached=True)
    two = launch_code_analyzer_step(registry, context, workspace, detached=True)
    assert one.launched and one.presentation == 'module_process'
    assert one.metadata['module_instance_id'] != two.metadata['module_instance_id']
    assert one.url == 'http://127.0.0.1:12345/'
    assert registry.calls[0].workspace_project_id == 'selected'
    assert registry.calls[0].project_root == context.project_root
    assert registry.calls[0].resources['repository'] == context.project_root
    assert registry.calls[0].runtime == context.runtime
    assert context.workspace_project_id is None
    assert not registry.stops


def test_embedded_and_legacy_repository_binding(tmp_path):
    context, workspace = scope(tmp_path)
    registry = Registry()
    embedded = launch_code_analyzer_step(registry, context, workspace, detached=False)
    assert embedded.launched and embedded.surface == 'analysis' and not registry.calls
    workspace['projects'] = []
    launch = launch_code_analyzer_step(registry, context, workspace, detached=True)
    assert launch.metadata['workspace_project_id'] is None
    assert registry.calls[0].host_project_id == str(context.project_root)


def test_missing_adapter_and_ambiguous_or_stale_scope_fail_closed(tmp_path):
    context, workspace = scope(tmp_path)
    registry = Registry(); registry.supported = False
    with pytest.raises(RuntimeRegistryError, match='No installed independent'):
        launch_code_analyzer_step(registry, context, workspace, detached=True)
    registry.supported = True
    with pytest.raises(RuntimeRegistryError, match='workspace changed'):
        launch_code_analyzer_step(registry, context, {'id': 'other'}, detached=True)
    workspace['projects'].append({'id': 'duplicate', 'path': str(context.project_root), 'available': True})
    with pytest.raises(RuntimeRegistryError, match='Several projects'):
        launch_code_analyzer_step(registry, context, workspace, detached=True)
    assert not registry.calls


@pytest.mark.parametrize('override', [{'url': 'https://example.invalid/'}, {'workspace_id': 'beta'},
                                     {'host_project_id': '/wrong'}, {'workspace_project_id': 'other'}])
def test_invalid_child_route_is_not_opened_and_only_new_child_is_stopped(tmp_path, override):
    context, workspace = scope(tmp_path)
    registry = Registry()
    launch_code_analyzer_step(registry, context, workspace, detached=True)
    registry.overrides = override
    with pytest.raises(RuntimeRegistryError, match='no valid'):
        launch_code_analyzer_step(registry, context, workspace, detached=True)
    assert registry.stops == ['child-2'] and 'child-1' in registry.contexts


def test_readiness_checks_exact_loopback_child_and_repository(tmp_path, monkeypatch):
    context, workspace = scope(tmp_path)
    registry = Registry()
    launch_code_analyzer_step(registry, context, workspace, detached=True)
    calls = []
    class Connection:
        ready = False
        root = str(context.project_root)
        def __init__(self, host, port, timeout):
            calls.append((host, port, timeout))
        def request(self, method, path):
            assert (method, path) == ('GET', '/api/repository/current')
            if not self.ready: raise ConnectionRefusedError()
        def getresponse(self):
            return SimpleNamespace(status=200, read=lambda: json.dumps({'project_root': self.root}).encode())
        def close(self): pass
    monkeypatch.setattr('pah.code_analysis_launch.HTTPConnection', Connection)
    assert not code_analyzer_readiness(registry, 'child-1')['ready']
    Connection.ready = True
    assert code_analyzer_readiness(registry, 'child-1') == {'ready': True, 'module_instance_id': 'child-1', 'url': 'http://127.0.0.1:12345/'}
    assert all(x[:2] == ('127.0.0.1', 12345) for x in calls)
    Connection.root = '/unrelated'
    with pytest.raises(RuntimeRegistryError, match='different repository'):
        code_analyzer_readiness(registry, 'child-1')
    with pytest.raises(ModuleInstanceNotFound):
        code_analyzer_readiness(registry, 'other')


def test_route_wiring():
    source = (Path(__file__).resolve().parents[1] / 'pah/app.py').read_text()
    route = source.split('def orchestration_code_analysis_step_launch(step_id: str):', 1)[1].split('def quality_impact_workspace_key', 1)[0]
    assert 'require_enabled_module(module_id)' in route
    assert 'launch_code_analyzer_step(' in route
    assert 'runtime_registry.launch(' in route  # other workflow steps unchanged
    assert 'code_analyzer_readiness(runtime_registry, module_instance_id)' in source


def test_managed_process_readiness_with_real_local_child(tmp_path):
    import sys
    import time
    from pah.instance_runtime import InstanceRuntime
    from pah.runtime import RuntimeRegistry

    root = tmp_path / 'repo'; root.mkdir()
    runtime = InstanceRuntime(state_dir=tmp_path / 'state', instance_id='host')
    # A synthetic local child exposes precisely the existing Code Analyzer
    # repository status contract, without Flask or any outside service.
    code = '''import json, os
from http.server import HTTPServer, BaseHTTPRequestHandler
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        assert self.path == '/api/repository/current'
        data = json.dumps({'project_root': os.environ['PAH_HOST_PROJECT_ID']}).encode()
        self.send_response(200); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
HTTPServer(('127.0.0.1', int(os.environ['PAH_MODULE_PORT'])), Handler).serve_forever()
'''
    class Adapter:
        module_id = 'code_analyzer'
        def process_launch_spec(self, *, context):
            return {'command': [sys.executable, '-c', code], 'requested_port': 0, 'ui_path': '/'}
    registry = RuntimeRegistry([Adapter()], instance_runtime=runtime, policy_root=tmp_path)
    context = ModuleContext(project_root=root, resources={'repository': root}, workspace_id='alpha',
                            runtime={'instance_id': 'host'}).for_module('code_analyzer')
    workspace = {'id': 'alpha', 'projects': [{'id': 'selected', 'path': str(root), 'available': True}]}
    try:
        launch = launch_code_analyzer_step(registry, context, workspace, detached=True)
        identity = launch.metadata['module_instance_id']
        # This is a test deadline, not an application processing limit.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if code_analyzer_readiness(registry, identity)['ready']:
                break
            time.sleep(0.03)
        else:
            pytest.fail('Synthetic local child did not become ready')
        assert registry.instance_context(identity).workspace_project_id == 'selected'
        assert registry.stop_process(identity)
        with pytest.raises(ModuleInstanceNotFound):
            code_analyzer_readiness(registry, identity)
    finally:
        registry.shutdown_all()
        runtime.stop()


def test_generic_module_route_uses_same_scoped_launch_contract():
    # Flask-free route wiring check; the helper's real managed-child and
    # repository validation tests above exercise both execution modes.
    source = (Path(__file__).resolve().parents[1] / 'pah/app.py').read_text()
    route = source.split('def orchestration_module_launch(module_id: str):', 1)[1].split('def orchestration_module_shutdown', 1)[0]
    assert 'require_enabled_module(module_id)' in route
    assert 'launch_code_analyzer_step(' in route
    assert 'workspaces.workspace_snapshot(context.workspace_id)' in route
    assert 'set(payload) - {"detached"}' in route
    assert 'runtime_registry.launch(' in route  # other modules unchanged
