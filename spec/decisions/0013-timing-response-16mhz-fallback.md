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
3. **Restructuring for 32 MHz is the conditional next record**, not this
   one's recommendation: it opens if the 16 MHz measurement misses at the
   binding corner under extracted parasitics.
4. **Dropping 802.15.4 is not a timing response.** The LE 1M paths miss
   32 MHz too, so an LE 1M-only build does not close the row. Whether to
   drop 802.15.4 is decided on the sensitivity and area evidence by its own
   record, referencing [0001](0001-phy-set.md).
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

These are extrapolations of committed numbers, **not a 16 MHz STA run**;
none exists. They say the fallback is likely to close both PHYs on the two
models without wire RC, with 18–23 ns to spare at the slow corners, and that
under the only model with wire RC the binding corner has about 2 ns: thin,
and possibly thinner under extracted parasitics that nobody has produced.

## The three responses compared

| | (a) Both PHYs at 32 MHz: restructure or pipeline | (b) 16 MHz clock fallback | (c) LE 1M-only PHY fallback |
|---|---|---|---|
| PHY coverage | LE 1M + 802.15.4, the Target | LE 1M + 802.15.4 | LE 1M alone; drops 802.15.4, the 0001 fallback |
| The correlator path | Its 42.82 ns arrival must lose 10.86 ns (25 %) on the no-wire routed DEF and 13.06 ns on the estimate; the in-flow figure implies about half the path, and does not say which | 31.25 ns more period: +20.39 / +18.19 / +2.21 on the three models at `ss_n40C_1v60` | The block is removed |
| Effect on the LE violations | **Fixed only if the LE packet and sync paths are pipelined too** — a second restructure, not a consequence of the correlator's | Inside the added period on every model that reports the block: +28.20 no-wire, +26.50 estimate at `ss_n40C_1v60`; the in-flow sweep does not report it | **None.** The LE paths still miss 32 MHz, so (c) alone does not close the row; it would have to be combined with (a)'s LE half or with (b) |
| `L_dig`, timing-and-area §3 | Each pipeline stage adds 31.25 ns to `L_rx`. Measured `L_dig` is 69–78 clk (LE) and 42–43 clk (802.15.4) against 320 / 1024, so a few stages fit; spread must be re-measured, since a non-uniform pipeline grows it | The RTL's cycle counts do not change. The §3 cycle budgets halve (160 / 512 clk) and the same 78 / 43 clk fit; in µs at 16 MHz, 4.875 µs ≤ 10 µs and 2.69 µs ≤ 32 µs, spread 9 clk = 0.5625 µs ≤ 1 µs. Unmeasured: at `CLK_MHZ=16` the top strobes a sample every 2 clk, not 4 | LE budgets only; unchanged at either clock |
| Turnaround, 0006 | Unchanged. The timers fire early by `L_DIG_CYCLES`, which a restructure re-measures | Timers are parameterised by `CLK_MHZ` (LE `T_IFS` 4800 → 2400 cycles, 802.15.4 turnaround 6144 → 3072) and the lower-MAC benches have 16 MHz reports beside the 32 MHz ones. The top's `L_DIG_CYCLES` must be overridden at 16 MHz; `rtl/top/README.md` says the fallback is not measured | LE `T_IFS` only; unchanged |
| Kind under 0008 | None, if the Target column is met | **Recorded fallback outcome, not an amendment** (rule 2; §2's own text) | A record referencing 0001's supersede clause |
| Cost and risk | RTL redesign of blocks whose correctness is bit-exactness with the reference receiver ([0007](0007-bit-exactness.md)); the correlator's timing step compares the previous winner's score across three consecutive result vectors, so an added stage must keep that alignment. Closure is not shown on the one model with wire RC | One flow run at 62.5 ns and an STA with extracted parasitics. About 2 ns of margin on the RC estimate at the binding corner. A slower clock: the timestamp trigger's one-clock jitter becomes 62.5 ns, still inside its 1 µs | A scope cut justified by a timing result that does not show what 0001's clause asks for: that the 802.15.4 path alone cannot close. `baseband_top` instantiates `u_oq_be` unconditionally; no LE-only build exists |

Related evidence for (c), weighed here but not decided: 802.15.4 misses its
PER target and fallback
([sensitivity budget](../../sim/results/oqpsk-sensitivity-budget-2026-11-15.md):
at 7 dB the 95 % upper bound is 4.9 % against < 1 %), and the top is 2.98×
the cell-area budget ([layout/README.md](../../layout/README.md), "Area
against the budget"). Both are open direction questions in
[ROADMAP.md](../../ROADMAP.md), 2 and 3. The correlator alone is 28,492 of
the 123,485 mapped cells ([flow/synth/README.md](../../flow/synth/README.md)),
so dropping 802.15.4 would help both. That is a reason to decide (c) on its
own evidence, not a reason to call it a timing fix.

## Recommendation and the checks that verify it

**Next step: (b), the 16 MHz clock fallback, with both PHYs, measured.** It
is the ratified fallback; it needs no RTL change; it closes the LE paths
that (c) leaves open and that (a) would have to fix a second time; and it is
the cheapest measurement that decides whether any restructuring is needed at
all. (a)'s LE half is the conditional next record if this one misses.

The fallback is recorded as met only when all four checks pass:

1. **Corners.** `klt sta` on a routed DEF at 62.5 ns, 0.25 ns setup
   uncertainty, propagated clock, at all six Used corners in §1's order,
   with the request, the six Liberty digests and the run record committed
   the way the 32 MHz baseline was; nonnegative setup and hold-side slack at
   every corner, with `ss_n40C_1v60` binding for setup and `ff_n40C_1v95`
   for hold-side. The flow runs at 62.5 ns so that placement, CTS and repair
   optimise for the fallback, which the committed DEF, placed at 31.25 ns
   for `tt_025C_1v80`, did not.
2. **Parasitic model.** SPEF extracted from that routed DEF and annotated
   (`spef_annotation` non-null). A 62.5 ns claim on the no-wire routed DEF
   alone does not record the fallback as met: that model is 18 ns optimistic
   at the binding corner against the RC estimate, which leaves about 2 ns.
   Until a SPEF exists, every 16 MHz number is quoted beside the in-flow
   global-route RC figure, each labelled with its model.
3. **Bit-exactness.** The RTL is unchanged in logic, so the model blocks'
   trace-replay benches and negative controls ([0007](0007-bit-exactness.md))
   stand. What changes is the integration: `CLK_MHZ=16` strobes a sample
   every 2 clk. The full-top benches and the `klt functional-verification`
   reports re-run at `CLK_MHZ=16`, with their negative controls, before any
   16 MHz functional claim is made.
4. **Latency.** `make test-top-latency` at `CLK_MHZ=16`, with
   `LE_L_DIG_CYCLES` and `OQ_L_DIG_CYCLES` overridden as `rtl/top/README.md`
   and the `baseband_top` header say: with the §3 bounds until measured,
   then with the measured values. `L_rx`, `L_tx`, `L_dig` and
   spread(`L_dig`) are recorded in a new dated section of the latency record
   against the halved cycle budgets (160 / 512 clk) and the µs bounds,
   simulated at RTL level.

**Stop rule.** If check 1 or 2 misses at `ss_n40C_1v60`, the miss is
recorded as a miss, and (a), restructure at 16 MHz or at 32 MHz, is the
next record's question. (c) stays where 0001 put it: a record on the
sensitivity and area evidence.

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
- **`rtl/top`**: `CLK_MHZ=16` and the `L_DIG_CYCLES` overrides are exercised
  for the first time; the "not measured" note in `rtl/top/README.md` stands
  until check 4 records a number.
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
  tree of exact-width adders followed by an eight-way argmax. Measuring the
  fallback first costs one flow run and says whether any of that work is
  needed.
- *(c) as the timing response*: it leaves 36 LE endpoints missing at 32 MHz
  on the cited record, so it does not close the row it is offered for; and
  0001's supersede clause asks for a result showing the 802.15.4 path cannot
  close, which this is not, because the LE path misses too.
- *(b) and (c) together*: nothing in the timing evidence needs both; (c) is
  a scope decision with its own evidence.
- *Relaxing the 32 MHz row*: 0008 rule 1 and `CLAUDE.md` forbid it. The row
  stands as the target; its Fallback column is the sanctioned outcome.
