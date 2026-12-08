"""UI-08A: clearer job activity without guessing session ownership or outcomes."""
from __future__ import annotations

from pathlib import Path

from pah.workspace_activity import instance_activity_for_workspace


ROOT = Path(__file__).resolve().parents[1]
IDENTITY = 'host-a:pypique:one'


class Reader:
    module_id = 'pypique'
    module_instance_id = IDENTITY

    def snapshot(self):
        return {
            'owner': IDENTITY, 'module_id': self.module_id,
            'module_instance_id': IDENTITY,
            'jobs': [
                {'job_id': 'current', 'owner': IDENTITY, 'state': 'running', 'label': 'Training',
                 'progress': 0.25, 'cpu_seconds': 12.5, 'rss_bytes': 10485760,
                 'pid': 4321, 'started_at': '2026-12-07T12:00:00Z',
                 'updated_at': '2026-12-07T12:01:00Z',
                 'last_output_at': '2026-12-07T12:00:55Z', 'observation_status': 'sampled'},
                {'job_id': 'unresolved', 'owner': IDENTITY, 'state': 'unknown',
                 'reason': 'PID disappeared; outcome unknown', 'progress': float('nan')},
                {'job_id': 'previous', 'owner': IDENTITY, 'state': 'succeeded'},
                {'job_id': 'other-source', 'owner': 'another-instance', 'state': 'running'},
            ],
        }


def route(*, workspace='ws-a', host='host-a'):
    return {'workspace_id': workspace, 'owner_instance_id': host,
            'module_instance_id': IDENTITY, 'module_id': 'pypique',
            'host_project_id': '/projects/a'}


def activity(*, workspace='ws-a', host='host-a'):
    return instance_activity_for_workspace([route()], {IDENTITY: Reader()},
                                           workspace_id=workspace, host_instance_id=host)


def test_activity_is_bounded_to_exact_host_workspace_and_registered_instance():
    data = activity()
    assert data['job_count'] == 3
    assert data['reported_active_count'] == 1
    assert data['recorded_other_count'] == 2
    assert all(job['job_id'] != 'other-source' for job in data['instances'][0]['jobs'])
    assert activity(workspace='ws-b')['instances'] == []
    assert activity(host='host-b')['instances'] == []


def test_unknown_is_unresolved_not_active_and_does_not_invent_liveness():
    data = activity()
    jobs = {j['job_id']: j for j in data['instances'][0]['jobs']}
    assert jobs['current']['activity_group'] == 'reported_active'
    assert jobs['current']['progress'] == .25
    assert jobs['current']['cpu_seconds'] == 12.5
    assert jobs['current']['rss_bytes'] == 10485760
    assert jobs['current']['pid'] == 4321
    assert jobs['current']['last_output_at'] == '2026-12-07T12:00:55Z'
    assert jobs['unresolved']['activity_group'] == 'recorded_other'
    assert jobs['unresolved']['reason'].startswith('PID disappeared')
    assert jobs['unresolved']['progress'] is None
    assert jobs['unresolved']['liveness'] == 'not_reported'
    assert jobs['previous']['activity_group'] == 'recorded_other'
    assert 'session_id' not in jobs['current']
    assert 'project_id' not in jobs['current']


def test_host_wide_monitor_discloses_scope_and_separates_unknown():
    js = (ROOT/'pah/web/static/job-monitor.js').read_text(encoding='utf-8')
    html = (ROOT/'pah/web/templates/index.html').read_text(encoding='utf-8')
    workspace = (ROOT/'pah/web/static/pah-workspace-overview.js').read_text(encoding='utf-8')
    assert "new Set(['queued', 'running', 'paused', 'completing'])" in js
    assert "value === 'unresolved'" in js
    assert 'host-wide' in html.lower()
    assert 'value="unresolved"' in html
    assert 'workspace-recorded-jobs' in workspace
    assert 'reported_active' in workspace


def test_no_implicit_session_archive_cancellation_or_workspace_switching():
    # This safe patch changes read-only presentation, not the unresolved lifecycle policy.
    activity_source = (ROOT/'pah/workspace_activity.py').read_text(encoding='utf-8')
    assert 'activity_semantics' in activity_source
    assert 'session' in activity_source.lower()
    assert not any(word in activity_source for word in ('kill(', 'terminate(', 'os.remove('))
