"""Read-only state observations; all Git fixtures use local objects and refs."""
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

from pah.components import ECOSYSTEM, GIT_COMPONENTS
from pah.component_versions import component_version_snapshot, ComponentVersionManager
from pah import repository_state as state
from pah.source_locations import configure_source


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(repo, name, content="content"):
    (repo / name).write_text(content)
    git(repo, "add", "--", name)
    git(repo, "commit", "-m", name)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    # Tests never need a transport. Local objects are enough to model upstream.
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    host = tmp_path / "host"
    host.mkdir()
    repo = tmp_path / "pyPIQUE"
    repo.mkdir()
    git(repo, "init", "-b", "research/topic")
    git(repo, "config", "user.name", "Local Test")
    git(repo, "config", "user.email", "local@example.invalid")
    head = commit(repo, "pyproject.toml", '[project]\nname="pyPIQUE"\n')
    git(repo, "remote", "add", "lab/team", "https://user:fixture-secret@example.invalid/repo.git")
    git(repo, "update-ref", "refs/remotes/lab/team/target/branch", head)
    git(repo, "config", "branch.research/topic.remote", "lab/team")
    git(repo, "config", "branch.research/topic.merge", "refs/heads/target/branch")
    return host, repo, head


def observe(checkout):
    return state.inspect_repository(checkout[0], "pypique")


def test_exact_configured_tracking_and_no_credentials(checkout):
    host, repo, head = checkout
    item = observe(checkout)
    assert item["status"] == "current", item
    assert item["branch"] == "research/topic"
    assert item["remote"] == "lab/team"
    assert item["remote_branch_ref"] == "refs/heads/target/branch"
    assert item["upstream_ref"] == "refs/remotes/lab/team/target/branch"
    assert item["remote_head"] == head
    assert (item["ahead"], item["behind"]) == (0, 0)
    assert item["local_update_candidate"] and not item["execution_authorized"]
    assert item["remote_freshness"] == "not_checked" and not item["remote_contacted"]
    assert "fixture-secret" not in json.dumps(item)


def test_missing_tracking_never_infers_manifest_branch(checkout):
    _, repo, head = checkout
    git(repo, "config", "--unset", "branch.research/topic.merge")
    git(repo, "config", "--unset", "branch.research/topic.remote")
    git(repo, "update-ref", "refs/remotes/origin/main", head)
    item = observe(checkout)
    assert item["status"] == "remote_unknown"
    assert item["relation"] == "no_upstream"
    assert item["ahead"] is item["behind"] is item["remote_head"] is None
    assert not item["local_update_candidate"]


def test_deleted_tracking_ref_is_not_current(checkout):
    _, repo, _ = checkout
    git(repo, "update-ref", "-d", "refs/remotes/lab/team/target/branch")
    item = observe(checkout)
    assert item["relation"] in {"tracking_ref_missing", "tracking_ref_unmapped"}
    assert item["ahead"] is None and item["behind"] is None
    assert not item["local_update_candidate"]


def test_ahead_behind_and_diverged_from_local_refs(checkout):
    _, repo, head = checkout
    local = commit(repo, "local.txt")
    assert (observe(checkout)["ahead"], observe(checkout)["behind"]) == (1, 0)
    git(repo, "checkout", "-b", "other", head)
    upstream = commit(repo, "remote.txt")
    git(repo, "update-ref", "refs/remotes/lab/team/target/branch", upstream)
    git(repo, "checkout", "research/topic")
    item = observe(checkout)
    assert (item["ahead"], item["behind"], item["status"]) == (1, 1, "diverged")
    assert not item["local_update_candidate"]
    # Test fixture deliberately resets its own disposable branch only.
    git(repo, "reset", "--hard", head)
    item = observe(checkout)
    assert (item["ahead"], item["behind"], item["status"]) == (0, 1, "update_available")
    assert item["local_update_candidate"]
    assert local != upstream


def test_dirty_records_preserve_names_and_index(checkout):
    _, repo, _ = checkout
    filename = "untracked\nfile.txt"
    (repo / filename).write_text("private work")
    index = repo / ".git/index"
    before = (hashlib.sha256(index.read_bytes()).hexdigest(), index.stat().st_mtime_ns)
    refs = git(repo, "show-ref")
    item = observe(checkout)
    assert item["status"] == "modified_worktree"
    assert {r["path"] for r in item["change_records"]} == {filename}
    assert "dirty_worktree" in item["update_blockers"]
    assert before == (hashlib.sha256(index.read_bytes()).hexdigest(), index.stat().st_mtime_ns)
    assert refs == git(repo, "show-ref")
    assert (repo / filename).read_text() == "private work"


def test_detached_unborn_and_in_progress(checkout, tmp_path):
    host, repo, head = checkout
    git(repo, "checkout", "--detach", head)
    assert observe(checkout)["status"] == "detached"
    git(repo, "checkout", "research/topic")
    marker = repo / ".git/MERGE_HEAD"
    marker.write_text(head + "\n")
    assert "merge" in observe(checkout)["operations"]
    assert not observe(checkout)["local_update_candidate"]
    marker.unlink()
    empty = tmp_path / "empty"
    empty.mkdir()
    git(empty, "init", "-b", "main")
    (empty / "pyproject.toml").write_text('[project]\nname="pyPIQUE"\n')
    configure_source(host, "pypique", str(empty))
    item = observe(checkout)
    assert item["status"] == "unborn" and item["head"] is None


def test_actual_conflict(checkout):
    _, repo, base = checkout
    commit(repo, "conflict.txt", "ours")
    git(repo, "checkout", "-b", "other", base)
    commit(repo, "conflict.txt", "theirs")
    git(repo, "checkout", "research/topic")
    result = subprocess.run(["git", "-C", str(repo), "merge", "other"], capture_output=True)
    assert result.returncode != 0
    item = observe(checkout)
    assert item["status"] == "conflict" and item["conflicts"] == ["conflict.txt"]
    assert not item["local_update_candidate"]


def test_inherited_git_overrides_do_not_redirect(checkout, monkeypatch, tmp_path):
    _, repo, head = checkout
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nonexistent"))
    monkeypatch.setenv("GIT_WORK_TREE", str(tmp_path))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "foreign-index"))
    item = observe(checkout)
    assert item["head"] == head and item["resolved_path"] == str(repo)
    assert item["status"] == "current"


def test_external_filter_fails_closed_without_running_helper(checkout, tmp_path):
    _, repo, _ = checkout
    sentinel = tmp_path / "ran"
    git(repo, "config", "filter.example.clean", f"touch {sentinel}; cat")
    (repo / ".gitattributes").write_text("* filter=example\n")
    item = observe(checkout)
    assert item["status"] == "inspection_error" and item["dirty"] is None
    assert "filters configured" in item["diagnostic"]
    assert not sentinel.exists()


def test_fsmonitor_helper_is_not_invoked(checkout, tmp_path):
    _, repo, _ = checkout
    sentinel = tmp_path / "ran"
    helper = tmp_path / "monitor"
    helper.write_text(f"#!/bin/sh\ntouch '{sentinel}'\n")
    helper.chmod(0o755)
    git(repo, "config", "core.fsmonitor", str(helper))
    assert observe(checkout)["status"] == "current"
    assert not sentinel.exists()


def test_failed_comparison_never_returns_zero_counts(checkout, monkeypatch):
    original = state._git
    def fail(repo, *args, **kwargs):
        if args[0] == "rev-list":
            raise state.RepositoryInspectionError("fixture comparison failed")
        return original(repo, *args, **kwargs)
    monkeypatch.setattr(state, "_git", fail)
    item = observe(checkout)
    assert item["status"] == "inspection_error"
    assert item["ahead"] is None and item["behind"] is None
    assert not item["ok"] and not item["local_update_candidate"]


def test_hidden_index_entries_block_candidate(checkout):
    _, repo, _ = checkout
    git(repo, "update-index", "--assume-unchanged", "pyproject.toml")
    item = observe(checkout)
    assert item["hidden_index_entries"]
    assert item["status"] == "worktree_unverified"
    assert not item["local_update_candidate"]


def test_shallow_history_unknown_even_when_cached_tip_matches(checkout):
    _, repo, head = checkout
    (repo / ".git/shallow").write_text(head + "\n")
    item = observe(checkout)
    assert item["relation"] == "shallow_history"
    assert item["ahead"] is None and item["behind"] is None
    assert not item["local_update_candidate"]


def test_local_upstream_and_ambiguous_configuration(checkout):
    _, repo, _ = checkout
    git(repo, "config", "branch.research/topic.remote", ".")
    assert observe(checkout)["relation"] == "local_upstream"
    git(repo, "config", "--add", "branch.research/topic.merge", "refs/heads/main")
    assert observe(checkout)["relation"] == "ambiguous_upstream"


def test_invalid_and_extracted_candidates_never_invoke_state_git(checkout, monkeypatch, tmp_path):
    host, repo, _ = checkout
    wrong = tmp_path / "wrong"
    wrong.mkdir()
    (wrong / "pyproject.toml").write_text('[project]\nname="wrong"\n')
    monkeypatch.setenv("PAH_SOURCE_PYPIQUE", str(wrong))
    monkeypatch.setattr(state, "_git", lambda *args, **kwargs: pytest.fail("state Git invoked"))
    assert observe(checkout)["status"] == "invalid"
    (wrong / "pyproject.toml").write_text('[project]\nname="pyPIQUE"\n')
    assert observe(checkout)["status"] == "source_only"


def test_existing_component_view_uses_canonical_projection(checkout):
    host, _, _ = checkout
    component = next(c for c in GIT_COMPONENTS if c.key == "pypique")
    item = component_version_snapshot(host, component)
    assert item["schema"] == "pah-repository-state@1"
    assert item["pinned"] is None and not item["recordable"]
    snapshot = ComponentVersionManager(host).snapshot()
    assert next(c for c in snapshot["components"] if c["key"] == "pypique")["branch"] == "research/topic"
    complete = state.repository_snapshot(host)
    assert {c["key"] for c in complete["components"]} == set(ECOSYSTEM.components)
    assert not complete["execution_authorized"]


def test_gitlinks_block_without_inspecting_nested_checkout(checkout):
    _, repo, head = checkout
    git(repo, "update-index", "--add", "--cacheinfo", f"160000,{head},nested")
    git(repo, "commit", "-m", "nested pointer")
    item = observe(checkout)
    assert item["gitlinks_present"] and not item["local_update_candidate"]
    assert "nested_gitlinks" in item["update_blockers"]


def test_linked_worktree_uses_own_head_and_index(checkout, tmp_path):
    host, repo, head = checkout
    linked = tmp_path / "linked"
    git(repo, "worktree", "add", "-b", "linked", str(linked), head)
    configure_source(host, "pypique", str(linked))
    (linked / "new.txt").write_text("linked only")
    item = observe(checkout)
    assert item["branch"] == "linked" and item["dirty"]
    assert item["resolved_path"] == str(linked)
    assert {r["path"] for r in item["change_records"]} == {"new.txt"}


def test_custom_refspec_maps_upstream_without_guessing(checkout):
    _, repo, head = checkout
    git(repo, "config", "remote.lab/team.fetch", "+refs/heads/*:refs/remotes/cache/*")
    git(repo, "update-ref", "refs/remotes/cache/target/branch", head)
    item = observe(checkout)
    assert item["upstream_ref"] == "refs/remotes/cache/target/branch"
    assert item["remote"] == "lab/team"
    assert item["status"] == "current"
