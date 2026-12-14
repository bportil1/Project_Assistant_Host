"""Owner provisioning must use the host policy, not standalone authorization."""
from pathlib import Path
import os
import subprocess

from pah import external_policy, lifecycle
from pah.components import BROWSER_ASSETS


def _setup(tmp_path, monkeypatch):
    root = tmp_path / "host"
    root.mkdir()
    workbench = tmp_path / "workbench"
    workbench.mkdir()
    (workbench / "pyproject.toml").write_text('[project]\nname="research-document-workbench"\nversion="0.6.14"\n')
    monkeypatch.setenv("PAH_SOURCE_TECH_DOCUMENTS", str(workbench))
    monkeypatch.setattr("pah.source_locations._editable_install_path", lambda *_: None)
    asset = next(a for a in BROWSER_ASSETS if a.key == "workbench_preview")
    script = workbench / "scripts/vendor_preview.py"
    script.parent.mkdir()
    script.touch()
    monkeypatch.setattr(lifecycle, "BROWSER_ASSETS", (asset,))
    for key in ("PAH_LOCAL_ONLY", "PIP_NO_INDEX", "GIT_ALLOW_PROTOCOL", "PAH_EXTERNAL_POLICY_FILE", "PAH_EXTERNAL_POLICY_REVISION", "PAH_EXTERNAL_POLICY_ALLOW"):
        monkeypatch.delenv(key, raising=False)
    return root, workbench, asset


def test_workbench_preview_provisioning_binds_live_host_policy(tmp_path, monkeypatch):
    root, workbench, asset = _setup(tmp_path, monkeypatch)
    calls = []
    def fake(command, **kwargs):
        calls.append((command, kwargs))
        for marker in asset.markers:
            path = lifecycle._asset_path(root, asset, marker)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(lifecycle, "_run", fake)
    assert lifecycle.provision_assets(root, Path("/fake/python"))
    assert not calls
    enabled = external_policy.configure_policy(root, allow_external=True,
        expected_revision=external_policy.policy_snapshot(root)["revision"], acknowledge_risk=True)
    assert not lifecycle.provision_assets(root, Path("/fake/python"))
    command, kwargs = calls[0]
    assert command == [Path("/fake/python"), workbench / "scripts/vendor_preview.py"]
    assert kwargs["env"]["PAH_EXTERNAL_POLICY_FILE"] == str(external_policy.policy_path(root))
    assert kwargs["env"]["PAH_EXTERNAL_POLICY_REVISION"] == enabled["revision"]
    assert kwargs["env"]["PAH_EXTERNAL_POLICY_ALLOW"] == "1"
    assert "PAH_EXTERNAL_POLICY_ALLOW" not in os.environ
    # The complete local asset set remains usable after permission revocation.
    external_policy.configure_policy(root, allow_external=False, expected_revision=enabled["revision"])
    assert not lifecycle.provision_assets(root, Path("/fake/python"))
    assert lifecycle.provision_assets(root, Path("/fake/python"), force=True)
    assert len(calls) == 1


def test_revocation_after_initial_review_prevents_provisioning(tmp_path, monkeypatch):
    root, _, _ = _setup(tmp_path, monkeypatch)
    enabled = external_policy.configure_policy(root, allow_external=True,
        expected_revision=external_policy.policy_snapshot(root)["revision"], acknowledge_risk=True)
    real = lifecycle.bind_runtime_policy
    def revoke_then_bind(*args, **kwargs):
        external_policy.configure_policy(root, allow_external=False, expected_revision=enabled["revision"])
        return real(*args, **kwargs)
    monkeypatch.setattr(lifecycle, "bind_runtime_policy", revoke_then_bind)
    monkeypatch.setattr(lifecycle, "_run", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("script executed")))
    assert "no longer permits" in lifecycle.provision_assets(root, Path("/fake/python"))[0]
