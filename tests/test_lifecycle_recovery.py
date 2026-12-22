"""Local regression tests for managed lifecycle reporting and ZIP refresh."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from pah.application_readiness import application_readiness
from pah.shared_bootstrap import satisfies_all, SharedBootstrapError
from pah.source_refresh import refresh_zip
from pah.source_locations import SourceLocationError
from pah.managed_installation_state import _publish, read_state, SCHEMA


class LifecycleRecoveryTest(unittest.TestCase):
    def test_packaging_constraints(self):
        self.assertTrue(satisfies_all("0.4.2", (">=0.4.0,<0.5", ">=0.4.2,<0.5")))
        self.assertTrue(satisfies_all("0.4.2", ("~=0.4.0",)))
        self.assertFalse(satisfies_all("0.4.2", ("==0.4.0",)))
        self.assertFalse(satisfies_all("0.4.2", (">=0.4.3",)))
        with self.assertRaises(SharedBootstrapError):
            satisfies_all("0.4.2", ("invalid",))

    def test_manifest_does_not_prove_installation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = SimpleNamespace(standalone_eligible=True, resolved_path="/source", diagnostic="valid")
            python = root / "python"
            python.touch()
            with patch("pah.application_readiness.resolve_source", return_value=source), \
                 patch("pah.application_readiness._venv_python", return_value=python), \
                 patch("pah.application_readiness.observe") as observe:
                state = application_readiness(root, ["ml_lab"], manifest_ids=["ml_lab"],
                                              native_runtime_ids=["ml_lab"])["ml_lab"]
                self.assertTrue(state["registered"])
                self.assertFalse(state["installed"])
                self.assertFalse(state["ready"])
                self.assertEqual(state["status"], "reconciliation_required")
                observe.assert_not_called()

    def test_registered_runtime_and_running_environment_required(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _publish(root, {"schema": SCHEMA, "run": None, "receipts": {"ml_lab": {}}})
            python = root / "python"
            python.touch()
            source = SimpleNamespace(standalone_eligible=True, resolved_path="/source", diagnostic="valid")
            observation = {"components": {"ml_lab": {"ok": True, "version": "1.0"}}}
            with patch("pah.application_readiness.resolve_source", return_value=source), \
                 patch("pah.application_readiness._venv_python", return_value=python), \
                 patch("pah.application_readiness.observe", return_value=observation), \
                 patch.object(sys, "prefix", str(root / ".venv")):
                state = application_readiness(root, ["ml_lab"], manifest_ids=["ml_lab"],
                                              native_runtime_ids=[])["ml_lab"]
                self.assertTrue(state["installed"])
                self.assertFalse(state["registered"])
                self.assertEqual(state["status"], "registration_failed")
                state = application_readiness(root, ["ml_lab"], manifest_ids=["ml_lab"],
                                              native_runtime_ids=["ml_lab"])["ml_lab"]
                self.assertTrue(state["ready"])

    def test_refresh_preserves_old_source_and_invalidates_receipts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "host"
            target = root / "modules" / "PAH_Shared"
            target.mkdir(parents=True)
            (target / "pyproject.toml").write_text('[project]\nname="pah-shared"\nversion="0.4.0"\n')
            (target / "local-notes.txt").write_text("preserve me")
            archive = Path(temp) / "shared.zip"
            with zipfile.ZipFile(archive, "w") as out:
                out.writestr("shared/pyproject.toml", '[project]\nname="pah-shared"\nversion="0.4.2"\n')
            _publish(root, {"schema": SCHEMA, "run": None, "receipts": {"pah": {}, "ml_lab": {}}})
            result = refresh_zip(root, "pah_shared", archive)
            self.assertIn("0.4.2", (target / "pyproject.toml").read_text())
            self.assertEqual((Path(result["backup"]) / "local-notes.txt").read_text(), "preserve me")
            self.assertEqual(read_state(root)["receipts"], {})

    def test_invalid_archive_leaves_source_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "host"
            target = root / "modules" / "PAH_Shared"
            target.mkdir(parents=True)
            original = '[project]\nname="pah-shared"\nversion="0.4.0"\n'
            (target / "pyproject.toml").write_text(original)
            archive = Path(temp) / "bad.zip"
            with zipfile.ZipFile(archive, "w") as out:
                out.writestr("../escape", "invalid")
            with self.assertRaises(SourceLocationError):
                refresh_zip(root, "pah_shared", archive)
            self.assertEqual((target / "pyproject.toml").read_text(), original)

    def test_git_source_is_never_replaced(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "host"
            target = root / "modules" / "PAH_Shared"
            target.mkdir(parents=True)
            (target / "pyproject.toml").write_text('[project]\nname="pah-shared"\n')
            subprocess.run(["git", "init", "-q", str(target)], check=True)
            archive = Path(temp) / "shared.zip"
            archive.touch()
            with self.assertRaises(SourceLocationError):
                refresh_zip(root, "pah_shared", archive)
            self.assertTrue((target / ".git").is_dir())


class LocalWheelhouseTest(unittest.TestCase):
    def test_freeze_rejects_direct_references(self):
        from pah.local_environment import _freeze_wheels
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, frozen = root / "source", root / "frozen"
            source.mkdir()
            frozen.mkdir()
            with zipfile.ZipFile(source / "example-1-py3-none-any.whl", "w") as out:
                out.writestr("example-1.dist-info/METADATA",
                             "Name: example\nVersion: 1\nRequires-Dist: other @ https://example.invalid/other.whl\n")
            with self.assertRaises(ValueError):
                _freeze_wheels(source, frozen)

    def test_local_environment_drops_inherited_pip_configuration(self):
        from pah.local_environment import _local_env
        import os
        with patch.dict(os.environ, {"PIP_INDEX_URL": "https://example.invalid", "PYTHONPATH": "/other"}):
            env = _local_env()
        self.assertNotIn("PIP_INDEX_URL", env)
        self.assertNotIn("PYTHONPATH", env)
        self.assertEqual(env["PIP_NO_INDEX"], "1")
        self.assertEqual(env["PAH_LOCAL_ONLY"], "1")

    def test_failed_rebuild_restores_previous_environment(self):
        from pah.local_environment import rebuild
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / ".venv").mkdir()
            (root / ".venv" / "original").write_text("old")
            def fail(*args):
                (root / ".venv").mkdir()
                (root / ".venv" / "partial").write_text("new")
                raise ValueError("fixture failure")
            with patch("pah.local_environment.prepare", side_effect=fail):
                with self.assertRaisesRegex(ValueError, "fixture failure"):
                    rebuild(root, root)
            self.assertEqual((root / ".venv" / "original").read_text(), "old")
            failed = list((root / ".pah/environment-backups").glob("failed-*"))
            self.assertEqual(len(failed), 1)
            self.assertTrue((failed[0] / "partial").is_file())


if __name__ == "__main__":
    unittest.main()
