# REL-LC-02C — Explicit Git source acquisition

## Scope and ownership

Builds on REL-LC-02B's destination validation, canonical source classifier and atomic no-replace publication. No new persistent source registry. Acquisition has a separate read-only `plan-clone` command and explicit `acquire-git` command under `pah.source_locations`. The requested component must be one of the seven configurable standalone sources; PAH Core and the unresolved Research Search companion are not acquisition targets.

Exact URLs are supplied per command or through `PAH_CLONE_URL_<KEY>`; no owner-based inference or fallback to unverified manifest remote hints. `--branch` or `PAH_CLONE_BRANCH_<KEY>` selects a branch/tag, otherwise Git resolves remote HEAD. Plan records are not execution permissions or locks. The acquisition command revalidates its arguments and destination; it does not execute an imported plan file. Local absolute paths and file URLs work in offline mode. HTTPS and SSH require `--allow-network` and no offline flags. Other transports and embedded credentials are refused. Existing `GIT_ALLOW_PROTOCOL` restrictions are respected, and Git clone receives only the selected protocol.

Cloning occurs inside a private staging directory in the destination parent with recursive submodules disabled. Git config/environment overrides are isolated from the clone, templates disabled and HTTPS redirects refused. SSH agent and ordinary OS SSH configuration remain available; authentication must already work. Terminal prompts and global Git credential helpers are unavailable in this operation. Failures expose a generic transport/revision or authentication/access category without echoing potentially credential-bearing Git stderr. No remote authentication or ownership is certified.

Before publication, verify static package identity and independent Git ownership, record HEAD, and recheck the destination. Use the shared no-replace primitive. Never overwrite an existing destination, or update/fetch/reset an existing source. Registration is optional and separate from publication; if registration fails retain the published checkout. Trusted destination parent and platform limitations from 02B still apply. Acquisition does not execute package builds or applications. No arbitrary archive/source size limits are added.

The legacy setup aliases `--force-download` / `--clone-missing` are retained but only use explicitly configured missing sources and require separate network permission. `PAH_CLONE_DRY_RUN=1` with these flags now exits before virtual environment creation or package installation. Ordinary non-preview setup still uses the existing package installation behavior; complete offline enforcement and profile-driven setup are later work. A missing/invalid explicit target cannot silently be replaced by a different candidate.

## Roadmap delta

- REL-LC-02C delivered: explicit Git acquisition planning, local transport, network authorization gates, staged validation, atomic publication and legacy bulk migration.
- REL-LC-02 (3/3) implementation delivered; real private remote access and Windows publication are not live accepted. Do not claim a complete supported installation from successful acquisition.
- P1: 6/24 planned patches delivered. Next: REL-LC-03A, canonical source resolver and registry consolidation. Existing installation/runtime/updater consumers still require enforcement migration; source metadata identity is not proof of provenance.
- No HSQA_DBN redesign, scientific changes, external repository access, dependency downloads, or canonical Universal Roadmap overwrite.
