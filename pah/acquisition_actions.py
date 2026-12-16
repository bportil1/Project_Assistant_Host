"""Reviewed browser acquisition actions; reuse canonical source owners.

Plans are local observations, not authorization. The reviewed token detects
changed inputs/settings, not a cryptographic authorization credential.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import zipfile

from .acquisition_settings import preview_clone
from .core.file_locking import interprocess_lock
from .source_acquisition import acquire_zip, _destination, _members
from .source_classification import inspect_source, managed_source_path
from .source_clone import acquire_git
from .source_locations import (KNOWN_KEYS, SourceLocationError,
                               _source_candidate, configure_source,
                               resolve_source)

SCHEMA = 'pah-acquisition-review@1'
_FIELDS = {'key', 'method', 'remote', 'branch', 'destination', 'path'}


def _request(payload):
    if (not isinstance(payload, dict) or set(payload) != _FIELDS
            or not isinstance(payload['key'], str) or payload['key'] not in KNOWN_KEYS
            or payload['method'] not in ('git', 'zip', 'locate')
            or any(payload[k] is not None and (not isinstance(payload[k], str) or not payload[k].strip())
                   for k in ('remote', 'branch', 'destination', 'path'))):
        raise SourceLocationError('Invalid acquisition request; select a managed component and one source method.')
    if payload['method'] == 'git' and payload['path'] is not None:
        raise SourceLocationError('Git acquisition does not accept an archive/source path.')
    if payload['method'] != 'git' and (payload['remote'] is not None or payload['branch'] is not None or payload['path'] is None):
        raise SourceLocationError('Local acquisition requires an explicit path and no remote or branch.')
    if payload['method'] == 'locate' and payload['destination'] is not None:
        raise SourceLocationError('Registration does not create a destination.')
    return payload


def _digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else _stream_digest(stream)


def _stream_digest(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(chunk)
    return digest.hexdigest()


def review_acquisition(root: Path, payload: object) -> dict:
    request = _request(payload)
    key, method = request['key'], request['method']
    saved = None
    current = resolve_source(root, key)
    plan = {'schema': SCHEMA, 'component_id': key, 'method': method,
            'previous_source': current.to_dict(), 'previous_saved_path': saved,
            'network_required': False, 'execution_authorized': False,
            'installation_verified': False}
    if method == 'git':
        clone = preview_clone(root, {k: request[k] for k in ('key','remote','branch','destination')})
        plan.update(clone=clone, destination=clone['destination'], network_required=clone['network_required'])
    elif method == 'locate':
        # Explicit local seed, not a persistent pointer to another checkout.
        observation = inspect_source(root, key, Path(request['path']), origin='explicit_local_seed')
        if not observation.standalone_eligible or observation.source_kind != 'git':
            raise SourceLocationError('Select an independent local Git checkout; use ZIP import for snapshots. ' + observation.diagnostic)
        target = managed_source_path(root, key)
        if Path(observation.resolved_path) == target:
            plan.update(destination=str(target), located=observation.to_dict())
        else:
            from .source_clone import local_seed_details
            details = local_seed_details(Path(observation.resolved_path))
            clone = preview_clone(root, {'key': key, 'remote': observation.resolved_path,
                                         'branch': details['branch'], 'destination': str(target)})
            plan.update(destination=clone['destination'], located=observation.to_dict(), clone=clone, seed=details)
    else:
        if current.source_kind != 'missing' or current.standalone_eligible:
            raise SourceLocationError('Selected source is present or invalid; reuse it or repair its mapping before importing.')
        observation = inspect_source(root, key, Path(request['path']))
        if observation.source_kind != 'archive':
            raise SourceLocationError('Select an existing absolute local ZIP file.')
        if request['destination'] is None:
            candidate, _ = _source_candidate(root.resolve(), key)
        else:
            candidate = Path(request['destination'])
        target = _destination(root, key, candidate)
        archive = Path(observation.resolved_path)
        # Validate archive names before review; actual extraction validates CRC and identity.
        try:
            with zipfile.ZipFile(archive) as zf:
                _members(zf)
            digest = _digest(archive)
        except (OSError, zipfile.BadZipFile) as exc:
            raise SourceLocationError('Cannot inspect local ZIP archive.') from exc
        plan.update(archive=str(archive), archive_sha256=digest, destination=str(target))
    from .external_policy import external_decision
    decision = external_decision(root, 'git_acquisition', transport=plan['clone']['transport']) if plan['network_required'] else None
    plan['network_blocked'] = bool(decision and not decision['permitted'])
    plan['network_policy'] = decision
    plan['plan_token'] = hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return plan


def execute_acquisition(root: Path, payload: object) -> dict:
    if (not isinstance(payload, dict) or set(payload) != {'request','plan_token','allow_network'}
            or not isinstance(payload['plan_token'], str) or type(payload['allow_network']) is not bool):
        raise SourceLocationError('Provide a reviewed request, plan token and boolean compatibility field allow_network. Host policy controls external communication.')
    request = _request(payload['request'])
    # Serialize managed browser acquisitions across the host. Existing CLI and external
    # source registry writers are not coordinated by this operation lock.
    with interprocess_lock(root.resolve() / '.pah' / 'acquisition-execution.lock'):
        plan = review_acquisition(root, request)
        if plan['plan_token'] != payload['plan_token']:
            raise SourceLocationError('Acquisition review is stale; inspect and review again.')
        if plan['network_blocked']:
            raise SourceLocationError('Host external communication policy: ' + ' '.join(plan['network_policy']['blockers']))
        allow = plan['network_required']  # legacy executor argument, not a permission
        key, method = request['key'], request['method']
        if method == 'git':
            result = acquire_git(root, key, remote=request['remote'], branch=request['branch'],
                                 destination=Path(request['destination']) if request['destination'] else None,
                                 allow_network=allow, register=True, expected_plan=plan['clone'])
        elif method == 'zip':
            result = acquire_zip(root, key, Path(plan['archive']), Path(plan['destination']), register=True)
        elif 'seed' in plan:
            from .source_clone import local_seed_details
            seed = Path(plan['located']['resolved_path'])
            if local_seed_details(seed) != plan['seed']:
                raise SourceLocationError('Local seed changed; review again.')
            result = acquire_git(root, key, remote=str(seed), branch=plan['seed']['branch'],
                                 destination=Path(plan['destination']), register=True,
                                 expected_plan=plan['clone'], expected_commit=plan['seed']['commit'],
                                 seed_origin=plan['seed']['origin'])
        else:
            selected = configure_source(root, key, plan['destination'])
            result = {'destination': str(selected), 'registered': True}
        return {'schema': 'pah-acquisition-result@1', 'component_id': key, 'method': method,
                'destination': result['destination'], 'registered': result['registered'],
                'observed_commit': result.get('observed_commit'), 'installation_verified': False}
