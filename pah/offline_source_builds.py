"""Build wheels from trusted canonical local sources without dependency acquisition.

The selected build interpreter must already contain the backend and its build
requirements. Build hooks are trusted executable code, not sandboxed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

from .components import ECOSYSTEM
from .source_locations import require_source
from .offline_provisioning import _destination, _inventory, _offline_env, _packaging, _run, ProvisioningError


class OfflineSourceError(ProvisioningError):
    pass


def offline_requested():
    return any(os.environ.get(k, '').lower() in ('1', 'true', 'yes', 'on')
               for k in ('PIP_NO_INDEX', 'PAH_LOCAL_ONLY'))


def project_metadata(source):
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib
    path = source / 'pyproject.toml'
    if not path.is_file() or not path.resolve().is_relative_to(source.resolve()):
        raise OfflineSourceError('Static local pyproject.toml required')
    with path.open('rb') as stream:
        doc = tomllib.load(stream)
    project = doc.get('project', {})
    build = doc.get('build-system', {})
    if not isinstance(project, dict) or not isinstance(build, dict) or not isinstance(project.get('optional-dependencies', {}), dict):
        raise OfflineSourceError('Invalid project/build-system metadata')
    if not project.get('name') or not build.get('build-backend') or not isinstance(build.get('requires'), list):
        raise OfflineSourceError('Explicit project identity and build-system declaration required')
    if set(project.get('dynamic', ())) & {'dependencies', 'optional-dependencies', 'version'}:
        raise OfflineSourceError('Dynamic dependency/version metadata is unsupported for offline source builds')
    Requirement, _, _, _ = _packaging()
    groups = [build['requires'], project.get('dependencies', []), *project.get('optional-dependencies', {}).values()]
    for group in groups:
        if not isinstance(group, list):
            raise OfflineSourceError('Invalid dependency declaration')
        for raw in group:
            if Requirement(raw).url is not None:
                raise OfflineSourceError('Direct-reference dependency rejected in local project metadata')
    return project, build


# Query metadata and marker values from the actual destination interpreter, not
# the process running lifecycle. No owner imports or package acquisition.
_PROBE = '''
import json,sys,os,platform
from importlib.metadata import distributions
v=sys.implementation.version
iv=f'{v.major}.{v.minor}.{v.micro}'
if v.releaselevel!='final': iv+=v.releaselevel[0]+str(v.serial)
print(json.dumps({'markers':{'implementation_name':sys.implementation.name,'implementation_version':iv,
'os_name':os.name,'platform_machine':platform.machine(),'platform_release':platform.release(),
'platform_system':platform.system(),'platform_version':platform.version(),
'platform_python_implementation':platform.python_implementation(),'python_full_version':platform.python_version(),
'python_version':'.'.join(platform.python_version_tuple()[:2]),'sys_platform':sys.platform},
'distributions':[{'name':d.metadata.get('Name'),'version':d.version,'requires':d.requires or [],
'extras':d.metadata.get_all('Provides-Extra') or []} for d in distributions()]}))
'''


def verify_local_requirements(python, requirements, *, cwd, extras=()):
    """Verify the selected installed dependency closure without resolving URLs."""
    Requirement, canonical, _, Version = _packaging()
    result = subprocess.run([str(python), '-I', '-c', _PROBE], cwd=cwd, env=_offline_env(),
                            capture_output=True, text=True, check=True)
    observation = json.loads(result.stdout)
    installed = {}
    for item in observation['distributions']:
        if item['name']:
            installed.setdefault(canonical(item['name']), []).append(item)
    markers = observation['markers']
    pending = [(raw, tuple(extras)) for raw in requirements]
    visited = set()
    while pending:
        raw, context = pending.pop()
        req = Requirement(raw)
        if req.url is not None:
            raise OfflineSourceError(f'Direct-reference dependency rejected: {req.name}')
        if req.marker and not any(req.marker.evaluate({**markers, 'extra': x}) for x in ('', *context)):
            continue
        key = canonical(req.name)
        matches = installed.get(key, [])
        if len(matches) != 1 or not req.specifier.contains(Version(matches[0]['version']), prereleases=True):
            raise OfflineSourceError(f'Offline editable/build dependency unavailable or incompatible: {req.name}{req.specifier}; prepare local dependencies first')
        item = matches[0]
        selected = tuple(sorted(canonical(x) for x in req.extras))
        if not set(selected).issubset({canonical(x) for x in item['extras']}):
            raise OfflineSourceError(f'Installed dependency does not declare selected extras: {req.name}')
        token = (key, selected)
        if token not in visited:
            visited.add(token)
            pending.extend((dep, selected) for dep in item['requires'])
    return markers


def legacy_editable_preflight(python, spec, *, cwd):
    """Only existing local source paths are allowed, not arbitrary pip specs."""
    _, canonical, _, _ = _packaging()
    path, sep, suffix = str(spec).rpartition('[')
    if sep:
        if not suffix.endswith(']'):
            raise OfflineSourceError('Malformed editable extra')
        extras = tuple(canonical(x) for x in suffix[:-1].split(','))
        source = (cwd / path).resolve()
    else:
        extras = ()
        source = (cwd / spec).resolve()
    project, build = project_metadata(source)
    optional = {canonical(k): v for k, v in project.get('optional-dependencies', {}).items()}
    if any(extra not in optional for extra in extras):
        raise OfflineSourceError('Unknown editable extra')
    requires = [*build['requires'], *project.get('dependencies', [])]
    verify_local_requirements(python, requires, cwd=cwd)
    for extra in extras:
        verify_local_requirements(python, optional[extra], cwd=cwd, extras=(extra,))
    suffix = '[' + ','.join(extras) + ']' if extras else ''
    return project['name'] + suffix, str(source) + suffix


def _source_files(source):
    # For Git use current tracked and nonignored files, including local edits.
    # Never copy repository metadata or ignored runtime state into build staging.
    if (source / '.git').exists():
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_ALLOW_PROTOCOL='file', GIT_OPTIONAL_LOCKS='0')
        data = subprocess.check_output(['git', '-C', str(source), 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], env=env)
        paths = sorted(set(os.fsdecode(x) for x in data.split(b'\0') if x))
    else:
        paths = []
        for parent, dirs, files in os.walk(source, followlinks=False):
            dirs[:] = sorted(x for x in dirs if x not in {'.git', '.pah', '.venv', 'venv', 'modules', 'build', 'dist', '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache'}
                             and not x.startswith('.venv-') and not x.endswith('.egg-info'))
            for name in (*dirs, *files):
                path = Path(parent) / name
                if path.is_symlink():
                    raise OfflineSourceError(f'Symbolic link in source snapshot: {path.relative_to(source)}')
            paths.extend(str((Path(parent) / x).relative_to(source)) for x in files if not x.endswith(('.pyc', '.pyo')))
    for name in paths:
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts or '.git' in relative.parts or relative.parts[0] in {'.pah', '.venv', 'modules'}:
            raise OfflineSourceError(f'Unsupported source snapshot path: {relative}')
        path = source / relative
        if not path.exists() and not path.is_symlink():
            continue  # locally deleted tracked file
        if (any(p.is_symlink() for p in (path, *path.parents) if p != source and p.is_relative_to(source))
                or not path.resolve().is_relative_to(source) or not stat.S_ISREG(path.stat().st_mode)):
            raise OfflineSourceError(f'Only regular source files supported: {relative}')
        yield relative


def prepare_builder(root, key, wheelhouses, destination):
    """Prepare a new build-only venv using local binary packages exclusively."""
    component = ECOSYSTEM.component(key)
    source = require_source(root, component.key)
    _, build = project_metadata(source)
    target = _destination(root, destination)
    if target.is_relative_to(source):
        raise OfflineSourceError('Build environment must be outside the source checkout')
    inventory = _inventory(wheelhouses)
    # Do not allow PAH or application wheels to be pulled into a build environment
    # incidentally. A separately audited backend dependency can be added later.
    _, canonical, _, _ = _packaging()
    owners = {canonical(c.package.distribution) for c in ECOSYSTEM.components.values() if c.package and c.package.distribution}
    inventory = {name: item for name, item in inventory.items() if item['name'] not in owners}
    requirements = ['pip>=23', *build['requires']]
    target.mkdir(mode=0o700)
    log = target / 'pah-build-provisioning.log'
    python = target / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    try:
        with tempfile.TemporaryDirectory(prefix='pah-build-wheelhouse-') as temporary:
            scratch = Path(temporary)
            links = scratch / 'wheels'
            links.mkdir()
            for name, item in inventory.items():
                shutil.copyfile(item['path'], links / name)
            env = _offline_env()
            _run([sys.executable, '-I', '-m', 'venv', target], cwd=scratch, env=env, log=log)
            _run([python, '-I', '-m', 'pip', '--disable-pip-version-check', '--no-input', '--no-cache-dir',
                  'install', '--no-index', '--only-binary=:all:', '--find-links', links, *requirements],
                 cwd=scratch, env=env, log=log)
            _run([python, '-I', '-m', 'pip', '--disable-pip-version-check', '--no-input', 'check'],
                 cwd=scratch, env=env, log=log)
            verify_local_requirements(python, requirements, cwd=scratch)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise OfflineSourceError(f'Build environment incomplete; candidate retained at {target}; see {log}: {exc}') from exc
    return {'schema': 'pah-offline-build-environment@1', 'component_id': component.key,
            'interpreter': str(python), 'requirements': requirements, 'log': str(log), 'staged': False}


def source_fingerprint(source, files=None):
    """Hash the exact eligible source tree (paths, modes and file contents)."""
    entries = []
    for relative in sorted(_source_files(source) if files is None else files):
        path = source / relative
        entries.append([relative.as_posix(), stat.S_IMODE(path.stat().st_mode), _sha256(path)])
    return hashlib.sha256(json.dumps(entries, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()


def source_revision(source):
    """An observed local HEAD is descriptive; dirty source is separately hashed."""
    if not (source / '.git').exists():
        return None
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_ALLOW_PROTOCOL='file', GIT_OPTIONAL_LOCKS='0')
    result = subprocess.run(['git', '-C', str(source), 'rev-parse', '--verify', 'HEAD'],
                            env=env, capture_output=True, text=True, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def build_wheel(root, key, wheelhouse, interpreter):
    component = ECOSYSTEM.component(key)
    source = require_source(root, component.key)
    project, build = project_metadata(source)
    if not project.get('version'):
        raise OfflineSourceError('Static project.version required')
    destination = Path(wheelhouse).expanduser().resolve(strict=True)
    if not destination.is_dir() or destination.is_relative_to(source) or destination.is_relative_to(root.resolve() / 'modules'):
        raise OfflineSourceError('Choose an existing wheelhouse outside the source checkout and embedded modules')
    # Do not resolve interpreter symlinks: a venv's executable may link to base Python.
    python = Path(interpreter).expanduser().absolute()
    if not python.is_file():
        raise OfflineSourceError('Build interpreter missing')
    verify_local_requirements(python, ['pip', *build['requires']], cwd=source)
    with tempfile.TemporaryDirectory(prefix='pah-source-build-', dir=destination) as temporary:
        scratch = Path(temporary)
        copied = scratch / 'source'
        copied.mkdir()
        output = scratch / 'wheel'
        output.mkdir()
        revision = source_revision(source)
        files = list(_source_files(source))
        for relative in files:
            target = copied / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relative, target)
        fingerprint = source_fingerprint(copied, files)
        if require_source(root, component.key) != source:
            raise OfflineSourceError('Canonical source changed during snapshot')
        log = scratch / 'build.log'
        try:
            _run([python, '-I', '-m', 'pip', '--disable-pip-version-check', '--no-input', '--no-cache-dir',
                  'wheel', '--no-index', '--no-deps', '--no-build-isolation', '--check-build-dependencies',
                  '--wheel-dir', output, copied], cwd=scratch, env=_offline_env(), log=log)
        except ProvisioningError as exc:
            raise OfflineSourceError(f'Local wheel build failed: {log.read_text(errors="replace") if log.exists() else exc}') from exc
        inventory = _inventory([output])
        _, canonical, _, Version = _packaging()
        if len(inventory) != 1:
            raise OfflineSourceError('Expected exactly one owner wheel')
        name, wheel = next(iter(inventory.items()))
        if wheel['name'] != canonical(component.package.distribution) or Version(wheel['version']) != Version(project['version']):
            raise OfflineSourceError('Built wheel identity/version does not match canonical source')
        if (require_source(root, component.key) != source or source_fingerprint(source) != fingerprint
                or source_revision(source) != revision):
            raise OfflineSourceError('Canonical source changed during wheel build; wheel not published')
        final = destination / name
        digest = _sha256(wheel['path'])
        # Same filesystem; hard-link publication is atomic and cannot replace.
        try:
            os.link(wheel['path'], final)
        except FileExistsError as exc:
            raise OfflineSourceError(f'Wheel already exists; preserved: {final}') from exc
    return {'schema': 'pah-offline-source-build@1', 'component_id': component.key, 'source': str(source),
            'wheel': str(final), 'sha256': digest, 'build_interpreter': str(python),
            'source_fingerprint': fingerprint, 'git_head': revision, 'installation_verified': False}


def _sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    sub = parser.add_subparsers(dest='command', required=True)
    build = sub.add_parser('build')
    build.add_argument('component')
    build.add_argument('--wheelhouse', required=True, type=Path)
    build.add_argument('--build-interpreter', required=True, type=Path)
    prepare = sub.add_parser('prepare-builder')
    prepare.add_argument('component')
    prepare.add_argument('--wheelhouse', required=True, type=Path, action='append')
    prepare.add_argument('--destination', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = (build_wheel(args.root, args.component, args.wheelhouse, args.build_interpreter)
                  if args.command == 'build' else prepare_builder(args.root, args.component, args.wheelhouse, args.destination))
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyError) as exc:
        print(f'Offline source build error: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
