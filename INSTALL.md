# PAH — Installation Guide

## External communication policy (INT-01-03A–D)

The host-wide external communication policy now gates managed Git acquisition and refresh, Python dependency downloads, and browser/system asset provisioning. Its default is local-only. In a running host, open **Tools → Environment → Workspaces & projects → External Source Management**. Select the host-wide checkbox and accept the risk warning to save the permission, or clear it to revoke permission. **Apply & Refresh Restrictions** re-reads the effective restrictions. For initial command-line setup before PAH can run, explicitly enable the policy using:

```bash
python -m pah.external_policy status
python -m pah.external_policy allow --expected-revision unconfigured --acknowledge-risk
```

Use `unconfigured` only for a new policy; otherwise copy the current revision from `status`. To revoke permission, run `python -m pah.external_policy deny --expected-revision CURRENT_REVISION` with the current revision. Enabling permission may permit transmission of local information during selected external operations. It does not initiate an operation or override `PAH_LOCAL_ONLY`, `PIP_NO_INDEX`, or Git transport restrictions. Existing in-flight operations are not cancelled. See [enforcement scope](docs/architecture/rel-lc/INT-01-03B_EXTERNAL_POLICY_ENFORCEMENT.md).

### Managed runtime compatibility (INT-01-03D.8)

The supported host installation now requires `pah-shared>=0.4.1,<0.5` and runtime policy contract 1. Reconcile the local PAH_Shared source and rerun setup for the existing profile before launching applications. The managed Reference Manager and Document Workbench environments also require Shared; their standalone local workflows retain their owner-defined optional dependency behavior. An older isolated environment without the required Shared wheel must be reprovisioned using the local wheelhouse/build-report workflow, not silently upgraded during a launch. Setup, Doctor and independent activation check actual policy functionality as well as installed package metadata. Activation also checks the policy module against installed evidence and selected source bytes.

The policy covers audited managed operation boundaries, not arbitrary executable or notebook code, mounted network filesystems, third-party services, previously running transfers or browser navigation outside the application. Isolated launch recipes remain hard offline. The Literature Review Collector provider code remains unaudited; Reference Manager launch/reuse checks do not establish provider enforcement. Browser-dependent behavior and installed-owner parity require acceptance on the target machine. Policy refresh does not automatically restart processes or contact services.

For local contract validation from the host source repository:

```bash
PYTHONPATH="$PWD:$HOME/cluster/PAH_Shared/src" PIP_NO_INDEX=1 PAH_LOCAL_ONLY=1 GIT_ALLOW_PROTOCOL=file python -m pytest -q tests/test_int01_policy_integration.py tests/test_int01_external_lifecycle.py tests/test_int01_legacy_owner_policy.py tests/test_int01_workbench_asset_policy.py
```

### Profile-scoped setup (REL-LC-03B)

Preview a profile with `python3 -m pah.lifecycle plan --profile core`. To
install selected validated local sources, run `./scripts/setup.sh --profile
core`, `./scripts/setup.sh --profile software_quality_lab`,
`./scripts/setup.sh --profile code_data_lab`, or
`./scripts/setup.sh --profile custom --component ml_lab`. An explicit profile
acquires missing selected modules from explicitly configured remotes, then
requires all selected sources and blocks unresolved owner contracts before
creating the venv. Setup without a profile considers available standalone
sources, skips missing implicit optional sources, and reports incomplete setup
if required PAH_Shared is unavailable. Invalid or stale explicit locations
require repair. No unselected packages are automatically removed.

For local-only legacy setup use `PAH_LOCAL_ONLY=1 PIP_NO_INDEX=1` with **already
installed** build tools and runtime dependencies. Offline legacy editable
installs check local dependency metadata, disable indexes and dependency
acquisition, and ignore inherited pip configuration. Missing dependencies
are an explicit failure, not an automatic installation. Asset and system-tool
provisioning are opt-in (`--with-assets`, `--with-system-tools`) and blocked
during offline setup. The legacy setup still installs into the host venv;
new independent environments can instead be provisioned with local wheels
as described below. Trusted package startup and build code are not sandboxed.
See `docs/architecture/rel-lc/REL-LC-03B_SETUP_SELECTION.md`.


**PREPARED & AUTHORED BY BRYAN PORTILLO**

*Project Assistant Host · External installation reference · December 2026*

> **Installation modes.** PAH Core can be installed by itself. Independently maintained analysis, scientific, document, and reference applications can be installed separately and integrated when desired. A successful Core installation does not assert that every optional tool is ready.

## 1. Requirements

| Component | Requirement |
| --- | --- |
| Python | **3.10 or newer** |
| Operating system | POSIX-style environment recommended for integrated PTY terminal (Linux is the primary example) |
| Packaging | Python `venv`, `pip`, a compatible `setuptools` build backend, and packages available from an approved source or local wheel cache |
| Browser | Modern browser; local Ace/xterm assets for the full editor and terminal interface |
| Git | Used for Git workspace workflows and standalone source revision operations |
| Optional | PAH_Shared for shared graph capabilities; Graphviz, Quarto, TeX, notebook libraries, and module-specific dependencies as needed |

### Source layout

PAH owns the installation locations, not the application repositories' contents. Each managed component is an independent Git clone, never a host Git submodule. The host ignores the entire `modules/` directory.

```text
Project_Assistant_Host/
├── .git/
├── .venv/
├── modules/
│   ├── PAH_Shared/                       # required infrastructure
│   ├── Code_Repository_Cataloguer/       # optional
│   ├── ML_Lab/                          # optional
│   ├── pyPIQUE/                         # optional
│   ├── HSQA_DBN/                        # optional
│   ├── Research_Document_Workbench/     # optional
│   └── Research_Paper_Repository_Manager/ # optional
└── scripts/
```

Setup, launcher, component status and repository updates resolve the same fixed paths. They do not discover sibling directories, saved external pointers or old editable-install locations. External development checkouts are unaffected. Local ZIP imports remain available as explicit offline snapshots without Git history.

### Migrate an existing installation

Stop PAH and its applications. From the PAH root, explicitly identify the directory containing your existing clean Git repositories:

```bash
./scripts/setup.sh --import-local-repos ..
```

This clones the committed source of each selected repository into `modules/`, retains its configured origin if available, then reconciles the installed packages. No fetch is performed during local migration. Existing managed clones are preserved, and dirty external checkouts are rejected rather than silently losing changes. For a smaller initial testing installation:

```bash
./scripts/setup.sh --profile custom --component code_analyzer --component ml_lab --import-local-repos ..
```

For a fresh installation, use the setup interface to clone an explicit remote or configure the selected repositories' remotes once and run `./scripts/setup.sh --profile PROFILE`. The host-wide external communication policy governs network acquisition. Existing `PAH_SOURCE_*` and `PAH_SHARED_SOURCE` location overrides and saved path mappings no longer select installations. The old `.pah/source_locations.json` is retained untouched (even if malformed). Pointer set/reset and portable pointer import/export commands are retired; use explicit local Git/ZIP acquisition instead.

## 2. Install PAH Core alone

Download or clone the PAH source into `Project_Assistant_Host` and open a terminal in that directory.

```bash
cd /path/to/Project_Assistant_Host
./scripts/setup.sh
```

The setup script creates or uses `.venv`, installs PAH Core, checks the environment, and reports unavailable optional components. It does **not** require embedded Git submodules. Ordinary setup now bootstraps missing required PAH_Shared from an explicitly configured or reviewed source. Without an explicit profile it does not automatically clone optional applications.

### First-time required infrastructure (REL-LC-05D-05)

If only PAH Core is present, interactive setup offers a Git clone, local ZIP import, clean local Git checkout to clone into modules/, or defer. The reviewed destination is shown before execution. Existing eligible Shared sources are reused without fetching or advancing revisions. Explicit repository addresses are required; PAH does not infer an owner or remote.

For unattended setup, a saved acquisition remote or `PAH_CLONE_URL_PAH_SHARED` can supply the missing source. Local Git transport needs no network authorization. SSH/HTTPS and Python dependency downloads require the host-wide policy to permit them. In local-only mode, setup requires preinstalled dependencies and build tooling. Legacy `--allow-network` is accepted but cannot authorize a network operation.

```bash
./scripts/setup.sh --shared-source /absolute/path/to/PAH_Shared
./scripts/setup.sh --shared-zip /absolute/path/to/PAH_Shared.zip
./scripts/setup.sh --shared-remote /absolute/path/to/local/shared-git-repository
```

These are alternatives, not sequential commands. To remember an acquisition remote, use `python -m pah.acquisition_settings set pah_shared REMOTE` or the Environment source configuration. `--no-shared-acquisition` disables the initial bootstrap; in-app installation and `update --no-pull` already use it because they reconcile only previously validated sources. The legacy bulk `--clone-missing` flag uses the same selected acquisition service.

If Shared acquisition is deferred or fails and the default source is missing, ordinary setup attempts a diagnostic Core installation and returns nonzero. If Core installed successfully, start `.venv/bin/python run.py` and repair Shared through Environment → Required infrastructure. Explicit profiles acquire missing sources from configured remotes or fail before installation if acquisition cannot be completed. An invalid authoritative source is not replaced automatically. Missing local Python dependencies or failed build tools can still prevent the diagnostic host from installing.

A minimal base Python may lack `packaging`; setup prepares the build tooling before selected dependency constraint inspection and can evaluate constraints through the prepared host interpreter. Python 3.10 still requires a TOML parser available for initial static source validation.

### First-time installation wizard (REL-LC-05D-06)

After the initial host environment is available, run `python run.py` using `.venv`. Choose **First-time setup / manage installation** on Welcome (or **Tools → Environment → Applications → Installation setup / profiles** from the host). No workspace or project is required. The wizard reports missing Shared infrastructure, existing application metadata, and the recommended next step from local observations.

1. Save Core, Software Quality Lab, Code & Data Lab, Research Workbench, Full ecosystem, or Custom applications. Every selection includes PAH Core and PAH_Shared. Saving selects installation scope only; nothing is downloaded or installed.
2. For each missing or invalid source, choose Git, ZIP, or register an existing source. Review and execute the actual source action. Existing valid sources are reused. Local ZIP paths refer to the host filesystem; remote URLs are explicit. Review the source action; external Git access is determined by the saved host policy.
3. Once all selected sources are valid, review one profile-scoped installation into the existing `.venv`. Offline mode is the default; online dependency installation requires the host policy to permit external communication. Stop all other PAH sessions and application instances before reconciling the environment. Monitor the real job state and local diagnostic log.
4. Restart the host after a completed installation (or a failure that changed the environment). Return to the wizard and inspect current source, Shared readiness, application metadata and registration observations. These do not certify all imports, dependencies or runtime workflows. Return to Welcome to create/load a workspace and enable installed applications explicitly.

The wizard retains only the chosen profile and custom application IDs in `.pah/setup_selection.json`. Reopening or restarting re-observes sources and packages; it never automatically repeats acquisition, retries a failed install, or persists review tokens. The separate host-wide policy is persistent. A running installation is observed through the existing installation job manager. Terminal job diagnostics are kept in `.pah/installation-jobs/`; profile installation is not transactional and interrupted package changes are not automatically rolled back. Existing wheel-only installations can be observed without a checkout, but source reconciliation requires validated sources. This wizard is an opt-in entry point; it does not block existing workspace navigation or certify live scientific acceptance.

### Fresh-installation acceptance (REL-LC-05D)

For a clean Core-only test, use a separate checkout and state directory, acquire
Shared during setup, then acquire and install ML_Lab through the Welcome wizard.
The read-only local checkpoint runner observes the initial, acquired, installed
and project-bound launched stages. See [the acceptance protocol](docs/architecture/rel-lc/REL-LC-05D_08_FRESH_INSTALLATION_ACCEPTANCE.md)
for exact commands, dependency authorization, restart, and manual scientific and
existing-installation checks. A passing checkpoint is not release acceptance.

### Explicit Git source acquisition (REL-LC-02C)

Source acquisition can be performed separately or as part of selected-profile setup. Existing valid managed sources need no clone. For missing sources, provide an exact remote supplied by the repository owner, not an inferred account/name. For example, using a local Git checkout as the source:

```bash
python -m pah.source_locations plan-clone pypique --remote /absolute/path/to/source-repo
python -m pah.source_locations acquire-git pypique --remote /absolute/path/to/source-repo --register
```

For a network remote, first preview with `plan-clone` using its exact SSH or HTTPS URL. Run `acquire-git` with the same arguments after explicitly enabling the host policy. `PAH_LOCAL_ONLY=1` or `PIP_NO_INDEX=1` blocks network Git acquisition even if authorized; local file transport remains available. Existing `GIT_ALLOW_PROTOCOL` restrictions are honored. HTTPS URLs must not contain embedded credentials; SSH agent/OS SSH configuration can be used. For deterministic transport enforcement the acquisition subprocess does not use global/system Git config, URL rewriting or credential helpers, and disables terminal prompts. Private HTTPS repositories requiring credential helpers may therefore need a separately obtained local checkout. No authentication is bypassed. No remote redirects or recursive submodule cloning are enabled.

`--branch` selects an explicit branch/tag; omission uses the remote's HEAD. No branch name is inferred. The destination is the canonical ignored `modules/<repository>` path. `--register` is retained for compatibility and does not create an external pointer. A staged clone is checked against static package metadata and published using the same atomic no-replace operation as ZIP acquisition. The observed commit is recorded, but remote ownership and installation compatibility are not certified.

The legacy `./scripts/setup.sh --force-download` (alias `--clone-missing`) remains a bulk compatibility entry point. It only attempts missing components with saved acquisition remotes or explicit `PAH_CLONE_URL_<KEY>` settings; `PAH_CLONE_BRANCH_<KEY>` is optional. `PAH_CLONE_OWNER` and legacy manifest URL hints no longer authorize cloning. External transports require the host policy; legacy `--allow-network` cannot override it. To preview the bulk operation without cloning or installing anything:

```bash
PAH_CLONE_DRY_RUN=1 ./scripts/setup.sh --clone-missing
```

Missing remote settings and invalid candidates produce visible failures; existing sources are never replaced. Prefer the separate `acquire-git` command when you only want source acquisition. In offline mode, legacy setup performs dependency-preserving editable installs; explicit local wheel provisioning is the way to install new dependency environments. Legacy setup without offline flags retains its historical pip behavior. Offline lifecycle update requires `--no-pull` without latest flags.

### Offline source builds and independent environments (REL-LC-04C)

Run the following from the standalone PAH root with Python 3.10+ and locally
installed `packaging>=23` (and `tomli>=2` on Python 3.10). Supply trusted wheel
files and existing parent directories. The destination venv must not exist.

```bash
python -m pah.offline_source_builds prepare-builder pah_shared \
  --wheelhouse ~/wheelhouse/build-tools \
  --destination ~/cluster/build-envs/pah-shared-builder

python -m pah.offline_source_builds build pah_shared \
  --build-interpreter ~/cluster/build-envs/pah-shared-builder/bin/python \
  --wheelhouse ~/wheelhouse/applications

python -m pah.offline_provisioning provision ml_lab \
  --wheelhouse ~/wheelhouse/applications \
  --wheelhouse ~/wheelhouse/scientific \
  --destination ~/cluster/ML_Lab/.venv-isolated --stage
```

Build the corresponding owner wheel as well before provisioning an application.
`prepare-builder` installs the selected source's declared build requirements
from local wheels only; it does not register an application environment.
`build` uses a temporary copy of the canonical standalone source and publishes
one validated wheel without overwriting an existing wheel. Git snapshots use
tracked and nonignored working files, not just HEAD. Extracted snapshots omit
common runtime/build directories. Dynamic version/dependency metadata and
symlinks are unsupported. Use stable, trusted sources and wheelhouses.

The wheel provisioning path resolves dependencies and extras locally, checks
installed metadata and optionally stages the environment. Explicit project
launches can use a staged environment after REL-LC-04D verification (see below). This is not a sandbox for owner
build hooks or installed Python code. See the REL-LC-04C architecture notes.

Activate the environment and launch:

```bash
source .venv/bin/activate
python run.py
```

To open a project immediately:

```bash
python run.py /path/to/project
```

PAH normally binds to `127.0.0.1:8765`; the port may differ for launcher-managed instances. Use `python run.py --no-browser` to suppress automatic browser opening.

### Check readiness

```bash
python -m pah.lifecycle doctor
```

Doctor reports the Python environment, installed components, optional browser assets, and tool readiness. A warning about an absent optional module is not evidence that PAH Core failed to install. Use `python -m pah.lifecycle doctor --json` for structured diagnostics.

## 3. Enable local browser assets and optional tools

In the current setup, browser-asset and system-tool provisioning are **opt-in**:

```bash
./scripts/setup.sh --with-assets
./scripts/setup.sh --with-system-tools
```

These options can require a network connection, downloaded archives, system package managers, or elevated permissions. Review the tools and use them only in an environment where those operations are allowed. If you need an offline install, prepackage the assets and dependencies locally instead.

When the needed local browser assets are absent, the host may start but advanced editor/terminal features may be incomplete. Ace and xterm.js are loaded from PAH's local static assets when provisioned.

PAH_Shared is required infrastructure in every installation profile. A legacy diagnostic Core-only installation without it is incomplete. Setup checks the public graph assets and compares their contents against the selected standalone source. Use the independently maintained PAH_Shared installation, not an obsolete bundled copy.

## 4. Add standalone research applications

Each application maintains its **own source tree, configuration, project management, and installation guidance**. PAH acquires missing selected applications during explicit profile setup; ordinary setup never advances existing Git branches without explicit update intent.

1. Acquire the desired repository into `modules/` using selected-profile setup, an explicit local clone import, or a ZIP import as described above.
2. Read and satisfy that module's own prerequisites, including compatible local tools and scientific libraries.
3. From PAH's root, rerun `./scripts/setup.sh` to install configured optional standalone distributions into the host environment; alternatively, follow the application's independent instructions for its own environment.
4. Run `python -m pah.lifecycle doctor` and open PAH to inspect module discovery and readiness.
5. Enable installed modules for the intended research workspace in **Resources…**.

An unavailable or failed optional module can be skipped while PAH Core remains installed. **It will not magically gain multi-instance support:** the installed module adapter must advertise the necessary independent process launch contract.

### Integration capability matrix

| Capability | Standalone application | With PAH, when supported |
| --- | --- | --- |
| Own projects, datasets, models, papers | Managed entirely by the application | Still owned by the application |
| Core analysis or document features | Provided by the application | Accessible through the integrated application |
| Cross-application workspace context | User-managed or application-specific | PAH resource mappings and context contracts |
| Process management | Application-specific | PAH discovery, launch, inspection, and targeted shutdown for compatible adapters |
| Central job view | Application-specific | PAH displays explicitly published telemetry; it does not infer unreported jobs |
| Cross-module artifacts | Application-specific imports/exports | PAH can route validated references and supported handoffs when both participants implement the contract |

The following six standalone projects declare the `pah.runtimes` entry-point and an independent `process_launch_spec()` in their reviewed source snapshots. These are **source-contract observations**, not proof of successful launch on every operating system or installation.

| Standalone source checkout | PAH module ID | Optional install specification used by PAH setup |
| --- | --- | --- |
| `Code_Repository_Cataloguer` | `code_analyzer` | `../Code_Repository_Cataloguer[web]` |
| `pyPIQUE` | `pypique` | `../pyPIQUE[full]` |
| `HSQA_DBN` | `hsqa_dbn` | `../HSQA_DBN[visual]` |
| `ML_Lab` | `ml_lab` | `../ML_Lab[ui]` |
| `Research_Document_Workbench` | `tech_documents` | `../Research_Document_Workbench[web]` |
| `Research_Paper_Repository_Manager` | `reference_manager` | `../Research_Paper_Repository_Manager[web]` |

These are the default install specifications from `pah/components.py`. For configured external locations, PAH preserves the specified optional extras while using the selected absolute source paths. PAH Core setup installs available modules on a best-effort basis. A missing optional dependency can leave the module unavailable even when PAH Core installs successfully. See each module's root `INSTALL.md` for its independently managed environment and requirements.

**Supporting components have different roles.** `PAH_Shared` is an independently installed library, not a launched PAH module. Literature Review Collector (Research Search, `paper_searcher`) is independently runnable, but this snapshot has **no** `pah.runtimes` adapter or generic PAH multi-instance launch support. The Reference Manager's legacy Research Search button still expects `modules/paper_searcher/run.py` within its own repository; a standalone Research Search checkout is **not** automatically discovered by that button. See the Reference Manager and Literature Review Collector installation guides for the current workaround and limitations.

Do not assume every integration capability is available for every module. Verify readiness, instance launch, UI health, job reporting and artifact handoffs separately on the installed deployment. A separate process does not automatically prevent concurrent writes to the same application-owned data.

## 5. Launch and manage multiple PAH sessions

After activating PAH's environment:

```bash
pah list
pah open WORKSPACE_ID
pah open WORKSPACE_ID --new-instance
```

`pah open` reuses a running host instance for the workspace when possible; `--new-instance` opens another host process. This CLI controls **PAH host instances**, not arbitrary module jobs.

To stop one host instance:

```bash
pah stop INSTANCE_ID
```

To stop all running PAH host instances associated with a workspace:

```bash
pah stop --workspace WORKSPACE_ID
```

Use `pah --help` and `pah list` before stopping an instance. The host's **Instances** dialog separately handles supported module-owned child processes.

## 6. Updating or repairing an installation

The host lifecycle includes setup, diagnostics, optional provisioning, and an explicit update path. Ordinary setup does not advance managed repository revisions. Review repository updates before reconciling the installed distributions.

Useful local diagnostics:

```bash
python -m pah.lifecycle doctor
python -m pah.lifecycle doctor --json
python -m pah.lifecycle --help
```

To re-run an installation from the checked-out source without requesting optional system provisioning:

```bash
./scripts/setup.sh
```

An advanced lifecycle update interface exists for intentional source updates. Avoid remote-update operations unless you have reviewed their effects and configured connectivity. Do not use historical embedded-submodule initialization commands as a substitute for installing standalone modules.

### Existing installs from older layouts

If you have a historical PAH checkout containing embedded module gitlinks, review their contents and uncommitted work **before** retiring them. PAH's migration helper can preview retirement, but it is not part of the normal fresh-install path:

```bash
python3 scripts/retire_embedded_modules.py
```

Do not delete potentially modified embedded worktrees or run recursive Git cleanup against them until the migration outcome has been reviewed.

## 7. Troubleshooting

| Symptom | Action |
| --- | --- |
| `./scripts/setup.sh` reports a missing build backend | Install compatible pip/setuptools/wheel from your approved package source or local wheel cache; retry |
| Component Versions shows Source not found | Use **Manage source** to acquire the missing managed repository |
| Component Versions shows Source available (no Git) | You can install or inspect an extracted source ZIP, but Git update requires a genuine standalone checkout and tracking branch |
| Missing optional module source | Acquire the module in installation setup or select a smaller profile |
| `pah-shared` unavailable | Core remains usable with the current installer; shared graph-dependent functions may be unavailable |
| Empty editor or terminal panel | Verify required local Ace/xterm browser assets and reload |
| Module is installed but not visible | Run Doctor; inspect module entry-point registration and workspace enabled state |
| `New instance` is disabled | Module may lack the process-launch contract or be disabled for this workspace |
| A service address is occupied | Check running PAH instances with `pah list`; review configured port or launch a separate managed instance |
| Graph/LaTeX/notebook export fails | Verify the owning tool's optional packages and required local system executables |
| Installed version differs from managed source | Use Install / reconcile required infrastructure or rerun setup; restart PAH after installation |

## 8. Deployment and data boundaries

By default, PAH stores its workspace catalog and runtime state under `~/.local/share/pah/`. A configured `PAH_STATE_DIR` or instance-level state selection can change that path. Application outputs remain under their owning module or the user's selected destination.

Local-process isolation does not prevent simultaneous writers from modifying the same shared dataset, model results, database, or document. Use application-level controls and separate output roots when independent writable state is required.

PAH runs local programs with the current user's permissions. Avoid exposing the development server beyond the loopback interface unless you have deployed separate security and authentication controls.

For the actual user workflow after installation, see the [PAH User Manual](USER_MANUAL.md). For the short feature overview, see the [README](README.md).

### Updating repositories from the PAH panel

Open **Tools → Environment → Sources, versions & compatibility → Component Versions & Sources**. The manager includes PAH Core, PAH_Shared and the six primary applications. For acquisition or local checkout import, use **Installation setup / profiles** or the application’s **Manage source** action. The component versions panel is for repository inspection and reviewed updates, not path editing. The host source is fixed to this PAH checkout; there is no persistent external source pointer.

1. **Refresh Local** inspects cached refs without network access. Check each selected repository's blockers.
2. Select specific repositories. **Refresh Selected Upstreams** is optional; local remotes are permitted subject to transport restrictions; configured external remotes require the host-wide external communication policy. Hard offline restrictions override the saved setting.
3. **Review Selected Updates** displays complete current/target commit IDs, paths and configured tracking refs. It never fetches or modifies a checkout. **Select Eligible Updates** selects only preliminary clean, behind-upstream candidates; the backend still performs target checks.
4. Stop affected applications and review the exact commits, then choose **Apply reviewed fast-forwards**. Applying uses only cached commits, never installs packages, and never fetches. Cancel or close to discard the review. On failure or uncertain completion, refresh local status and obtain a new review; earlier repositories in a batch may already have changed.
5. Reconcile and verify installation separately. Restart PAH after updating its own source or required shared infrastructure. **Run Compatibility Checks** is a separate, explicitly selected operation using the legacy host test interpreter (including PAH host tests). It does not establish independent environment readiness.

### Update and reinstall managed modules from setup

Stop PAH and its applications before changing the installed environment. A plain
setup command installs from the current managed checkouts without fetching or
advancing them. To intentionally advance existing selected clones and reconcile
installed packages in one operation, run:

```bash
# Use verified cached upstream commits only (no Git network refresh).
./scripts/setup.sh --profile code_data_lab --update-modules

# Explicitly refresh the configured upstreams first, then fast-forward and install.
./scripts/setup.sh --profile code_data_lab --update-modules --refresh-modules
```

Both commands exclude the PAH host repository from Git mutation. A dirty,
diverged, detached or untracked-upstream selected clone blocks the update rather
than being reset or stashed. Existing clones are preflighted before any branch
advance; requested refreshes are completed before the final update plans are
applied. Network refresh obeys the host policy and hard offline restrictions.
Newly acquired modules are already at their selected revision and are not
updated again during that run. The operation is not transactional across
repositories: completed acquisitions, refreshed refs or earlier fast-forwards
are preserved if a later step fails. Installation is not started on update
failure. Local dependency packages and build tooling must still be available
in offline mode. The graphical update workflow remains separate for now.

The lower-level three-step workflow remains available from PAH root via CLI:

```bash
python -m pah.repository_updates plan pypique
python -m pah.repository_updates refresh pypique
python -m pah.repository_updates plan pypique
python -m pah.repository_updates apply pypique --plan-token TOKEN_FROM_REVIEWED_PLAN
```

The refresh command above assumes an explicitly configured local remote. SSH/HTTPS requires the enabled host policy and no hard offline or transport restriction. Review the exact target commit and copy its token; the apply command performs no network access or installation. Use `pah` or `pah_shared` to target those repositories. The old combined `update.sh` pull and `--latest-modules`/`--latest-shared` operations are retired. `PAH_LOCAL_ONLY=1 PIP_NO_INDEX=1 ./scripts/update.sh --no-pull` can explicitly reconcile a legacy installation if its local dependencies are prepared. Managed independent environments require rebuilding/reprovisioning and verification after source changes. Stop affected running instances before updating. See `docs/architecture/rel-lc/REL-LC-05B_REPOSITORY_UPDATES.md`.

If setup is run without access to package indexes, first ensure Flask, build tools, `pah-shared` (when required), and module-specific dependencies are available in the selected local environment. A source ZIP alone does not supply every Python dependency.

---

**Attribution.** Installation guide prepared and authored by **Bryan Portillo**. PAH Core is a host/orchestration application; the standalone modules it can launch and any third-party tools remain independently maintained components.

### Verify a managed independent installation (REL-LC-04D-01)

New offline wheel provisioning records local installation evidence before
staging. Verify it without changing the environment:

```bash
python -m pah.installed_verification ml_lab
```

For source matching, retain the JSON output of `pah.offline_source_builds build`
(outside the source checkout) and pass each required owner report with
`--source-build-report`. See
`docs/architecture/rel-lc/REL-LC-04D_01_INSTALLATION_EVIDENCE.md`.
Existing venvs without managed evidence remain unverified. This check does not
activate independent runtimes or replace existing packages.

### Explicit staged runtime launch (REL-LC-04D-02)

Use the PAH host interpreter for the following commands, with the local source
locations already configured. First build the owner and PAH_Shared wheels and
retain their JSON reports in the host's ignored state directory. For example,
from the PAH checkout (the wheelhouse and prepared builder must already exist):

```bash
mkdir -p .pah/installation-build-reports
python -m pah.offline_source_builds build pah_shared \
  --build-interpreter ~/cluster/build-envs/pah-shared-builder/bin/python \
  --wheelhouse ~/wheelhouse/applications \
  > .pah/installation-build-reports/pah_shared.json
python -m pah.offline_source_builds build ml_lab \
  --build-interpreter ~/cluster/build-envs/pah-shared-builder/bin/python \
  --wheelhouse ~/wheelhouse/applications \
  > .pah/installation-build-reports/ml_lab.json
```

If matching wheels were already built, copy their original build reports into
these exact filenames instead. Do not regenerate a report by editing it. Builds
never overwrite an existing wheel; use a new wheelhouse for a same-version
rebuild, and keep the old wheel/evidence together if needed. A failed build may
leave an empty redirected report; verification rejects it.

Provision a new staged environment using those wheels and its other local
requirements as described above. Existing staged environments created before
installation evidence was implemented cannot be retroactively approved. Use a
new destination and explicitly clear the old binding if replacing it; clearing
a binding does not delete or stop an existing environment or its processes.
Ensure the host itself contains the current PAH_Shared package, including the
04B-03 producer capability.

```bash
python -m pah.runtime_activation ml_lab
```

This is an installation and shared-capability preflight, not a launch. It
verifies the managed receipt, dependency closure, selected wheel fingerprints,
current owner and shared source revisions, host graph asset parity and public
asset access in both interpreters. A positive result means launch preparation
can be attempted. It does not prove the application's server is healthy.

In Workspace Home, open **Staged independent application environments**, select
an available project, and choose **Verify and launch staged environment**. This
requires the application to be enabled in the workspace and a current launch
session. This first project-launch integration is scoped to ML_Lab, pyPIQUE and
Code Analyzer. Existing legacy launch buttons retain their original behavior;
there is no automatic activation or fallback. A staged-only application may
need to be explicitly enabled through the existing workspace module API until
catalog integration is completed. The project-launch API accepts
`runtime_mode: "isolated"` and `session_id` only; it does not accept interpreter,
command, environment or report paths. The host rechecks installation evidence
on each explicit launch, then checks the owner recipe and synthetic telemetry
protocol before supervising the child. Existing instances are not retargeted.

Source changes (including documentation changes in the fingerprinted tree)
require a new matching build and staged installation. Keep build reports,
wheelhouses and virtual environments outside owner source snapshots or ignored
by their source checkout. A source report is trusted local evidence, not a
signature. The checks are not a sandbox; do not concurrently mutate sources or
installed environments during a launch. Full application runtime acceptance,
artifact handoffs, legacy host imports and remaining owner-specific project
launch contracts remain separate work.

### Install an acquired application from PAH (REL-LC-05D-04)

After acquiring PAH_Shared and the application source, open **Tools → Environment
→ Applications → Install / reconcile**. Choose offline (preinstalled local
dependencies) or select online Python dependency installation when the host policy permits it,
review the selected sources and host interpreter, and apply. Core and Shared
are reconciled along with the selected application. The Required Infrastructure
panel also exposes a Core-profile install action. Close other applications and
PAH sessions first. Inspect installation status and the local diagnostic log;
restart PAH after installation, then enable the application for the workspace.
The action does not clone repositories, provision browser/system tools or
activate independent environments. A failed install can leave partial package
changes. See `docs/architecture/rel-lc/REL-LC-05D_04_IN_APP_INSTALLATION.md`.

### Manage an existing installation

Open **Tools → Environment → Applications** for the Application Manager. It shows all managed application declarations, including missing owners. Resolve required PAH_Shared source prerequisites before installing a selected application. Each Git-backed application links to the existing repository status/review dialog with that owner selected; this does not fetch or update automatically. Use Installation diagnostics to inspect the current host installation job, including its local log path and restart requirement. Restart the PAH process after a package-changing installation attempt before submitting another installation or launching applications. Workspace enablement is separate from installation. Existing source and runtime observations are not proof of full scientific readiness.
