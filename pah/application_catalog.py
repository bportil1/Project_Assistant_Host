"""Manifest-driven management inventory, independent of workspace discovery.

This observes the running host's installed metadata, not a staged interpreter.
It never loads entry points, acquires sources or grants launch authorization.
"""
from __future__ import annotations

from importlib import metadata
from pathlib import Path
from types import SimpleNamespace
from typing import Callable, Iterable

from .components import ECOSYSTEM
from .component_environments import configuration, ComponentEnvironmentError
from .source_classification import _canonical_distribution
from .source_locations import resolve_source, validate_editable_entry_point, SourceLocationError


def application_catalog(root: Path, *, enabled: Iterable[str] = (),
                        registered: Iterable[str] = (),
                        runtime_status: Callable[[str], dict] | None = None,
                        distributions=None) -> dict:
    """Observe all declared applications/companions, even on a Core-only host.

    Runtime status (when supplied) is an existing adapter observation, not an
    installed dependency audit. A wheel may be installed without a checkout.
    Unknown third-party plugins remain in workspace discovery, not this managed
    repository inventory. Staged environments are not probed or activated.
    """
    root = Path(root).resolve()
    enabled, registered = set(enabled), set(registered)
    declarations = [c for c in ECOSYSTEM.components.values()
                    if c.role in {'application', 'companion'}]
    wanted = {_canonical_distribution(c.package.distribution) for c in declarations if c.package}
    packages = {name: [] for name in wanted}
    metadata_error = False
    try:
        for dist in metadata.distributions() if distributions is None else distributions:
            name = dist.metadata.get('Name')
            if isinstance(name, str) and _canonical_distribution(name) in wanted:
                packages[_canonical_distribution(name)].append(dist)
    except Exception:
        # Do not interpret an incomplete enumeration as proof of absence.
        metadata_error = True
    staged_error = False
    try:
        staged = {c['component_id']: c['staged'] is not None for c in configuration(root)['components']}
    except ComponentEnvironmentError:
        staged, staged_error = {}, True
    from .managed_installation_state import read_state
    try:
        journal = read_state(root)
        receipts = journal["receipts"]
    except (ValueError, OSError):
        receipts = {}
    rows = []
    for c in declarations:
        source = resolve_source(root, c.key).to_dict()
        item = {
            'module_id': c.key, 'display_name': c.label, 'role': c.role,
            'repository_name': c.repository_name, 'owner_contract': c.owner_contract,
            'distribution': c.package.distribution if c.package else None,
            'source_observation': source, 'installed': None, 'version': None,
            'installation_status': 'unresolved', 'installation_diagnostic': None,
            'registered': c.key in registered, 'enabled': c.key in enabled,
            'staged': None if staged_error else staged.get(c.key, False),
            'runtime': None, 'runtime_observation': 'not_checked',
            'managed_verification': 'not_observed',
        }
        if c.package is None or c.owner_contract != 'archive_metadata':
            item['installation_diagnostic'] = 'Managed installation contract is not yet available.'
        elif metadata_error:
            item.update(installation_status='unknown', installation_diagnostic='Host package metadata inspection failed.')
        else:
            matches = packages[_canonical_distribution(c.package.distribution)]
            if not matches:
                item.update(installed=False, installation_status='missing')
            elif len(matches) != 1:
                item.update(installation_status='ambiguous', installation_diagnostic='Multiple distributions claim this package identity.')
            else:
                dist = matches[0]
                item.update(installed=True, installation_status='metadata_present')
                try:
                    item['version'] = dist.version
                    if not isinstance(dist.version, str) or not dist.version.strip():
                        raise ValueError('Missing distribution version')
                    validate_editable_entry_point(root, SimpleNamespace(dist=dist))
                    entries = {(ep.group, ep.name) for ep in dist.entry_points}
                    if not set(c.package.entry_points).issubset(entries):
                        item.update(installation_status='entry_points_missing',
                                    installation_diagnostic='Expected owner entry-point metadata is missing.')
                    elif source['standalone_eligible'] and c.role == 'application':
                        # Do not treat mere package metadata or registration as
                        # proof of a reconciled installation. Compare the receipt
                        # to the current local owner. Doctor performs full
                        # target-interpreter dependency evidence checks.
                        from .managed_environment import source_record
                        receipt = receipts.get(c.key, {})
                        if (receipt.get('source') != source_record(root, c.key)
                                or receipt.get('startup_verified') is not True
                                or receipt.get('identity', {}).get('version') != item['version']):
                            item.update(installation_status='reconciliation_required',
                                        installation_diagnostic='Installed package lacks matching managed source/startup evidence; run setup.',
                                        managed_verification='reconciliation_required')
                        else:
                            item['managed_verification'] = 'matching_source_startup_receipt'
                        if not item['registered'] and item['installation_status'] == 'metadata_present':
                            item['installation_diagnostic'] = 'Source receipt present; owner not registered in running host. Restart or inspect discovery errors.'
                        elif item['registered'] and runtime_status is not None:
                            try:
                                item['runtime'] = runtime_status(c.key)
                                item['runtime_observation'] = 'observed'
                            except Exception:
                                item['runtime_observation'] = 'failed'
                    elif not item['registered']:
                        item['installation_diagnostic'] = 'Package metadata present; owner not registered in running host. Restart or inspect discovery errors.'
                    elif runtime_status is not None:
                        try:
                            item['runtime'] = runtime_status(c.key)
                            item['runtime_observation'] = 'observed'
                        except Exception:
                            item['runtime_observation'] = 'failed'
                except (SourceLocationError, OSError, ValueError, TypeError, AttributeError, RuntimeError):
                    item.update(installation_status='metadata_invalid', installation_diagnostic='Installed metadata or selected editable source is invalid.')
        rows.append(item)
    return {'schema': 'pah-application-catalog@1', 'modules': rows,
            'environment': 'running_host', 'staged_configuration_error': staged_error,
            'shared_source': resolve_source(root, 'pah_shared').to_dict(),
            'dependency_verification': 'not_performed', 'execution_authorized': False}
