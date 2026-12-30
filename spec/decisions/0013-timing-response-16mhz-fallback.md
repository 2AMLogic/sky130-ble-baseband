# 0013 — Timing response to the 32 MHz setup miss: the 16 MHz clock fallback is the proposed next step

- Status: accepted
- Date: 2026-12-27
- Parent: issue #373. Baseline on `main` at `8119db6`: the routed-DEF STA
  record PR #376 published for #42 (flow SHA `77db8f1`). Every number below
  is simulated; none is measured silicon.

## Decision

1. **The 32 MHz row is missed, and is recorded as a miss.** On the cited
   six-corner STA record the routed `baseband_top` fails the ratified clock
   row ([timing-and-area §2](../timing-and-area.md): 32 MHz, 31.25 ns, 0.25 ns
   setup uncertainty, every Used corner) at `ss_n40C_1v60` and
   `ss_100C_1v60`. No Target, Fallback or Stretch value changes
   ([0008](0008-ratification-and-amendment.md) rule 1).
2. **The response is the 16 MHz clock fallback**, the same row's Fallback
   column, with both PHYs kept. It is **proposed and unverified until
   measured**: no 16 MHz STA run and no top-level 16 MHz simulation exists.
   When the checks below pass, it is a recorded fallback outcome (0008
   rule 2), not an amendment.
3. **Revisit restructuring if the fallback misses timing.** Negative setup
   or hold-side slack at any Used corner in the extracted-parasitic run
   opens a follow-up decision on restructuring.
4. **LE 1M-only closure at 32 MHz is unverified.** The LE violations were
   measured on the dual-PHY build. Selecting the PHY fallback requires a
   separate record referencing [0001](0001-phy-set.md), with evidence that
   the 802.15.4 path cannot close.
5. **Any I/O timing claim needs a separate additive amendment.** The
   baseline times register-to-register paths and the asynchronous-reset
   checks only.

## Evidence: the baseline, three models, each labelled

### The cited run: routed DEF, klt 0.10.0, 2026-12-20

The committed signoff evidence is `manifests/reports/sta/routed.json`
(39,888 bytes, SHA-256 `e3e4bdb2…84cc`), with its record in
`flow/sta/records/routed/record.json` and each corner's generated Tcl and
OpenROAD transcript beside it. Inputs: the routed DEF, SHA-256
`453883fc…7bb0f` (`geometry_source: routed`, receipt
`flow/pnr/records/2026-12-20/attempt9-route-outputs-artifact.json`); flow SHA
`77db8f1`, clean tree, loom-crew-6; klt 0.10.0 (git `9152898a`); OpenROAD
`26Q3-1510-g6cb3f2b704`; PDK open_pdks
`f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` (`sky130A`), cell library
`sky130_fd_sc_hd`; the six Used Liberty files, SHA-256 in
`flow/sta/liberties.json`. Request `flow/sta/request.json`: 31.25 ns on
`clk`, 0.25 ns setup uncertainty, no hold uncertainty, propagated clock
(21,035 sinks), no input or output delays, no other constraint. Parasitics:
**none** — `spef_annotation` is null, `electrical_checks.parasitics_source`
is `none`, and the generated Tcl sets no wire RC and no wire-load model. The
report times the placed and routed cells with their own clock tree and pin
capacitances, and **no wire delay**.

| Corner | Setup WNS (ns) | Setup TNS (ns) | Setup violators | Hold-side WNS (ns) | Data hold (ns) |
|---|---:|---:|---:|---:|---:|
| `ss_n40C_1v60` | −10.858 | −525.92 | 87 | +0.185 (removal) | +0.633 |
| `ss_100C_1v60` | −8.499 | −362.68 | 51 | +0.290 (removal) | +0.634 |
| `tt_025C_1v80` | +11.877 | 0 | 0 | +0.168 (removal) | +0.310 |
| `tt_100C_1v80` | +11.583 | 0 | 0 | +0.187 (removal) | +0.315 |
| `ff_n40C_1v95` | +19.265 | 0 | 0 | +0.117 (removal) | +0.190 |
| `ff_100C_1v95` | +18.806 | 0 | 0 | +0.142 (removal) | +0.198 |

All six corners are `timing_status: constrained`. The binding setup corner
is `ss_n40C_1v60` and the binding hold-side corner is `ff_n40C_1v95`, as §1
and §2 name; no hold, recovery or removal check has negative slack at any
corner. `constraint_completeness` is `incomplete` at every corner: 2,376
unconstrained endpoints (primary outputs among them) and zero unclocked
registers. **What this record claims from the run is limited to
register-to-register paths and the asynchronous-reset recovery and removal
checks.** No I/O path is timed; an I/O timing claim needs an additive
amendment that adds input and output delays first. The electrical checks are
not a timing result and are not graded here: max transition and max
capacitance are `unsupported` at both slow corners
([2AMLogic/klayout-tools#10054](https://github.com/2AMLogic/klayout-tools/issues/10054)),
whose transcripts list 13,835 and 1,662 slews over the limit.

*Note added 2026-12-30 (#41); nothing above is changed.* The paragraph above
describes the klt 0.10.0 report this record was argued on. The klt 0.10.15
report now committed under item 5 marks both classes `checked` at all six
corners, with the same 13,835 and 1,662 slew violations
([flow/sta/README.md](../../flow/sta/README.md#electrical-checks-reported-not-graded)).
They are still not graded, and the decision does not change.

### The violating paths, per block, at both slow corners

From the setup-violations block of each corner's committed transcript,
`flow/sta/records/routed/<corner>.stdout.log`:

| Corner | Block | Violating endpoints | Worst slack (ns) | Worst endpoint |
|---|---|---:|---:|---|
| `ss_n40C_1v60` | `u_oq_be/u_corr`, the 802.15.4 despreader correlator | 51 | −10.86 | `_52940_/Q → _52617_/D`: required 31.96, arrival 42.82 |
| `ss_n40C_1v60` | `u_le_be/u_pkt`, the LE 1M packet engine | 35 | −3.05 | `_23030_/D`: required 31.93, arrival 34.97 |
| `ss_n40C_1v60` | `u_le_be/u_sync`, the LE 1M access-address acquisition | 1 | −0.20 | `_65843_/D` |
| `ss_100C_1v60` | `u_oq_be/u_corr` | 51 | −8.50 | `_52940_/Q → _52617_/D` |
| `ss_100C_1v60` | `u_le_be/*` | 0 | — | no LE endpoint violates on this model at this corner |

The worst path is in the 802.15.4 correlator at every corner, the four that
pass included. But **the miss is not only on the O-QPSK path**: on the
routed DEF at `ss_n40C_1v60`, 36 LE 1M endpoints miss, the packet engine's
worst by 3.05 ns. Every violating endpoint is an enabled flop's `D` pin
(`sky130_fd_sc_hd__edfxtp_1`): a data path into a register, not a
clock-gating or reset check.

### Two more models of the same design, labelled

All slack values in ns, setup / hold-side WNS.

| Model | Source | Clock | Uncertainty | Wire delay | `ss_n40C_1v60` | `ss_100C_1v60` | `tt_025C_1v80` | `tt_100C_1v80` | `ff_n40C_1v95` | `ff_100C_1v95` |
|---|---|---|---|---|---|---|---|---|---|---|
| **Routed DEF, no wire RC** (cited) | `manifests/reports/sta/routed.json`, klt 0.10.0 | propagated | 0.25 ns setup | none | −10.858 / +0.185 | −8.499 / +0.290 | +11.877 / +0.168 | +11.583 / +0.187 | +19.265 / +0.117 | +18.806 / +0.142 |
| **Netlist estimate** | `manifests/reports/sta/estimate.json`, klt 0.10.0, as-built netlist `11953b60…f905e` | ideal | 0.25 ns setup | Liberty wire-load `Small`, mode `top` | −13.057 / +0.196 | −10.442 / +0.299 | +10.771 / +0.178 | +10.469 / +0.197 | +18.480 / +0.121 | +18.019 / +0.147 |
| **In-flow sweep** | `manifests/reports/pnr.json`, klt 0.9.2, the same routed DEF | ideal | none | global-route RC estimate (`estimate_parasitics -global_routing`, `interconnect_corner: nom`) | −29.038 / +0.276 | −23.309 / +0.400 | +4.526 / +0.238 | +4.510 / +0.258 | +14.692 / +0.165 | +14.341 / +0.191 |

The in-flow sweep is the P&R run's own. That run placed and routed at
`tt_025C_1v80`, 31.25 ns, seed 1, and swept the slow corners without
optimising for them.

The netlist estimate's per-block counts, from its own transcripts: at
`ss_n40C_1v60`, `u_corr` 51 (worst −13.06), `u_pkt` 41 (−4.75), `u_sync` 1
(−1.74); at `ss_100C_1v60`, `u_corr` 51 (−10.44), `u_pkt` 16 (−1.42). So
under a wire-load model the LE packet engine misses at `ss_100C_1v60` too,
where the no-wire routed DEF shows it passing: the LE path has little margin
at 32 MHz at either slow corner. The in-flow sweep does not report its
violating paths per block.

**None of the three has extracted parasitics.** The cited number is the most
optimistic: at `ss_n40C_1v60` the in-flow sweep, which at least estimates
wire RC, is 18.2 ns worse, and at `ss_100C_1v60` 14.8 ns. Isolating the
effect of wire RC on the critical path would need the same path under the
same clock constraints in two models, which no run has done.

### What 16 MHz gives on each model: arithmetic, not a measurement

Adding 31.25 ns to the period adds 31.25 ns to every setup slack of a given
model on the same paths; hold checks do not depend on the period. So the
existing routed DEF at 62.5 ns would show, at `ss_n40C_1v60` /
`ss_100C_1v60`: routed no-wire **+20.39 / +22.75**; netlist estimate
**+18.19 / +20.81**; in-flow sweep **+2.21 / +7.94**. The in-flow figures
carry no uncertainty, so 0.25 ns comes off them: about +1.96 at the binding
corner. The LE packet engine, the second worst block, would sit at +28.20 on
the routed DEF and +26.50 on the estimate at `ss_n40C_1v60`.

The extrapolation gives 18–23 ns at the slow corners on the two models
without wire RC and about 2 ns at `ss_n40C_1v60` on the global-route RC
estimate. The fallback build needs its own routed timing measurements with
extracted parasitics.

## The three responses compared

| | (a) Both PHYs at 32 MHz: restructure or pipeline | (b) 16 MHz clock fallback | (c) LE 1M-only PHY fallback |
|---|---|---|---|
| PHY coverage | LE 1M + 802.15.4, the Target | LE 1M + 802.15.4 | LE 1M alone; drops 802.15.4, the 0001 fallback |
| The correlator path | Its 42.82 ns arrival must lose 10.86 ns (25 %) on the no-wire routed DEF and 13.06 ns on the estimate; the in-flow figure implies about half the path, and does not say which | 31.25 ns more period: +20.39 / +18.19 / +2.21 on the three models at `ss_n40C_1v60` | The block is removed |
| Effect on the LE violations | The new layout must close the LE packet-engine and sync paths as well as the correlator | The added period gives +28.20 ns on the no-wire model and +26.50 ns on the estimate at `ss_n40C_1v60`. The fallback build still needs STA | The dual-PHY layout has 36 LE violations at `ss_n40C_1v60`. An LE-only layout can change placement, loading and clock insertion. Closure at 32 MHz needs fresh evidence |
| `L_dig`, timing-and-area §3 | Each added RX pipeline cycle costs 31.25 ns. The [32 MHz RTL latency record](../../verification/top/latency_record.md) measures 69–78 cycles for LE and 42–43 for 802.15.4. Re-measure latency and spread after restructuring | The 10 µs and 32 µs budgets become 160 and 512 cycles. The two-clock RX sample grid and TX cadence changes call for fresh measurements of the component latencies, total and spread | The 10 µs LE budget applies. Measure latency and spread on the LE-only implementation |
| Turnaround, 0006 | The wall-clock deadlines still apply. Recalibrate the early-fire compensation from the measured `L_dig` | At 16 MHz the nominal deadlines are 2,400 cycles for LE `T_IFS` and 3,072 cycles for the 802.15.4 ACK. Calibrate each early-fire parameter and verify both deadlines at the pins | The 150 µs LE `T_IFS` deadline still applies. Verify it with LE-only latency compensation |
| Kind under 0008 | None, if the Target column is met | **Recorded fallback outcome, not an amendment** (rule 2; §2's own text) | A record referencing 0001's supersede clause |
| Cost and risk | Datapath redesign and bit-exact verification ([0007](0007-bit-exactness.md)). The correlator's timing step compares the previous winner's score across three consecutive result vectors, so added stages must keep that alignment | Parameterize the LE TX divider, adapt verification, then re-synthesize and route at 62.5 ns with extracted-parasitic STA. The current global-route RC estimate leaves about 2 ns at `ss_n40C_1v60` | Requires an LE-only build and its own verification. `baseband_top` currently instantiates `u_oq_be` unconditionally |

Related evidence for (c), weighed here but not decided: 802.15.4 misses its
PER target and fallback
([sensitivity budget](../../sim/results/oqpsk-sensitivity-budget-2026-11-15.md):
at 7 dB the 95 % upper bound is 4.9 % against < 1 %), and the top is 2.98×
the cell-area budget ([layout/README.md](../../layout/README.md), "Area
against the budget"). Both are open direction questions in
[ROADMAP.md](../../ROADMAP.md), 2 and 3. The correlator alone is 28,492 of
the 123,485 mapped cells ([flow/synth/README.md](../../flow/synth/README.md)),
so the scope cut could reduce area. The choice needs its own record under
0001, with the sensitivity, area and timing evidence identified.

## Recommendation and the checks that verify it

**Next step: (b), verify the 16 MHz clock fallback with both PHYs.** The
added period gives the largest documented LE setup violations room on the
models that report them. Measuring the fallback build will show whether
the datapaths also need restructuring.

The clock fallback keeps the target 8 Msps interface rate on a two-clock
sample grid ([frontend-interface §§1, 3.2](../frontend-interface.md)). Today
[`bb_tx_path`](../../rtl/top/bb_tx_path.v) changes the 802.15.4 tick via
`SAMPLE_CLKS`, while [`le1m_tx`](../../rtl/le1m_tx/le1m_tx.v) still uses four
clocks per word and eight words per symbol. At 16 MHz that delivers
0.5 Msymbol/s. Give LE TX the two-clock slot as well, preserving its
four-clock slot at 32 MHz.

Use one configuration for the final functional run and the physical flow.
Record the RTL commit, `CLK_MHZ=16`, and the calibrated `LE_L_DIG_CYCLES` and
`OQ_L_DIG_CYCLES` values from check 4. Pass those values to simulation and to
fresh synthesis before routing. Record the elaborated values in both runs
and link the routed netlist, DEF, SPEF and STA report to that configuration
through the run records and artifact digests. A 62.5 ns constraint alone
can leave the default netlist's 4,800-cycle LE timer in place, nominally
300 µs at 16 MHz before compensation.

The fallback is recorded as met only when all four checks pass:

1. **Corners.** Place and route the fallback netlist at 62.5 ns. Run
   `klt sta` on that route with a propagated clock and 0.25 ns setup
   uncertainty at all six Used corners. Commit the request, Liberty digests
   and run record. Require nonnegative setup and hold-side slack at each
   corner. Report the least setup slack and least hold-side slack, with
   their measured binding corners and path groups.
2. **Parasitic model.** Extract SPEF from that route and verify annotation
   in each corner's report (`spef_annotation` present for the matching
   build). No-wire and global-route RC results can guide exploration. Missing
   or unverified annotation leaves fallback timing unverified.
3. **Bit-exactness and cadence.** Re-run the affected trace-replay and
   full-top benches at 16 MHz and publish the `klt functional-verification`
   reports with their [0007](0007-bit-exactness.md) negative controls.
   Compare word values and assert two clocks between consecutive
   `tx_valid` strobes within each transmission, including host TX, LE timed
   response and 802.15.4 auto-ACK. Check LE symbol spacing of 16 clocks
   (1 Msymbol/s) and 802.15.4 chip spacing of 8 clocks (2 Mchip/s, 256 clocks
   per symbol). As a cadence negative control, restore the old four-clock
   LE divider at 16 MHz and require the cadence assertion to fail with
   the expected words intact. Exercise the four-clock grid at 32 MHz as a
   regression for the existing configuration.
4. **Latency and turnaround.** Extend the [shared top runner](../../verification/top/run_top.py)
   and its Makefile entry points to pass all three parameters at elaboration.
   Today `make test-top-latency` builds the default top even if the variables
   are set on the command line. Assert the effective parameters and the
   62.5 ns clock in the fallback benches. Run a negative control with the
   default elaboration and require a configuration failure. Drive
   `rx_valid` on a nominal two-clock grid using the shared stimulus across
   packet lengths and offsets. Measure `L_rx`, `L_tx`, `L_dig` and
   spread(`L_dig`) at the [0010](0010-digital-latency-reference-points.md)
   reference points. At 16 MHz the §3 limits in that order are
   96 / 64 / 160 / 16 cycles for LE and 256 / 256 / 512 / 64 cycles for
   802.15.4. Start calibration with the §3 total bounds as provisional
   overrides, derive compensation from the measurements, then re-run with
   the final values and the tightened-bound negative control. Measure the
   interval from the last RX sample to the first TX word with the final
   values. Check LE at 2,400 cycles (±32) and 802.15.4 ACK start at
   3,072 cycles under [0006](0006-lower-mac-split.md)'s deadline rules.
   Append the RTL results in cycles and µs to the
   [latency record](../../verification/top/latency_record.md).

**Stop rule.** Record a timing miss and open the restructuring decision
if the annotated run has negative setup or hold-side slack at any Used
corner. Missing evidence leaves the fallback unverified. A functional or
latency failure also blocks recording the fallback as met.

## Classification under 0008

This record amends no ratified file. It records a miss under rule 1 and
proposes the Fallback column of an unchanged row; when that fallback is
measured, it is a recorded outcome under rule 2. It therefore adds no line
to 0008's changelog, as [0012](0012-drop-vendored-tiers-doc.md) did not; a
later record that moves a value or a meaning makes its own entry.

## Who is affected

- **The closure work that follows** (#42, item 5): it implements (b) and
  shows the four checks, not a correlator restructure.
- **`flow/sta`**: a 62.5 ns request beside the 31.25 ns one, with its own
  record; the 32 MHz record stays as committed evidence of the miss.
- **RTL and verification**: the LE divider, fallback elaboration,
  stimulus grid and acceptance checks are part of #42's closure work.
- **ROADMAP**: open direction question 1 now carries this record's
  recommendation, (b), proposed; "Now" item 3 is done when this record
  merges.
- **Recorded evidence**: none is edited (0008 rule 4).

## Bounds on this record

1. No Target, Fallback or Stretch value changes; §1 to §4 of
   `timing-and-area.md` are unchanged.
2. Every 16 MHz number above is labelled a fallback and is proposed or
   unverified until measured. No 16 MHz STA run, no STA run with extracted
   parasitics and no top-level 16 MHz simulation existed when this was
   written.
3. Timing claims are limited to the register-to-register paths and the
   asynchronous-reset checks of the cited record. No I/O timing claim is
   made; one needs an additive amendment.
4. Decision [0001](0001-phy-set.md) is not superseded. Dropping 802.15.4
   needs its own record that references it.
5. The electrical checks (max transition, max capacitance) are not graded
   here; they are a flow-repair matter that the 62.5 ns flow run reports.

## Rejected

- *(a) now*: the required cut is unknown where it matters — the three models
  disagree by 18 ns at the binding corner and none isolates wire RC — and
  the no-wire figure already asks a quarter off a path that is a three-level
  tree of exact-width adders followed by an eight-way argmax. The measured
  fallback will inform whether that work is needed.
- *(c) now*: the available timing evidence comes from the dual-PHY route.
  Decide the scope cut under 0001 and measure timing on an LE-only build
  before claiming closure.
- *(b) and (c) together*: nothing in the timing evidence needs both; (c) is
  a scope decision with its own evidence.
- *Relaxing the 32 MHz row*: 0008 rule 1 and `CLAUDE.md` forbid it. The row
  stands as the target; its Fallback column is the sanctioned outcome.
