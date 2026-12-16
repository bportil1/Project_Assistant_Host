"""Workspace Home embedded access must preserve the exact selected project."""
from pathlib import Path
import pytest
from pah.core.workspace import WorkspaceManager, WorkspaceError
from pah.workspace_launch import project_launch_context
from pah.context_scope import WorkspaceContextGuard


def test_host_project_selection_is_ephemeral_and_does_not_inherit_other_resources(tmp_path):
    root = tmp_path / 'projects'; root.mkdir()
    for name in ('old', 'new'): (root / name).mkdir()
    manager = WorkspaceManager(tmp_path / 'state')
    manager.register_root('local', path=root)
    manager.create_workspace('Research', activate=True, enabled_modules=['code_analyzer'], projects=[
        {'name': 'Old', 'root_id': 'local', 'relative_path': 'old'},
        {'name': 'New', 'root_id': 'local', 'relative_path': 'new'}])
    manager.set_resource('research', 'repository', root_id='local', relative_path='old')
    manager.set_resource('research', 'outputs', root_id='local', relative_path='old')
    before = manager.state_file.read_bytes()
    guard = WorkspaceContextGuard('host')
    token = guard.capture(workspace_id='research', project_root=manager.root, resources=manager.effective_resources()).context_token
    context = project_launch_context(manager.workspace_snapshot('research'), 'new', 'code_analyzer', runtime={})
    manager.select_host_project('research', 'new', expected_root=context.project_root)
    assert manager.root == root / 'new'
    assert manager.selected_workspace_project_id == 'new'
    assert manager.resolved_resources() == {'repository': root / 'new'}
    assert manager.snapshot()['workspace_project_id'] == 'new'
    assert manager.workspace_snapshot('research')['resources']['repository']['path'] == str(root / 'old')
    assert manager.state_file.read_bytes() == before
    assert guard.capture(workspace_id='research', project_root=manager.root, resources=manager.effective_resources()).context_token != token
    assert WorkspaceManager(manager.state_dir).root == root / 'old'
    with pytest.raises(WorkspaceError):
        manager.select_host_project('research', 'new', expected_root=root / 'old')
    (root / 'new').rmdir()
    assert manager.root is None and manager.resolved_resources() == {}
    manager.activate('research')
    assert manager.root == root / 'old' and manager.selected_workspace_project_id is None


def test_embedded_route_and_detached_route_are_distinct():
    root = Path(__file__).resolve().parents[1] / 'pah'
    server = (root/'app.py').read_text()
    route = server.split('def workspace_open_embedded_analyzer(',1)[1].split('@app.post(',1)[0]
    assert 'locked_session' in route and 'project_launch_context' in route and 'select_host_project' in route
    assert 'launch_instance(' not in route
    assert '/host?app_focus=code_analyzer' in route
    script = (root/'web/static/pah-workspace-overview.js').read_text()
    assert '/code-analyzer/open' in script and '/instances`' in script
    assert 'data.host_instance_id !== home.dataset.hostId' in script
    host = (root/'web/static/pah.js').read_text()
    assert "await setMode('analysis')" in host
    assert "open_native_analyzer(context.project_root)" in route
    assert "focus.get('project') !== state.selectedWorkspaceProject" in host


def test_http_workspace_embedded_selection(tmp_path, monkeypatch):
    pytest.importorskip('flask')
    from pah import create_app
    from pah.contracts import ModuleManifest
    from pah.full_tools import FullToolManager
    started = []
    def start(self, surface):
        assert surface == "analysis"
        started.append(self._workspace)
        return {"available": True}
    monkeypatch.setattr(FullToolManager, "start", start)
    monkeypatch.setattr(FullToolManager, "analysis_bound_to", lambda self, root: bool(started and started[-1] == root))
    app = create_app(state_dir=tmp_path/'state')
    app.config['TESTING'] = True
    app.extensions['pah_module_registry'].register(ModuleManifest('code_analyzer','Code Analyzer'), replace=True)
    registry = app.extensions['pah_runtime_registry']
    original_get = registry.get
    monkeypatch.setattr(registry, 'get', lambda module: object() if module == 'code_analyzer' else original_get(module))
    monkeypatch.setattr(registry, 'launch_instance', lambda *a, **kw: pytest.fail('No independent process should be launched'))
    root = tmp_path/'source'; root.mkdir()
    try:
        with app.test_client() as client:
            assert client.put('/api/shared-roots/local', json={'path':str(root)}).status_code == 200
            assert client.post('/api/research-workspaces/initialize', json={'name':'Research','activate':True,'enabled_modules':['code_analyzer'],'projects':[{'name':'Project','root_id':'local'}]}).status_code == 200
            session = client.post('/api/research-workspaces/research/sessions',json={}).get_json()['session']['session_id']
            url = '/api/research-workspaces/research/projects/project/code-analyzer/open'
            assert client.post(url,json={}).status_code == 400
            assert client.post(url,json={'session_id':session,'path':'/tmp'}).status_code == 400
            response = client.post(url,json={'session_id':session})
            assert response.status_code == 200, response.get_json()
            assert response.get_json()['url'] == '/host?app_focus=code_analyzer'
            assert started == [root]
            snapshot = client.get('/api/workspace').get_json()
            assert snapshot['root'] == str(root) and snapshot['workspace_project_id'] == 'project'
            assert client.get('/host?app_focus=code_analyzer').status_code == 200
    finally:
        app.extensions['pah_shutdown']()
