# Work Plan

Backlog snapshot from current GitHub label state, maintained by the Guide role.
Direction lives in the hand-written roadmap: [ROADMAP.md](ROADMAP.md).

The body below is a snapshot of GitHub label state as of the last merged docs-maintenance PR — it may lag live labels until the next one merges. The `_Generated:` stamp at the top of the generated region dates the snapshot.

<!-- guide:plan-body:start -->
_Generated: 2026-12-02T17:08:09Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

- **#267**: chore(loom): resync installed Loom to v0.20.70 *(held: champion merge-risk hold)*

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

- **#72**: baseband_top flat synthesis does not complete in 45 min (blocks item 1 netlist) *(held)*

## Important

`loom:important`; taken before unlabelled work.

- **#52**: T1 item 1f: baseband top, real synthesis script, committed sky130_fd_sc_hd netlist, item-1 attestation *(held)*
- **#240**: Dedupe the 320-sample RX RSSI window and scaler out of oqpsk_rx_corr, le1m_rx_sync, and both *_rx_pkt modules *(held)*
- **#281**: Narrow le1m_rx_cordic pipeline, use 3-mul Gauss in le1m_rx_disc, and fold symmetric taps in both RX FIRs

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#279**: Drop 125-octet tbuf copy buffer and constant ACK flops in bb_tx_path by streaming oqpsk_tx from host_fifo
- **#281**: Narrow le1m_rx_cordic pipeline, use 3-mul Gauss in le1m_rx_disc, and fold symmetric taps in both RX FIRs
- **#285**: Shrink oqpsk_rx_sync history, fold le1m_gauss/le1m_frame, share PHY-exclusive regs in bb_rx_adapt, and drop duplicate sum in rx_moving_sum
- **#296**: Replace 31-tap msum tree, drop ghp reset, balance correlator adders, and eliminate prev_vec/o_vec in oqpsk_rx_corr and oqpsk_rx_pkt

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

- **#283**: perf(bb_tx_path): stream 802.15.4 host TX from the FIFO, abort on mid-frame flush
- **#299**: perf(rtl): shrink redundant state in oqpsk_rx_sync, bb_rx_adapt, rx_moving_sum, le1m_gauss and le1m_frame

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

- **#267**: chore(loom): resync installed Loom to v0.20.70 *(held: champion merge-risk hold)*

## Proposed

Issues carrying `loom:curated`.

- **#5**: Track the gap to T1 (klayout-tools design-evidence-tiers.md) *(curated)*
- **#52**: T1 item 1f: baseband top, real synthesis script, committed sky130_fd_sc_hd netlist, item-1 attestation *(curated)* *(held)*
- **#72**: baseband_top flat synthesis does not complete in 45 min (blocks item 1 netlist) *(curated)* *(held)*
- **#279**: Drop 125-octet tbuf copy buffer and constant ACK flops in bb_tx_path by streaming oqpsk_tx from host_fifo *(curated)*
- **#296**: Replace 31-tap msum tree, drop ghp reset, balance correlator adders, and eliminate prev_vec/o_vec in oqpsk_rx_corr and oqpsk_rx_pkt *(curated)*

## Proposed (Architect / Hermit)

- **#297**: Drop 40 negators/linear chains in le1m_rx_sync and narrow residual 32/44-bit arithmetic in le1m_rx_pkt *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 1 |
| Very important | 1 |
| Important | 3 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 4 |
| Held, no other bucket | 12 |
| PRs awaiting review | 2 |
| Approved PRs awaiting merge | 1 |
| Curated | 5 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
