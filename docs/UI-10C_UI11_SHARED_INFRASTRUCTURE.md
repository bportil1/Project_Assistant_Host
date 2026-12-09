# UI-10C / UI-11 integrated requirement — PAH_Shared classification and readiness

**Scope and baseline:** Apply after UI-10B to the standalone PAH checkout. This is a bounded implementation of the UI-11 acceptance requirement inside the UI-01–10 architecture; UI-11–17 are cross-cutting requirements, not a new seven-patch sequence.

## Implemented

- **Tools → Environment → Required Infrastructure** reports PAH_Shared as required infrastructure. It is **not a scientific application** and is not included in app count, module navigation, launcher or workspace application's rendered list.
- A new read-only `GET /api/infrastructure/shared` route checks the intended PAH virtual-environment interpreter using the **existing** PAH_Shared local requirements/version/asset probes. Statuses distinguish `ready`, `missing`, `incompatible`, `missing_assets`, `interpreter_unavailable`, and `check_failed`. An installable **source directory is tracked separately** from a working installed package. No files are changed during this check.
- The Environment panel reuses the existing `pah_shared` source-location operation and component-version UI; it introduces no second source configuration or storage layer. Explicit refresh is available.
- An accidental/legacy `pah_shared`, `pah-shared` or `pahshared` Python entry-point manifest is not registered as a scientific module by PAH's default module registry. A saved workspace with an old PAH_Shared application association **remains intact on disk**; its launcher card excludes that association from the application's count, notes the legacy state, and refers to Environment. Workspace overview and host module-state presentation do not show that association as an application.
- All scientific-module entry points, installed-but-unhealthy module diagnostics, workspace actions, job monitoring, source updates, and scientific workflow behavior are otherwise unchanged.

## Deliberate limitations / gates

1. **Setup enforcement remains P1**, not UI-10C. The existing `pah/lifecycle.py` setup and Doctor still use optional-PAH_Shared behavior. The new endpoint declares `required: true` as the approved *policy* and `enforced_by_setup: false` as the current *implementation*. Do not infer that a PAH install is complete merely because UI classification is done. P1 must reconcile setup, install/Doctor exit code, missing/incompatible assets, source resolution and offline install failures. Do not install incomplete or old vendored PAH_Shared.
2. Missing PAH `.venv` is its own `interpreter_unavailable` state. A package in the browser host's *other* interpreter is not an adequate substitute for proving compatibility in the expected PAH venv.
3. UI-12 generic component inventory and re-use parity across PAH/pyPIQUE/HSQA_DBN/ML_Lab/Code Analyzer are **not** implemented here.
4. UI-13–17 remaining accessibility, multi-project/instance canonical ownership, comprehensive option mapping, startup journeys, actual handoff production, and restored-job/session behavior need separate acceptance. A session archive is not a job cancellation or process reattachment mechanism.
5. A real running PAH server and actual installed modules were not available to this isolated source inspection. UI-10B's real-host live acceptance must still run on the user machine, including this new readiness endpoint and Environment panel.

## Apply and validate

```bash
git apply --check ~/Downloads/UI-10C-UI11-PAH-Shared-required-infrastructure.patch
git apply ~/Downloads/UI-10C-UI11-PAH-Shared-required-infrastructure.patch
python3 -m pytest -q tests/test_ui11_shared_infrastructure.py tests/test_launcher.py tests/test_ui09c_environment_toolbar.py tests/test_ui10_integrated_acceptance.py tests/test_ui10b_live_acceptance.py
node --check pah/web/static/pah.js
```

**Roadmap:** P0 UI-01–09C delivered; UI-10A mocked-browser tests delivered; UI-10B local live-host gate delivered (real host not yet executed); **UI-10C/UI-11 infrastructure classification delivered and source-tested**; UI-12–17 residual integrated requirements and real-host acceptance remain pending; **P1 permanent install/Doctor enforcement** is deferred until the outstanding UI decisions/acceptance permit it; **P2 two lab handoff repositories** follow P1.

**Security and ownership:** Local-only. Does not download, clone, fetch, install, launch or stop processes, modify project directories, erase legacy entries, or edit any PAH `modules/*` directory. The standalone PAH source is the only patch target.
