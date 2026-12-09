# REL-LC-05C — Reviewed repository updates in Environment

## Ownership and behavior

The existing Component Versions tool under Environment / Sources owns the browser workflow. It reuses `ComponentVersionManager`, `repository_state` and `repository_updates`; no duplicate state registry or Git executor is introduced. GIT_COMPONENTS remains the application-only installation projection. The manager adds the two manifest infrastructure identities independently, without inferring remote addresses. The host source is fixed; the unresolved research companion is not a managed update target. Source registration remains separate.

Local inspection shows preliminary blockers, cached upstream refs, and the last successful selected refresh (not global remote freshness). Explicit selection is required, with an eligible-behind selection shortcut. Source-only or dirty checkouts can be selected for separate compatibility checks, not mutation. A preliminary candidate is not a safe-update guarantee: target and ignored-file checks occur in the existing service.

The browser submits:

- POST `/api/components/fetch`: `{"keys":["pypique"],"allow_network":false}`. Network access requires an explicit boolean true, subject to offline and transport policy. Selection changes and subsequent operations clear consent.
- POST `/api/components/update-plan`: `{"keys":["pypique"]}`. No repository mutation or network. The exact branch, path, tracking ref, current and target commits are displayed before the separate apply button is available.
- POST `/api/components/update`: `{"keys":["pypique"],"plan_tokens":{"pypique":"<reviewed token>"}}`. No network, reinstall, or test. The server revalidates the complete selection and each plan before executing. Strict request validation rejects omitted/duplicate selections, malformed tokens, and the obsolete combined-update flags.

Selection and other actions are disabled during review; cancellation/close discards the review. During requests the dialog prevents duplicate actions and ordinary closing. Applying consumes the browser review before submission. Failure or ambiguous completion marks the observation stale and requires a fresh local status and new review rather than automatic retry. The manager invalidates cached compatibility before beginning a batch, including partial failure. Compatibility tests remain separately requested, include host tests, and explicitly selected PAH_Shared now contributes its own test target when available. They still use the host interpreter and are not staged-runtime acceptance.

## Scope and limitations

Stop affected application instances before updating; host/shared source updates require installation reconciliation and PAH restart. The tool cannot guarantee external processes are stopped or prevent other Git clients from racing the checkout. Batches are sequential, not transactional. Offline settings are not a security sandbox. Existing localhost trust assumptions remain; plan tokens bind observations, not authenticated human approval. No external remote access or owner source modifications are part of this patch. Browser acceptance uses real Chromium with controlled HTTP fixtures; actual host HTTP integration requires Flask in the validation environment. Windows and live integrated acceptance remain pending.

## Roadmap delta

REL-LC-05C implementation delivered with local validation; REL-LC-05 implementation phase complete. Live acceptance and recovery records remain open. Next: REL-LC-06A installation lock manifests. No canonical roadmap or ledger replacement.
