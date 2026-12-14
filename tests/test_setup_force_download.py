"""Opt-in missing-source bootstrap, tested exclusively with local Git repos."""
from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from pah.components import BROWSER_ASSETS
from pah.lifecycle import _asset_path, _parser
from pah.source_clone import CloneError, _clone_url, clone_missing_sources
from pah.source_locations import DISTRIBUTIONS, SOURCE_NAMES


def _sources_except(tmp_path: Path, excluded: str) -> Path:
    root = tmp_path / "Project_Assistant_Host"
    root.mkdir()
    for key, name in SOURCE_NAMES.items():
        if key == excluded:
            continue
        folder = tmp_path / name
        folder.mkdir()
        (folder / "pyproject.toml").write_text(
            f'[project]\nname = "{DISTRIBUTIONS[key]}"\nversion = "0.0.0"\n', encoding="utf-8"
        )
    return root


def _local_source_remote(tmp_path: Path, key: str) -> Path:
    seed = tmp_path / "seed"
    seed.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=seed, check=True)
    subprocess.run(["git", "config", "user.name", "tests"], cwd=seed, check=True)
    subprocess.run(["git", "config", "user.email", "tests@local"], cwd=seed, check=True)
    (seed / "pyproject.toml").write_text(
        f'[project]\nname = "{DISTRIBUTIONS[key]}"\nversion = "0.4.0"\n', encoding="utf-8"
    )
    subprocess.run(["git", "add", "."], cwd=seed, check=True)
    subprocess.run(["git", "commit", "-qm", "test"], cwd=seed, check=True)
    return seed


def test_force_download_flag_is_explicit():
    assert _parser().parse_args(["setup", "--force-download"]).clone_missing is True
    assert _parser().parse_args(["setup", "--clone-missing"]).clone_missing is True
    assert _parser().parse_args(["setup"]).clone_missing is False


def test_missing_standalone_source_clone_from_local_remote(tmp_path, monkeypatch):
    root = _sources_except(tmp_path, "pah_shared")
    source = _local_source_remote(tmp_path, "pah_shared")
    target = tmp_path / "PAH_Shared"
    monkeypatch.setenv("PAH_CLONE_URL_PAH_SHARED", str(source))
    monkeypatch.delenv("PIP_NO_INDEX", raising=False)
    monkeypatch.delenv("PAH_LOCAL_ONLY", raising=False)
    assert clone_missing_sources(root) == []
    assert (target / "pyproject.toml").exists()
    assert (target / ".git").is_dir()
    # Re-running must not clone/fetch/update any existing directory.
    (target / "private.txt").write_text("keep", encoding="utf-8")
    monkeypatch.setenv("PAH_CLONE_URL_PAH_SHARED", "/nonexistent/remote")
    assert clone_missing_sources(root) == []
    assert (target / "private.txt").read_text() == "keep"


def test_existing_noninstallable_directory_is_preserved(tmp_path, monkeypatch):
    root = _sources_except(tmp_path, "pah_shared")
    path = tmp_path / "PAH_Shared"
    path.mkdir()
    (path / "private.txt").write_text("preserve")
    monkeypatch.setenv("PAH_CLONE_URL_PAH_SHARED", "/not/a/repo")
    errors = clone_missing_sources(root)
    assert len(errors) == 1 and "will not overwrite" in errors[0]
    assert (path / "private.txt").read_text() == "preserve"


def test_dry_run_never_creates_or_clones(tmp_path, monkeypatch):
    root = _sources_except(tmp_path, "pah_shared")
    monkeypatch.setenv("PAH_CLONE_DRY_RUN", "1")
    monkeypatch.setenv("PAH_CLONE_URL_PAH_SHARED", "/not/a/repo")
    assert clone_missing_sources(root) == []
    assert not (tmp_path / "PAH_Shared").exists()


def test_no_network_when_offline_required(tmp_path, monkeypatch):
    from pah.source_clone import acquire_git
    root = _sources_except(tmp_path, "pah_shared")
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    with pytest.raises(CloneError, match="local-only"):
        acquire_git(root, "pah_shared", remote="https://example.invalid/shared.git", allow_network=True)


def test_owner_hint_does_not_authorize_inferred_url(monkeypatch):
    monkeypatch.setenv("PAH_CLONE_OWNER", "test-account")
    monkeypatch.delenv("PAH_CLONE_URL_PYPIQUE", raising=False)
    with pytest.raises(CloneError, match="no explicit remote"):
        _clone_url("pypique")
    monkeypatch.setenv("PAH_CLONE_URL_PYPIQUE", "ssh://git@example.invalid/group/pyPIQUE.git")
    assert _clone_url("pypique")[0] == "ssh://git@example.invalid/group/pyPIQUE.git"


def test_workbench_assets_follow_configured_standalone_source(tmp_path, monkeypatch):
    root = tmp_path / "host"
    root.mkdir()
    location = tmp_path / "separate" / "Research_Document_Workbench"
    location.mkdir(parents=True)
    (location / "pyproject.toml").write_text('[project]\nname="research-document-workbench"\n')
    monkeypatch.setenv("PAH_SOURCE_TECH_DOCUMENTS", str(location))
    asset = next(item for item in BROWSER_ASSETS if item.key == "workbench_reveal")
    script = _asset_path(root, asset, asset.script)
    assert script == location / "scripts/vendor_reveal.py"
