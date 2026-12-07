# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.
Direction lives in the hand-written roadmap: [ROADMAP.md](ROADMAP.md).

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot.

<!-- guide:plan-body:start -->
_Generated: 2026-12-07T06:31:54Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#72**: baseband_top flat synthesis does not complete in 45 min (blocks item 1 netlist) *(held)*

## Important

`loom:important`; taken before unlabelled work.

- **#52**: T1 item 1f: baseband top, real synthesis script, committed sky130_fd_sc_hd netlist, item-1 attestation *(held)*
- **#240**: Dedupe the 320-sample RX RSSI window and scaler out of oqpsk_rx_corr, le1m_rx_sync, and both *_rx_pkt modules *(held)*

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#344**: Retire docs/process/verify-guide-plan-body-receipt.sh: dead since the v0.20.78 resync, still cited as the #242 record's re-derivation path

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

_None._

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

_None._

## Proposed

Issues carrying `loom:curated`.

- **#5**: Track the gap to T1 (klayout-tools design-evidence-tiers.md) *(curated)*
- **#52**: T1 item 1f: baseband top, real synthesis script, committed sky130_fd_sc_hd netlist, item-1 attestation *(curated)* *(held)*
- **#72**: baseband_top flat synthesis does not complete in 45 min (blocks item 1 netlist) *(curated)* *(held)*
- **#340**: Retire the issue-201 synthesis trial harness (routes-batch.sh, profile.sh -d and -r noabc_*): answered, still drawing fixes *(curated)*
- **#344**: Retire docs/process/verify-guide-plan-body-receipt.sh: dead since the v0.20.78 resync, still cited as the #242 record's re-derivation path *(curated)*

## Proposed (Architect / Hermit)

- **#340**: Retire the issue-201 synthesis trial harness (routes-batch.sh, profile.sh -d and -r noabc_*): answered, still drawing fixes *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 1 |
| Important | 2 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 1 |
| In Progress (`loom:building`) | 0 |
| Held, no other bucket | 11 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 5 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
