# REL-LC-05B — Authorized repository refresh and reviewed fast-forward

## Contract

`pah.repository_updates` is the canonical mutation service for the standalone
source owners in the ecosystem manifest. It builds on the read-only inspector
introduced in 05A. It neither installs packages nor runs compatibility tests.

Three distinct operations:

1. `refresh KEY [--allow-network]` explicitly reads the configured remote's
   exact branch. A local absolute path/file URL is allowed offline; SSH and
   HTTPS require explicit authorization, non-offline mode, and an allowed
   `GIT_ALLOW_PROTOCOL` transport. Relative paths, ambiguous URL declarations,
   embedded credentials, and unsupported transports are rejected. No URL is
   guessed. Remote errors are summarized without disclosing raw diagnostics.
2. `plan KEY` inspects the cached tracking commit without contacting a remote
   or changing Git metadata. It reports the exact current commit, branch,
   upstream ref, target commit, and plan token. This deterministic token binds
   the observation, including a digest of configured endpoint information; it
   is a stale-plan check, not a secret, signature, or authorization credential.
3. `apply KEY --plan-token TOKEN` repeats the plan, acquires a PAH operation
   lock in the Git common directory, repeats the checks, and merges the exact
   reviewed commit with `--ff-only --no-autostash --no-overwrite-ignore`. It
   performs no remote access and does not switch branches, stash, reset,
   recurse into submodules, commit parent gitlinks or reinstall packages.

Refresh uses an isolated temporary bare repository, with an explicit remote
URL and exact branch refspec. It imports objects into the destination without
updating FETCH_HEAD or using configured refmaps. It refuses a rewind relative
to the previous cached tracking commit and publishes only the expected direct
tracking ref with compare-and-swap `update-ref --no-deref`. Rejected refreshes
may leave newly imported, unreachable Git objects; they do not automatically
clean or rewrite repository history. SSH uses batch mode and the user's trusted
OS SSH configuration; global Git config, credential helpers, hooks, recursive
fetch, tag fetching, pruning, redirects, and automatic maintenance are disabled
for execution. Internal local object transfer uses file transport; external
transport restrictions apply to the requested endpoint.

## Safety and eligibility

- All selected checkouts must meet the 05A clean, attached, comparable cached
  upstream rules. A new branch with no cached upstream must be initialized
  manually. Local-ahead, diverged, interrupted, shallow and incomplete states
  are rejected, including for refresh. No history repair is attempted.
- Recheck canonical source identity, path, head, branch, tracking configuration,
  and cached target before mutation. Reject symbolic tracking references.
- Validate target static distribution identity directly from its Git tree;
  reject new gitlinks and embedded PAH host module files in either the current or target host tree.
- Reject ignored local file/directory overlap with the target tree. Git's
  `--no-overwrite-ignore` provides a second checkout safeguard. Preserve other
  ignored files. Untracked nonignored files block the entire operation.
- Reject external filters, URL rewriting, selected sparse/partial checkout and
  index configuration, and branch-specific merge options conservatively.
- Serialize PAH operations on the same Git common directory. A stale lock
  after interruption is not automatically removed. Do not remove it until
  confirming that no PAH operation is active.
- Post-check the actual checkout; if unexpected state is observed, fail with
  diagnostics and leave it for inspection. No destructive automatic rollback.

This is a trusted-local-repository workflow, not a Git sandbox. It requires
stable checkouts and no concurrent external Git operations or configuration
edits. The PAH lock does not coordinate arbitrary Git clients or guarantee an
atomic worktree transaction with external writers. Global configuration is
not used for mutation; configurations that depend on it may need manual
handling. Full remote transport/authentication acceptance is pending; the
regressions use local file transport only.

## Legacy entry points

- ComponentVersionManager now exposes `plan_update`, explicit `fetch` with
  `allow_network`, and `update` with a per-component `plan_tokens` mapping.
  It preflights every selected plan before changing the first checkout. A
  later failure can leave earlier repositories advanced: completed keys are
  reported, and no automatic rollback occurs. Tests and package installation
  are separate. Custom/noncanonical repositories cannot be mutation targets.
- POST `/api/components/update-plan` accepts `keys`; POST `/api/components/update`
  requires matching `plan_tokens`; POST `/api/components/fetch` accepts explicit
  `allow_network: true` (not a string or truthy value). The existing browser
  controls are not yet migrated to these contracts (05C). Old requests fail
  closed. The CLI supports host and shared updates as well as applications;
  the existing manager selection still covers its declared applications.
- `restore_pinned` and `record` reject all mutations. Legacy submodule helpers
  are retired; custom status observations remain read-only for compatibility.
- `scripts/update.sh --no-pull` remains an explicit local-source installation
  reconciliation command. The combined implicit host-pull and latest-module/
  latest-shared flows refuse to execute. Use the canonical CLI instead. Offline
  package policy still requires the established offline flags; `--no-pull`
  alone is not an offline package-installation guarantee.

## Example (from PAH root)

```
python -m pah.repository_updates plan pypique
python -m pah.repository_updates refresh pypique
python -m pah.repository_updates plan pypique
python -m pah.repository_updates apply pypique --plan-token TOKEN_FROM_PLAN
```

The refresh example assumes a configured local Git remote. A network refresh
requires explicit `--allow-network`, only if authorized by the operator and
outside offline mode. Applying a cached plan needs no network. Inspect actual
commit IDs before copying the token; do not automatically pipe a new plan into
apply. Host and shared repository keys are `pah` and `pah_shared`.

After advancing a source, installed wheel evidence may no longer match.
Rebuild and provision a new candidate through REL-LC-04C/04D, or deliberately
reconcile a legacy editable installation. Runtime activation remains subject
to current verification. Stop affected application instances and host services
before changing their source, particularly editable installations; this
repository service does not supervise or stop existing running processes.

## Validation and roadmap delta

New tests use temporary real local Git repositories with no external server
access. They cover reviewed exact revisions, stale plans, ignored collisions,
remote rewinds, target identity/gitlink validation, operation locks, hooks,
network authorization, malformed remote configuration, changed tracking refs,
manager migration, and retired legacy mutation endpoints. Existing tests that
required embedded submodule updates or implicit branch selection were replaced
with non-mutation assertions for the retired paths. System-tool tests that
mock provisioning are separately exercised with offline flags absent; no
installer or external service is invoked.

REL-LC-05B implementation delivered, pending live acceptance. REL-LC-05C must
migrate Environment controls to the explicit plan/review/refresh contracts,
expose source-only updates for the host and shared components, and distinguish
source revision changes from installation and runtime readiness. REL-LC-06
owns durable rollback/reconstruction records. REL-LC-07/08 own integrated
failure-path and clean-machine acceptance.
