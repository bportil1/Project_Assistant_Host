"""Fresh-install regression for the uploaded post-MI-08 PAH Core revision."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import subprocess

from pah import lifecycle
from pah.components import PYTHON_COMPONENTS, BROWSER_ASSETS


def test_pah_only_archive_needs_no_sibling_checkouts_or_git(tmp_path, monkeypatch):
    host = tmp_path / "Project_Assistant_Host"
    host.mkdir()
    (host / "pyproject.toml").write_text('[project]\nname="project-assistant-host"\n')
    (host / ".gitmodules").write_text('[submodule "legacy"]\n path = modules/legacy\n')
    commands=[]

    def run(args, **kw):
        commands.append([str(x) for x in args])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(lifecycle, "_run", run)
    monkeypatch.setattr(lifecycle, "declared_constraints", lambda *_a, **_k: ())
    outcome = lifecycle.install_python_components(host, Path("/venv/python"))
    assert not outcome["shared_ready"] and outcome["failures"]
    assert len([cmd for cmd in commands if "-e" in cmd]) == 1
    assert [cmd[-1] for cmd in commands if "-e" in cmd] == ["."]
    assert not any(cmd[0] in {"git", "sudo", "apt-get"} for cmd in commands)


def test_failed_optional_checkout_does_not_abort_core(tmp_path, monkeypatch, capsys):
    host = tmp_path / "Project_Assistant_Host"
    host.mkdir()
    (host / "pyproject.toml").write_text('[project]\nname="project-assistant-host"\n')
    repo = tmp_path / "ML_Lab"
    repo.mkdir()
    (repo / "pyproject.toml").write_text('[project]\nname="ml-lab"\n')
    shared = tmp_path / "PAH_Shared"
    shared.mkdir()
    (shared / "pyproject.toml").write_text('[project]\nname="pah-shared"\nversion="0.4.0"\n')
    monkeypatch.setattr(lifecycle, "bootstrap_pah_shared", lambda *_a, **_k: "0.4.0")
    commands=[]

    def run(args, **kw):
        cmd=[str(x) for x in args]
        commands.append(cmd)
        if cmd[-1] == str(repo) + "[ui]":
            raise subprocess.CalledProcessError(1, cmd)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(lifecycle, "_run", run)
    monkeypatch.setattr(lifecycle, "declared_constraints", lambda *_a, **_k: ())
    lifecycle.install_python_components(host, Path("/venv/python"))
    assert any(cmd[-1] == "." for cmd in commands)
    assert any(cmd[-1] == str(repo) + "[ui]" for cmd in commands)
    assert "Optional ML Lab unavailable" in capsys.readouterr().out


def test_registry_and_core_metadata_mark_scientific_modules_optional():
    assert all(not c.required for c in PYTHON_COMPONENTS if c.key != "pah")
    assert all(not c.required for c in BROWSER_ASSETS)
    root = Path(__file__).resolve().parents[1]
    text = (root / "pyproject.toml").read_text()
    assert '"Flask>=3.0,<4"' in text
    assert '"packaging>=23"' in text
    assert 'graph = ["pah-shared>=0.4.1,<0.5"]' in text


def test_default_setup_does_not_provision_assets_or_privileged_tools(tmp_path, monkeypatch):
    from test_rel_lc03b_setup_selection import write_source
    root = write_source(tmp_path / "PAH", "pah")
    write_source(root, "pah_shared")
    commands=[]
    monkeypatch.setattr(lifecycle, "_python_ok", lambda: True)
    monkeypatch.setattr(lifecycle, "ensure_venv", lambda *_: tmp_path / ".venv/bin/python")
    monkeypatch.setattr(lifecycle, "install_python_components", lambda *_a, **_k: commands.append("core") or {"failures": [], "pip_completed": ["pah"]})
    monkeypatch.setattr(lifecycle, "provision_assets", lambda *_a, **_k: commands.append("assets"))
    monkeypatch.setattr(lifecycle, "provision_system_tools", lambda *_: commands.append("system"))
    monkeypatch.setattr(lifecycle, "doctor_report", lambda *_a, **_k: {"ok": True, "shared": {"ok": True}})
    monkeypatch.setattr(lifecycle, "print_doctor", lambda *_: None)
    assert lifecycle.setup(root) == 0
    assert commands == ["core"]


def test_parser_accepts_optional_provisioning():
    parser=lifecycle._parser()
    opts=parser.parse_args(["setup", "--with-assets", "--with-system-tools"])
    assert opts.with_assets and opts.with_system_tools


def test_doctor_readiness_core_only_requires_shared_and_ignores_legacy_gitmodules(tmp_path, monkeypatch):
    host = tmp_path / "Project_Assistant_Host"
    host.mkdir()
    (host / "pyproject.toml").write_text('[project]\nname="project-assistant-host"\n')
    (host / ".gitmodules").write_text('[submodule "legacy"]\n path = modules/missing\n')
    venv = host / ".venv/bin/python"
    venv.parent.mkdir(parents=True)
    venv.touch()
    monkeypatch.setattr(lifecycle, "_run", lambda *_a, **_k: (_ for _ in ()).throw(
        AssertionError("doctor should not invoke Git submodules")))
    monkeypatch.setattr(lifecycle, "_installed_version", lambda *_: None)
    monkeypatch.setattr(lifecycle, "_import_status", lambda *_a, **_k: (True, []))
    monkeypatch.setattr(lifecycle, "_entry_point_status", lambda *_a, **_k: (True, []))
    monkeypatch.setattr(lifecycle, "_code_analyzer_api_status", lambda *_a, **_k: (True, None))
    report = lifecycle.doctor_report(host)
    assert report["host_python_prerequisites_ok"] is True
    assert report["ok"] is False
    assert report["shared"]["required"] is True
    assert not any(item["submodule_state"] for item in report["components"])
