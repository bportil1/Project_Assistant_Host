# PAH — Project Assistant Host

**Local-first research workspace and modular application orchestrator**

**PREPARED & AUTHORED BY BRYAN PORTILLO**

*PAH software development and documentation · Public user edition*

PAH brings local source-code work, research documents, analysis applications, references, and project artifacts into one workspace. It provides an editor, terminal, project/resource management, and interfaces for launching independently maintained research tools. The individual tools remain usable without PAH and retain ownership of their own projects, models, datasets, documents, and results.

**PAH is an orchestrator, not the owner of scientific module source code.** Setup manages independent Git clones under ignored `modules/`. No Git submodules or tracked module contents are required.

## What you can do

| PAH capability | Purpose |
| --- | --- |
| **Research workspaces** | Associate code, documents, papers, datasets, assets, and outputs with a reusable logical workspace. |
| **Source workspace** | Browse and edit local files, work in an integrated terminal, select Python environments, and use optional local Git. |
| **Labs and tools** | Open registered analysis or research applications from a shared interface when those applications are installed. |
| **Independent instances** | Start and supervise additional PAH workspace processes; launch separate module processes where the module exposes the required adapter. |
| **Jobs and artifacts** | Inspect reported jobs and available outputs; coordinate supported cross-module references and handoffs. |
| **Documents and references** | Open document, notebook, presentation, and literature workflows supplied by separately installed companion applications. |
| **Explicit connectivity** | Local operation by default; remote Git and other network-dependent operations require separate configuration or user action. |

### PAH and standalone modules

PAH does not implement or replace the specialized applications below. Their features depend on what is installed and available locally.

| Standalone application | Area of use |
| --- | --- |
| Code Analyzer / Code Repository Cataloguer | Source exploration, code analysis, dependency graphs, and source evidence. |
| ML_Lab | Data exploration, feature profiling, representations, comparisons, and general ML workflows. |
| pyPIQUE | Static-analysis evidence and configurable software-quality assessment models. |
| HSQA_DBN | HSQA-specific experiments and model-analysis workflows. |
| Research Document Workbench | Documents, notebooks, LaTeX, and presentation projects. |
| Research Paper Repository Manager | Literature libraries, references, and bibliography workflows. |

PAH_Shared can provide optional shared visual components. Research Search is a separate companion integration where available. A registered module may appear in a Lab or other navigation surface without giving PAH control of that module's internal files.

## Quick start

**Requirements:** Python 3.10+, a compatible local Python environment, and operating-system support for the desired features. The integrated terminal is designed for a POSIX-style local environment, such as Linux. Browser assets, graph tools, and companion applications may have additional prerequisites.

Obtain and unpack the PAH source into its own directory. From that directory:

```bash
./scripts/setup.sh
source .venv/bin/activate
python run.py
```

PAH normally opens on `http://127.0.0.1:8765`. To open an existing project directly:

```bash
python run.py /path/to/project
```

To avoid automatically opening a browser, add `--no-browser` to the `python run.py` command.

The installer uses your configured Python package sources or local wheel cache. A fully offline installation requires dependencies to be available locally. Optional browser assets and some module functionality may need separate provisioning.

**[Full installation and setup guide](INSTALL.md)** — core-only, standalone modules, PAH integration, local assets, and troubleshooting.

## First session

1. Open **Resources…** to create or select a research workspace and map the desired local resource roots.
2. Use **Open Directory** to work directly with a project folder, or select an existing research workspace.
3. Use the workspace editor and terminal, and open **Labs**, **Documents**, or **References** when their providers are installed.
4. Use **Instances** for independently managed module processes when supported; **Jobs** shows telemetry reported through PAH's monitoring contract.
5. Save and export work through the owning module. PAH's workspace state does not replace module-owned project or result storage.

## What PAH adds to a standalone application

PAH adds a shared navigation surface, logical workspace/resource selection, module discovery, supported process lifecycle management, and optional cross-application job and artifact coordination. **It does not automatically add multi-writer protection to a module's own files**, nor does every module support every integration surface. Capability and readiness are reported for the actual installation.

For workflows, controls, limitations, and troubleshooting, see the **[User Manual](USER_MANUAL.md)**.

## Local data and connectivity

PAH keeps its workspace catalog and host runtime records in local application state (normally `~/.local/share/pah/`). Selected source, datasets, papers, and experiment results remain at their mapped paths. Processes for separate workspaces can have distinct runtime directories, but applications deliberately using the same writable project paths can still affect each other.

Remote operations—such as manually enabled Git synchronization or optional external-provider functions—are separate from ordinary local use. Review a provider's own settings before allowing it to communicate outside your machine.

## Documentation

- [User Manual](USER_MANUAL.md) — workspace, editor, labs, instances, jobs, and integrated workflows.
- [Installation Guide](INSTALL.md) — fresh setup, optional applications, operation modes, diagnostics, and upgrades.

---

**Attribution.** Prepared and authored by **Bryan Portillo**. PAH provides the orchestration and workspace interfaces described here; the scientific applications and third-party libraries it integrates are separate projects with their own development histories and attribution.

### Shared Lab Workflow Rail (LCF-01)

Code Analysis Lab now consumes PAH_Shared's reusable `lab_workflow_rail`
assets (introduced in 0.4.2). Install the corresponding PAH_Shared patch in
the same Python environment before opening the Lab. Core-only/other surfaces
retain their existing dependency policy; a missing rail fails explicitly at
Lab launch, without falling back to a duplicate host implementation. No
installation or repository update is triggered by opening the Lab. Existing
workflow definitions, provider launches, artifacts and Quality Impact remain
owned by their current components.
