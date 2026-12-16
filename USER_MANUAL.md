# PAH — User Manual

## External communication policy (INT-01-03C)

Open **Tools → Environment → Workspaces & projects → External Source Management**. The host-wide setting defaults to local-only. Select **Allow external services communication** and accept the explicit warning to save permission; clear it to revoke permission. **Apply & Refresh Restrictions** re-reads the effective policy and its diagnostics without starting any external operation. Hard offline and Git transport restrictions remain in force. Managed repository acquisition/refresh, dependency and browser/system-tool downloads consult the saved policy before execution. 03D gates workspace Git transfers and PAH Research Search launch dispatch; managed child launches receive the canonical policy file binding and launch-time restrictions. Existing isolated runtimes remain offline. Refresh reports stale launch settings without restarting jobs. Owner-side service enforcement is still unverified; existing operations are not cancelled. This is not a firewall. The CLI remains available before graphical startup; see INSTALL.md. See [graphical policy controls](docs/architecture/rel-lc/INT-01-03C_EXTERNAL_POLICY_UI.md).

**PREPARED & AUTHORED BY BRYAN PORTILLO**

*Project Assistant Host · External user manual · December 2026*

> **Scope.** This guide describes PAH Core's user-facing orchestration and workspace tools. Optional functionality is visible only when its owning application and prerequisites are installed. Detailed scientific or document-analysis instructions belong to those applications' own manuals.

## Contents

1. [Start here](#1-start-here)
2. [Research workspaces and resources](#2-research-workspaces-and-resources)
3. [Source workspace and file editing](#3-source-workspace-and-file-editing)
4. [Labs and independently installed applications](#4-labs-and-independently-installed-applications)
5. [Instance management](#5-instance-management)
6. [Jobs, evidence, and artifacts](#6-jobs-evidence-and-artifacts)
7. [Document and reference workflows](#7-document-and-reference-workflows)
8. [Local Git and optional remote operations](#8-local-git-and-optional-remote-operations)
9. [Storage, boundaries, and safe use](#9-storage-boundaries-and-safe-use)
10. [Troubleshooting and terms](#10-troubleshooting-and-terms)

## 1. Start here

PAH is a **local-first host** for research and software projects. It combines a source workspace with independently installed analysis, data, document, and reference applications. PAH manages access to those applications through discovery, launch, routing, monitoring, and limited cross-module contracts; it does not absorb their implementation or data ownership.

### First-use workflow

1. Complete the appropriate [installation](INSTALL.md) and launch `python run.py` from the PAH checkout with its environment activated.
2. In the top bar, choose a research workspace or click **Resources…** to create one.
3. Choose the folders and registered roots for your repository, documents, papers, datasets, or other research resources.
4. Use **Open Directory** to open the repository/resource you want to edit in the native workspace.
5. Open optional **Labs**, **Documents**, or **References** to perform work in the owning application.
6. Use **Instances** and **Jobs** to inspect available processes and published job information.

When starting PAH without a selected project, the local launcher can help choose an existing workspace or open a new instance. The exact initial screen depends on how PAH is launched and on stored workspace state.

### Installation setup and profiles

On the Welcome screen, select **First-time setup / manage installation** to configure an installation before creating a workspace. The same page is available under **Tools → Environment → Applications → Installation setup / profiles**. Select and save a profile or individual applications, resolve any missing standalone sources, then review the selected installation. Required PAH_Shared is included in every profile. External Git cloning and dependency downloads consult the persistent host-wide external communication policy; offline mode remains available. Use External Source Management in the host Environment panel, or see INSTALL.md for the CLI setting before graphical startup. Existing sources are reused and no workspace is created or changed by setup.

Installation modifies the existing host environment: stop other sessions and application instances first, inspect the job/log, then restart the host. The selected profile is retained; reopening the wizard re-observes current source and package state instead of rerunning previously reviewed operations. Package metadata and registration are not proof of a successful scientific launch. Return to Welcome to create/load a workspace and explicitly enable the applications. See [installation instructions](INSTALL.md) for acquisition methods and limitations.

### Reading availability indicators

An application can be **installed**, **enabled for a workspace**, and **running**—these are different conditions. An installed module may be disabled in the current research workspace; an enabled module may not be running; an unavailable dependency may block only one workflow. Treat the displayed capability and readiness message as authoritative for the current installation.

## 2. Research workspaces and resources

A research workspace is a logical selection of related resource locations. It need not be a single physical directory or a Git repository.

### Create a workspace

1. Select **Resources…** from the top bar.
2. Choose **New Research Workspace…**.
3. Give the workspace a useful name and choose a preset, such as a document-oriented, literature-oriented, software-analysis, or data-research arrangement.
4. Associate any needed registered roots with resource roles.
5. Review which module capabilities are enabled, then create the workspace.

Presets provide a starting configuration; they do not create missing external applications. You can adjust resource mappings later.

### Resource roles

| Role | Example contents | Owning system |
| --- | --- | --- |
| Repository | Source files, version control | Filesystem / source tools |
| Documents | Papers, manuscripts, notebooks | Document Workbench or selected directory |
| Papers / bibliography | PDF collections, citation files | Reference Manager or selected directory |
| Datasets | Raw and derived observations | ML_Lab or project-specific tools |
| Assets / notes | Figures, attachments, notes | User's project |
| Outputs / archive | Results, export packages, archival records | Application or user-selected storage |

PAH stores the **mapping** of these roles, not a copy of all data. A missing or disconnected registered root remains visible as unavailable until the location is accessible again.

### Switching workspaces

Changing the selected workspace changes the host's active selection. It should not be treated as permission to rewrite the internal working state of modules already running in other processes. An independently launched module instance retains the workspace context assigned at its launch; an older hosted module may instead have a narrower, single-instance integration. Consult **Instances** before changing or stopping active work.

## 3. Source workspace and file editing

### Project tree and editor

Use **Open Directory** to select a local directory. The project tree enables file browsing, opening, creation, rename, and other supported filesystem actions. The Ace-based editor provides text editing, search, selection, syntax-aware navigation, and ordinary clipboard behavior. Use the file's save control or supported keyboard shortcut to write changes.

> **Save-conflict caution.** An open file may have changed in another window or process. PAH's editor uses file-revision checking for its native file-save path, but this does not guarantee conflict detection in every independently installed module. If a save is rejected, review both versions rather than overwriting blindly.

### Terminal and Python environment

Open **Tools → Terminal** or use the terminal pane. PAH uses a local pseudo-terminal for shell commands and interactive programs. **Tools → Python Environment** lets you create or choose a Python environment for the active workspace; changing the selection can restart the embedded terminal so its environment is correct.

The integrated terminal executes commands with the permissions of your local user. It is not a security sandbox. Review unfamiliar commands before running them.

### Panes and windows

Project Tree, Project Tools, editor, and terminal regions can be shown, hidden, or resized. Some tools can open in a separate browser window without becoming a separate scientific project. **A detached window is not the same thing as a new module instance.** Use the dedicated instance manager when process-level separation is needed.

## 4. Labs and independently installed applications

PAH discovers modules through their published installation/adapter contracts. Modules remain independently runnable outside PAH.

| Surface | Provider or functionality | Important boundary |
| --- | --- | --- |
| **Unified Analysis** | Host-level code and evidence coordination | Depends on registered analysis providers and valid inputs |
| **Labs → Code Analysis Lab** | Multi-step software-analysis workflows | Scientific processing remains with the modules |
| **Labs → ML Lab** | ML_Lab interface and data analysis | ML_Lab owns datasets, experiments, and results |
| **Documents** | Research Document Workbench | Workbench owns paper projects and builds |
| **References** | Research Paper Repository Manager | Reference Manager owns library records |
| **Research Search** | Optional companion integration | Available only when its companion runtime is configured |

A Lab represents a coordinated user workflow. A step marked **blocked** or **unavailable** should not be interpreted as an empty result or a successful operation. Read its prerequisite status before retrying.

### Typical cross-application workflow

1. Use the repository workspace and Code Analyzer to select or inspect source material.
2. When supported, publish or select a compatible artifact for another registered application.
3. Launch the owning application and complete its internal analysis or modeling steps.
4. Use PAH's artifact or job views to inspect the registered handoff, keeping source identity and limitations visible.
5. Export final results through the owning application.

Handoff availability depends on module versions, adapter capabilities, and the artifact's validated structure. PAH does not silently convert incompatible scientific representations.

## 5. Instance management

PAH offers two related but distinct levels of process control.

### PAH workspace instances

A PAH host process can be bound to one research workspace. Use the launcher or CLI to open another host process when you want two independent PAH sessions.

```bash
pah list
pah open WORKSPACE_ID
pah open WORKSPACE_ID --new-instance
pah stop INSTANCE_ID
```

`pah open` normally reuses an existing host instance for the selected workspace. `--new-instance` requests an additional host instance. For a whole workspace's running host processes, `pah stop --workspace WORKSPACE_ID` is available; verify targets before using it. `pah list --json` provides machine-readable state.

These commands operate on **PAH host processes**, not arbitrary jobs inside the scientific modules. See `pah --help` for the exact installed command contract.

### Module instances

Select **Instances** in PAH's top bar. The dialog lists known running module instances with their identity, workspace association, PID, endpoint, and ownership status where available.

- **New instance** is enabled only if the installed module adapter advertises an independent process launch contract and the module is enabled in the workspace.
- **Open window** opens a known local UI endpoint when one is available.
- **Stop** targets one PAH-owned child process; legacy or externally managed instances may not be stoppable from this dialog.

Two instances of one module can have separate process state and runtime directories, while deliberately using the **same output directory or database** remains a shared-data operation. For independent editing or experiments, use the module's own project isolation controls and distinct writable destinations.

## 6. Jobs, evidence, and artifacts

Use **Jobs** or **Tools → Job Monitor** to review jobs reported by connected modules. The monitor is a host-side view of published state; it does not create, own, or automatically reconstruct jobs from module-private databases.

Job information may include status, originating module, instance identity, latest output, and completion or failure details when the provider publishes them. A blank list can mean that no compatible telemetry was reported; it is not proof that no background work exists.

Artifact references may record where an output came from, which workspace and module instance published it, and whether it remains available or has been withdrawn. Use validated references for cross-module handoffs rather than guessing a file's meaning from its name.

> **Evidence limitation.** Static-analysis findings, experiment measures, and inferred relationships retain the meaning and limitations imposed by their originating tools. A reported finding is not automatically a confirmed defect; an absent output is not automatically a negative scientific result.

## 7. Document and reference workflows

### Documents and presentations

When Research Document Workbench is installed, select **Documents**. Typical supported materials include Markdown, LaTeX, BibTeX, diagrams, notebooks, and presentation projects. Rendering and export options depend on the Workbench installation and available tooling, such as a TeX distribution, Quarto, or compatible notebook components.

A notebook can contain executable Python code and saved outputs. Exporting a notebook need not execute its cells again; review the Workbench's own execution and export settings.

### References and citation handoff

When Reference Manager is installed, choose **References** to work with PDF libraries, metadata, citations, and bibliography records. Projects can associate a paper/library root separately from the active source-code root. Citation or bibliography handoffs require explicit supported actions; merely detecting a `.bib` file does not automatically import it.

### Overleaf-related work

A downloaded Overleaf ZIP can be imported as a local source project. Git-backed synchronization is a separate operation and must be deliberately enabled and configured. No Overleaf connection is necessary for ordinary local document work.

## 8. Local Git and optional remote operations

PAH does not turn an ordinary directory into a Git repository automatically. Use **Tools → Git** to inspect an existing repository or explicitly initialize local Git for a project.

Local status, diffs, staging, commits, and branch operations are separate from remote synchronization. Remote Git operations require **Manual Remote** to be enabled for the relevant workspace/session and an explicit fetch, pull, or push request. No background remote synchronization is implied.

PAH does not own its managed modules' Git history. Independent clones live under the ignored `modules/` directory. Those are standalone repositories with their own revision and update lifecycles. **Tools → Environment → Sources, versions & compatibility → Component Versions & Sources** reports repository state for the host, shared infrastructure and primary applications. Select repositories explicitly, optionally refresh their configured upstreams (external access requires the host-wide policy), review complete current and target commit IDs, then apply the reviewed local-only fast-forwards. Source-only ZIP checkouts cannot be Git-updated. Repository updates do not reinstall packages or run compatibility tests. Stop affected instances beforehand; restart PAH after host/shared updates and installation reconciliation. See the installation guide for the refresh, plan, and apply workflow.

## 9. Storage, boundaries, and safe use

| Data | Typical location or ownership |
| --- | --- |
| PAH workspace catalog | `~/.local/share/pah/` unless a different state directory is configured |
| PAH runtime metadata and process logs | Instance-specific paths under the PAH state directory |
| Opened repository and source files | Their original filesystem location |
| ML datasets and scientific results | Module-owned or user-selected project/output roots |
| Paper projects and bibliography libraries | Workbench/Reference Manager project locations |
| Browser pane/layout preferences | Browser-local settings |

Local-first does not mean that *every* optional installed provider is offline. Network-dependent scanners, remote repositories, synchronization services, or package installers may communicate externally when configured or invoked. Inspect their own settings before use.

PAH's generic orchestration contract is not an operating-system security sandbox and does not provide arbitrary shared-file locking across modules.

## 10. Troubleshooting and terms

| Symptom | First checks |
| --- | --- |
| PAH Core setup fails | Python version, build tools, pip availability, and the output of the setup command |
| Core runs but a module is missing | Is its standalone source installed and its runtime adapter registered? Is it enabled for this workspace? |
| New Instance is disabled | Check module enablement and whether the adapter supports independent process launching |
| Editor or terminal is blank | Verify local Ace/xterm browser assets; see [INSTALL.md](INSTALL.md) |
| A graph or export is unavailable | Verify optional PAH_Shared, Graphviz, notebook, LaTeX, or Quarto prerequisites as appropriate |
| A job does not appear | Confirm the provider actually publishes telemetry to PAH |
| A resource is unavailable | Inspect the workspace's registered root and filesystem permissions |
| An analysis result appears stale | Re-check source revision, originating instance, and the module's own validation records |
| A module window points to the wrong project | Inspect its recorded instance/workspace identity and its own project selection; do not reuse unrelated output paths |

**Terminology.** A *workspace* is PAH's logical group of resource mappings. A *host instance* is a running PAH process. A *module type* is one registered standalone application; a *module instance* is one running process of that application. An *artifact reference* is a registered descriptor or pointer, not a guarantee that PAH owns the content.

For fresh installs, optional modules, and diagnostics, continue to the [Installation Guide](INSTALL.md).

---

**Attribution and antecedents.** This manual was prepared and authored by **Bryan Portillo** for PAH. PAH's orchestration behavior is distinct from the scientific methods, editors, runtime libraries, and individual applications supplied by independent projects. Their respective origins and contributions should not be attributed to PAH by implication.

### Application Manager

Under **Tools → Environment → Applications**, use Acquire / locate source for missing owners, Manage source for existing sources, and Install / reconcile for validated sources with the required infrastructure source available. Infrastructure status / repair opens the existing Shared readiness panel. Repository updates opens the existing reviewed updater with the selected Git owner preselected; review and apply remain distinct. Installation diagnostics shows the current host-session job and retained log path, even when the initiating panel was closed. After restart, prior logs remain in `.pah/installation-jobs/`; the live manager does not claim to reconstruct historical jobs. Registered applications with valid host package metadata can be enabled or disabled in the selected workspace. Disabling requires confirmation because it can stop that workspace's managed runtime. No workspace is implicitly created or enabled by acquisition or installation.

### Persistent host navigation (INT-01-04)

Tools is the only permanent navigation dropdown. The host header displays the current host context and observed external policy; it never exposes a second permission control. Tools contains All Workspaces, Workspaces & Projects, External Source Management, and Workspace editor. The existing Environment dialog remains the sole policy editor.

On Host Tools, application entries are hidden until the active workspace and installed module profile agree. Unified Analysis appears for selected pyPIQUE or Code Analyzer; Labs shows only selected installed lab providers; Documents and References require their selected installed applications. A blank or unresolved workspace has no application entries. The source editor remains available through Tools, and unselected optional analysis panes are hidden without changing saved layout preferences. Workspace directory, workspace overview, setup and Git retain Tools access without changing the active workspace. The workspace overview retains its session-close confirmation when returning to All Workspaces. The startup chooser is unchanged.
