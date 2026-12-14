"""Explicit local activation gate for managed independent applications.

Reports are trusted local build records, not signatures. No cached approval is
used. Browser clients can select a launch mode, never a report or interpreter.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from . import component_environments as ce
from .components import ECOSYSTEM
from .installed_verification import RECEIPT, sha256, verify_installation
from .offline_provisioning import _offline_env, _packaging
from .source_locations import resolve_source
from .shared_bootstrap import _GRAPH_ASSETS as GRAPH_ASSETS
from .shared_policy_probe import PROBE, contract_expectation
from .telemetry_preflight import TELEMETRY_OWNERS

REPORT_DIRECTORY = Path('.pah/installation-build-reports')

_SHARED_PROBE = PROBE + r'''
import hashlib, importlib.metadata as md, json, sys
from pathlib import Path
import pah_shared
from pah_shared import static_asset
from pah_shared.job_telemetry import PRODUCER_PROTOCOL_VERSION
from pah_shared.job_telemetry import exchange
names, expected_policy = json.loads(sys.argv[1])
policy_file = Path(verify_runtime_policy(expected_policy)).resolve(strict=True)
import re
dists = [d for d in md.distributions() if re.sub(r'[-_.]+','-',d.metadata.get('Name','')).lower() == 'pah-shared']
if len(dists) != 1:
    raise ValueError('ambiguous shared distribution')
dist = dists[0]
assets = {}
for name in names:
    resource = static_asset(name)
    data = resource.read_bytes()
    path = Path(str(resource)).resolve(strict=True)
    if not data or not path.is_file() or path.read_bytes() != data:
        raise ValueError('invalid public asset')
    assets[name] = {'path':str(path), 'sha256':hashlib.sha256(data).hexdigest()}
if PRODUCER_PROTOCOL_VERSION != 1 or not callable(exchange.job_scope):
    raise ValueError('missing telemetry capability')
print(json.dumps({'version':dist.version,'prefix':str(Path(sys.prefix).resolve()),
                  'assets':assets,'producer_protocol':PRODUCER_PROTOCOL_VERSION,
                  'runtime_policy_contract':1, 'runtime_policy_file':str(policy_file),
                  'package_files':[str(Path(pah_shared.__file__).resolve()), str(Path(exchange.__file__).resolve()), str(policy_file)]}))
'''


def shared_capabilities(root, interpreter, *, expected_prefix=None):
    """Check public assets, source bytes, producer and runtime policy capabilities.

    The host may be editable; the independent target must be confined to its
    verified prefix. The caller separately verifies its installed RECORD files.
    """
    _, _, _, Version = _packaging()
    from packaging.specifiers import SpecifierSet
    with tempfile.TemporaryDirectory(prefix='pah-shared-capabilities-') as scratch:
        proc = subprocess.run([str(interpreter), '-I', '-c', _SHARED_PROBE, json.dumps([GRAPH_ASSETS, contract_expectation()])],
                              cwd=scratch, env=_offline_env(), capture_output=True, text=True, timeout=30)
    if proc.returncode:
        raise ValueError('Required PAH_Shared graph, producer or runtime policy capability unavailable')
    report = json.loads(proc.stdout)
    policy = [d.constraint for d in ECOSYSTEM.component('pah').dependencies if d.component == 'pah_shared']
    if not policy or not all(Version(report['version']) in SpecifierSet(spec) for spec in policy):
        raise ValueError('Installed PAH_Shared version is incompatible with current host policy')
    if set(report['assets']) != set(GRAPH_ASSETS) or report['producer_protocol'] != 1 or report.get('runtime_policy_contract') != 1:
        raise ValueError('Invalid shared capability response')
    source = resolve_source(root, 'pah_shared')
    source_static = Path(source.resolved_path) / 'src/pah_shared/static' if source.standalone_eligible else None
    if expected_prefix is not None and report['prefix'] != expected_prefix:
        raise ValueError('Shared capability interpreter prefix changed')
    recorded = None
    if expected_prefix is not None:
        evidence = json.loads((Path(expected_prefix) / RECEIPT).read_text(encoding="utf-8"), object_pairs_hook=ce._unique_pairs)
        recorded = evidence["snapshot"]["packages"]["pah-shared"]["files"]
        for raw in report['package_files']:
            path = Path(raw)
            if not path.is_relative_to(Path(expected_prefix)) or recorded.get(path.relative_to(expected_prefix).as_posix()) != sha256(path):
                raise ValueError('Imported shared capability is not part of the verified installed distribution')
    for name, asset in report['assets'].items():
        path = Path(asset['path'])
        if expected_prefix is not None:
            if not path.is_relative_to(Path(expected_prefix)):
                raise ValueError('Shared asset escapes verified environment')
            if recorded.get(path.relative_to(expected_prefix).as_posix()) != asset['sha256']:
                raise ValueError('Public shared asset is not part of the verified installed distribution')
        if source_static is not None:
            current = source_static / name
            if not current.is_file() or sha256(current) != asset['sha256']:
                raise ValueError(f'Installed PAH_Shared graph asset differs from current source: {name}')
    if source_static is not None:
        current = source_static.parent / 'runtime_policy.py'
        if not current.is_file() or sha256(current) != sha256(Path(report['runtime_policy_file'])):
            raise ValueError('Installed PAH_Shared runtime policy differs from current source')
    report['source_assets_matched'] = source_static is not None
    return report


def report_paths(root, key):
    """One conventional local build-report location; never accept HTTP paths."""
    component = ce._component(key)
    base = Path(root).resolve() / REPORT_DIRECTORY
    owners = [component.key]
    if component.key in TELEMETRY_OWNERS or any(d.component == 'pah_shared' for d in component.dependencies):
        owners.append('pah_shared')
    paths = [base / (owner + '.json') for owner in owners]
    if any(not path.is_file() or path.is_symlink() for path in paths):
        raise ValueError('Required local source-build reports missing; see INSTALL.md')
    return paths


def activation_report(root, key, *, observation=None, host_interpreter=None):
    """Preflight only: never launches or saves approval."""
    root = Path(root).resolve()
    result = {'schema':'pah-runtime-activation-check@1', 'component_id':key,
              'ready_for_launch_preparation':False, 'launched':False, 'diagnostics':[]}
    try:
        current = ce.inspect_environment(root, key)
        if observation is not None and current != observation:
            raise ValueError('Staged interpreter changed before verification')
        key = current['component_id']
        result['component_id'] = key
        paths = report_paths(root, key)
        verification = verify_installation(root, key, interpreter=current['interpreter'], source_reports=paths)
        result['installation'] = verification
        if not all(verification[field] for field in ('evidence_verified','dependency_compatibility_verified','source_revision_verified')):
            raise ValueError('Installed-package or source revision verification failed: ' + '; '.join(verification['diagnostics']))
        # The host itself must be able to serve its required shared infrastructure.
        result['host_shared'] = shared_capabilities(root, host_interpreter or sys.executable)
        if key in TELEMETRY_OWNERS or 'pah-shared' in verification['selected_wheels']:
            result['application_shared'] = shared_capabilities(root, current['interpreter'], expected_prefix=current['prefix'])
        if ce.inspect_environment(root, key) != current:
            raise ValueError('Staged interpreter changed during verification')
        result['ready_for_launch_preparation'] = True
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        result['diagnostics'].append(str(exc) if isinstance(exc, ValueError) else f'Activation verification failed ({type(exc).__name__})')
    return result


def verify_for_launch(root, key, observation):
    """Production verifier injected into the existing supervisor."""
    from .runtime import RuntimeRegistryError
    report = activation_report(root, key, observation=observation)
    if not report['ready_for_launch_preparation']:
        raise RuntimeRegistryError('Independent activation blocked: ' + '; '.join(report['diagnostics']))
    return True


def staged_project_modules(root, supported):
    """Read configuration only. No interpreter execution during page rendering."""
    try:
        return sorted(set(ce._read(root)) & set(supported))
    except ce.ComponentEnvironmentError:
        return []


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('component')
    args = parser.parse_args(argv)
    result = activation_report(args.root, args.component)
    print(json.dumps(result, indent=2))
    return 0 if result['ready_for_launch_preparation'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
