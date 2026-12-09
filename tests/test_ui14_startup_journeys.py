"""Atomic startup configuration, with no project or process mutation."""
from pathlib import Path

import pytest

from pah.core.workspace import WorkspaceError, WorkspaceManager


def test_initial_projects_commit_together_without_changing_active_context(tmp_path):
    manager = WorkspaceManager(tmp_path / 'state')
    root = tmp_path / 'source'
    root.mkdir()
    (root / 'one').mkdir(); (root / 'two').mkdir()
    manager.register_root('local', path=root)
    manager.create_workspace('Existing', activate=True)
    initial = manager.create_workspace('Research', enabled_modules=['ml_lab'], projects=[
        {'name':'One', 'root_id':'local', 'relative_path':'one'},
        {'name':'Two', 'root_id':'local', 'relative_path':'two'},
    ])
    assert initial['enabled_modules'] == ['ml_lab']
    assert initial['resources'] == {}
    assert [p['id'] for p in initial['projects']] == ['one', 'two']
    assert all(p['available'] for p in initial['projects'])
    assert manager.active_workspace_id == 'existing'
    assert not (root / '.git').exists()
    assert WorkspaceManager(tmp_path / 'state').projects('research') == initial['projects']


@pytest.mark.parametrize('invalid', [
    {'name':'Invalid', 'root_id':'missing'},
    {'name':'Invalid', 'root_id':'local', 'relative_path':'missing'},
    {'name':'Invalid', 'root_id':'local', 'relative_path':'../escape'},
    {'name':'Invalid', 'root_id':'local', 'relative_path':'escape'},
    {'name':'Different', 'root_id':'alias'},
    {'name':'First', 'root_id':'local', 'relative_path':'other'},
    {'name':'', 'root_id':'local'},
    'not an object',
])
def test_invalid_initial_project_leaves_catalog_unchanged(tmp_path, invalid):
    manager = WorkspaceManager(tmp_path / 'state')
    root = tmp_path / 'source'; root.mkdir(); (root / 'other').mkdir()
    outside = tmp_path / 'outside'; outside.mkdir(); (root / 'escape').symlink_to(outside, target_is_directory=True)
    manager.register_root('local', path=root)
    manager.register_root('alias', path=root)
    manager.create_workspace('Existing', activate=True)
    before = manager.state_file.read_bytes()
    with pytest.raises(WorkspaceError):
        manager.create_workspace('Invalid', projects=[{'name':'First', 'root_id':'local'}, invalid])
    assert manager.state_file.read_bytes() == before
    assert manager.active_workspace_id == 'existing'
    assert manager.workspace_snapshot('invalid') == {}


def test_initialization_route_projects_and_legacy_blank_flow(tmp_path):
    pytest.importorskip('flask')
    from pah import create_app
    app = create_app(state_dir=tmp_path / 'state')
    app.config.update(TESTING=True)
    root = tmp_path / 'source'; root.mkdir(); (root / 'one').mkdir(); (root / 'two').mkdir()
    with app.test_client() as client:
        assert client.put('/api/shared-roots/local', json={'path':str(root)}).status_code == 200
        client.post('/api/research-workspaces', json={'name':'Existing','activate':True})
        config = client.get('/api/research-workspaces/initialization').get_json()
        assert not any(x['module_id'] in ('pah_shared','pah-shared','pahshared') for x in config['modules'])
        request = {'name':'Research','activate':False,'enabled_modules':[], 'projects':[
            {'name':'One','root_id':'local','relative_path':'one'},
            {'name':'Two','root_id':'local','relative_path':'two'},
        ]}
        response = client.post('/api/research-workspaces/initialize', json=request)
        assert response.status_code == 200
        assert len(response.get_json()['workspace']['projects']) == 2
        assert client.get('/api/workspace').get_json()['workspace_id'] == 'existing'
        request['name'] = 'Invalid'
        request['projects'][1]['relative_path'] = 'missing'
        assert client.post('/api/research-workspaces/initialize', json=request).status_code == 400
        assert client.get('/api/research-workspaces/invalid').status_code == 404
        assert client.post('/api/research-workspaces/initialize', json={'name':'Bad','enabled_modules':['pah_shared']}).status_code == 400
        assert not (root / '.git').exists()
