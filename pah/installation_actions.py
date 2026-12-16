"""Reviewed selected managed installation jobs, using the CLI lifecycle owners.

The running host must be restarted after a successful install. Progress is
process state and a local diagnostic log, not a fabricated percentage.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import threading
from uuid import uuid4

from .components import ECOSYSTEM
from .core.file_locking import interprocess_lock
from .lifecycle import LifecycleError, _venv_python, preflight_standalone_sources
from .offline_source_builds import project_metadata, verify_local_requirements
from .installed_verification import sha256
from .setup_wizard import selection_plan
from .installation_profiles import ProfileError


class InstallationActionError(ValueError):
    pass


def review_installation(root: Path, payload: object) -> dict:
    if not isinstance(payload, dict) or payload.get('mode') not in ('offline', 'online'):
        raise InstallationActionError('Select an installation scope and offline or online dependency mode.')
    source_action = payload.get('source_action', 'reconcile')
    if source_action not in ('reconcile', 'acquire', 'update_cached', 'update_refresh'):
        raise InstallationActionError('Unknown managed source action.')
    fields = set(payload) - {'source_action'}
    if fields == {'key', 'mode'} and isinstance(payload['key'], str):
        key = payload['key']
        owner = ECOSYSTEM.components.get(key)
        if not owner or owner.owner_contract != 'archive_metadata' or owner.role not in ('application', 'infrastructure') or not owner.package:
            raise InstallationActionError('Component does not have a managed installation contract.')
        profile = 'core' if key == 'pah_shared' else 'custom'
        components = [] if profile == 'core' else [key]
    elif fields == {'profile', 'components', 'mode'}:
        try:
            selected = selection_plan({k: payload[k] for k in ('profile', 'components')})
        except ProfileError as exc:
            raise InstallationActionError(str(exc)) from exc
        profile = selected['profile']
        components = selected['selected_component_ids'] if profile == 'custom' else []
        key = 'profile:' + profile
    else:
        raise InstallationActionError('Select one application or a declared installation profile.')
    root = root.resolve()
    python = _venv_python(root)
    if not python.is_file() or (root / '.venv').is_symlink() or not (root / '.venv/pyvenv.cfg').is_file():
        raise InstallationActionError('Existing local PAH .venv required; run initial setup first.')
    config = root / '.venv/pyvenv.cfg'
    settings = dict((k.strip().lower(), v.strip().lower()) for k, v in
                    (line.split('=', 1) for line in config.read_text(encoding='utf-8').splitlines() if '=' in line))
    if settings.get('include-system-site-packages') != 'false':
        raise InstallationActionError('Managed installation requires a venv without system site-packages.')
    try:
        selection = preflight_standalone_sources(root, profile=profile, components=components,
                                                 allow_missing=source_action != 'reconcile')
        from .setup_bootstrap import review_selected_acquisitions, review_selected_updates
        acquisitions = (review_selected_acquisitions(root, selection.order)
                        if source_action != 'reconcile' else [])
        pending = {req['key']: acq for req, acq in acquisitions}
        sources = []
        for component_id in selection.order:
            owner = ECOSYSTEM.component(component_id)
            if component_id in pending:
                sources.append({'key': component_id, 'path': pending[component_id]['destination'],
                                'distribution': owner.package.distribution, 'extra': owner.package.default_extra,
                                'metadata_sha256': None, 'action': 'acquire'})
                continue
            path = selection.paths[component_id]
            project, _ = project_metadata(path)
            sources.append({'key': component_id, 'path': str(path), 'distribution': project['name'],
                            'extra': owner.package.default_extra, 'metadata_sha256': sha256(path / 'pyproject.toml'),
                            'source_version': project.get('version')})
        updates = (review_selected_updates(root, [k for k in selection.order if k not in pending],
                                           refresh=source_action == 'update_refresh')
                   if source_action in ('update_cached', 'update_refresh') else [])
    except (LifecycleError, ValueError, OSError, KeyError, RuntimeError) as exc:
        raise InstallationActionError(f'Installation preflight failed: {exc}') from exc
    from .external_policy import external_decision
    decision = external_decision(root, 'dependency_download') if payload['mode'] == 'online' else None
    decisions = [d for d in [decision, *(acq['network_policy'] for _, acq in acquisitions),
                             *(update['network_policy'] for update in updates)] if d is not None]
    blockers = [reason for d in decisions if not d['permitted'] for reason in d['blockers']]
    plan = {'schema': 'pah-installation-review@1', 'key': key, 'mode': payload['mode'],
            'profile': profile, 'components': components, 'sources': sources,
            'source_action': source_action, 'acquisitions': [{'request': req, 'plan': acq} for req, acq in acquisitions],
            'updates': updates, 'network_required': bool(decisions),
            'interpreter': str(python), 'venv_config_sha256': sha256(config), 'interpreter_resolved': str(python.resolve()),
            'network_blocked': bool(blockers), 'network_policy': {'blockers': blockers, 'decisions': decisions} if decisions else None,
            'restart_required': True, 'execution_authorized': False}
    plan['plan_token'] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    return plan


def _environment(plan):
    # Do not inherit pip targets, index credentials, Python path or clone dry-run
    # settings. Preserve source bindings explicitly, and respect existing offline policy.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('PIP_', 'PYTHON', 'PAH_', 'CONDA', 'LD_', 'DYLD_', 'GIT_'))
           and k.upper() not in {'VIRTUAL_ENV', '__PYVENV_LAUNCHER__'}}
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_NO_INPUT='1', PIP_DISABLE_PIP_VERSION_CHECK='1', GIT_ALLOW_PROTOCOL='file')
    if plan['mode'] == 'offline':
        env.update(PAH_LOCAL_ONLY='1', PIP_NO_INDEX='1')
    return env


def _install(root, plan, log):
    cmd = [plan['interpreter'], '-u', '-m', 'pah.lifecycle', '--root', str(root),
           'setup', '--no-shared-acquisition', '--profile', plan['profile']]
    for key in plan['components']:
        cmd.extend(['--component', key])
    if plan['mode'] == 'online':
        from .external_policy import require_external
        require_external(root, 'dependency_download')
    env = _environment(plan)
    with log.open('ab') as stream:
        # Execute the reviewed managed-source actions using the same owners as
        # CLI setup. Do not rediscover external checkouts or reread unreviewed remotes.
        from .setup_bootstrap import execute_selected_acquisitions, execute_selected_updates
        reviewed = [(a['request'], a['plan']) for a in plan['acquisitions']]
        for result in execute_selected_acquisitions(root, reviewed):
            stream.write(f"Acquired {result['component_id']}: {result['destination']}\n".encode()); stream.flush()
        for result in execute_selected_updates(root, plan['updates'], refresh=plan['source_action'] == 'update_refresh'):
            stream.write(f"Updated {result['key']}: {result['new']}\n".encode()); stream.flush()
        # Newly acquired and advanced sources must satisfy the same static
        # validation as already present sources before any pip invocation.
        selection = preflight_standalone_sources(root, profile=plan['profile'], components=plan['components'])
        for key in selection.order:
            project_metadata(selection.paths[key])
        result = subprocess.run(cmd, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                stdout=stream, stderr=subprocess.STDOUT, check=False)
        if result.returncode:
            return result.returncode
        result = subprocess.run([plan['interpreter'], '-I', '-m', 'pip', 'check'], cwd=root, env=env,
                                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT, check=False)
        if result.returncode:
            return result.returncode
        requirements = [source['distribution'] + ('[' + source['extra'] + ']' if source['extra'] else '')
                        for source in plan['sources']]
        verify_local_requirements(plan['interpreter'], requirements, cwd=root)
        stream.write(b'Selected installed dependency closure verified.\n')
        return 0


class InstallationJobs:
    """One installation at a time per host process; cross-process managed lock.

    Status is live in this host process. Local logs and terminal result files
    survive a restart. An externally interrupted installation is not rolled back.
    """
    def __init__(self):
        self._lock = threading.RLock()
        self._job = None
        self._restart_pending = False

    def busy(self):
        with self._lock:
            return bool(self._job and self._job["state"] in ("queued", "running"))

    def restart_pending(self):
        with self._lock:
            return self._restart_pending

    def status(self):
        with self._lock:
            if self._job is None:
                return {'schema': 'pah-installation-job@1', 'job': None}
            job = dict(self._job)
            try:
                job['log_bytes'] = Path(job['log']).stat().st_size
            except OSError:
                job['log_bytes'] = None
            return {'schema': 'pah-installation-job@1', 'job': job}

    def start(self, root, payload, *, active_instances=lambda: False):
        if (not isinstance(payload, dict) or set(payload) != {'request', 'plan_token', 'allow_network'}
                or not isinstance(payload['plan_token'], str) or type(payload['allow_network']) is not bool):
            raise InstallationActionError('Reviewed installation request, plan token and boolean compatibility field allow_network required. Host policy controls external communication.')
        root = root.resolve()
        with self._lock:
            if self._job and self._job['state'] in ('queued', 'running'):
                raise InstallationActionError('An installation is already in progress.')
            if self._restart_pending:
                raise InstallationActionError('Restart PAH before starting another installation.')
            plan = review_installation(root, payload['request'])
            if plan['plan_token'] != payload['plan_token']:
                raise InstallationActionError('Installation review is stale; review again.')
            if plan['network_blocked']:
                raise InstallationActionError('Host external communication policy: ' + ' '.join(plan['network_policy']['blockers']))
            if active_instances():
                raise InstallationActionError('Stop all registered application instances before modifying the host environment.')
            identity = uuid4().hex
            directory = root / '.pah' / 'installation-jobs' / identity
            directory.mkdir(mode=0o700, parents=True, exist_ok=False)
            log = directory / 'installation.log'
            log.touch(mode=0o600, exist_ok=False)
            self._job = {'id': identity, 'key': plan['key'], 'state': 'queued', 'log': str(log),
                         'message': 'Waiting for managed installation lock.', 'restart_required': False, 'exit_code': None}
            # Non-daemon: orderly process exit waits for the installer rather than
            # abandoning a partially modified venv. No cancellation/rollback here.
            try:
                threading.Thread(target=self._worker, args=(root, dict(payload['request']), plan, log, active_instances),
                                 name='pah-installation-' + identity, daemon=False).start()
            except RuntimeError as exc:
                self._job.update(state='failed', message='Could not start installation worker.', restart_required=self._restart_pending)
                raise InstallationActionError('Could not start installation worker.') from exc
            return self.status()

    def _worker(self, root, request, plan, log, active_instances):
        started = False
        terminal = {'state': 'failed', 'restart_required': False,
                    'message': 'Installation aborted; inspect the local diagnostic log.'}
        try:
            with interprocess_lock(root / '.pah' / 'installation-execution.lock'):
                if review_installation(root, request) != plan or active_instances():
                    raise InstallationActionError('Source review or active instance state changed before installation.')
                with self._lock:
                    self._job.update(state='running', message='Running selected setup and dependency consistency checks.')
                started = True
                code = _install(root, plan, log)
                terminal = {'state': 'completed' if code == 0 else 'failed', 'exit_code': code,
                            'restart_required': True,
                            'message': 'Selected setup and pip check passed; restart PAH to discover applications.' if code == 0 else
                            'Installation or readiness check failed. Environment may be partially changed; inspect the local log before retrying.'}
        except Exception as exc:
            terminal['restart_required'] = started
            try:
                with log.open('a', encoding='utf-8') as stream:
                    stream.write(f'Installation aborted: {exc}\n')
            except OSError:
                pass
        finally:
            # Publish terminal state and write its result under the same lock;
            # a subsequent start must not replace the record before persistence.
            with self._lock:
                self._restart_pending = self._restart_pending or terminal['restart_required']
                terminal['restart_required'] = self._restart_pending
                self._job.update(terminal)
                try:
                    (log.parent / 'result.json').write_text(json.dumps(self._job, indent=2), encoding='utf-8')
                except OSError:
                    self._job['message'] += ' Could not persist terminal result.'
