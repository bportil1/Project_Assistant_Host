# REL-LC-01C — Installation profiles and dependency closure

Status: delivered, declaration-level regression tested; execution and live installation remain pending. Based on the supplied PAH archive and the delivered patches through REL-LC-01B.

## Scope and entry points

`pah.installation_profiles` owns the pure profile selection and planning projection of the canonical ecosystem manifest. `python -m pah.lifecycle profiles` lists named selections; `python -m pah.lifecycle plan --profile NAME` emits a JSON `pah-installation-plan@1` record. No additional persistent profile registry, workspace configuration, source location settings or package declarations are introduced. The legacy setup and update operations are unchanged; they do not consume this plan yet.

| Profile ID | Primary application selections |
| --- | --- |
| `core` | None |
| `software_quality_lab` | pyPIQUE, HSQA_DBN |
| `code_data_lab` | Code Analyzer, ML_Lab |
| `research_workbench` | Document Workbench, Reference Manager |
| `full` | All manifest application-role components |
| `custom` | Explicit component IDs via repeated `--component` |

All profiles include every manifest-required host/infrastructure component. Empty custom is equivalent in component membership to Core. Aliases are canonicalized and duplicate selections deduplicated. Unknown IDs and attempts to combine a named profile with explicit component selections fail. Full means all primary applications, not all companion capabilities. Research Search (`paper_searcher`) may be explicitly selected in custom, but is blocked until its owner source/package contract is established. The existing Reference Manager relationship is unresolved; the planner does not invent a required dependency edge. Reference Manager plans report that uncertainty even when the companion is not selected.

```sh
python -m pah.lifecycle profiles
python -m pah.lifecycle plan --profile core
python -m pah.lifecycle plan --profile software_quality_lab
python -m pah.lifecycle plan --profile code_data_lab
python -m pah.lifecycle plan --profile custom --component pypique --component ml_lab
```

## Planning contract

The closure follows declared edges, including the selected package's default-extra edges, and emits a deterministic dependency-first component order. Component entries identify selection reasons (required, explicitly selected, or declared dependency), package identities and default extras, repository labels and owner evidence. Dependency edges preserve the declared version constraints and evidence. The full primary application profile is derived from manifest roles; profiles are not workspace presets.

`declaration_status=resolved` means the selected declarations can be enumerated with no currently recorded owner-contract blocker; it is not evidence of satisfiable package constraints, source identity, installation, availability or readiness. `blocked` means at least one selected/dependency component has an unresolved or unverified owner contract. Both statuses emit a plan, and neither authorizes execution. CLI returns 0 for resolved declaration, 1 for blocked declaration and 2 for invalid selection. Both plans explicitly state `execution_authorized=false`, `installation_verified=false`, and pending source, dependency, environment, compatibility and package/asset checks. The read-only commands bypass the lifecycle root resolution and never invoke setup, subprocesses, runtime discovery or network access. Output is stdout; user may explicitly redirect it into a local file.

This planner is not a version constraint solver. It preserves declared constraints for subsequent package/environment checks; it does not select versions, infer owner dependencies, probe an installed interpreter, configure virtual environments, change workspace module enablement, launch scientific software, or assemble lab distributions. Only default extras are represented in schema v1. Actual profile execution, source validation, independent environment management, dependency resolution and package verification remain scheduled for 02/03/04. No new current owner snapshots were used, so prior archive evidence and unverified declarations remain labeled as such.

## Validation and roadmap

99 targeted tests passed, including 16 new profile test cases, manifest/projection parity, standalone source configuration, source-owner lifecycle, offline editable installation, shared bootstrap and infrastructure checks. Profile tests cover all named profiles, required infrastructure, default extras, deterministic custom selections, alias normalization, transitive closure through a synthetic manifest, unresolved companion diagnostics, invalid input, and read-only lifecycle CLI behavior. No dependency installation, external transport or live application execution was performed.

REL-LC-01A/B/C delivered (3/24). Next: REL-LC-02A source classification. Actual installation enforcement, live acceptance and prior legacy Git regression debt remain pending. HSQA_DBN interface redesign, P2 and LT-01 remain excluded. Canonical Universal Roadmap and ledgers are not overwritten.
