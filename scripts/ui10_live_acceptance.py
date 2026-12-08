#!/usr/bin/env python3
"""UI-10B: explicitly local, nondestructive-by-default live PAH acceptance.

Run only against a running PAH instance bound to loopback. No external services,
remote redirects, repository access, child-process launches or job cancellation.
The optional session exercise leaves its deliberate archival receipt in PAH.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, OpenerDirector, ProxyHandler, Request, build_opener


class CheckError(Exception):
    pass


class _RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LocalPAH:
    """Loopback-only transport. Does not honor proxy environment or redirects."""

    def __init__(self, base_url: str, timeout: float = 12):
        url = urlsplit(base_url)
        if (url.scheme != 'http' or url.hostname not in {'localhost', '127.0.0.1', '::1'}
                or url.username or url.password or url.query or url.fragment or url.path not in ('', '/')):
            raise ValueError('Base URL must be an HTTP loopback origin, e.g. http://127.0.0.1:58477')
        try:
            port = url.port
        except ValueError as exc:
            raise ValueError('Invalid loopback port') from exc
        if port is None:
            raise ValueError('An explicit PAH port is required')
        # Resolve the 'localhost' alias to a literal loopback address so no
        # hosts-file/DNS alias can redirect requests to another machine.
        host = '127.0.0.1' if url.hostname == 'localhost' else url.hostname
        self.base_url = f'http://[{host}]:{port}' if ':' in host else f'http://{host}:{port}'
        self.timeout = timeout
        self.opener: OpenerDirector = build_opener(ProxyHandler({}), _RejectRedirects())

    def request(self, path: str, *, method: str = 'GET', payload: dict | None = None) -> tuple[int, str]:
        if not path.startswith('/') or path.startswith('//'):
            raise ValueError('Only absolute local PAH API paths are supported')
        data = None if payload is None else json.dumps(payload).encode('utf-8')
        headers = {'Accept': 'application/json, text/html'}
        if data is not None:
            headers['Content-Type'] = 'application/json'
            headers['Origin'] = self.base_url
        req = Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=self.timeout) as response:
                return response.status, response.read().decode('utf-8', errors='replace')
        except HTTPError as exc:
            raise CheckError(f'HTTP {exc.code} for {path}') from exc
        except (OSError, URLError, TimeoutError) as exc:
            raise CheckError(f'Cannot reach local PAH at {path} ({type(exc).__name__})') from exc

    def get_html(self, path: str, *markers: str) -> str:
        code, body = self.request(path)
        if code != 200 or any(marker not in body for marker in markers):
            raise CheckError(f'Expected page content missing at {path}')
        return body

    def json(self, path: str, *, method: str = 'GET', payload: dict | None = None,
             status: int = 200) -> dict:
        code, body = self.request(path, method=method, payload=payload)
        if code != status:
            raise CheckError(f'Expected HTTP {status}, got {code} at {path}')
        try:
            result = json.loads(body)
        except ValueError as exc:
            raise CheckError(f'Non-JSON response at {path}') from exc
        if not isinstance(result, dict) or result.get('ok') is not True:
            raise CheckError(f'Unsuccessful PAH response at {path}')
        return result


def _check(condition: bool, reason: str):
    if not condition:
        raise CheckError(reason)


def _identifier(value) -> str:
    if not isinstance(value, str) or not value:
        raise CheckError('Workspace identifier must be a nonempty string')
    return quote(value, safe='')


class Acceptance:
    def __init__(self, client: LocalPAH):
        self.client = client
        self.results: list[dict] = []

    def run(self, name: str, action):
        try:
            summary = action() or ''
        except (CheckError, ValueError, KeyError, TypeError) as exc:
            self.results.append({'name': name, 'status': 'FAIL', 'detail': str(exc)})
            return None
        if isinstance(summary, dict):
            # Never echo raw API snapshots: they may include private roots,
            # local paths, environment settings and instance identities.
            metrics = ('instances', 'jobs', 'artifacts', 'sessions')
            detail = ', '.join(f'{key}={summary[key]}' for key in metrics if key in summary)
            detail = detail or 'Response contract passed'
        else:
            detail = str(summary)
        self.results.append({'name': name, 'status': 'PASS', 'detail': detail})
        return summary

    def report(self) -> dict:
        return {
            'schema': 'pah.ui10b-live-acceptance@1',
            'created_at': datetime.now(timezone.utc).isoformat(),
            'base': 'local PAH loopback',
            'checks': self.results,
            'passed': sum(r['status'] == 'PASS' for r in self.results),
            'failed': sum(r['status'] == 'FAIL' for r in self.results),
            'scope': 'observed running PAH; no scientific-module execution or crash/restart proof',
        }


def _workspace_observation(client: LocalPAH, workspace_id: str) -> dict:
    uri = f'/api/research-workspaces/{_identifier(workspace_id)}'
    detail = client.json(uri)
    _check(detail.get('workspace', {}).get('id') == workspace_id, 'Workspace-detail identity mismatch')
    host_id = detail.get('host_instance_id')
    _check(isinstance(host_id, str) and bool(host_id), 'Missing PAH host identity')
    client.get_html(f'/workspaces/{_identifier(workspace_id)}', 'workspaceSessionPanel', 'workspaceArtifactsPanel')

    activity = client.json(uri + '/instance-activity')
    _check(activity.get('workspace_id') == workspace_id, 'Activity workspace mismatch')
    _check(activity.get('host_instance_id') == host_id, 'Activity host mismatch')
    instances = activity.get('instances')
    _check(isinstance(instances, list), 'Activity instance list missing')
    _check(activity.get('instance_count') == len(instances), 'Activity instance count inconsistent')
    ids = set()
    for item in instances:
        identity = item.get('module_instance_id')
        _check(isinstance(identity, str) and bool(identity), 'Invalid instance identity in activity')
        _check(identity not in ids, 'Duplicate instance identity in activity')
        ids.add(identity)
        jobs = item.get('jobs') or []
        _check(isinstance(jobs, list), 'Invalid instance job data')
        for job in jobs:
            _check(job.get('activity_group') in {'reported_active', 'recorded_other'}, 'Invalid activity group')
            if job.get('state') == 'unknown':
                _check(job.get('activity_group') != 'reported_active', 'Unknown job presented as active')

    publications = client.json(uri + '/published-artifacts')
    _check(publications.get('workspace_id') == workspace_id, 'Artifact workspace mismatch')
    _check(publications.get('host_instance_id') == host_id, 'Artifact host mismatch')
    _check(publications.get('count') == len(publications.get('artifacts', [])), 'Artifact count inconsistent')

    history = client.json(uri + '/sessions')
    _check(history.get('workspace_id') == workspace_id, 'Session history workspace mismatch')
    _check(history.get('count') == len(history.get('sessions', [])), 'Session history count inconsistent')
    for session in history['sessions']:
        _check(session.get('workspace_id') == workspace_id, 'Cross-workspace session in history')
        if session.get('state') == 'open':
            _check(session.get('unconfirmed_open') is True, 'Open session incorrectly treated as confirmed closed')

    return {'host_id': host_id, 'instance_ids': ids,
            'instances': len(instances), 'jobs': activity.get('job_count', 0),
            'artifacts': publications['count'], 'sessions': history['count']}


def _exercise_session(client: LocalPAH, workspace_id: str) -> str:
    """Explicit opt-in: persists one real session receipt, never launches jobs."""
    uri = f'/api/research-workspaces/{_identifier(workspace_id)}/sessions'
    opened = client.json(uri, method='POST', payload={}, status=201).get('session')
    _check(isinstance(opened, dict) and opened.get('state') == 'open', 'Session creation did not report open')
    session_id = opened.get('session_id')
    _check(isinstance(session_id, str) and bool(session_id), 'Session creation did not provide identity')
    # A failed close leaves an unconfirmed open record. Report this explicitly;
    # never silently retry with a different cancellation/closure policy.
    closed = client.json(uri + '/' + quote(session_id, safe='') + '/close',
                         method='POST', payload={'policy': 'keep_background'}).get('session')
    _check(isinstance(closed, dict) and closed.get('session_id') == session_id
           and closed.get('state') == 'closed'
           and closed.get('closure_policy') == 'keep_background', 'Session did not archive correctly')
    history = client.json(uri)
    _check(any(row.get('session_id') == session_id and row.get('state') == 'closed'
               for row in history.get('sessions', [])), 'Closed session missing from persistent history')
    return 'One session created/closed; receipt retained, jobs untouched'


def _job_monitor(client: LocalPAH) -> str:
    jobs = client.json('/api/jobs')
    sources = jobs.get('sources')
    _check(isinstance(sources, list), 'Job Monitor did not supply source list')
    count = 0
    unknown = 0
    for source in sources:
        rows = source.get('jobs', [])
        _check(isinstance(rows, list), 'Invalid Job Monitor source')
        count += len(rows)
        unknown += sum(job.get('state') == 'unknown' for job in rows if isinstance(job, dict))
    _check(jobs.get('job_count') == count, 'Job Monitor count differs from source records')
    return f'{len(sources)} sources, {count} host-wide jobs, {unknown} unknown outcomes (historical, not active)'


def _browser_check(client: LocalPAH) -> str:
    """Live Chromium smoke, intercepting every request: same-origin GET only."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise CheckError('Playwright unavailable locally; omit --browser') from exc
    import shutil
    binary = next((shutil.which(x) for x in ('chromium', 'chromium-browser', 'google-chrome')
                   if shutil.which(x)), None)
    if binary is None:
        raise CheckError('Chromium unavailable locally; omit --browser')
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=binary, headless=True, args=['--no-sandbox'])
        try:
            page = browser.new_page()
            def restrict(route):
                request_url = urlsplit(route.request.url)
                if (route.request.method != 'GET' or
                        request_url.scheme != 'http' or
                        f'{request_url.scheme}://{request_url.netloc}' != client.base_url):
                    route.abort()
                else:
                    route.continue_()
            page.route('**/*', restrict)
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(client.base_url + '/', wait_until='domcontentloaded')
            page.locator('#pahWelcome').wait_for()
            _check(page.locator('#pahWelcome').evaluate("e=>e.matches(':modal')"), 'Welcome did not open as a modal')
            _check(page.locator('.welcome-shell').get_attribute('inert') is not None,
                   'Welcome left background interactive')
            page.goto(client.base_url + '/launcher', wait_until='domcontentloaded')
            page.locator('#launcherWorkspaces').wait_for()
            page.goto(client.base_url + '/host', wait_until='domcontentloaded')
            page.locator('#toolsEnvironment').wait_for()
            _check(page.locator('#pahEnvironmentDialog').count() == 1, 'Environment dialog absent')
            _check(page.locator('#toolsJobMonitor').count() == 1, 'Job Monitor missing from Tools')
            _check(page.locator('#pahActiveWorkspaceName').count() == 1, 'Read-only context missing')
            page.locator('#toolsMenuToggle').click()
            page.locator('#toolsEnvironment').click()
            _check(page.locator('#pahEnvironmentDialog').evaluate('e => e.open'),
                   'Tools → Environment did not open the actual dialog')
            for moved_id in ('researchWorkspaceSelect', 'workspaceLauncherButton',
                             'workspaceNewButton', 'workspaceResourcesButton', 'workspacePath',
                             'openWorkspace', 'recentWorkspaces', 'moduleInstancesToggle'):
                _check(page.locator('#pahEnvironmentDialog #' + moved_id).count() == 1,
                       'Relocated Environment control missing: ' + moved_id)
            page.locator('#pahEnvironmentClose').click()
            page.locator('#toolsMenuToggle').click()
            page.locator('#toolsJobMonitor').click()
            _check(page.locator('#jobMonitorDrawer').is_visible(),
                   'Tools → Job Monitor did not open')
            # Do not click anything that could launch a process or select a workspace.
            _check(not errors, 'Live JavaScript raised an error: ' + '; '.join(errors[:2]))
            return 'Welcome, launcher, Environment dialog and Job Monitor opened in local Chromium'
        finally:
            browser.close()


def accept(client: LocalPAH, *, workspace_id: str | None = None, second_workspace_id: str | None = None,
           exercise_session: bool = False, include_jobs: bool = False,
           browser: bool = False) -> dict:
    gate = Acceptance(client)
    welcome = gate.run('Welcome route', lambda: (client.get_html('/', 'id="pahWelcome"', 'Create New Workspace',
                                                                    'Load Existing Workspace', 'Create PAH Handoff Package') and 'chooser present'))
    if welcome is None:
        # A down host should not require five more HTTP timeout periods.
        return gate.report()
    gate.run('Launcher route', lambda: (client.get_html('/launcher', 'id="launcherWorkspaces"') and 'launcher present'))
    gate.run('Host Environment route', lambda: (client.get_html('/host', 'id="pahEnvironmentDialog"',
                                                               'id="toolsJobMonitor"', 'id="pahActiveWorkspaceName"') and 'Environment present'))
    baseline = gate.run('Active workspace baseline', lambda: client.json('/api/workspace'))
    catalog = gate.run('Workspace catalog', lambda: client.json('/api/research-workspaces'))
    launcher = gate.run('Launcher API', lambda: client.json('/api/launcher'))
    if isinstance(catalog, dict) and isinstance(launcher, dict):
        def match_catalog():
            ids = {r['id'] for r in catalog.get('workspaces', [])}
            launch_ids = {r['id'] for r in launcher.get('workspaces', [])}
            _check(ids == launch_ids, 'Launcher and catalog list different workspaces')
            return f'{len(ids)} workspace(s) listed consistently'
        gate.run('Launcher/catalog identity', match_catalog)
    if isinstance(catalog, dict):
        available = [row['id'] for row in catalog.get('workspaces', []) if isinstance(row, dict) and row.get('id')]
        selected = workspace_id or (available[0] if available else None)
        other = second_workspace_id or (next((item for item in available if item != selected), None))
        if selected:
            one = gate.run('Workspace A scoped routes', lambda: _workspace_observation(client, selected))
            if other and other != selected:
                two = gate.run('Workspace B scoped routes', lambda: _workspace_observation(client, other))
                if isinstance(one, dict) and isinstance(two, dict):
                    def isolate():
                        _check(one['host_id'] == two['host_id'], 'Compared responses came from different PAH hosts')
                        _check(one['instance_ids'].isdisjoint(two['instance_ids']),
                               'Same live module instance attributed to two different workspaces')
                        return 'No instance identity shared across inspected workspace scopes'
                    gate.run('Workspace instance isolation', isolate)
            if exercise_session:
                gate.run('Opt-in durable session round trip', lambda: _exercise_session(client, selected))
        elif exercise_session:
            gate.run('Opt-in durable session round trip', lambda: (_ for _ in ()).throw(
                CheckError('No workspace available; this script will not create one implicitly')))
    if include_jobs:
        gate.run('Host-wide Job Monitor integrity', lambda: _job_monitor(client))
    if browser:
        gate.run('Live Chromium navigation', lambda: _browser_check(client))
    if baseline is not None:
        def not_retargeted():
            final = client.json('/api/workspace')
            _check(final.get('workspace_id') == baseline.get('workspace_id')
                   and final.get('root') == baseline.get('root'),
                   'Active global host workspace/root changed during acceptance')
            return 'Global active workspace and repository root unchanged'
        gate.run('No global workspace retargeting', not_retargeted)
    return gate.report()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', required=True, help='Live PAH HTTP loopback URL with explicit port')
    parser.add_argument('--workspace-id', help='Existing workspace for scoped GET checks')
    parser.add_argument('--second-workspace-id', help='Optional distinct workspace for isolation checks')
    parser.add_argument('--exercise-session', action='store_true',
                        help='OPT-IN: creates and archives one test session, leaving a durable receipt')
    parser.add_argument('--include-jobs', action='store_true', help='Read and summarize global Job Monitor records')
    parser.add_argument('--browser', action='store_true', help='Live local Chromium smoke with GET-only request guard')
    parser.add_argument('--report', type=Path, help='Optional local JSON report; fails if file exists')
    parser.add_argument('--timeout', type=float, default=12)
    args = parser.parse_args(argv)
    try:
        if args.timeout <= 0:
            raise ValueError('Timeout must be positive')
        client = LocalPAH(args.base_url, args.timeout)
        report = accept(client, workspace_id=args.workspace_id,
                        second_workspace_id=args.second_workspace_id,
                        exercise_session=args.exercise_session,
                        include_jobs=args.include_jobs, browser=args.browser)
        for result in report['checks']:
            print(f"{result['status']:4}  {result['name']}: {result['detail']}")
        print(f"UI-10B acceptance: {report['passed']} passed, {report['failed']} failed")
        if args.report:
            path = args.report.expanduser().resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(report, stream, indent=2)
                stream.write('\n')
            print('Saved private local acceptance report:', path)
        return 0 if not report['failed'] else 1
    except (ValueError, OSError) as exc:
        print('UI-10B cannot run:', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
