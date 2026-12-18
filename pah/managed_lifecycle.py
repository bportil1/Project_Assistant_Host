"""One managed installation transaction for CLI setup, update and GUI jobs."""
from pathlib import Path
from contextlib import contextmanager

from .components import ECOSYSTEM
from .installation_profiles import plan_installation
from .source_locations import resolve_source, SOURCE_NAMES
from .managed_sources import review_sources, execute_sources, blockers
from .managed_installation_state import InstallationRun
from .external_policy import external_decision


@contextmanager
def installation_lock(root):
    from .core.file_locking import interprocess_lock
    directory = Path(root).resolve() / ".pah"
    lock = directory / "installation-execution.lock"
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise ValueError("Invalid local managed state directory.")
    if lock.is_symlink() or (lock.exists() and not lock.is_file()):
        raise ValueError("Invalid managed installation lock location.")
    with interprocess_lock(lock):
        yield

def selected_scope(root, profile=None, components=(), *, all_missing=False, import_base=None):
    from .setup_wizard import read_selection
    if profile is not None:
        return plan_installation(profile, components=components)
    if components:
        raise ValueError("--component requires --profile custom")
    if all_missing:
        return plan_installation("full")
    saved = read_selection(root)
    applications = set(plan_installation(**saved)["selected_component_ids"]) if saved else set()
    for key, owner in ECOSYSTEM.components.items():
        if owner.role != "application":
            continue
        source = resolve_source(root, key)
        if source.source_kind != "missing" or (
            import_base and (Path(import_base).expanduser() / SOURCE_NAMES[key]).is_dir()
        ):
            applications.add(key)
    if saved and applications == set(plan_installation(**saved)["selected_component_ids"]):
        return plan_installation(**saved)
    return plan_installation("custom" if applications else "core", components=sorted(applications))


def remember_scope(root, scope, *, merge=False):
    from .setup_wizard import save_selection
    if merge:
        current = selected_scope(root)
        apps = set(current["selected_component_ids"]) | set(scope["selected_component_ids"])
        scope = plan_installation("custom" if apps else "core", components=sorted(apps))
    save_selection(root, {"profile": scope["profile"],
                         "components": scope["selected_component_ids"] if scope["profile"] == "custom" else []})


def execute(root, scope, source_plan, *, offline, with_assets=False, force_assets=False, with_tools=False):
    """Caller holds the common installation-execution lock.

    Recover by re-observing, not by replaying old commands. Never claim an
    incomplete diagnostic host installation as a completed setup.
    """
    from .lifecycle import (ensure_venv, ensure_build_tools, preflight_standalone_sources,
                            preserve_legacy_code_analyzer_shadow, provision_assets,
                            provision_system_tools, LifecycleError)
    from .managed_environment import run_in_target
    from .managed_readiness import verify_selected
    if scope["declaration_status"] != "resolved":
        raise LifecycleError("Selected owner contracts are unresolved.")
    if blockers(source_plan):
        raise LifecycleError("Host external communication policy: " + " ".join(blockers(source_plan)))
    if not offline and not external_decision(root, "dependency_download")["permitted"]:
        raise LifecycleError("Host policy does not authorize dependency downloads.")
    for requested, operation in ((with_assets, "browser_asset_download"), (with_tools, "system_tool_download")):
        if requested and not external_decision(root, operation)["permitted"]:
            raise LifecycleError("Host policy does not authorize " + operation)
    run = InstallationRun(root, scope["component_order"], source_plan["action"])
    if run.data["run"]["recovering_interrupted_run"]:
        print("Interrupted installation detected; reconciling the actual current source and package state.", flush=True)
    try:
        run.phase("source_reconciliation")
        def progress(row):
            run.source_result(row)
            print(f"{row['key']}: {row['status']} " + str(row.get("revision") or row.get("reason") or ""), flush=True)
        execute_sources(root, source_plan, progress=progress)
        selection = preflight_standalone_sources(root, profile=scope["profile"],
            components=scope["selected_component_ids"] if scope["profile"] == "custom" else ())
        if tuple(scope["component_order"]) != selection.order:
            raise LifecycleError("Selected dependency order changed.")
        run.invalidate_selected()
        python = ensure_venv(root)
        cfg = root / ".venv/pyvenv.cfg"
        if (root / ".venv").is_symlink() or not cfg.is_file() or not any(
                line.strip().lower().replace(" ", "") == "include-system-site-packages=false"
                for line in cfg.read_text().splitlines()):
            raise LifecycleError("Managed installation requires its own isolated local .venv.")
        ensure_build_tools(root, python, offline=offline)
        preserve_legacy_code_analyzer_shadow(root)
        records = run_in_target(root, python, selection.order, offline=offline)
        if with_assets:
            failures = provision_assets(root, python, force=force_assets, selection=selection)
            if failures:
                raise LifecycleError("Requested asset provisioning failed: " + "; ".join(failures))
        if with_tools:
            failures = provision_system_tools(root)
            if failures:
                raise LifecycleError("Requested system tool provisioning failed: " + "; ".join(failures))
        run.phase("installed_readiness")
        results, receipts = verify_selected(root, python, records)
        for row in results:
            print(f"{row['key']}: {row['status']} {row.get('diagnostic') or ''}", flush=True)
        if any(not row["ok"] for row in results):
            raise LifecycleError("Selected installed environment failed readiness verification; see the owner diagnostics above.")
        # Required host browser assets are part of the readiness contract.
        from .lifecycle import _asset_present
        from .components import BROWSER_ASSETS
        for asset in BROWSER_ASSETS:
            if asset.required and not _asset_present(root, asset, selection=selection):
                raise LifecycleError(f"Required browser asset missing: {asset.label}")
        run.complete(receipts)
        print("Selected managed sources, dependencies, installed identity and native startup verified.", flush=True)
        return 0
    except BaseException as exc:
        run.fail(str(exc))
        raise
