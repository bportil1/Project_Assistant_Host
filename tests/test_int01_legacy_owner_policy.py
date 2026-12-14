"""Canonical binding for trusted legacy adapters without process-global mutation."""
import json
import os
import subprocess
import sys

import pytest

from pah import external_policy as policy
from pah.runtime import RuntimeRegistry


def test_legacy_adapter_receives_canonical_live_binding(tmp_path, monkeypatch):
    pytest.importorskip("pah_shared.runtime_policy")
    for key in ("PAH_LOCAL_ONLY", "PIP_NO_INDEX", "GIT_ALLOW_PROTOCOL", "PAH_EXTERNAL_POLICY_ALLOW",
                "PAH_EXTERNAL_POLICY_FILE", "PAH_EXTERNAL_POLICY_REVISION"):
        monkeypatch.delenv(key, raising=False)
    root = tmp_path / "host"
    root.mkdir()
    policy.configure_policy(root, allow_external=True, acknowledge_risk=True,
                            expected_revision=policy.policy_snapshot(root)["revision"])
    class Owner:
        module_id = "pypique"
        def status(self, **kwargs):
            return {"module_id": self.module_id, "available": True}
        def launch(self, **kwargs):
            pytest.fail("Legacy unbound launch was used")
        def launch_with_policy(self, *, context, detached, bind_child_environment):
            self.env = {**os.environ, "PAH_EXTERNAL_POLICY_FILE": "/forged", "PAH_EXTERNAL_POLICY_ALLOW": "1"}
            bind_child_environment(self.env)
            return {"module_id": self.module_id, "launched": True, "presentation": "url", "url": "http://127.0.0.1:8766/"}
    owner = Owner()
    registry = RuntimeRegistry((owner,), policy_root=root)
    assert registry.launch("pypique").launched
    assert owner.env["PAH_EXTERNAL_POLICY_FILE"] == str(policy.policy_path(root))
    assert "PAH_EXTERNAL_POLICY_FILE" not in os.environ
    code = "from pah_shared.runtime_policy import external_decision; import json; print(json.dumps(external_decision('research_service')))"
    def observe():
        completed = subprocess.run([sys.executable, "-c", code], env=owner.env, capture_output=True, text=True, check=True)
        return json.loads(completed.stdout)
    assert observe()["permitted"]
    policy.configure_policy(root, allow_external=False, expected_revision=policy.policy_snapshot(root)["revision"])
    assert not observe()["permitted"]
    assert observe()["policy_changed_since_launch"]
    assert registry.launch("pypique").launched
    assert owner.env["PAH_EXTERNAL_POLICY_ALLOW"] == "0"


def test_pypique_adapter_receives_policy_before_child_launch(tmp_path, monkeypatch):
    owner = pytest.importorskip("pique_py.integrations.pah")
    for key in ("PAH_LOCAL_ONLY", "PIP_NO_INDEX", "GIT_ALLOW_PROTOCOL", "PAH_EXTERNAL_POLICY_ALLOW",
                "PAH_EXTERNAL_POLICY_FILE", "PAH_EXTERNAL_POLICY_REVISION"):
        monkeypatch.delenv(key, raising=False)
    root = tmp_path / "host"
    root.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    policy.configure_policy(root, allow_external=True, acknowledge_risk=True,
                            expected_revision=policy.policy_snapshot(root)["revision"])
    monkeypatch.setattr(owner, "_visual_runtime_available", lambda: True)
    monkeypatch.setattr(owner, "resolve_visualizer_port", lambda *a: 18766)
    monkeypatch.setattr(owner.time, "sleep", lambda _: None)
    launched = []
    class Child:
        pid = 12345
        def poll(self):
            return None
    def fake_popen(command, **kwargs):
        launched.append(kwargs["env"])
        return Child()
    monkeypatch.setattr(owner.subprocess, "Popen", fake_popen)
    from pah.contracts import ModuleContext
    context = ModuleContext(project_root=project, working_root=project)
    adapter = owner.PyPIQUERuntimeAdapter()
    registry = RuntimeRegistry((adapter,), policy_root=root)
    assert registry.launch("pypique", context).launched
    assert launched[0]["PAH_EXTERNAL_POLICY_ALLOW"] == "1"
    assert launched[0]["PAH_EXTERNAL_POLICY_FILE"] == str(policy.policy_path(root))
    assert "PAH_EXTERNAL_POLICY_FILE" not in os.environ
    policy.configure_policy(root, allow_external=False, expected_revision=policy.policy_snapshot(root)["revision"])
    # Existing children retain the launch binding; the shared reader observes live denial.
    fresh = RuntimeRegistry((owner.PyPIQUERuntimeAdapter(),), policy_root=root)
    assert fresh.launch("pypique", context).launched
    assert launched[-1]["PAH_EXTERNAL_POLICY_ALLOW"] == "0"
    assert launched[-1]["PAH_LOCAL_ONLY"] == "1"
