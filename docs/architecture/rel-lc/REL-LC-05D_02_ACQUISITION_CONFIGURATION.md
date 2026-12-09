# REL-LC-05D-02 — Persistent acquisition configuration and explicit source discovery

## Scope and status

The first-time installation workflow must be able to obtain sources when only
PAH Core is present. This milestone implements acquisition intent and discovery,
not an automatic bootstrap, installation, authentication wizard, or download UI.
It follows 05D-01, which separates catalog declarations from installed packages.
05D-03 will connect reviewed Git/ZIP acquisition and source registration to
that catalog. 05D-04 through 08 remain as planned; REL-LC-06A remains deferred.

## Ownership and safety

* `pah.acquisition_settings` stores explicit remote/optional branch or tag in
  ignored `.pah/acquisition_settings.json` (`pah-acquisition-settings@1`).
  This is acquisition intent, not a source mapping, credentials store, verified
  provenance, install receipt, or persistent network authorization. Do not put
  passwords or tokens in remote paths. Existing Git transport validation rejects
  URL userinfo credentials, query strings, unsupported helpers, and insecure
  transports. SSH user names remain supported.
* Writes are locked and atomically replaced. Invalid/duplicate-key settings
  fail closed and are preserved. Read-only discovery does not create state.
* Remote precedence: explicit argument, `PAH_CLONE_URL_<KEY>`, saved remote.
  Branch/tag precedence: explicit argument, `PAH_CLONE_BRANCH_<KEY>`, saved
  branch/tag **only when using the saved remote**, otherwise remote HEAD.
  Never infer addresses or default branches from historical manifest hints.
* `source_locations.json` still owns validated source locations. Reuse an
  eligible selected source. Default clone destinations are canonical sibling
  candidates, not stale editable-install paths. Explicit destination previews
  use the existing atomic no-overwrite acquisition checks; active source-path
  overrides block registration previews. Previewing does not reserve a path.
* `discover_at` inspects only the exact manifest repository names under a
  user-selected existing absolute base. No recursive disk search or automatic
  registration; symlink escapes are rejected. The result is a static identity
  observation, not proof of provenance or installed readiness.
* `source_clone.plan_clone` and the existing explicit acquisition/legacy
  `--clone-missing` entry points consume saved remote configuration. Network
  execution still requires explicit permission and respects offline flags and
  Git transport restrictions. Saving or previewing never grants permission.
* Core itself and the unresolved Research Search companion are not configurable
  acquisition targets at this stage. Their existing manifest contracts remain.

## Local command examples

```sh
python -m pah.acquisition_settings list
python -m pah.acquisition_settings discover --base ~/cluster
python -m pah.acquisition_settings set ml_lab /absolute/path/to/trusted/local/ML_Lab
python -m pah.source_locations plan-clone ml_lab
python -m pah.source_locations acquire-git ml_lab --register
python -m pah.acquisition_settings clear ml_lab
```

The set example assumes an actual local Git remote. The acquire command is a
separate explicit operation; it never installs a package. To use a network
remote, save the actual authorized SSH or HTTPS URL and explicitly authorize
network acquisition when invoking the existing acquire command. Offline flags
continue to prohibit it. Missing dependency acquisition is not addressed here.

## Browser-facing backend

- GET `/api/components/acquisition-configuration`: observations, saved/effective
  remote settings, optional default destination plan and diagnostics.
- POST same path: exact `{key, remote, branch}`, remote null clears a preference.
- POST `/api/components/acquisition-discovery`: exact `{base}`; local read only.
- POST `/api/components/acquisition-plan`: exact `{key, remote, branch,
  destination}`; null uses defaults. Rejects an eligible or invalid selected
  source instead of cloning over or silently bypassing it. No execution route.

The next milestone will build the UI and execution review on these services.
Current UI remains unchanged. Settings and planned paths are machine-specific,
not portable installation lock records. Read-only observations can become stale;
actual execution must revalidate. Local state and configured remote paths are
assumed trusted. Global Git credential helpers remain disabled by the existing
acquisition executor; external authentication has not been verified.

## Validation

Local Git fixtures only. No network access, external repositories, dependency
installation, or owner source changes are needed. Tests exercise saved remote
precedence, actual local cloning, offline rejection, malformed registry
preservation, locking, candidate discovery, custom destination planning, and
API payload contracts. Live HTTP acceptance requires Flask and remains pending
when Flask is unavailable in the validation environment.
