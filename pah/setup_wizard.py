"""Persist only explicit setup intent; derive progress from current observations.

No workspace is created or enabled, no acquisition or installation is run here.
Review tokens, credentials, and network approvals are never persisted by the wizard.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from .application_catalog import application_catalog
from .components import ECOSYSTEM
from .core.file_locking import interprocess_lock
from .installation_profiles import installation_profiles, plan_installation, ProfileError
from .shared_infrastructure import shared_infrastructure_snapshot
from .source_locations import resolve_source

SCHEMA = 'pah-setup-selection@1'


def selection_plan(payload):
    if (not isinstance(payload, dict) or set(payload) != {'profile', 'components'}
            or not isinstance(payload['profile'], str) or not isinstance(payload['components'], list)
            or any(not isinstance(k, str) or k not in ECOSYSTEM.components
                   or ECOSYSTEM.component(k).role != 'application' for k in payload['components'])):
        raise ProfileError('Select a declared profile or custom managed application IDs.')
    plan = plan_installation(payload['profile'], components=payload['components'], manifest=ECOSYSTEM)
    if plan['declaration_status'] != 'resolved':
        raise ProfileError('Selected profile contains an unresolved installation contract.')
    return plan


def _path(root):
    return Path(root).resolve() / '.pah' / 'setup_selection.json'


def read_selection(root):
    path = _path(root)
    if not path.exists() and not path.is_symlink():
        return None
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError('not a regular file')
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or set(data) != {'schema', 'selection'} or data['schema'] != SCHEMA:
            raise ValueError('unsupported schema')
        selection_plan(data['selection'])
        return data['selection']
    except (OSError, ValueError) as exc:
        raise ProfileError('Saved setup selection is invalid; explicitly save a new selection to repair it.') from exc


def save_selection(root, payload):
    plan = selection_plan(payload)
    selection = {'profile': plan['profile'], 'components': plan['selected_component_ids'] if plan['profile'] == 'custom' else []}
    path = _path(root)
    with interprocess_lock(path.with_suffix('.lock')):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ProfileError('Setup selection must be a regular local file.')
        temp = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, prefix='.setup-', delete=False) as stream:
                temp = Path(stream.name)
                os.chmod(temp, 0o600)
                json.dump({'schema': SCHEMA, 'selection': selection}, stream, sort_keys=True, indent=2)
                stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
    return selection


def setup_snapshot(root, *, registered=(), job=None, restart_required=False):
    """Re-observe installation; never infer completion from saved wizard state."""
    root = Path(root).resolve()
    diagnostic = None
    try:
        saved = read_selection(root)
    except ProfileError as exc:
        saved, diagnostic = None, str(exc)
    selection = saved or {'profile': 'core', 'components': []}
    plan = selection_plan(selection)
    shared = shared_infrastructure_snapshot(root)
    catalog = application_catalog(root, registered=registered)
    apps = {row['module_id']: row for row in catalog['modules']}
    busy = bool(job and job.get('state') in ('queued', 'running'))
    from .managed_readiness import observe
    from .lifecycle import _venv_python
    verification = (observe(root, _venv_python(root), plan['component_order'])
                    if not busy and not restart_required else None)
    statuses = verification['components'] if verification else {}
    rows = []
    for key in plan['component_order']:
        owner = ECOSYSTEM.component(key)
        source = resolve_source(root, key).to_dict()
        app = apps.get(key)
        status = statuses.get(key)
        rows.append({'key': key, 'label': owner.label, 'role': owner.role, 'source': source,
                     'installation_status': status['status'] if status else 'verification_pending',
                     'registered': app['registered'] if app else None,
                     'source_version': shared.get('source_version') if key == 'pah_shared' else None,
                     'installation_diagnostic': status.get('diagnostic') if status else None})
    missing = [row['key'] for row in rows if not row['source']['standalone_eligible']]
    unregistered = [row['key'] for row in rows if row['role'] == 'application' and
                    (row['installation_status'] != 'ready' or not row['registered'])]
    observed = (bool(verification) and not verification['journal_error'] and
                bool(verification['last_run']) and verification['last_run']['state'] == 'completed' and
                all(row['ok'] for row in statuses.values()) and not unregistered and not missing)
    if busy:
        step = 'installing'
    elif restart_required:
        step = 'restart_required'
    elif diagnostic or saved is None:
        step = 'select_profile'
    elif observed:
        step = 'observed_available'
    elif missing:
        step = 'acquire_sources'
    else:
        step = 'review_installation'
    return {'schema': 'pah-setup-wizard@1', 'selection': selection, 'selection_saved': saved is not None,
            'selection_diagnostic': diagnostic, 'step': step,
            'host_state': 'infrastructure_incomplete' if not statuses.get('pah_shared', {}).get('ok') else
            'applications_present' if any(a['installed'] is True for a in apps.values()) else
            'application_metadata_unknown' if any(a['installed'] is None for a in apps.values() if a['role'] == 'application') else 'core_with_infrastructure',
            'profiles': [{'key': p.key, 'label': p.label, 'applications': list(p.applications)}
                         for p in installation_profiles(ECOSYSTEM)],
            'applications': [{'key': a['module_id'], 'label': a['display_name'],
                              'installation_status': a['installation_status']} for a in apps.values() if a['role'] == 'application'],
            'rows': rows, 'missing_sources': missing, 'shared_ready': bool(statuses.get('pah_shared', {}).get('ok')),
            'selected_metadata_and_registration_observed': observed, 'restart_required': bool(restart_required),
            'job': job, 'installation_verified': observed, 'execution_authorized': False}
