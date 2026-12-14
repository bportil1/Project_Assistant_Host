"""End-to-end local source journey, plus read-only live checkpoint contract.

Package execution is simulated in the journey; actual Git operations are not.
The HTTP runner tests use a real loopback server, not a deployed PAH server.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import subprocess
import threading

import pytest

from pah import lifecycle, installation_actions as install, acquisition_actions as acquire, setup_wizard as wizard
from pah.components import ECOSYSTEM
from pah.source_locations import resolve_source
from pah.application_catalog import application_catalog
from test_rel_lc03b_setup_selection import write_source, fake_installer
from test_rel_lc05d_application_catalog import Distribution
from test_rel_lc05d_installation_actions import terminal, submit
from test_setup_force_download import _local_source_remote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from rel_lc05d_acceptance import observe, main, APPLICATIONS
from ui10_live_acceptance import LocalPAH


@pytest.fixture
def clean_host(tmp_path, monkeypatch):
    for key in ECOSYSTEM.components:
        for prefix in ('PAH_SOURCE_', 'PAH_CLONE_URL_', 'PAH_CLONE_BRANCH_'):
            monkeypatch.delenv(prefix + key.upper(), raising=False)
    for name in ('PAH_SHARED_SOURCE', 'PAH_CLONE_DRY_RUN'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('PAH_LOCAL_ONLY', '1')
    monkeypatch.setenv('PIP_NO_INDEX', '1')
    monkeypatch.setenv('GIT_ALLOW_PROTOCOL', 'file')
    return write_source(tmp_path / 'demo' / 'Project_Assistant_Host', 'pah')


def test_core_only_to_ml_profile_failure_restart_retry(clean_host, tmp_path, monkeypatch):
    root = clean_host
    shared_seed = tmp_path / 'shared-origin'; shared_seed.mkdir()
    ml_seed = tmp_path / 'ml-origin'; ml_seed.mkdir()
    shared_remote = _local_source_remote(shared_seed, 'pah_shared')
    ml_remote = _local_source_remote(ml_seed, 'ml_lab')
    for source in (root, shared_remote, ml_remote):
        with (source / 'pyproject.toml').open('a') as stream:
            stream.write('\n[build-system]\nrequires=["setuptools>=68"]\nbuild-backend="setuptools.build_meta"\n')
        if source != root:
            subprocess.run(['git', 'add', 'pyproject.toml'], cwd=source, check=True)
            subprocess.run(['git', 'commit', '-qm', 'build metadata'], cwd=source, check=True)
    python = install._venv_python(root); python.parent.mkdir(parents=True); python.touch()
    (root / '.venv/pyvenv.cfg').write_text('include-system-site-packages = false\n')
    events = []
    fake_installer(monkeypatch, events)
    monkeypatch.setattr(lifecycle, 'ensure_venv', lambda *_: python)
    monkeypatch.setattr(lifecycle, 'doctor_report', lambda *_a, **_kw: {'ok': True, 'shared': {'ok': True}})
    monkeypatch.setattr(lifecycle, 'print_doctor', lambda *_: None)
    # Actual bootstrap and Git publication; only package installation is mocked.
    assert lifecycle.setup(root, shared_remote=str(shared_remote)) == 0
    shared = root.parent / 'PAH_Shared'
    assert (shared / '.git').is_dir() and not (root.parent / 'ML_Lab').exists()
    assert events == ['build', ('shared', shared, ('>=0.4.1,<0.5',)), '.']
    monkeypatch.setattr(wizard, 'shared_infrastructure_snapshot', lambda *_: {'ready': True, 'status': 'ready'})
    installed = []
    monkeypatch.setattr(wizard, 'application_catalog', lambda root, **kw: application_catalog(root, distributions=installed, **kw))
    wizard.save_selection(root, {'profile': 'custom', 'components': ['ml_lab']})
    assert wizard.setup_snapshot(root)['missing_sources'] == ['ml_lab']
    req = {'key': 'ml_lab', 'method': 'git', 'remote': str(ml_remote), 'branch': 'main', 'destination': None, 'path': None}
    plan = acquire.review_acquisition(root, req)
    assert not (root.parent / 'ML_Lab').exists()
    acquire.execute_acquisition(root, {'request': req, 'plan_token': plan['plan_token'], 'allow_network': False})
    ml = root.parent / 'ML_Lab'
    assert (ml / '.git').is_dir() and wizard.setup_snapshot(root)['step'] == 'review_installation'
    # Protect both dirty source and existing user data during installation/retry.
    (shared / 'local-note.txt').write_text('shared local changes')
    (ml / 'local-note.txt').write_text('ML local changes')
    data = root.parent / 'existing-data'; data.mkdir(); (data / 'observations.csv').write_text('x\n1\n')
    request = {'profile': 'custom', 'components': ['ml_lab'], 'mode': 'offline'}
    def fail(root, plan, log):
        log.write_text('controlled install failure\n'); return 1
    monkeypatch.setattr(install, '_install', fail)
    jobs = install.InstallationJobs(); jobs.start(root, submit(root, request)); failed = terminal(jobs)
    assert failed['state'] == 'failed' and failed['restart_required']
    assert wizard.setup_snapshot(root, job=failed, restart_required=jobs.restart_pending())['step'] == 'restart_required'
    with pytest.raises(install.InstallationActionError, match='Restart PAH'):
        jobs.start(root, submit(root, request))
    assert not wizard.setup_snapshot(root)['selected_metadata_and_registration_observed']
    # New process/session equivalent, actual setup selection plus mocked pip calls.
    events.clear()
    def retry(root, plan, log):
        code = lifecycle.setup(root, profile=plan['profile'], components=plan['components'], shared_acquisition=False)
        log.write_text('controlled package boundary\n')
        return code
    monkeypatch.setattr(install, '_install', retry)
    retry_jobs = install.InstallationJobs(); retry_jobs.start(root, submit(root, request)); done = terminal(retry_jobs)
    assert done['state'] == 'completed' and done['restart_required']
    assert events == ['build', ('shared', shared, ('>=0.4.1,<0.5',)), '.', str(ml) + '[ui]']
    assert Path(failed['log']).read_text() == 'controlled install failure\n'
    assert json.loads(Path(done['log']).with_name('result.json').read_text())['state'] == 'completed'
    installed.append(Distribution())
    assert wizard.setup_snapshot(root)['step'] == 'review_installation'  # metadata alone is insufficient
    observed = wizard.setup_snapshot(root, registered=['ml_lab'])
    assert observed['step'] == 'observed_available' and not observed['installation_verified']
    assert (shared / 'local-note.txt').read_text() == 'shared local changes'
    assert (ml / 'local-note.txt').read_text() == 'ML local changes'
    assert (data / 'observations.csv').read_text() == 'x\n1\n'
    assert not (root / 'modules').exists() and not (root.parent / 'pyPIQUE').exists()
    assert resolve_source(root, 'ml_lab').standalone_eligible


@pytest.fixture
def local_http():
    state = {'phase': 'initial', 'bad': None, 'calls': []}
    def responses(path):
        phase, bad = state['phase'], state['bad']
        acquired = phase != 'initial'; installed = phase in ('installed', 'launched')
        source = {'source_kind': 'git' if acquired else 'missing', 'standalone_eligible': acquired}
        modules = [{'module_id': k, 'installed': installed if k == 'ml_lab' else False,
                    'installation_status': 'metadata_present' if installed and k == 'ml_lab' else 'missing',
                    'registered': installed and k == 'ml_lab', 'source_observation': source if k == 'ml_lab' else {},
                    'private_path': '/secret/source'} for k in sorted(APPLICATIONS)] + [{'module_id': 'research_search'}]
        if bad == 'missing_catalog': modules.pop(0)
        if bad == 'unregistered': next(r for r in modules if r['module_id'] == 'ml_lab')['registered'] = False
        setup = {'ok': True, 'schema': 'pah-setup-wizard@1', 'execution_authorized': False, 'installation_verified': False,
                 'shared_ready': installed, 'restart_required': bad == 'restart', 'selection_saved': acquired,
                 'rows': [{'key': k} for k in ('pah','pah_shared','ml_lab')], 'missing_sources': [] if acquired else ['ml_lab'],
                 'step': 'observed_available' if installed else 'review_installation' if acquired else 'select_profile',
                 'selected_metadata_and_registration_observed': installed}
        if path == '/': return '<a href="/setup">Setup</a>'
        if path == '/setup': return 'setupProfile setupSources setupInstallReview'
        if path == '/api/components/applications': return {'ok': True, 'schema': 'pah-application-catalog@1', 'environment': 'running_host', 'restart_required': False, 'modules': modules}
        if path == '/api/setup/status': return setup
        if path == '/api/infrastructure/shared': return {'ok': True, 'shared': {'required': True, 'enforced_by_setup': True, 'ready': installed, 'source_observation': source}}
        if path == '/api/components/installation-status': return {'ok': True, 'schema': 'pah-installation-job@1', 'job': {'state': 'failed'} if bad == 'failed' else None}
        if path == '/api/research-workspaces/ws': return {'ok': True, 'workspace': {'id': 'ws', 'enabled_modules': ['ml_lab'], 'projects': [{'id': 'project', 'available': bad != 'project_unavailable'}]}, 'host_instance_id': 'host'}
        if path == '/api/research-workspaces/ws/instance-activity': return {'ok': True, 'workspace_id': 'ws', 'host_instance_id': 'other' if bad == 'wrong_host' else 'host', 'instances': [{'module_id': 'ml_lab', 'module_instance_id': 'instance', 'workspace_project_id': 'other' if bad == 'wrong_project' else 'project', 'managed_process': True, 'openable': True, 'lifecycle': 'running' if bad != 'stopped' else 'stopped'}]}
        return None
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def do_GET(self):
            state['calls'].append(('GET', self.path))
            if state['bad'] == 'redirect':
                self.send_response(302); self.send_header('Location', 'https://example.invalid/'); self.end_headers(); return
            result = responses(self.path)
            if result is None: self.send_error(404); return
            body = (json.dumps(result) if isinstance(result, dict) else result).encode()
            self.send_response(200); self.end_headers(); self.wfile.write(body)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    try: yield f'http://127.0.0.1:{server.server_port}', state
    finally: server.shutdown(); server.server_close(); thread.join()


@pytest.mark.parametrize('phase', ['initial', 'acquired', 'installed', 'launched'])
def test_live_checkpoints_read_only(local_http, phase):
    url, state = local_http; state['phase'] = phase
    result = observe(LocalPAH(url), phase, workspace='ws', project='project')
    assert result['checkpoint_passed'] and not result['release_accepted'] and result['manual_gates']
    assert all(method == 'GET' for method, _ in state['calls'])
    assert '/secret/source' not in json.dumps(result)


@pytest.mark.parametrize('bad', ['missing_catalog','unregistered','restart','failed','wrong_host','wrong_project','project_unavailable','stopped','redirect'])
def test_invalid_launch_checkpoint_fails(local_http, bad):
    url, state = local_http; state.update(phase='launched', bad=bad)
    assert not observe(LocalPAH(url), 'launched', workspace='ws', project='project')['checkpoint_passed']


def test_cli_exit_and_report(local_http, capsys):
    url, state = local_http
    assert main(['--base-url', url, '--phase', 'initial']) == 0
    assert json.loads(capsys.readouterr().out)['release_accepted'] is False
    assert main(['--base-url', url, '--phase', 'installed']) == 1
    with pytest.raises(SystemExit): main(['--base-url', 'https://example.invalid:443', '--phase', 'initial'])
    with pytest.raises(SystemExit): main(['--base-url', url, '--phase', 'launched'])
