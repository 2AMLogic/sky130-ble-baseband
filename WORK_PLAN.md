# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.
Direction lives in the hand-written roadmap: [ROADMAP.md](ROADMAP.md).

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot.

<!-- guide:plan-body:start -->
_Generated: 2026-12-25T04:30:59Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#40**: T1 item 3 (DRC clean): klt drc clean on the routed baseband, coverage quoted *(held)*

## Important

`loom:important`; taken before unlabelled work.

- **#41**: T1 item 4 (LVS clean): klt lvs match of the routed baseband against its gate-level netlist *(held)*
- **#42**: T1 item 5 (corner verification): klt sta at the six Used sky130_fd_sc_hd corners at 32 MHz, plus the bit-exact suite as a klt functional-verification report *(held)*
- **#44**: T1 item 7 (post-layout verification): SDF-annotated re-run of the bit-exact suite on the post-route netlist *(held)*
- **#240**: Dedupe the 320-sample RX RSSI window and scaler out of oqpsk_rx_corr, le1m_rx_sync, and both *_rx_pkt modules
- **#373**: Timing closure: the routed top misses 32 MHz setup at both slow corners on the O-QPSK correlator path *(held)*
- **#395**: Grade the seven item 6 rows with klt yield count entries now that klayout-tools#9989 is closed

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#395**: Grade the seven item 6 rows with klt yield count entries now that klayout-tools#9989 is closed

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#240**: Dedupe the 320-sample RX RSSI window and scaler out of oqpsk_rx_corr, le1m_rx_sync, and both *_rx_pkt modules

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

_None._

## Proposed

Issues carrying `loom:curated`.

- **#5**: Track the gap to T1 (klayout-tools design-evidence-tiers.md) *(curated)*
- **#40**: T1 item 3 (DRC clean): klt drc clean on the routed baseband, coverage quoted *(curated)* *(held)*
- **#41**: T1 item 4 (LVS clean): klt lvs match of the routed baseband against its gate-level netlist *(curated)* *(held)*
- **#42**: T1 item 5 (corner verification): klt sta at the six Used sky130_fd_sc_hd corners at 32 MHz, plus the bit-exact suite as a klt functional-verification report *(curated)* *(held)*
- **#44**: T1 item 7 (post-layout verification): SDF-annotated re-run of the bit-exact suite on the post-route netlist *(curated)* *(held)*
- **#240**: Dedupe the 320-sample RX RSSI window and scaler out of oqpsk_rx_corr, le1m_rx_sync, and both *_rx_pkt modules *(curated)*
- **#395**: Grade the seven item 6 rows with klt yield count entries now that klayout-tools#9989 is closed *(curated)*

## Proposed (Architect / Hermit)

_None._

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 1 |
| Important | 6 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 1 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 3 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 7 |
| Architect / Hermit proposals | 0 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
