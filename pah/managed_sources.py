"""Single selected-source plan for terminal and graphical installation.

A release address selects a target, not permission to communicate. Existing
checkouts retain their actual branch and upstream. Automatic sync only advances
safe, clean fast-forwards; it never switches branches, overwrites or stashes.
"""
from __future__ import annotations

from pathlib import Path

from .acquisition_actions import review_acquisition
from .external_policy import external_decision
from .repository_state import inspect_repository
from .repository_updates import plan_update, review_refresh, refresh_upstream, apply_update
from .setup_bootstrap import execute_selected_acquisitions
from .source_locations import resolve_source, SOURCE_NAMES, SourceLocationError

MODES = ("synchronize", "acquire", "reconcile", "update_cached", "update_refresh")


def _local_seed(root, base, key):
    candidate = base / SOURCE_NAMES[key]
    if candidate.is_symlink() or not candidate.resolve().is_relative_to(base):
        raise SourceLocationError(f"{key}: selected import escapes its base directory.")
    return str(candidate)


def review_sources(root: Path, keys, *, action="synchronize", shared_remote=None,
                   shared_zip=None, shared_source=None, import_base=None):
    if action not in MODES:
        raise SourceLocationError("Unknown managed source action.")
    keys = tuple(keys)
    root = Path(root).resolve()
    base = Path(import_base).expanduser().resolve(strict=True) if import_base else None
    if base is not None and not base.is_dir():
        raise SourceLocationError("Local import base is not a directory.")
    acquisitions, updates, preserved, errors = [], [], [], []
    for key in keys:
        if key == "pah":
            continue  # never mutate the code executing the lifecycle
        source = resolve_source(root, key)
        if not source.standalone_eligible:
            if source.source_kind != "missing" or action == "reconcile":
                errors.append(f"{key}: {source.diagnostic}")
                continue
            request = dict(key=key, method="git", remote=None, branch=None, path=None, destination=None)
            if base is not None:
                request.update(method="locate", path=_local_seed(root, base, key))
            elif key == "pah_shared":
                if shared_source is not None:
                    request.update(method="locate", path=str(Path(shared_source).expanduser().absolute()))
                elif shared_zip is not None:
                    request.update(method="zip", path=str(Path(shared_zip).expanduser().absolute()))
                elif shared_remote is not None:
                    request.update(remote=shared_remote)
            try:
                plan = review_acquisition(root, request)
                acquisitions.append({"request": request, "plan": plan})
            except (ValueError, OSError, RuntimeError) as exc:
                errors.append(f"{key}: {exc}")
            continue

        if action in {"reconcile", "acquire"} or base is not None:
            preserved.append({"key": key, "reason": "selected local source retained"})
            continue
        state = inspect_repository(root, key)
        if action == "synchronize" and not state["local_update_candidate"]:
            # A dirty/ahead/detached/source-only checkout may intentionally be
            # a development or offline snapshot. Never overwrite it; however,
            # refuse actual conflicted or uninspectable Git state.
            unsafe = {"conflicts", "operation_in_progress", "inspection_incomplete",
                      "nested_gitlinks", "hidden_index_entries", "unborn_head"}
            if unsafe.intersection(state["update_blockers"]):
                errors.append(f"{key}: unsafe Git state: {', '.join(state['update_blockers'])}")
            else:
                preserved.append({"key": key, "reason": state["status"],
                                  "head": state["head"], "blockers": state["update_blockers"]})
            continue
        try:
            if action == "update_cached":
                updates.append({"key": key, "mode": "cached", "review": {"update": plan_update(root, key),
                                                                      "network_policy": None}})
            else:
                refresh = review_refresh(root, key)
                decision = refresh["network_policy"]
                if action == "synchronize" and decision is not None and not decision["permitted"]:
                    # Cached refs remain local evidence; do not claim remote freshness.
                    updates.append({"key": key, "mode": "cached", "review": {"update": refresh["update"],
                                                                           "network_policy": None},
                                    "refresh_skipped": decision["blockers"]})
                else:
                    updates.append({"key": key, "mode": "refresh", "review": refresh})
        except (ValueError, OSError, RuntimeError) as exc:
            errors.append(f"{key}: {exc}")
    if errors:
        raise SourceLocationError("Managed source preflight failed:\n  - " + "\n  - ".join(errors))
    return {"schema": "pah-managed-source-plan@1", "action": action, "keys": list(keys),
            "acquisitions": acquisitions, "updates": updates, "preserved": preserved}


def network_decisions(plan):
    return [decision for decision in [
        *(item["plan"]["network_policy"] for item in plan["acquisitions"]),
        *(item["review"]["network_policy"] for item in plan["updates"]),
    ] if decision is not None]


def blockers(plan):
    return list(dict.fromkeys(reason for d in network_decisions(plan)
                              if not d["permitted"] for reason in d["blockers"]))


def execute_sources(root: Path, plan: dict, *, progress=lambda *args: None):
    """All reviews must match before acquisition/fetch. Fetches precede merges.

    A failed multi-repository operation can leave verified clones or refreshed
    cached refs; no reset or rollback of user data is attempted. Retry reviews
    the actual state again, rather than resuming a stale execution token.
    """
    if blockers(plan):
        raise SourceLocationError("Host external communication policy: " + " ".join(blockers(plan)))
    reviewed = [(a["request"], a["plan"]) for a in plan["acquisitions"]]
    for item in plan["updates"]:
        key = item["key"]
        current = (review_refresh(root, key) if item["mode"] == "refresh" else
                   {"update": plan_update(root, key), "network_policy": None})
        if current != item["review"]:
            raise SourceLocationError(f"{key}: source update review changed; review again.")
    results = []
    for result in execute_selected_acquisitions(root, reviewed):
        row = {"key": result["component_id"], "status": "acquired", "destination": result["destination"],
               "revision": result.get("observed_commit")}
        results.append(row)
        progress(row)
    for item in plan["updates"]:
        if item["mode"] == "refresh":
            refresh_upstream(root, item["key"], plan_token=item["review"]["update"]["plan_token"])
    # Validate every post-fetch fast-forward before advancing any branch.
    ready = [(item, plan_update(root, item["key"])) for item in plan["updates"]]
    for item, current in ready:
        # Cached-only plans must stay exact; a concurrent Git mutation is not
        # permission to install another revision.
        if item["mode"] == "cached" and current != item["review"]["update"]:
            raise SourceLocationError(f"{item['key']}: cached update changed during source reconciliation.")
    for item, current in ready:
        result = apply_update(root, item["key"], plan_token=current["plan_token"])
        row = {"key": item["key"], "status": "fast_forwarded" if result["changed"] else "unchanged",
               "revision": result["new"], "remote_refreshed": item["mode"] == "refresh",
               "refresh_skipped": item.get("refresh_skipped")}
        results.append(row)
        progress(row)
    for item in plan["preserved"]:
        row = {**item, "status": "preserved"}
        results.append(row)
        progress(row)
    return results
