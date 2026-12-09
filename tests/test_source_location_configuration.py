"""Regression tests for external standalone checkouts and UI source resolution."""
from __future__ import annotations

from pathlib import Path
import os
import subprocess

import pytest

from pah.components import GIT_COMPONENTS, PYTHON_COMPONENTS
from pah.component_versions import ComponentVersionManager, component_version_snapshot
from pah.lifecycle import preflight_standalone_sources, git_component_snapshot
from pah.shared_bootstrap import declared_constraints, _sources
from pah.source_locations import (
    SourceLocationError, configure_source, source_path,
    resolved_git_component, resolved_python_component,
)


def _make_source(path: Path, name: str = "fixture") -> Path:
    path.mkdir(parents=True)
    (path / "pyproject.toml").write_text(f'[project]\nname="{name}"\n', encoding="utf8")
    return path


def test_external_source_location_config_applies_to_setup_and_updater(tmp_path, monkeypatch):
    root = tmp_path / "checkout" / "Project_Assistant_Host"
    root.mkdir(parents=True)
    (root / "pyproject.toml").write_text('[project]\nname="project-assistant-host"\n')
    path = _make_source(tmp_path / "other" / "arbitrary-name", name="pyPIQUE")
    manager = ComponentVersionManager(root)
    saved = manager.set_source_location("pypique", str(path))
    item = next(x for x in saved["components"] if x["key"] == "pypique")
    assert item["resolved_path"] == str(path)
    assert item["source_available"] is True
    assert item["git_available"] is False
    assert item["status"] == "source_only"
    assert "source_locations.json" in str(root / ".pah" / "source_locations.json")
    py = next(c for c in PYTHON_COMPONENTS if c.key == "pypique")
    installable = resolved_python_component(root, py)
    assert installable.path == str(path)
    assert installable.install_spec == f"{path}[full]"
    preflight_standalone_sources(root)
    manager.set_source_location("pypique", None)
    assert source_path(root, "pypique") == (root.parent / "pyPIQUE").resolve()


def test_external_git_root_supports_local_status(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    repo = _make_source(tmp_path / "outside" / "my-pypique", name="pyPIQUE")
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Research"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "pyproject.toml"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "Initial"], check=True, capture_output=True)
    configure_source(root, "pypique", str(repo))
    item = ComponentVersionManager(root).snapshot()["components"][1]
    assert item["key"] == "pypique"
    assert item["status"] == "remote_unknown"
    assert item["git_available"] is True
    assert item["checked_out"]
    assert item["owner_repo"] is None
    assert not (root / "modules").exists()


def test_nested_or_embedded_sources_are_rejected_even_if_installable(tmp_path):
    root = tmp_path / "host"
    root.mkdir()
    bad = _make_source(root / "modules" / "pypique", name="pyPIQUE")
    with pytest.raises(SourceLocationError, match="outside PAH"):
        configure_source(root, "pypique", str(bad))
    parent = tmp_path / "outside"
    parent.mkdir()
    subprocess.run(["git", "init", str(parent)], capture_output=True, check=True)
    child = _make_source(parent / "child", name="pyPIQUE")
    with pytest.raises(SourceLocationError, match="inside another Git checkout"):
        configure_source(root, "pypique", str(child))


def test_unknown_component_relative_and_non_installable_paths_fail(tmp_path):
    root = tmp_path / "host"
    root.mkdir()
    with pytest.raises(SourceLocationError, match="Unrecognized"):
        configure_source(root, "other", str(tmp_path))
    with pytest.raises(SourceLocationError, match="absolute"):
        configure_source(root, "pypique", "../source")
    with pytest.raises(SourceLocationError, match="No installable"):
        configure_source(root, "pypique", str(tmp_path))
    assert not (root / ".pah" / "source_locations.json").exists()


def test_shared_source_constraints_come_from_configured_standalone_location(tmp_path):
    root = tmp_path / "host"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname="project-assistant-host"\n')
    selected = _make_source(tmp_path / "different" / "ml")
    (selected / "pyproject.toml").write_text('[project]\nname="ml_lab"\n[project.optional-dependencies]\nui=["pah-shared>=0.4,<0.5"]\n')
    configure_source(root, "ml_lab", str(selected))
    assert declared_constraints(root) == (">=0.4,<0.5",)
    shared = _make_source(tmp_path / "libs" / "shared", name="pah-shared")
    configure_source(root, "pah_shared", str(shared))
    assert _sources(root) == (shared,)


def test_zip_source_is_not_updated_as_parent_git_checkout(tmp_path):
    parent = tmp_path / "parent"
    parent.mkdir()
    subprocess.run(["git", "init", str(parent)], capture_output=True, check=True)
    raw = _make_source(parent / "zip")
    root = tmp_path / "host"
    root.mkdir()
    component = next(c for c in GIT_COMPONENTS if c.key == "pypique")
    # Direct Git-status checks refuse to misidentify the parent as the source owner.
    detached = component.__class__(**{**component.__dict__, "path": str(raw)})
    assert git_component_snapshot(root, detached)["ok"] is False


def test_environment_source_override_is_not_overwritten_by_ui(tmp_path, monkeypatch):
    root = tmp_path / "host"
    root.mkdir()
    source = _make_source(tmp_path / "special", name="pyPIQUE")
    monkeypatch.setenv("PAH_SOURCE_PYPIQUE", str(source))
    assert source_path(root, "pypique") == source
    with pytest.raises(SourceLocationError, match="Environment override"):
        configure_source(root, "pypique", str(source))


def test_static_component_source_controls_exist():
    base = Path(__file__).resolve().parents[1]
    script = (base / "pah/web/static/pah.js").read_text()
    template = (base / "pah/web/templates/index.html").read_text()
    app = (base / "pah/app.py").read_text()
    assert "/api/components/source" in script
    assert '@app.post("/api/components/source")' in app
    assert "componentVersionsSharedSource" in template
    assert "Locate source" in script
    assert "Git update unavailable for source-only" in script


def test_wrong_package_identity_is_rejected(tmp_path):
    root = tmp_path / "host"
    root.mkdir()
    source = _make_source(tmp_path / "unrelated", name="unrelated-library")
    with pytest.raises(SourceLocationError, match="not expected"):
        configure_source(root, "pypique", str(source))


def test_existing_editable_install_metadata_discovered_locally(tmp_path, monkeypatch):
    from importlib import metadata
    import json
    root = tmp_path / "host"
    root.mkdir()
    source = _make_source(tmp_path / "outside" / "pyPIQUE", name="pyPIQUE")
    class Dist:
        def read_text(self, name):
            assert name == "direct_url.json"
            return json.dumps({"url": source.as_uri(), "dir_info": {"editable": True}})
    monkeypatch.setattr(metadata, "distribution", lambda name: Dist())
    assert source_path(root, "pypique") == source


def test_git_update_fast_forwards_current_tracked_branch_without_switching(tmp_path, monkeypatch):
    import pah.component_versions as cv
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    original = tmp_path / "original"
    original.mkdir()
    subprocess.run(["git", "init", "-b", "custom-main", str(original)], check=True, capture_output=True)
    for key, value in (("user.name", "Research"), ("user.email", "test@example.invalid")):
        subprocess.run(["git", "-C", str(original), "config", key, value], check=True)
    (original / "pyproject.toml").write_text('[project]\nname="pyPIQUE"\n')
    subprocess.run(["git", "-C", str(original), "add", "pyproject.toml"], check=True)
    subprocess.run(["git", "-C", str(original), "commit", "-m", "first"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(original), "remote", "add", "origin", str(remote)], check=True)
    subprocess.run(["git", "-C", str(original), "push", "-u", "origin", "custom-main"], check=True, capture_output=True)
    work = tmp_path / "source" / "renamed-pypique"
    work.parent.mkdir()
    subprocess.run(["git", "clone", "-b", "custom-main", str(remote), str(work)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(work), "config", "user.name", "Research"], check=True)
    subprocess.run(["git", "-C", str(work), "config", "user.email", "test@example.invalid"], check=True)
    (original / "example.txt").write_text("second\n")
    subprocess.run(["git", "-C", str(original), "add", "example.txt"], check=True)
    subprocess.run(["git", "-C", str(original), "commit", "-m", "second"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(original), "push"], check=True, capture_output=True)
    root = tmp_path / "host"
    root.mkdir()
    configure_source(root, "pypique", str(work))
    manager = ComponentVersionManager(root)
    manager.fetch(["pypique"])
    before = next(x for x in manager.snapshot()["components"] if x["key"] == "pypique")
    assert before["behind"] == 1 and before["status"] == "update_available"
    monkeypatch.setattr(cv, "_install_selected", lambda *_: pytest.fail("Repository update must not install"))
    reviewed = manager.plan_update(["pypique"])["plans"][0]
    finished = manager.update(["pypique"], plan_tokens={"pypique": reviewed["plan_token"]})
    assert finished["installs"] == []
    item = next(x for x in finished["components"] if x["key"] == "pypique")
    assert item["branch"] == "custom-main"
    assert item["status"] == "current"
    assert (work / "example.txt").read_text() == "second\n"
    assert item["checked_out"] != before["checked_out"]
    assert not (root / "modules").exists()
