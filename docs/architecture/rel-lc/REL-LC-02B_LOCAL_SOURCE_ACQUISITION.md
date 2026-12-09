# REL-LC-02B — Validated local source acquisition

## Scope and ownership

Delivered implementation, pending application in the user's standalone host checkout and live acceptance. Builds on REL-LC-02A. No changes to application repositories, scientific workspace settings, Git histories, installer dependency resolution or remote access policy.

`pah.source_locations.validate_source_path` now uses `inspect_source` rather than a separate partial TOML parser. This applies to source registration via the existing CLI, Component Versions API and legacy clone validation. Registration requires a static matching distribution name and established independent Git/non-Git ownership. Static-only legacy `setup.py` sources, unavailable TOML parsers, damaged Git metadata, nested sources and proposed bundles are blocked rather than treated as verified. Existing saved mappings are not rewritten; installer and runtime enforcement follows in REL-LC-03.

## Commands

Existing source (absolute path, with `~` accepted):

```sh
python -m pah.source_locations set pypique ~/cluster/pyPIQUE
```

Local archive, explicit new destination with existing parent:

```sh
python -m pah.source_locations acquire-zip pypique ~/Downloads/pyPIQUE-main.zip --destination ~/cluster/pyPIQUE-snapshot
```

Add `--register` to save this validated location in the existing source registry; otherwise no mapping changes. An active environment override blocks registered extraction. No installation, package execution, Git initialization, clone, pull or network operation occurs. The archive remains unchanged. The JSON result uses `pah-local-acquisition@1`; neither installation verification nor execution authorization is implied.

## Acquisition safeguards

1. Validate the explicit archive candidate and destination. The destination must be outside PAH, outside embedded `modules/`, and its parent must be an existing non-Git directory with established ownership. Existing destinations (including empty directories and dangling symbolic links) are never replaced.
2. Inspect every central-directory member before extraction. Reject traversal, absolute and drive paths, ambiguous separators, duplicate/case-aliased paths, file/directory collisions, links, special files, encrypted members and `.git` metadata. Flat sources and one wrapper directory are supported; multiple roots without root metadata are rejected. Preserve ordinary executable bits, never privileged permission bits.
3. Stream into a private temporary directory under the destination parent, reading file members to EOF for CRC verification. Validate the staged component with the canonical classifier. No project code is executed. Recheck destination before publication.
4. Publish by atomic no-replace directory rename (Linux `renameat2(RENAME_NOREPLACE)`, Windows `os.rename`). Fail closed when no supported primitive exists or the filesystem rejects it. Ordinary validation/extraction failures clean staging and leave prior sources/config intact. A destination created concurrently cannot be replaced even if empty.
5. Optional registration happens after successful publication. If registration fails, report the retained valid source and error; do not delete it or report registration success. The archive and existing sources are not changed.

## Limits and remaining work

- The destination parent must be user-controlled, not a hostile shared directory subject to concurrent ancestor replacement. This is not a general-purpose sandbox or provenance verifier. Publication is atomic for the directory, not a combined directory-and-registry transaction; abrupt process termination may leave staging or a published but unregistered source. Registry cross-process lost-update protection is not addressed here.
- Linux publication tested; Windows branch not tested and other platforms fail closed. Python 3.10 still requires locally installed `tomli` when `tomllib` is unavailable. Git must be available for ownership inspection. No arbitrary archive count or size caps, but extraction requires sufficient disk and time; no space reservation is guaranteed. No arbitrary archive member paths are executed.
- `inspect` still only classifies ZIP candidates; full validation happens during `acquire-zip`. No archive provenance, signature, dependency compatibility or installed package verification is claimed.
- Remote acquisition changes are REL-LC-02C; unified source consumption is REL-LC-03. P2 verifies bundled ownership. No existing legacy remote behavior is newly authorized by this patch.

## Regression evidence

Local targeted suite: 151 passed, 0 failures/skips (includes 35 new test executions). Seven existing acquisition tests passed separately with Git restricted to local file transport. A supplied pyPIQUE-main(8).zip was extracted and registered inside a disposable temporary directory; no application was run. Native Windows, other filesystems, live application and actual user installation not verified.

## Roadmap delta

REL-LC-01A–C delivered; REL-LC-02A and 02B delivered (5/24 planned patches). REL-LC-02C next. Canonical roadmap and ledger unchanged; copy this delta into them during reconciliation. HSQA_DBN redesign and LT-01 remain deferred.
