"""Explicit wheel-only provisioning of new, staged application environments.

Wheelhouses and the selected interpreter must be trusted and stable during the
operation. This constrains pip's acquisition paths, not arbitrary installed code.
No owner build hooks, source checkouts, hardware probes or runtime activation.
"""
from __future__ import annotations

import argparse
from email import policy
from email.parser import BytesParser
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from . import component_environments as ce
from .components import ECOSYSTEM
from .telemetry_preflight import TELEMETRY_OWNERS


class ProvisioningError(ValueError):
    pass


def _packaging():
    try:
        from packaging.requirements import Requirement
        from packaging.utils import canonicalize_name, parse_wheel_filename
        from packaging.version import Version
    except ImportError as exc:
        raise ProvisioningError("Install packaging>=23 in the host from a trusted local wheel first") from exc
    return Requirement, canonicalize_name, parse_wheel_filename, Version


def _inventory(wheelhouses):
    Requirement, canonical, parse_filename, Version = _packaging()
    wheels = {}
    if not wheelhouses:
        raise ProvisioningError("At least one explicit local wheelhouse is required")
    for raw in wheelhouses:
        directory = Path(raw).expanduser().resolve(strict=True)
        if not directory.is_dir():
            raise ProvisioningError(f"Not a wheelhouse directory: {directory}")
        for path in sorted(directory.iterdir()):
            if path.suffix.lower() != '.whl':
                continue
            if path.is_symlink() or not path.is_file():
                raise ProvisioningError(f"Wheel must be a regular non-symlink file: {path.name}")
            if path.name in wheels:
                if wheels[path.name]['path'] == path:
                    continue
                raise ProvisioningError(f"Duplicate wheel filename: {path.name}")
            try:
                name, version, _, _ = parse_filename(path.name)
                with zipfile.ZipFile(path) as archive:
                    members = [i for i in archive.infolist() if i.filename.count('/') == 1
                               and i.filename.endswith('.dist-info/METADATA')]
                    if len(members) != 1:
                        raise ValueError('expected one wheel metadata member')
                    metadata = BytesParser(policy=policy.default).parsebytes(archive.read(members[0]))
                if (metadata.defects or len(metadata.get_all('Name', [])) != 1
                        or len(metadata.get_all('Version', [])) != 1
                        or canonical(metadata['Name']) != name or Version(metadata['Version']) != version):
                    raise ValueError('wheel identity mismatch')
                extras = {canonical(x) for x in metadata.get_all('Provides-Extra', [])}
                for value in metadata.get_all('Requires-Dist', []):
                    req = Requirement(value)
                    # Even inactive extras/markers may not introduce acquisition URLs.
                    if req.url is not None:
                        raise ProvisioningError(f"Direct-reference dependency rejected in {path.name}")
                wheels[path.name] = {'path': path, 'name': name, 'version': str(version), 'extras': extras}
            except ProvisioningError:
                raise
            except (OSError, ValueError, TypeError, zipfile.BadZipFile) as exc:
                raise ProvisioningError(f"Invalid wheel metadata: {path.name}") from exc
    if not wheels:
        raise ProvisioningError("No wheels found in the selected wheelhouses")
    return wheels


def _destination(root, raw):
    path = Path(raw).expanduser().absolute()
    if path.exists() or path.is_symlink():
        raise ProvisioningError(f"Destination already exists; no changes made: {path}")
    parent = path.parent.resolve(strict=True)
    if not parent.is_dir():
        raise ProvisioningError("Destination parent must be an existing directory")
    target = parent / path.name
    if target.exists() or target.is_symlink():
        raise ProvisioningError("Destination already exists")
    for forbidden in (root.resolve() / '.venv', root.resolve() / 'modules'):
        if target.is_relative_to(forbidden) or target.is_relative_to(forbidden.resolve()):
            raise ProvisioningError("Destination cannot be inside the host environment or embedded modules")
    if any((ancestor / 'pyvenv.cfg').exists() for ancestor in (parent, *parent.parents)):
        raise ProvisioningError("Destination cannot be nested in another virtual environment")
    for binding in ce._read(root).values():
        if target.is_relative_to(Path(binding['prefix']).resolve()):
            raise ProvisioningError("Destination overlaps an existing staged environment")
    return target


def _prepare(root, key, wheelhouses, destination, *, extras=(), torch_version=None, build_tools=False, stage=False):
    Requirement, canonical, _, Version = _packaging()
    component = ce._component(key)
    key = component.key
    if component.owner_contract != 'archive_metadata':
        raise ProvisioningError('Owner contract is not verified')
    dest = _destination(root, destination)
    if stage and key in ce._read(root):
        raise ProvisioningError('An existing staged binding must be cleared explicitly before staging a new one')
    selected = set()
    for extra in (component.package.default_extra, *extras):
        if extra is None:
            continue
        # Validate the extra as a single identifier, not arbitrary pip syntax.
        if not isinstance(extra, str) or not re.fullmatch(r'[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*', extra):
            raise ProvisioningError('Invalid extra name')
        selected.add(canonical(extra))
    selected = sorted(selected)
    owner = canonical(component.package.distribution)
    inventory = _inventory(wheelhouses)
    candidates = [w for w in inventory.values() if w['name'] == owner]
    if not candidates:
        raise ProvisioningError(f'No owner wheel for {owner}')
    if any(not set(selected).issubset(w['extras']) for w in candidates):
        raise ProvisioningError('Every owner wheel in the selected wheelhouses must declare the requested extras; curate the wheelhouse')
    requirements = [owner + ('[' + ','.join(selected) + ']' if selected else '')]
    shared = ECOSYSTEM.component('pah_shared').package.distribution
    constraints = {d.constraint for d in component.dependencies if d.component == 'pah_shared'
                   and (d.when_extra is None or canonical(d.when_extra) in selected)}
    # Managed owner policy and telemetry may require Shared even when the
    # standalone owner treats it as an optional dependency.
    if constraints or key in TELEMETRY_OWNERS:
        constraints.update(d.constraint for d in ECOSYSTEM.component('pah').dependencies if d.component == 'pah_shared')
        requirements.append(shared + ','.join(sorted(constraints)))
        shared_wheels = [w for w in inventory.values() if w['name'] == canonical(shared)]
        if not shared_wheels:
            raise ProvisioningError('Required PAH_Shared wheel missing')
        from packaging.specifiers import SpecifierSet
        if not any(all(Version(w['version']) in SpecifierSet(spec) for spec in constraints) for w in shared_wheels):
            raise ProvisioningError('No compatible PAH_Shared wheel for current managed runtime policy')
    needs_torch = key == 'hsqa_dbn' or (key == 'ml_lab' and bool(set(selected) & {'neural', 'energy', 'experimental-neural'}))
    if needs_torch and not torch_version:
        raise ProvisioningError('Specify an exact --torch-version for the selected CPU/accelerator wheel build')
    if torch_version:
        if not needs_torch:
            raise ProvisioningError('Torch version supplied without an audited Torch capability selection')
        try:
            version = str(Version(torch_version))
        except ValueError as exc:
            raise ProvisioningError('Invalid exact Torch version') from exc
        # ==2.x also accepts local version variants. === selects the exact version.
        requirements.append('torch===' + version)
        if not any(w['name'] == 'torch' and w['version'] == version for w in inventory.values()):
            raise ProvisioningError('Exact requested Torch wheel version not found')
    # Exclude host packages and unselected Torch builds from the resolver pool.
    # A new transitive Torch requirement must fail rather than silently select hardware.
    host = canonical(ECOSYSTEM.component('pah').package.distribution)
    excluded = sorted(name for name, w in inventory.items() if w['name'] == host
                      or (w['name'] == 'torch' and (not needs_torch or w['version'] != version)))
    inventory = {name: w for name, w in inventory.items() if name not in excluded}
    if build_tools:
        requirements.extend(['setuptools>=68', 'wheel'])
    for req in requirements:
        Requirement(req)
    report = {'schema': 'pah-offline-provisioning-plan@1', 'component_id': key,
              'destination': str(dest), 'base_interpreter': sys.executable,
              'extras': selected, 'requirements': requirements, 'torch_version': torch_version,
              'wheel_files': sorted(inventory), 'excluded_wheel_files': excluded,
              'shared_required': bool(constraints or key in TELEMETRY_OWNERS), 'stage_requested': stage,
              'dependency_resolution_performed': False, 'activation_enabled': False}
    return report, inventory


def plan(root, key, wheelhouses, destination, **options):
    """Read-only validation; pip will evaluate platform tags and markers later."""
    return _prepare(root, key, wheelhouses, destination, **options)[0]


def _offline_env():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('PIP_', 'PYTHON', 'PAH_', 'CONDA', 'LD_', 'DYLD_'))
           and k.upper() not in {'VIRTUAL_ENV', '__PYVENV_LAUNCHER__'}}
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX='1', PAH_LOCAL_ONLY='1', GIT_ALLOW_PROTOCOL='file')
    return env


def _run(command, *, cwd, env, log):
    with log.open('ab') as stream:
        result = subprocess.run([str(x) for x in command], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=stream, stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        raise ProvisioningError(f'{command[3] if len(command) > 3 else "Process"} failed (exit {result.returncode})')


def provision(root, key, wheelhouses, destination, **options):
    from .installed_verification import sha256, wheel_selection, record_provisioning
    report, inventory = _prepare(root, key, wheelhouses, destination, **options)
    dest = Path(report['destination'])
    # Create at final path: venv scripts embed absolute paths. Never move a venv.
    # mkdir is exclusive; no deletion or replacement of an existing directory.
    dest.mkdir(mode=0o700)
    log = dest / 'pah-provisioning.log'
    env = _offline_env()
    python = dest / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    try:
        with tempfile.TemporaryDirectory(prefix='pah-wheelhouse-') as scratch:
            scratch = Path(scratch)
            links = scratch / 'wheels'
            links.mkdir()
            # Only verified wheel files are exposed to pip, never arbitrary HTML
            # index pages or archives in the original wheelhouse directories.
            for name, wheel in inventory.items():
                # Freeze the actual bytes used by pip, not hardlinks to mutable wheels.
                shutil.copyfile(wheel['path'], links / name)
            frozen = _inventory([links])
            for wheel in frozen.values():
                wheel['sha256'] = sha256(wheel['path'])
            _run([sys.executable, '-I', '-m', 'venv', dest], cwd=scratch, env=env, log=log)
            _run([python, '-I', '-m', 'pip', '--disable-pip-version-check', '--no-input',
                  '--no-cache-dir', 'install', '--no-index', '--only-binary=:all:',
                  '--find-links', links, '--report', dest / 'pah-pip-install-report.json', *report['requirements']], cwd=scratch, env=env, log=log)
            _run([python, '-I', '-m', 'pip', '--disable-pip-version-check', '--no-input', 'check'],
                 cwd=scratch, env=env, log=log)
            selected = wheel_selection(dest / 'pah-pip-install-report.json', frozen)
            if any(sha256(frozen[w['filename']]['path']) != w['sha256'] for w in selected.values()):
                raise ProvisioningError('Selected wheel changed during installation')
        obs = ce.inspect_environment(root, report['component_id'], python)
        if (obs['metadata_status'] != 'observed'
                or obs['distributions']['project-assistant-host']['status'] != 'missing'):
            raise ProvisioningError('Installed owner metadata incomplete or PAH Core present')
        if report['shared_required']:
            if obs['distributions']['pah-shared']['status'] != 'metadata_present':
                raise ProvisioningError('Required shared distribution metadata missing')
        evidence = record_provisioning(root, report, obs, selected)
        if report['stage_requested']:
            ce.stage_environment(root, report['component_id'], python, replace_existing=False)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ProvisioningError(f'Provisioning incomplete; new directory retained at {dest}; see {log}: {exc}') from exc
    return {**report, 'schema': 'pah-offline-provisioning-result@1', 'dependency_resolution_performed': True,
            'pip_check_passed': True, 'interpreter': str(python), 'staged': report['stage_requested'],
            'installation_verified': False, 'log': str(log),
            'pip_report': str(dest / 'pah-pip-install-report.json'), 'evidence': evidence, 'observation': obs}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('plan', 'provision'):
        p = sub.add_parser(command)
        p.add_argument('component')
        p.add_argument('--wheelhouse', type=Path, action='append', required=True)
        p.add_argument('--destination', type=Path, required=True)
        p.add_argument('--extra', action='append', default=[])
        p.add_argument('--torch-version')
        p.add_argument('--with-build-tools', action='store_true')
        p.add_argument('--stage', action='store_true')
    args = parser.parse_args(argv)
    try:
        result = (plan if args.command == 'plan' else provision)(args.root, args.component, args.wheelhouse,
                    args.destination, extras=args.extra, torch_version=args.torch_version,
                    build_tools=args.with_build_tools, stage=args.stage)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f'Offline provisioning error: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
