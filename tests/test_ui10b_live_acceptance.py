"""UI-10B live acceptance runner: local-only transport, lifecycle and scope."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading
from urllib.error import HTTPError

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from ui10_live_acceptance import LocalPAH, accept, main


@pytest.fixture
def local_host():
    calls = []
    sessions = {'a': [], 'b': []}
    workspaces = [{'id': 'a', 'name': 'A'}, {'id': 'b', 'name': 'B'}]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_result(self, content, code=200):
            is_json = isinstance(content, dict)
            data = json.dumps(content).encode() if is_json else content.encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json' if is_json else 'text/html')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            calls.append(('GET', self.path))
            path = self.path
            if path == '/redirect':
                self.send_response(302)
                self.send_header('Location', 'http://example.com/')
                self.end_headers()
                return
            pages = {'/': '<dialog id="pahWelcome">Create New Workspace Load Existing Workspace Create PAH Handoff Package</dialog>',
                     '/launcher': '<div id="launcherWorkspaces"></div>',
                     '/host': '<dialog id="pahEnvironmentDialog"></dialog><div id="toolsJobMonitor"></div><div id="pahActiveWorkspaceName"></div>'}
            if path in pages:
                self.send_result(pages[path])
            elif path == '/api/workspace':
                self.send_result({'ok': True, 'workspace_id': 'a', 'root': None})
            elif path == '/api/research-workspaces':
                self.send_result({'ok': True, 'workspaces': workspaces})
            elif path == '/api/launcher':
                self.send_result({'ok': True, 'workspaces': workspaces})
            elif path == '/api/jobs':
                self.send_result({'ok': True, 'sources': [{'owner': 'module', 'jobs': [
                    {'job_id': 'old', 'state': 'unknown'}, {'job_id': 'new', 'state': 'running'}]}], 'job_count': 2})
            elif path.startswith('/workspaces/'):
                self.send_result('<div id="workspaceSessionPanel"></div><div id="workspaceArtifactsPanel"></div>')
            elif path.startswith('/api/research-workspaces/'):
                parts = path.split('/')
                workspace = parts[3]
                if workspace not in sessions:
                    self.send_result({'ok': False}, 404)
                    return
                if len(parts) == 4:
                    self.send_result({'ok': True, 'workspace': {'id': workspace}, 'host_instance_id': 'host-a'})
                elif parts[4] == 'instance-activity':
                    self.send_result({'ok': True, 'workspace_id': workspace, 'host_instance_id': 'host-a',
                                      'instance_count': 1, 'job_count': 1,
                                      'instances': [{'module_instance_id': workspace + '-1', 'jobs': [
                                          {'job_id': 'old', 'state': 'unknown', 'activity_group': 'recorded_other'}]}]})
                elif parts[4] == 'published-artifacts':
                    self.send_result({'ok': True, 'workspace_id': workspace, 'host_instance_id': 'host-a',
                                      'count': 1, 'artifacts': [{'artifact_id': workspace + '-artifact'}]})
                elif parts[4] == 'sessions':
                    self.send_result({'ok': True, 'workspace_id': workspace, 'count': len(sessions[workspace]),
                                      'sessions': sessions[workspace]})
                else:
                    self.send_result({'ok': False}, 404)
            else:
                self.send_result({'ok': False}, 404)

        def do_POST(self):
            calls.append(('POST', self.path))
            length = int(self.headers.get('Content-Length', '0'))
            payload = json.loads(self.rfile.read(length))
            parts = self.path.split('/')
            workspace = parts[3]
            if workspace not in sessions or parts[4] != 'sessions':
                self.send_result({'ok': False}, 404)
                return
            if len(parts) == 5:
                if payload != {}:
                    self.send_result({'ok': False}, 400)
                    return
                record = {'workspace_id': workspace, 'session_id': 'a' * 32,
                          'state': 'open', 'unconfirmed_open': True}
                sessions[workspace].append(record)
                self.send_result({'ok': True, 'session': record}, 201)
            elif len(parts) == 7 and parts[6] == 'close' and payload == {'policy': 'keep_background'}:
                record = next(item for item in sessions[workspace] if item['session_id'] == parts[5])
                record.update(state='closed', closure_policy='keep_background', unconfirmed_open=False)
                self.send_result({'ok': True, 'session': record})
            else:
                self.send_result({'ok': False}, 409)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', calls, sessions
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


@pytest.mark.parametrize('url', [
    'https://127.0.0.1:1234', 'http://example.com:1234',
    'http://localhost:1234/foreign', 'http://127.0.0.1:1234?x=y',
    'http://user:pass@127.0.0.1:1234', 'http://127.0.0.1',
    'http://0.0.0.0:1234', 'http://127.1:1234',
])
def test_rejects_non_loopback_or_non_origin_urls(url):
    with pytest.raises(ValueError):
        LocalPAH(url)


def test_rejects_redirects_instead_of_contacting_another_host(local_host):
    url, calls, _ = local_host
    with pytest.raises(Exception, match='HTTP 302'):
        LocalPAH(url).request('/redirect')
    assert calls == [('GET', '/redirect')]


def test_default_live_probe_is_read_only_and_workspace_scoped(local_host):
    url, calls, sessions = local_host
    report = accept(LocalPAH(url))
    assert report['failed'] == 0, report['checks']
    assert report['passed'] >= 10
    assert all(method == 'GET' for method, _ in calls)
    assert sessions == {'a': [], 'b': []}
    assert any(row['name'] == 'Workspace instance isolation' and row['status'] == 'PASS'
               for row in report['checks'])


def test_opt_in_session_round_trip_and_unknown_jobs_remain_unresolved(local_host):
    url, calls, sessions = local_host
    report = accept(LocalPAH(url), workspace_id='a', second_workspace_id='b',
                    exercise_session=True, include_jobs=True)
    assert report['failed'] == 0, report['checks']
    assert [path for method, path in calls if method == 'POST'] == [
        '/api/research-workspaces/a/sessions',
        '/api/research-workspaces/a/sessions/' + 'a' * 32 + '/close',
    ]
    assert sessions['a'][0]['state'] == 'closed'
    assert sessions['b'] == []
    assert any('2 host-wide jobs, 1 unknown outcomes' in item['detail'] for item in report['checks'])


def test_cli_reports_and_refuses_to_overwrite_private_report(local_host, tmp_path):
    url, calls, _ = local_host
    report = tmp_path / 'ui10b.json'
    assert main(['--base-url', url, '--report', str(report)]) == 0
    assert report.stat().st_mode & 0o777 == 0o600
    data = json.loads(report.read_text())
    assert data['failed'] == 0
    assert main(['--base-url', url, '--report', str(report)]) == 2
    assert data == json.loads(report.read_text())
    assert not any(method == 'POST' for method, _ in calls)
