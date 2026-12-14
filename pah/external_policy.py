"""Canonical host-installation external communication policy (INT-01-03A).

This module makes policy decisions, not network requests. Callers must consult
it immediately before an external operation. Managed lifecycle executors now
consult it; runtime propagation and the PAH research dispatch gate are
separate from owner-side network enforcement. It is not a process sandbox or a system firewall.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from uuid import uuid4

from .core.file_locking import interprocess_lock

SCHEMA = 'pah-external-policy@1'
DEFAULT_REVISION = 'unconfigured'
# External operations only. Local file transport, loopback APIs and local
# computation are intentionally outside this gate. Never classify an unknown
# external operation as local simply because it is not in this catalog.
OPERATIONS = {
    'git_acquisition': ('ssh', 'https'),
    'git_refresh': ('ssh', 'https'),
    'workspace_git': ('ssh', 'https'),
    'dependency_download': (None,),
    'browser_asset_download': (None,),
    'system_tool_download': (None,),
    'research_service': (None,),
    'application_service': (None,),
}


class ExternalPolicyError(ValueError):
    """Policy cannot be read, changed, or used to authorize an operation."""


class ExternalPolicyConflict(ExternalPolicyError):
    """The reviewed policy revision has been superseded."""


def policy_path(root: Path) -> Path:
    # Deliberately independent of workspace and session state directories.
    return Path(root).resolve() / '.pah' / 'external_communication.json'


def _regular_or_missing(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise ExternalPolicyError('Policy metadata must be a regular local file.')
    return True


def _check_directory(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(info.st_mode):
        raise ExternalPolicyError('Policy metadata directory must be a real local directory.')


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ExternalPolicyError('Duplicate policy field.')
        result[key] = value
    return result


def _read(root: Path) -> dict:
    path = policy_path(root)
    if not path.parent.parent.is_dir():
        raise ExternalPolicyError('Host installation directory does not exist.')
    _check_directory(path.parent)
    if not _regular_or_missing(path):
        return {'schema': SCHEMA, 'allow_external': False, 'revision': DEFAULT_REVISION}
    raw = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique)
    if (not isinstance(raw, dict) or set(raw) != {'schema', 'allow_external', 'revision'}
            or raw['schema'] != SCHEMA or type(raw['allow_external']) is not bool
            or not isinstance(raw['revision'], str)
            or not re.fullmatch(r'[0-9a-f]{32}', raw['revision'])):
        raise ExternalPolicyError('Invalid policy format.')
    return raw


def _observe(root: Path) -> dict:
    try:
        data = _read(root)
    except (OSError, ValueError, RuntimeError):
        # Do not expose malformed contents or path/credential details. Never
        # convert an unreadable or corrupt policy into an implicit permission.
        return {'valid': False, 'configured_allow_external': None, 'revision': None,
                'diagnostic': 'External communication policy is unreadable or invalid; repair the local policy file.'}
    return {'valid': True, 'configured_allow_external': data['allow_external'],
            'revision': data['revision'], 'diagnostic': None}


def _hard_overrides() -> list[str]:
    # Preserve the existing lifecycle's legacy interpretation of PIP_NO_INDEX
    # as an offline signal as well as PAH_LOCAL_ONLY. Unknown nonempty values
    # are treated conservatively, not as permission to communicate.
    return [key for key in ('PAH_LOCAL_ONLY', 'PIP_NO_INDEX')
            if os.environ.get(key, '').strip().lower() not in ('', '0', 'false', 'no', 'off')]


def _decision(observed: dict, overrides: list[str], git_protocols: str | None,
              operation: str, transport: str | None) -> dict:
    reasons = []
    if operation not in OPERATIONS or transport not in OPERATIONS[operation]:
        reasons.append('Unknown external operation or unsupported transport.')
    if not observed['valid']:
        reasons.append(observed['diagnostic'])
    elif observed['configured_allow_external'] is not True:
        reasons.append('Host external communication is disabled.')
    reasons.extend(f'{key} enforces local-only mode.' for key in overrides)
    if operation in ('git_acquisition', 'git_refresh', 'workspace_git') and git_protocols is not None:
        if transport not in git_protocols.split(':'):
            reasons.append('Git transport prohibited by GIT_ALLOW_PROTOCOL.')
    return {'operation': operation, 'transport': transport, 'permitted': not reasons,
            'blockers': reasons, 'revision': observed['revision']}


def external_decision(root: Path, operation: str, *, transport: str | None = None) -> dict:
    """Re-read the persisted policy and process restrictions for each decision.

    A permission is not an execution token. No decision may be cached across
    requests or used to skip the operation's own review and validation.
    """
    if not isinstance(operation, str) or (transport is not None and not isinstance(transport, str)):
        raise ExternalPolicyError('Invalid external operation or transport.')
    return _decision(_observe(root), _hard_overrides(), os.environ.get('GIT_ALLOW_PROTOCOL'), operation, transport)


def require_external(root: Path, operation: str, *, transport: str | None = None) -> dict:
    """Fail closed when a managed external operation is not permitted."""
    decision = external_decision(root, operation, transport=transport)
    if not decision['permitted']:
        raise ExternalPolicyError(' '.join(decision['blockers']))
    return decision


def policy_snapshot(root: Path) -> dict:
    """Read-only policy diagnostics, independent of any workspace/session."""
    observed = _observe(root)
    overrides = _hard_overrides()
    protocols = os.environ.get('GIT_ALLOW_PROTOCOL')
    return {'schema': SCHEMA, **observed, 'scope': 'host_installation',
            'base_external_permitted': observed['valid'] and observed['configured_allow_external'] is True and not overrides,
            'hard_offline_overrides': overrides,
            'git_transport_restriction_present': protocols is not None,
            'decisions': [_decision(observed, overrides, protocols, operation, transport)
                          for operation, transports in OPERATIONS.items() for transport in transports],
            'enforcement_phase': 'managed_lifecycle_and_runtime_boundary',
            'enforced_operations': ['git_acquisition', 'git_refresh', 'dependency_download',
                                    'browser_asset_download', 'system_tool_download', 'workspace_git'],
            'partial_operations': {'research_service': 'Reference Manager launch/reuse is guarded in patched source; Literature Review Collector provider requests remain unaudited. Installed owner coverage is not verified.',
                                   'application_service': 'Patched sources guard pyPIQUE managed requests, Workbench asset acquisition and local resource boundaries in Code Analyzer, ML_Lab and HSQA_DBN. Installed owner coverage and arbitrary executable behavior remain unverified.'},
            'pending_operations': ['research_service', 'application_service'],
            'execution_authorized': False}


def configure_policy(root: Path, *, allow_external: bool, expected_revision: str,
                     acknowledge_risk: bool = False) -> dict:
    """Explicit compare-and-swap update. Never contact external services.

    Every enable request requires a literal boolean risk acknowledgement.
    A stale settings view cannot overwrite a newer decision from another host
    session. Corrupt policy state must be explicitly repaired outside this API.
    """
    if type(allow_external) is not bool or type(acknowledge_risk) is not bool or not isinstance(expected_revision, str):
        raise ExternalPolicyError('Provide a boolean policy, boolean acknowledgement and expected revision.')
    if allow_external and not acknowledge_risk:
        raise ExternalPolicyError('Enabling external communication requires explicit risk acknowledgement.')
    path = policy_path(root)
    lock = path.with_suffix('.lock')
    try:
        current = _read(root)
        if current['revision'] != expected_revision:
            raise ExternalPolicyConflict('Policy changed; refresh restrictions before retrying.')
        _check_directory(path.parent)
        _regular_or_missing(lock)
        with interprocess_lock(lock):
            _check_directory(path.parent)
            current = _read(root)
            if current['revision'] != expected_revision:
                raise ExternalPolicyConflict('Policy changed; refresh restrictions before retrying.')
            # Preserve the revision for a true no-op; toggling back to a prior
            # value always gets a fresh revision, preventing stale ABA writes.
            if current['allow_external'] != allow_external or current['revision'] == DEFAULT_REVISION:
                data = {'schema': SCHEMA, 'allow_external': allow_external, 'revision': uuid4().hex}
                temp = None
                try:
                    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                                     prefix='.external-policy-', delete=False) as stream:
                        temp = Path(stream.name)
                        os.chmod(temp, 0o600)
                        json.dump(data, stream, sort_keys=True, indent=2)
                        stream.write('\n')
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(temp, path)
                finally:
                    if temp is not None:
                        temp.unlink(missing_ok=True)
    except ExternalPolicyError:
        raise
    except (OSError, ValueError, RuntimeError) as exc:
        raise ExternalPolicyError('Cannot update local external communication policy; inspect local metadata.') from exc
    return policy_snapshot(root)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('status', help='Read policy and restrictions without network access.')
    for action in ('allow', 'deny'):
        command = sub.add_parser(action)
        command.add_argument('--expected-revision', required=True)
        if action == 'allow':
            command.add_argument('--acknowledge-risk', action='store_true',
                                 help='Accept that managed external operations may transmit local information.')
    args = parser.parse_args(argv)
    try:
        result = policy_snapshot(args.root) if args.action == 'status' else configure_policy(
            args.root, allow_external=args.action == 'allow', expected_revision=args.expected_revision,
            acknowledge_risk=getattr(args, 'acknowledge_risk', False))
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result['valid'] else 2
    except ExternalPolicyError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
