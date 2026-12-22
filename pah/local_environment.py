"""Prepare or repair the managed host environment from a trusted local wheelhouse.

No sources are acquired. The selected sources must already be in modules/.
The wheelhouse must include build tools and third-party dependencies for the
selected profile. Existing environments are preserved and reconciled in place.
"""
from __future__ import annotations

import argparse
from email.parser import BytesParser
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile
from uuid import uuid4


def _local_env():
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("PIP_", "PYTHON", "GIT_"))}
    env.update(PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1",
               PIP_NO_INPUT="1", PAH_LOCAL_ONLY="1", GIT_ALLOW_PROTOCOL="file")
    return env


def _freeze_wheels(directory, destination):
    """Copy only local wheels and reject dependency URLs before invoking pip."""
    directory = Path(directory).expanduser().resolve(strict=True)
    if not directory.is_dir():
        raise ValueError("Wheelhouse must be a local directory.")
    count = 0
    for wheel in sorted(directory.glob("*.whl")):
        if wheel.is_symlink() or not wheel.is_file():
            raise ValueError(f"Wheel must be a regular file: {wheel.name}")
        copy = destination / wheel.name
        shutil.copyfile(wheel, copy)
        with zipfile.ZipFile(copy) as archive:
            names = [n for n in archive.namelist()
                     if n.count("/") == 1 and n.endswith(".dist-info/METADATA")]
            if len(names) != 1:
                raise ValueError(f"Invalid wheel metadata: {wheel.name}")
            metadata = BytesParser().parsebytes(archive.read(names[0]))
            for requirement in metadata.get_all("Requires-Dist", []):
                if "@" in requirement or "://" in requirement:
                    raise ValueError(f"Direct dependency references are unsupported: {wheel.name}")
        count += 1
    if not count:
        raise ValueError("No wheels found in the selected wheelhouse.")


def _run(command, root):
    subprocess.run([str(x) for x in command], cwd=root, env=_local_env(), check=True)


def _python(root):
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def prepare(root, wheelhouse, profile=None, components=()):
    root = Path(root).resolve()
    if not (root / "pyproject.toml").is_file():
        raise ValueError("Select the PAH source root.")
    if (root / ".venv").is_symlink():
        raise ValueError("The host .venv must be a real directory.")
    with tempfile.TemporaryDirectory(prefix="pah-local-wheels-") as temp:
        wheels = Path(temp)
        _freeze_wheels(wheelhouse, wheels)
        python = _python(root)
        if not python.is_file():
            if (root / ".venv").exists():
                raise ValueError("Incomplete .venv exists. Preserve it and move it aside before creating a new environment.")
            _run([sys.executable, "-I", "-m", "venv", root / ".venv"], root)
        cfg = root / ".venv/pyvenv.cfg"
        settings = dict((k.strip().lower(), v.strip().lower())
                        for k, v in (line.split("=", 1) for line in cfg.read_text().splitlines() if "=" in line))
        if settings.get("include-system-site-packages") != "false":
            raise ValueError("The host .venv must disable system site-packages.")
        # Existing installed metadata can also contain direct references.
        check = ("import importlib.metadata as m; "
                 "bad=[d.metadata.get('Name','?') for d in m.distributions() "
                 "if any('@' in r or '://' in r for r in (d.requires or []))]; "
                 "assert not bad, 'Installed direct-reference dependencies: '+str(bad)")
        _run([python, "-I", "-c", check], root)
        pip = [python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
               "--no-input", "--no-cache-dir", "install", "--no-index",
               "--only-binary=:all:", "--find-links", wheels]
        bootstrap = ["packaging>=23", "setuptools>=68", "wheel"]
        if sys.version_info < (3, 11):
            bootstrap.append("tomli>=2")
        _run([*pip, *bootstrap], root)
        # Resolve the same selected source contracts as managed setup. The
        # target interpreter supplies packaging and TOML support.
        request = json.dumps({"profile": profile, "components": list(components)})
        snippet = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from pah.managed_lifecycle import selected_scope
from pah.managed_environment import records, preflight
from pah.offline_source_builds import project_metadata
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.markers import default_environment
request = json.loads(sys.argv[2])
root = Path(sys.argv[1])
scope = selected_scope(root, request['profile'], request['components'])
rows = records(root, scope['component_order'])
# Validate owner identities, versions, extras and shared capabilities before
# asking pip to resolve third-party wheels.
preflight(root, rows, offline=False)
owners = {canonicalize_name(r['distribution']) for r in rows}
requirements = []
for row in rows:
    project, build = project_metadata(Path(row['path']))
    groups = [(build['requires'], ''), (project.get('dependencies', []), '')]
    if row['extra']:
        groups.append((project.get('optional-dependencies', {}).get(row['extra'], []), row['extra']))
    for group, extra in groups:
        for raw in group:
            req = Requirement(raw)
            if req.url:
                raise ValueError('Direct references are unsupported')
            if req.marker and not req.marker.evaluate({**default_environment(), 'extra': extra}):
                continue
            if canonicalize_name(req.name) not in owners:
                req.marker = None
                requirements.append(str(req))
print(json.dumps(list(dict.fromkeys(requirements))))
"""
        output = subprocess.check_output([str(python), "-I", "-c", snippet, str(root), request],
                                         cwd=root, env=_local_env(), text=True)
        requirements = json.loads(output)
        if requirements:
            _run([*pip, *requirements], root)
        args = [python, "-I", "-c",
                "import sys; sys.path.insert(0,sys.argv.pop(1)); "
                "from pah.lifecycle import main; sys.exit(main())",
                root, "--root", root, "setup", "--no-shared-acquisition"]
        if profile is not None:
            args += ["--profile", profile]
        for key in components:
            args += ["--component", key]
        _run(args, root)



def rebuild(root, wheelhouse, profile=None, components=()):
    """Replace the environment explicitly, retaining the old tree for recovery.

    Run from outside the managed venv after stopping PAH and its applications.
    Source trees are preserved. A failed new environment is also retained.
    """
    root = Path(root).resolve()
    environment = root / ".venv"
    if Path(sys.prefix).resolve() == environment.resolve():
        raise ValueError("Run --rebuild with a system Python outside the PAH .venv.")
    if environment.is_symlink() or not environment.is_dir():
        raise ValueError("--rebuild requires an existing real .venv directory.")
    state = root / ".pah"
    backups = state / "environment-backups"
    if state.is_symlink() or backups.is_symlink():
        raise ValueError("Invalid environment backup directory.")
    backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    backup = backups / ("previous-" + uuid4().hex)
    os.rename(environment, backup)
    print(f"Previous environment preserved at {backup}", flush=True)
    try:
        prepare(root, wheelhouse, profile, components)
    except BaseException:
        failed = backups / ("failed-" + uuid4().hex)
        if environment.exists() or environment.is_symlink():
            os.rename(environment, failed)
            print(f"Incomplete new environment preserved at {failed}", flush=True)
        os.rename(backup, environment)
        print("Previous environment restored. Run setup again to refresh verification evidence.", flush=True)
        raise
    return backup


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--wheelhouse", type=Path, required=True)
    parser.add_argument("--rebuild", action="store_true",
                        help="Preserve the old .venv and create a fresh one; run outside the PAH venv")
    parser.add_argument("--profile")
    parser.add_argument("--component", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        operation = rebuild if args.rebuild else prepare
        operation(args.root, args.wheelhouse, args.profile, args.component)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Local environment preparation failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
