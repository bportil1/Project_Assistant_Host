import json
import sys
import time
from pathlib import Path

import pytest

from pah.core.workspace import WorkspaceManager, WorkspaceError
from pah.workspace_launch import project_launch_context
from pah.instance_runtime import InstanceRuntime
from pah.runtime import RuntimeRegistry, ModuleInstanceConflict
from pah.workspace_activity import instance_activity_for_workspace


def setup_projects(tmp_path):
    manager = WorkspaceManager(tmp_path / 'catalog')
    root = tmp_path / 'projects'; root.mkdir()
    for name in ('one', 'two', 'other'):
        (root / name).mkdir()
    manager.register_root('local', path=root)
    manager.create_workspace('Active', activate=True, projects=[{'name':'Other','root_id':'local','relative_path':'other'}])
    manager.create_workspace('Target', enabled_modules=['ml_lab'], projects=[
        {'name':'One','root_id':'local','relative_path':'one'},
        {'name':'Two','root_id':'local','relative_path':'two'}])
    return manager, root


def test_context_does_not_inherit_global_resources(tmp_path):
    manager, root = setup_projects(tmp_path)
    before = manager.state_file.read_bytes()
    snapshot = manager.workspace_snapshot('target')
    snapshot['resources'] = {'repository': {'path':str(root/'other')}, 'outputs': {'path':str(root/'other')}}
    context = project_launch_context(snapshot, 'two', 'ml_lab', runtime={'instance_id':'h'})
    assert context.workspace_id == 'target'
    assert context.workspace_project_id == 'two'
    assert context.project_root == root/'two'
    assert context.host_project_id == str(root/'two')
    assert context.resources == {'repository':root/'two'} and context.results_root is None
    assert manager.active_workspace_id == 'active'
    assert manager.state_file.read_bytes() == before
    assert context.to_dict()['workspace_project_id'] == 'two'


@pytest.mark.parametrize('project,module', [('other','ml_lab'), ('one','pypique'), ('one','pah_shared'), ('one','hsqa_dbn')])
def test_invalid_scope_rejected(tmp_path, project, module):
    manager, _ = setup_projects(tmp_path)
    with pytest.raises(WorkspaceError):
        project_launch_context(manager.workspace_snapshot('target'), project, module, runtime={})


def test_deleted_project_rejected(tmp_path):
    manager, root = setup_projects(tmp_path)
    (root/'two').rmdir()
    with pytest.raises(WorkspaceError):
        project_launch_context(manager.workspace_snapshot('target'), 'two','ml_lab',runtime={})


def test_two_project_instances_keep_exact_binding(tmp_path):
    manager, root = setup_projects(tmp_path)
    runtime = InstanceRuntime(state_dir=tmp_path/'runtime', instance_id='ui17-host')
    class Adapter:
        module_id = 'ml_lab'
        def process_launch_spec(self, *, context):
            return {'command':[sys.executable,'-c',"import os,json,time,pathlib; pathlib.Path('binding.json').write_text(json.dumps({k:os.environ.get(k) for k in ('PAH_WORKSPACE_ID','PAH_WORKSPACE_PROJECT_ID','PAH_HOST_PROJECT_ID')})); time.sleep(25)"], 'requested_port':None}
    registry = RuntimeRegistry([Adapter()], instance_runtime=runtime)
    try:
        contexts = [project_launch_context(manager.workspace_snapshot('target'), p,'ml_lab',runtime={'instance_id':runtime.instance_id}) for p in ('one','two')]
        records = [registry.launch_instance('ml_lab',context=c) for c in contexts]
        ids = [r['module_instance_id'] for r in records]
        assert ids[0] != ids[1]
        for p, identity, record in zip(('one','two'),ids,records):
            route = registry.route_instance(identity)
            assert route['workspace_project_id'] == p and route['workspace_id']=='target'
            assert registry.instance_context(identity).project_root == root/p
            marker = Path(record['metadata']['runtime_dir'])/'binding.json'
            for _ in range(150):
                if marker.exists(): break
                time.sleep(.02)
            assert json.loads(marker.read_text()) == {'PAH_WORKSPACE_ID':'target','PAH_WORKSPACE_PROJECT_ID':p,'PAH_HOST_PROJECT_ID':str(root/p)}
        activity = instance_activity_for_workspace([registry.route_instance(i) for i in ids], {}, workspace_id='target',host_instance_id=runtime.instance_id)
        assert {i['workspace_project_id'] for i in activity['instances']} == {'one','two'}
        with pytest.raises(ModuleInstanceConflict):
            registry.launch_process('ml_lab',[sys.executable,'-c','pass'],context=contexts[0],workspace_project_id='two')
        registry.stop_process(ids[0]); assert registry.route_instance(ids[1])['managed_process']
        assert manager.active_workspace_id == 'active'
    finally:
        registry.shutdown_all(); runtime.stop()


def test_http_launch_identity_only(tmp_path, monkeypatch):
    pytest.importorskip('flask')
    from pah import create_app
    from pah.contracts import ModuleManifest
    app = create_app(state_dir=tmp_path/'state')
    app.config['TESTING'] = True
    registry = app.extensions['pah_runtime_registry']
    app.extensions['pah_module_registry'].register(ModuleManifest('ml_lab','ML Lab'), replace=True)
    calls = []
    monkeypatch.setattr(registry,'can_launch_instance',lambda module: module=='ml_lab')
    def launch(module, *, context):
        calls.append(context)
        return {'module_instance_id':'test-child'}
    monkeypatch.setattr(registry,'launch_instance',launch)
    monkeypatch.setattr(registry,'route_instance',lambda identity:{'module_instance_id':identity,'workspace_id':'target','workspace_project_id':'one','module_id':'ml_lab'})
    root=tmp_path/'source'; root.mkdir()
    try:
        with app.test_client() as client:
            assert client.put('/api/shared-roots/local',json={'path':str(root)}).status_code == 200
            assert client.post('/api/research-workspaces',json={'name':'Active','activate':True}).status_code == 200
            assert client.post('/api/research-workspaces/initialize',json={'name':'Target','activate':False,'enabled_modules':['ml_lab'],'projects':[{'name':'One','root_id':'local'}]}).status_code == 200
            url='/api/research-workspaces/target/projects/one/modules/ml_lab/instances'
            assert client.post(url,json={'path':'/other'}).status_code == 400
            assert client.post(url,data='not json',content_type='application/json').status_code == 400
            assert client.post(url.replace('/one/','/other/'),json={}).status_code == 400
            assert not calls
            assert client.post(url,json={}).status_code == 201
            assert len(calls)==1 and calls[0].project_root==root
            assert client.get('/api/research-workspaces').get_json()['active_workspace_id']=='active'
    finally:
        app.extensions['pah_shutdown']()
