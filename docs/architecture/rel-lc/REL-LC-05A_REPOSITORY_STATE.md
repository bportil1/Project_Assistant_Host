# REL-LC-05A — Canonical repository state inspection

## Scope and ownership

The manifest and `resolve_source` continue to own component identity and candidate
selection. `pah.repository_state` provides local Git observations for eligible
standalone Git sources only. It neither defines another source registry nor
fetches, updates, installs, or activates components. No scientific owner files
change. The CLI includes host, shared infrastructure, primary applications and
the unresolved companion; the existing Component Versions/Doctor projections
continue to list the primary applications.

## Read-only contract

```sh
python -m pah.repository_state pypique
python -m pah.repository_state
python -m pah.repository_state --root /path/to/Project_Assistant_Host ml_lab
```

The first command emits `pah-repository-state@1`; the second emits
`pah-repository-snapshot@1`. Exit zero means the observation was emitted, not
that a repository is current or eligible. An observation carries the original
source classification, timestamp, resolved location, branch and full ref, HEAD,
worktree change records and conflicts, in-progress operation markers, remote
name and configured remote branch ref, mapped local upstream ref and cached
upstream commit. Ahead/behind are nullable, not zero on inspection failure.
Remote URLs and Git command stderr are not included in Git-state diagnostics.
Manifest URL and branch hints are not used to infer an upstream.

`relation` separates cached divergence from worktree condition. The status
presentation prioritizes conflicts, ongoing operations, unborn and detached HEAD,
dirty or unverified worktrees, then cached relation. `current` means matches the
locally cached tracking ref; it never means the remote was queried or is current.
Shallow histories, unrelated histories, local-only upstreams, missing/ambiguous
configuration and missing/unmapped tracking refs are explicit non-candidates.

`local_update_candidate` is only a preliminary local-state signal: eligible
standalone Git root, clean and observable worktree, committed attached branch,
no operations, no hidden index entries or gitlinks, and equal to or behind the
cached remote tracking ref. It is **not** permission to execute a fetch or merge.
Every response explicitly says `remote_contacted: false`, `remote_freshness:
not_checked` (per component), and `execution_authorized: false`. In 05B, a
separate operation contract must validate the actual configured remote,
authorization, current worktree and target revision again. A missing tracking ref
may require an explicitly authorized fetch in 05B before comparison is possible.

## Implementation safeguards and boundaries

* No subprocess shell; inherited GIT_* overrides are removed. Git transport is
  prohibited (including lazy partial-clone object requests), optional index locks
  are disabled, replacement objects disabled, and fsmonitor disabled. The source
  classifier's separate ownership-only rev-parse remains read-only.
* Worktree records use porcelain v1 NUL delimiters, disable rename detection,
  include nonignored untracked files, and avoid recursing into gitlinks. A staged
  gitlink blocks eligibility; the updater must not touch a nested repository.
* Configured external clean/process filters block inspection rather than running
  checkout helpers. This is deliberately conservative, including globally
  configured filters such as Git LFS even when unused by the selected checkout.
  Users must not remove filters merely to make a repository appear eligible.
* Git command failures are reported, not treated as a clean worktree or equal
  revisions. Actual branch and HEAD and observed operation markers are rechecked;
  the compared upstream ref is also rechecked. This is not an atomic filesystem
  observation; concurrent index/config/worktree changes remain possible.
* Ignored files are not listed as ordinary changes. The actual update executor
  must preserve them; a clean status is not proof that checkout of another
  revision cannot collide with them. Index assume-unchanged/skip-worktree entries
  block eligibility. Trusted stable local repository configuration is assumed;
  inspection is not an OS sandbox. Git command count and output scale with the
  local worktree and history. No arbitrary row/node/file count cap is introduced.
* Existing application status/Doctor projections now use this inspector for
  manifest-owned components. Custom legacy GitComponent declarations retain
  their old projection. The old mutation helpers (including Git submodule
  compatibility methods, fetch/update and setup latest flags) are deliberately
  not replaced by this patch. 05B must migrate them to the canonical gate; 05C
  must expose new diagnostic fields and correct UI action eligibility. The
  legacy panel is not an authorization gate and must not be used as evidence
  that mutation has been made safe by this patch.

## Regression evidence and roadmap delta

19 new tests exercise real local Git repositories and local tracking refs, not
external remote access. Coverage includes actual conflict, branch with slash,
remote with slash, custom refspec mapping, missing upstream, missing cached ref,
ahead/behind/divergence, detached/unborn state, operation marker, unusual filename,
index/ref preservation, inherited Git overrides, external filter rejection,
fsmonitor nonexecution, failed comparison, hidden index entries, shallow
history, local/ambiguous upstream, source identity, gitlinks and linked worktree.
Four legacy updater tests fail on the preceding baseline (detached checkout
switching, fixed branch, assumed URL, nested submodule update); three older
system-tool/latest-shared tests fail with offline flags on both baselines.
No such test is rewritten to claim a successful update. See 05B and 07A for
reconciliation; full live acceptance remains outstanding.

REL-LC-05A delivered: read-only inspection foundation. 05B next: authorized
fetch, exact target preconditions, fast-forward-only update, failure reporting,
no implicit package reinstalls, and legacy entry-point migration. 05C follows
for Environment UI integration. No canonical Universal Roadmap or completed-work
ledger is overwritten by this delta.
