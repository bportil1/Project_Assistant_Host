"""Offline end-to-end lifecycle regression with real Git, pip and isolated venv.

Minimal synthetic owner packages exercise the installation contract, not the
scientific applications themselves. No external remote or index is contacted.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from importlib import metadata
from unittest.mock import patch

from pah.components import ECOSYSTEM
from pah.managed_lifecycle import selected_scope
from pah.managed_sources import review_sources, execute_sources, blockers
from pah.managed_installation_state import InstallationRun, read_state
from pah.managed_readiness import observe
from pah.lifecycle import setup, LifecycleError, _venv_python
from pah.installation_actions import review_installation, execute_reviewed


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def commit(path, name):
    git(path, "add", ".")
    git(path, "commit", "-m", name)
    return git(path, "rev-parse", "HEAD")


def project(path, name, version, suffix=""):
    write(path/"pyproject.toml", f"""[build-system]
requires=["setuptools>=68", "wheel"]
build-backend="setuptools.build_meta"
[project]
name="{name}"
version="{version}"
{suffix}
""")
    write(path/".gitignore", ".venv/\n.pah/\n/modules/\n*.egg-info/\n__pycache__/\nbuild/\n")


def initialize(path):
    git(path, "init", "-b", "main")
    git(path, "config", "user.email", "fixture@example.invalid")
    git(path, "config", "user.name", "Local fixture")
    return commit(path, "initial")


def copy_tools(python):
    """Seed already-installed local tooling; no package index is consulted."""
    dest = Path(subprocess.check_output([str(python), "-I", "-c",
        "import sysconfig;print(sysconfig.get_path('purelib'))"], text=True).strip())
    for name in ("setuptools", "wheel", "packaging"):
        dist = metadata.distribution(name)
        for file in dist.files or []:
            if ".." in Path(file).parts or not dist.locate_file(file).is_file():
                continue
            target = dest / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dist.locate_file(file), target)


class ManagedLifecycleTest(unittest.TestCase):
    def test_fresh_stale_recovery_and_reviewed_gui(self):
        if any(not shutil.which(x) for x in ("git",)):
            self.skipTest("Git required")
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
                "PAH_LOCAL_ONLY":"1", "PIP_NO_INDEX":"1", "GIT_ALLOW_PROTOCOL":"file"}):
            base = Path(directory)
            root, shared, ml = (base/x for x in ("host", "PAH_Shared", "ML_Lab"))
            for path in (root, shared, ml):
                path.mkdir()
            project(root, "project-assistant-host", "0.9.15",
                    'dependencies=["pah-shared>=0.4.2,<0.5"]\n[tool.setuptools.packages.find]\ninclude=["pah*", "flask*"]')
            # Under test: actual PAH orchestration; only the installed fixture
            # native application factory and its optional framework are synthetic.
            write(root/"pah/__init__.py", """
from .runtime import RuntimeRegistry
from .labs import ModuleRegistry
class Map:
    def iter_rules(self): return ["/"]
class App:
    url_map=Map()
    def __init__(self):
        from importlib.metadata import entry_points
        r,m=RuntimeRegistry(),ModuleRegistry()
        for ep in entry_points(group="pah.runtimes"): r.register(ep.load())
        for ep in entry_points(group="pah.modules"): m.register(ep.load())
        self.extensions={"pah_runtime_registry":r,"pah_module_registry":m}
def create_app(**kwargs): return App()
""")
            write(root/"flask/__init__.py", "")
            write(root/"pah/runtime.py", """
class HostSurfaceRuntimeAdapter: pass
class RuntimeRegistry:
    def __init__(self, **kw): self.rows={}
    def register(self, obj):
        a=obj() if callable(obj) else obj
        self.rows[a.module_id]=a
        return a
    def get(self,key): return self.rows.get(key)
""")
            write(root/"pah/labs/__init__.py", """
class ModuleRegistry:
    def __init__(self): self.rows={}
    def register(self, obj):
        a=obj() if callable(obj) else obj
        self.rows[a.module_id]=a
        return a
    def get(self,key): return self.rows.get(key)
""")
            # The production policy probe is part of the fixture contract.
            from pah import shared_policy_probe, external_policy
            write(root/"pah/shared_policy_probe.py",
                "from .external_policy import SCHEMA, OPERATIONS\n" +
                "def contract_expectation(): return {'schema': SCHEMA, 'operations': {k:list(v) for k,v in OPERATIONS.items()}}\n" +
                "PROBE = " + repr(shared_policy_probe.PROBE))
            write(root/"pah/external_policy.py", "SCHEMA="+repr(external_policy.SCHEMA)+"\nOPERATIONS="+repr(external_policy.OPERATIONS))
            initialize(root)
            project(shared, "pah-shared", "0.4.2", '[tool.setuptools.packages.find]\nwhere=["src"]\n[tool.setuptools.package-data]\npah_shared=["static/*"]')
            write(shared/"src/pah_shared/__init__.py",
                  "from pathlib import Path\n__version__='0.4.2'\ndef static_asset(name): return Path(__file__).parent/'static'/name\n")
            write(shared/"src/pah_shared/runtime_policy.py", f"""
SCHEMA={external_policy.SCHEMA!r}
OPERATIONS={external_policy.OPERATIONS!r}
RUNTIME_POLICY_CONTRACT_VERSION=1
class ExternalPolicyError(PermissionError): pass
def runtime_policy_snapshot(**kw): return {{'contract_version':1,'base_external_permitted':False}}
def external_decision(*a,**kw): return {{'permitted':False}}
def require_external(*a,**kw): raise ExternalPolicyError()
""")
            for name in ECOSYSTEM.required_shared_assets:
                write(shared/"src/pah_shared/static"/name, "fixture asset "+name)
            actual_shared = os.environ.get("PAH_TEST_SHARED_SOURCE")
            if actual_shared:
                # Optional maintained-owner replay, still entirely local.
                shutil.rmtree(shared)
                shutil.copytree(Path(actual_shared), shared,
                                ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", "*.egg-info"))
            with (shared/".gitignore").open("a") as stream:
                stream.write("\n*.egg-info/\n__pycache__/\n")
            initial = initialize(shared)
            project(ml, "ml-lab", "0.32.0", '''[project.optional-dependencies]
ui=["pah-shared>=0.4.2,<0.5"]
[project.entry-points."pah.modules"]
ml_lab="ml_lab:manifest"
[project.entry-points."pah.runtimes"]
ml_lab="ml_lab:adapter"
[tool.setuptools.packages.find]
include=["ml_lab*", "numpy*", "pandas*", "sklearn*", "joblib*"]
''')
            write(ml/"ml_lab/__init__.py", """
from types import SimpleNamespace
def manifest(): return SimpleNamespace(module_id="ml_lab")
class adapter:
    module_id="ml_lab"
    def status(self): pass
    def launch(self): pass
""")
            write(ml/"ml_lab/ui/__init__.py", "from pah import App\ndef create_app(**kw): return App()\n")
            write(ml/"ml_lab/process_ui.py", "def configuration_from_environment(env): return {}\n")
            for name in ECOSYSTEM.component("ml_lab").package.imports[1:]:
                if name != "flask":
                    write(ml/Path(*name.split("."))/"__init__.py", "")
            initialize(ml)
            # Fresh machine: release defaults are known but blocked by global policy.
            scope = selected_scope(root, "custom", ["ml_lab"])
            plan = review_sources(root, scope["component_order"])
            self.assertTrue(blockers(plan))
            self.assertEqual(plan["acquisitions"][0]["plan"]["clone"]["remote"],
                             "git@github.com:bportil1/PAH_Shared.git")
            with self.assertRaises(LifecycleError):
                setup(root, profile="custom", components=["ml_lab"])
            self.assertFalse((root/"modules").exists())
            python = _venv_python(root)
            subprocess.run([sys.executable, "-m", "venv", str(root/".venv")], check=True)
            copy_tools(python)
            with patch.dict(os.environ, {"PAH_CLONE_URL_PAH_SHARED":str(shared),
                                         "PAH_CLONE_URL_ML_LAB":str(ml)}):
                self.assertEqual(setup(root), 0)
                keys = scope["component_order"]
                self.assertTrue(all(x["ok"] for x in observe(root, python, keys)["components"].values()))
                checkout = root/"modules/PAH_Shared"
                self.assertEqual(git(checkout,"rev-parse","HEAD"), initial)
                # A new compatible source commit with the same distribution
                # version must still invalidate startup/install evidence.
                write(shared/"src/pah_shared/static/table.css", "updated fixture")
                new = commit(shared, "update shared")
                self.assertEqual(setup(root), 0)
                self.assertEqual(git(checkout,"rev-parse","HEAD"),new)
                self.assertEqual(read_state(root)["receipts"]["pah_shared"]["source"]["revision"],new)
                # Incompatible stale installed owner is repaired in one local pip transaction.
                stale_path = base/"stale"
                shutil.copytree(shared, stale_path, ignore=shutil.ignore_patterns(".git"))
                stale_meta = stale_path/"pyproject.toml"
                stale_meta.write_text(stale_meta.read_text().replace('0.4.2','0.4.0'))
                subprocess.run([str(python), "-I", "-m", "pip", "install", "--no-index", "--no-deps",
                                "--no-build-isolation","-e",str(stale_path)],check=True)
                self.assertFalse(observe(root,python,["pah_shared"])["components"]["pah_shared"]["ok"])
                # Simulated interruption is recovered from actual state, not old tokens.
                InstallationRun(root, keys, "synchronize").invalidate_selected()
                self.assertEqual(setup(root),0)
                self.assertIsNotNone(read_state(root)["run"]["recovering_interrupted_run"])
                self.assertTrue(all(x["ok"] for x in observe(root,python,keys)["components"].values()))
                # Same reviewed GUI engine, including source content binding.
                request={"key":"ml_lab","mode":"offline","source_action":"reconcile"}
                review=review_installation(root,request)
                self.assertEqual(execute_reviewed(root,{"request":request,"plan_token":review["plan_token"]}),0)
                # Preserve dirty developer changes. They invalidate old evidence.
                local=checkout/"src/pah_shared/static/table.css"
                write(local,"local uncommitted edit")
                self.assertFalse(observe(root,python,["pah_shared"])["components"]["pah_shared"]["ok"])
                plan=review_sources(root,keys)
                self.assertTrue(any(x["key"]=="pah_shared" for x in plan["preserved"]))
                execute_sources(root,plan)
                self.assertEqual(local.read_text(),"local uncommitted edit")
                # Broken native factory must not be treated as ready.
                write(root/"modules/ML_Lab/ml_lab/ui/__init__.py",
                      "def create_app(**kw): raise RuntimeError('fixture route collision')\n")
                with self.assertRaises(LifecycleError):
                    setup(root)
                self.assertEqual(read_state(root)["run"]["state"],"failed")
                self.assertFalse(observe(root,python,["ml_lab"])["components"]["ml_lab"]["ok"])


if __name__ == "__main__":
    unittest.main()
