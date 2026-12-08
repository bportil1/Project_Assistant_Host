"""UI-07: no guessed job membership or global workspace retargeting."""
from __future__ import annotations

from pah.workspace_activity import instance_activity_for_workspace


class Reader:
    def __init__(self, identity='host-a:pypique:one', module='pypique', *, fail=False):
        self.module_instance_id = identity
        self.module_id = module
        self.fail = fail

    def snapshot(self):
        if self.fail:
            raise OSError('producer unavailable')
        return {
            'owner': self.module_instance_id, 'module_id': self.module_id,
            'module_instance_id': self.module_instance_id,
            'jobs': [
                {'job_id': 'job-one', 'owner': self.module_instance_id,
                 'label': 'Analyze', 'state': 'running', 'updated_at': '2026-12-07T12:00:00Z'},
                {'job_id': 'job-other', 'owner': 'another-instance', 'state': 'succeeded'},
            ],
        }


def route(workspace='ws-a', host='host-a', identity='host-a:pypique:one', module='pypique'):
    return {
        'workspace_id': workspace, 'owner_instance_id': host,
        'module_id': module, 'module_instance_id': identity,
        'host_project_id': '/project/shared', 'lifecycle': 'running',
        'managed_process': True,
    }


def test_exact_host_workspace_and_instance_reader_only():
    routes = [route(), route(workspace='ws-b', identity='host-a:pypique:two'),
              route(host='host-b', identity='host-b:pypique:three')]
    readers = {
        'host-a:pypique:one': Reader(),
        'host-a:pypique:two': Reader('host-a:pypique:two'),
        'host-b:pypique:three': Reader('host-b:pypique:three'),
        'pypique': Reader('pypique'),  # module-wide source must not be used
    }
    result = instance_activity_for_workspace(routes, readers, workspace_id='ws-a', host_instance_id='host-a')
    assert result['instance_count'] == 1
    assert result['monitored_instances'] == 1
    assert result['job_count'] == 1
    assert result['instances'][0]['jobs'][0]['job_id'] == 'job-one'
    assert result['instances'][0]['host_project_id'] == '/project/shared'
    assert 'project_id' not in result['instances'][0]  # no invented first-class relationship
    assert not any('host-b' in str(x) for x in result['instances'])


def test_no_inference_from_legacy_module_reader_or_shared_project_path():
    routes = [route(identity='host-a:pypique:legacy')]
    result = instance_activity_for_workspace(routes, {'pypique': Reader('pypique')},
                                             workspace_id='ws-a', host_instance_id='host-a')
    assert result['instance_count'] == 1
    assert result['monitored_instances'] == 0
    assert result['job_count'] == 0
    assert result['instances'][0]['monitoring'] == 'not_attached'


def test_failing_or_malformed_reader_is_unavailable_without_partial_ownership():
    routes = [route()]
    for reader in (Reader(fail=True), Reader(module='hsqa_dbn'), None):
        result = instance_activity_for_workspace(routes, {'host-a:pypique:one': reader},
                                                 workspace_id='ws-a', host_instance_id='host-a')
        assert result['job_count'] == 0
        assert result['instances'][0]['monitoring'] != 'attached'


def test_unregistered_instance_not_present_even_if_reader_exists():
    result = instance_activity_for_workspace([], {'host-a:pypique:one': Reader()},
                                             workspace_id='ws-a', host_instance_id='host-a')
    assert result['instances'] == []
    assert result['job_count'] == 0


def test_endpoint_read_only_does_not_switch_workspace(tmp_path):
    import pytest
    pytest.importorskip('flask')
    from pah import create_app
    app = create_app(state_dir=tmp_path / 'state')
    app.config['TESTING'] = True
    with app.test_client() as client:
        client.post('/api/research-workspaces', json={'id': 'ws-a', 'name': 'A', 'activate': True})
        client.post('/api/research-workspaces', json={'id': 'ws-b', 'name': 'B'})
        result = client.get('/api/research-workspaces/ws-b/instance-activity')
        assert result.status_code == 200
        assert result.get_json()['workspace_id'] == 'ws-b'
        assert result.get_json()['instances'] == []
        assert result.headers['Cache-Control'] == 'no-store'
        assert client.get('/api/workspace').get_json()['workspace_id'] == 'ws-a'
        assert client.get('/api/research-workspaces/absent/instance-activity').status_code == 404
