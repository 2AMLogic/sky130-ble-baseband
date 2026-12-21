# Roadmap

A digital baseband (LE 1M GFSK and IEEE 802.15.4 O-QPSK modems plus the
time-critical lower MAC) on sky130 `sky130_fd_sc_hd`, taken through the
klayout-tools T1 checklist with every claim tied to a recorded result. The
deliverable is a `klt signoff` verdict of record that reads `met` on all 11 T1
items against the ratified revision-1 spec ([`spec/`](spec/README.md)), with
each miss against a ratified row either fixed or recorded as a named fallback
outcome by a decision record, never by relaxing the row.

Status as of 2026-12-21, `main` @ `de80a7e`. This file orders the work; it is
not evidence. The per-item ledger is issue #5; the verdict of record is
[`manifests/sky130-ble-baseband.signoff.json`](manifests/sky130-ble-baseband.signoff.json).
`WORK_PLAN.md` is the generated label view and `WORK_LOG.md` the merge history.
Every error rate and timing number below is simulated.

## Where it stands

On the README's maturity ladder:

| Step | State | Evidence |
|---|---|---|
| Spec ratified | done, revision 1 | [`spec/`](spec/README.md), decisions 0001-0012 |
| Reference receiver meets error-rate targets | partial | all four graded LE 1M rows meet the BER and packet-loss targets at 16 dB Eb/N0 ([`ber.json`](sim/results/2026-11-15-8bdc8843f6f8/ber.json), decisions 0009 and 0011); all three 802.15.4 rows miss PER < 1 % at 5 dB ([`per.json`](sim/results/2026-11-14-1564a0ec0cfb/per.json)), with the shortfall attributed in [`sim/README.md`](sim/README.md) (#137, closed) |
| RTL bit-exact against the reference | done, in simulation | trace-replay benches with negative controls; 22 `klt functional-verification` reports under `manifests/reports/fv/` |
| Turnaround timing verified | done, in simulation, RTL at 32 MHz | [`verification/top/latency_record.md`](verification/top/latency_record.md), decision 0010 |
| Layout DRC/LVS clean | routed, signoff runs incomplete | `layout/baseband_top.oas`, zero detailed-route violations, two byte-identical runs ([`layout/README.md`](layout/README.md)); no foundry-deck DRC report, no LVS report |
| Timing closed across corners | **missed** | routed-DEF STA passes the four typical and fast corners and misses setup at `ss_n40C_1v60` (-10.858 ns) and `ss_100C_1v60` (-8.499 ns) on the 802.15.4 correlator path ([`flow/sta/README.md`](flow/sta/README.md)) |
| Shuttle seat, measured silicon | not started | `measurements/` is empty |

On the T1 checklist (`klt signoff`, klayout-tools 0.10.0): **4 of 11 items
met** (1, 2, 9, 10).

| Item | Verdict | What is missing | Issue |
|---|---|---|---|
| 1 Design sources | **met** | re-attested on every RTL change ([`flow/synth/README.md`](flow/synth/README.md)) | #37, #52 (closed) |
| 2 Layout | **met** | evidence is the klt 0.9.2 run, retained at the 0.10.0 pin | #39 (closed) |
| 3 DRC clean | unmet, no evidence | a clean `klt drc` report on the committed stream, coverage quoted | #40 |
| 4 LVS clean | unmet, no evidence | driver and checker landed (#378); the full run has not produced a report ([`flow/lvs/README.md`](flow/lvs/README.md)) | #41 |
| 5 Corner verification | unmet, check failed | functional half passes; the cited STA fails setup at both slow corners | #42, #373 |
| 6 Monte Carlo | unmet, partial coverage | the 0.10.0 verdict still declares seven gaps. The [sweep counts](sim/README.md#item-6-statistical-evidence) need `klt yield` reports at a compatible pin | [klayout-tools#9989](https://github.com/2AMLogic/klayout-tools/issues/9989) (closed) |
| 7 Post-layout | unmet, no evidence | SDF flow and gate-level harness landed (#377, #381); the bounded pilot timed out with no report | #44 |
| 8 Characterization | unmet, no evidence | needs items 5, 6 and 7 | #45 |
| 9 Testbenches shipped | **met** | | #38 (closed) |
| 10 Repo hygiene | **met** | | #46 (closed) |
| 11 Power delivery | unmet, no evidence | `klt erc` supply spec, plus item 4's power-connectivity match | #47 |

Two budget misses are recorded and unresolved. Timing: above. Area: the
synthesized cell area is 1,192,023 µm², 2.98× the ≤ 0.40 mm² budget of
[`spec/timing-and-area.md`](spec/timing-and-area.md) section 4, and the core
is 3.72× its budget ([`layout/README.md`](layout/README.md#area-against-the-budget)).
The budgets are not edited; each needs a decision record.

## Now

1. **DRC on the routed stream** (#40, `loom:very-important`). #39 delivered
   `layout/baseband_top.oas`, but the full-deck run stopped after 138 minutes
   without a report. Resume when the runtime blocker clears or a longer job
   is available (see Blocked and waiting). Item 3 needs a clean `klt drc`
   report with all three coverage fields quoted. File any violations.
2. **Finish the LVS run** (#41). Extraction completed in 72 min at klt 0.10.0;
   the 137-minute run stopped with no report
   (`flow/lvs/records/2026-12-21-klt-0.10.0-attempt/`). Done when
   `flow/lvs/run.sh lvs` completes with signal and power connectivity both
   `match`, the report is published with `flow/lvs/run.sh record`, and item 4
   reads `met`. A mismatch or a stop is recorded as the outcome.
3. **Write the timing-response decision record** (#373). The routed-DEF
   baseline it waited for is on `main` (#376). Done when the next numbered
   record under `spec/decisions/` cites that baseline, compares the three
   responses #373 names, and recommends one with the checks that would verify
   it. The choice itself is an open direction question below.
4. **Qualify the post-layout pilot** (#44). The [pilot record](flow/pnr/records/2026-12-21-sdf-zosgg075/)
   shows an SDF interconnect insertion error and a timeout. Resume with a
   supported, reproducible configuration that annotates the failing path class
   and handles the routed SDF within the 60-minute pilot budget. Schedule the
   full matrix only after the positive pilot passes and the negative pilot
   fails its deliberate mismatch assertion.

## Next

- **Implement the chosen timing response and re-close** (follows #373; no
  implementation issue yet). Done when the routed-DEF report shows
  nonnegative setup and hold slack at all six Used corners, or the fallback
  outcome is recorded with its own evidence, and #42 can close item 5.
- **Power delivery** (#47). After item 4: a `klt erc` supply spec with one
  island per supply and checked ties, citing item 2's P&R response and item
  4's `power_connectivity: match`.
- **Land the RSSI-window dedupe** (#240, PR #363). RTL and functional
  evidence are done; the item-1 re-attestation is missing (see Blocked).

## Later

- **Characterization report** (#45). After items 5, 6 and 7. Power has no
  ratified row, so #45's curator note recommends reporting it per corner as
  informational, with no verdict.
- **Item 6 evidence**. The [v0.10.9 count-entry contract](https://github.com/2AMLogic/klayout-tools/blob/v0.10.9/docs/cli/yield.md#count-entries-per-operating-point-binary-counts)
  supports strict confidence-bound comparisons and observed loss fractions.
  Evaluate a compatible pin, generate `klt yield` reports from the counts at
  each operating point, cite them in the manifest and regenerate the verdict.
  The existing sweeps still miss the 5 dB target on all three 802.15.4 rows.
- **I/O timing**. The section-2 constraints time register-to-register paths
  only; #373 notes an additive spec amendment is needed before any I/O timing
  claim.
- **Deferred RTL features**: AGC (`agc_gain` is fixed mid-scale), the RSSI dB
  mapping and the 4 Msps fallback ([`rtl/README.md`](rtl/README.md)). Question
  first for each: does the ratified spec require it for the target row, or
  only for a fallback?

## Blocked and waiting

- **#40** carries `loom:blocked` for the open [DRC runtime issue, klayout-tools#9783](https://github.com/2AMLogic/klayout-tools/issues/9783).
  The [Builder's run record](https://github.com/2AMLogic/sky130-ble-baseband/issues/40#issuecomment-7898317340)
  estimates four hours or more on one core and suggests a hosted job with a
  raised timeout that saves the full report.
- **#41** needs a session that can restore the as-built netlist from the
  artifact store and hold a run longer than the three-hour Builder timeout,
  with memory above the observed 8.5 GiB peak (#41, latest comments).
- **PR #363** carries `loom:blocked`. Issue #240 carries `loom:building`.
  The item-1 re-attestation for the revised RTL needs the pinned synthesis
  and an artifact receipt from an authorized host. The earlier one-time
  ruling covered the previous revision.
- **#44** calls for reporting the insertion and runtime problems upstream
  with the [PDK-free reproducer](flow/pnr/records/2026-12-21-sdf-zosgg075/diagnostics/repro/README.md).
  Continuing with Icarus requires a release containing [klayout-tools#10083](https://github.com/2AMLogic/klayout-tools/pull/10083),
  which detects the insertion error. The pilot criteria above still apply.
- **#373** still carries `loom:blocked`. Its latest park cites the six-corner
  routed-DEF baseline from #42. [PR #376](https://github.com/2AMLogic/sky130-ble-baseband/pull/376)
  delivered it, so the decision can proceed. #42 remains open for timing closure.
- **#45** waits for items 5, 6 and 7. **#47** waits for LVS (#41).

## Not planned

- An RF front end, ADC, DAC or synthesizer; this repo stops at the digital
  interface ([`spec/frontend-interface.md`](spec/frontend-interface.md)).
- The upper link layer and protocol stacks.
- LE 2M and coded PHY before the LE 1M + 802.15.4 target closes.
- Any qualification, certification or standards-compliance claim (`CLAUDE.md`).
- Relaxing a ratified row to make a result pass (`CLAUDE.md`, decision 0008).

## Open direction questions

1. Timing (#373): restructure or pipeline the 802.15.4 correlator to hold
   both PHYs at 32 MHz, take the 16 MHz clock fallback, or take the LE 1M-only
   fallback that drops the block owning the failing path?
2. Area: the routed top is 2.98× the cell budget and 3.72× the core budget of
   `spec/timing-and-area.md` section 4, and no issue tracks it. Is the
   response an amended budget by decision record, an area-reduction effort,
   or does it fold into the answer to question 1?
3. **802.15.4 sensitivity.** The reference receiver misses the 5 dB target
   and the 7 dB fallback. At 7 dB its simulated nominal 95 % PER upper bound
   is 4.918 % against a strict limit of < 1 %. #137 attributed the shortfall.
   Should the receiver be reworked to meet the target, or should the project
   select the LE 1M-only fallback and drop 802.15.4?
   [Sensitivity budget](sim/results/oqpsk-sensitivity-budget-2026-11-15.md)
4. Order of work: should the remaining signoff items (3, 4, 7, 11) be
   completed on the current routed top, or wait until the timing and area
   responses produce a new route that they would have to be repeated on?
5. The maturity ladder ends at "shuttle seat" and "measured silicon", and the
   repository says nothing further about either. Is anything beyond T1 in
   scope for this roadmap?
