# REL-LC-04B-03 — Host-independent job producer compatibility

## Scope and status

This coordinated source change adds the producer implementation to PAH_Shared, updates five existing optional producer consumers and bridges legacy host exchange calls. It preserves the snapshot schema `pah.job-monitor.snapshot`, version 1. It does not activate staged environments, launch scientific applications, install packages, or change scientific algorithms or project/session ownership. Reference Manager has no audited producer and is not modified.

## Ownership and compatibility

- PAH_Shared `pah_shared.job_telemetry` owns reusable job models, producer registry, read-only observation primitives, stream capture and opt-in producer exchange. No PAH Core import or new dependency.
- PAH retains `WorkspaceJobReader`, Job Monitor aggregation, session/archive history and process supervision. Producer snapshots are observations, not a command or cancellation channel.
- Old `pah_jobs.exchange` producer entry points delegate to the shared producer when installed; one set of context variables and publisher state is then used in a host process. Legacy producer implementation and generic host job primitives remain as transition compatibility until required infrastructure enforcement. No competing top-level `pah_jobs` package is shipped by PAH_Shared.
- The five updated owners first try the existing host import (compatible with older host context handling), then the new shared import, then retain their prior optional/no-op behavior. Independent staged environments without PAH Core use the shared implementation. No new mandatory dependency or extra is added in this step; future installation plans must supply the producer-capable shared package for instrumented applications, including Workbench.
- The new shared `subprocess_monitor_env` propagates the selected monitor directory and strips inherited Python overrides instead of injecting host source. The legacy host helper is unchanged for existing legacy launches. Do not use it to prepare isolated launches.
- Current retention/throttling and redaction semantics are retained. This is not a durable final-job archive redesign. The host still owns exact instance-reader routing; do not treat a workspace-wide published file as proof of instance or session identity.

## Explicit preflight

`python -m pah.telemetry_preflight ml_lab` uses the staged interpreter, checks distribution metadata and rejects PAH Core presence, then runs a synthetic producer job in a disposable monitor directory. The existing host reader must recover the job ID, success state, progress and output. It does not execute an owner adapter or verify scientific telemetry. Old shared packages reporting the same version but lacking the new producer fail the test. A successful result sets only `producer_protocol_verified`, not `owner_telemetry_verified`, `installation_verified` or `activation_enabled`. Independent adapter checks strip inherited monitor-directory variables and reject owner-provided monitor destinations.

This is trusted code execution, not a sandbox. An installed package can execute arbitrary code. There is no automatic package installation or network access in the intended probe path. Do not use untrusted interpreters.

## Remaining acceptance and roadmap delta

- REL-LC-04B-03: shared producer, legacy exchange bridge, five optional owner migrations, disposable protocol preflight delivered; owner application runtime acceptance pending.
- REL-LC-04B remains incomplete: next stage must integrate explicit interpreter launch and instance-specific telemetry directory/reader binding with the current supervisor and session lifecycle, without fallback or cross-instance attribution. Do not activate independent environments before required dependency, installed asset and actual owner runtime acceptance. Legacy hosted tools and Reference Manager/Research Search interoperation remain separate.
- REL-LC-04C/D: package installation and dependency verification, shared revision/asset parity. Canonical Universal Roadmap and ledgers not overwritten.

## Validation

Run host tests with a patched standalone PAH_Shared source (or installed wheel):

```bash
PAH_SHARED_TELEMETRY_SOURCE=../PAH_Shared/src/pah_shared PYTHONPATH=../PAH_Shared/src PIP_NO_INDEX=1 PAH_LOCAL_ONLY=1 GIT_ALLOW_PROTOCOL=file python -m pytest -o addopts='' -q tests/test_rel_lc04b_telemetry.py tests/test_rel_lc04b_isolated_adapters.py tests/test_rel_lc04b_component_environments.py tests/test_jm1_registry.py tests/test_jm3b_published_jobs.py tests/test_jm4_module_observation.py tests/test_mi07_job_artifact_instance_isolation.py tests/test_p5_06_job_observation_contract.py
```

Local validation: 77 targeted host tests passed with shared producer; 28 overlapping legacy tests passed without explicitly adding shared source; three new shared tests passed. A local wheel built without dependency downloads and all six producer modules were present. The wheel was installed into a disposable environment without PAH Core; all 15 migrated import blocks and the actual lightweight pyPIQUE and HSQA_DBN producer wrappers were exercised. No full scientific application installs or live server launches; Python 3.10 and Windows unverified.
