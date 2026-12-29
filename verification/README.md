# verification

cocotb testbenches, and the flow that runs them with lint and synthesis.

## Cold start

From a fresh clone, with the pinned tools on `PATH` (below):

```
make venv   # once: .venv with the pinned cocotb
make        # every bench, negative control, lint, synth; exit 0 = all pass
```

Individual steps: `make test`, `make test-negative`, `make test-le1m-rx`,
`make test-le1m-rx-negative`, `make test-oqpsk`, `make test-oqpsk-negative`,
`make test-top`, `make test-top-negative`, `make test-top-latency`,
`make test-top-latency-negative`, `make test-fallback-16mhz`,
`make test-fallback-16mhz-negative`, `make lint`, `make synth`, `make synth-check`.

Every standalone bench and `make lint` needs only Icarus Verilog, Verilator
and the `make venv` Python environment: each runs the `check-verif-tools`
prerequisite, which pins those and does not probe for Yosys (`make
fv-reports` runs the same prerequisite around its pinned klt runs). A Yosys
executable is checked only by `make synth`, `make synth-check` and
`flow/synth/run-batch.sh`, and by `make check-tools`, the full preflight
`make all` runs; a missing Yosys stops none of the standalone targets.

- `test-le1m-rx` replays the shared RX stimulus of `verification/le1m_rx/cases.py`
  (CM-A noiseless and noisy, offset/drift/clock corners, bad CRC, missed detect,
  access-address errors, clipping, truncation) through `rtl/le1m_rx` and compares
  the RTL trace with the model trace exactly, by `rx_valid` sample index. Vectors
  are regenerated into `flow/build/le1m_rx/sim/vectors/` from the seeds in
  `cases.py`; they are simulated stimulus, not measurements. The `gain` records
  (stimulus echo) are not compared.
- `test-le1m-rx-negative` flips one expected `bit` record and fails unless the
  replay rejects it with an `expected=` mismatch.

- `test-oqpsk` replays `verification/oqpsk/cases.py` through `rtl/oqpsk`: TX payloads
  of 0, 1, 3, 18 (golden), 60 and 125 octets (127-octet PSDU) against
  `oqpsk_tx` words and `tx_active` edges, and RX loopback (PSDU 0..127, idle leads
  including one shorter than the filter/CORDIC latency, bad FCS, SFD miss, noise,
  silence, truncation, Gaussian noise, sample-clock drift with timing steps)
  against `oqpsk_rx` trace taps, by sample index, exactly. The committed
  `sim/model/golden/{tx_154_psdu20,rx_154_loopback_psdu20}.trace` are compared
  directly. The RX half is also run with `rx_valid` on every clk. Vectors land in
  `flow/build/oqpsk/sim/{tx,rx}/vectors/`; they are simulated stimulus, not measurements.
- `test-oqpsk-negative` flips one expected record in each half and fails unless
  each replay rejects it with a `first mismatch ... expected=` report.

- `test-top` drives `baseband_top` (every sub-block, `rtl/baseband.f`) through its
  pins only: APB for registers and FIFOs, `rx_i`/`rx_q`/`rx_valid` for samples,
  `tx_dev`/`tx_valid` for the modulator words, and a front-end model for
  `fe_ready`. Ten tests cover LE 1M and 15.4 TX/RX, automatic ACK, timed LE
  response, TX FIFO flush (underflow abort, last-octet boundary and recovery),
  address filtering on both PHYs, and switching PHYs. The 15.4 filter checks
  PAN and short address. The LE filter checks AdvA against OWN_ADDR and RxAdd
  against the configured address type for SCAN_REQ and CONNECT_IND. A rejected
  frame leaves no octets and no descriptor. The PHY-switch test receives three
  packets (LE → 15.4 → LE) across idle transitions with global reset deasserted.
  Stimulus and expected values come from the models (`sim/model/le1m_tx.py`,
  `oqpsk_tx.py`, the CM-A channel model and the 15.4 loopback). The bench
  prints `MEASURED` lines with the end-of-packet to rx_end / first-TX-word
  latencies that set `L_DIG_CYCLES` (rtl/top/README.md). The stimulus is
  noiseless. `test-top-negative` perturbs one expected value per test and
  checks that all ten distinct tests fail with an `expected=` report.
- `test-fallback-16mhz` (decision 0013) replays the LE 1M TX traces on the
  2-clock sample grid and runs the top and latency benches on the top elaborated
  at 16 MHz (62.5 ns clock, one `rx_valid` per two clocks; configuration in
  `verification/top/top_config.py`). Every top TX word must be two clocks after
  the previous one. `test-fallback-16mhz-negative` perturbs expectations,
  restores the 4-clock LE divider and builds the default elaboration; each must
  fail. RTL simulation only: no 16 MHz route or STA exists.
- `test-top-latency` (issue #122) measures L_rx, L_tx and L_dig and their spread
  in clk cycles at 32 MHz over a matrix of model-generated packets per PHY
  (LE 1M timed response on PDUs of 2 / 22 / 257 octets, 15.4 automatic ACK on
  PSDUs of 12 / 20 / 127 octets; 2 strobe-jitter seeds x 2 arrival-phase
  variants at the short length — timing phases for LE 1M (the CM-A model
  draws sub-sample timing), strobe-jitter alignments for 15.4 (the ideal
  loopback has no sub-sample phase knob) — then the mid and maximum lengths), plus the host-commanded
  TX path's L_tx. It fails if any maximum or spread(L_dig) exceeds the
  timing-and-area section 3 bounds converted at 32 MHz. The interpretation
  readings (L_tx from the TX-command strobe; the spread bound on L_dig; the
  LE air-end reference) are stated in `verification/top/latency_record.md`,
  the append-only record. It measures cycle counts on the RTL, not wall-clock
  timing, and makes no error-rate claim: the stimulus is noiseless.
  `test-top-latency-negative` tightens the LE L_dig bound below the measured
  minimum and fails unless the bench rejects it with an `expected=` report.
- `test-negative` runs the host and lower-MAC negative controls.
- `lint` is Verilator `--lint-only -Wall`: each block, then `baseband_top`; any
  warning fails. Every list comes from `rtl/baseband.f` (below), and `lint`
  first runs `check-rtl-list`, which fails if a `.v` under `rtl/` is declared
  there but missing, or present but undeclared.
- `synth` maps each module of `baseband_top` to `sky130_fd_sc_hd` cells at
  the `tt_025C_1v80` Liberty corner. It writes the hierarchical netlist to
  `flow/synth/baseband_top_netlist.v` and its provenance to
  `flow/synth/liberty_record.txt`. Run `make synth-check` to regenerate both
  and compare with the stored artifact digest and committed liberty record.
  See [synthesis results](../flow/synth/README.md) for the measured run.

Run outputs land under `flow/build/<block>/` (gitignored, never committed):
`sim/` and `sim_neg/` (simulator build and `results.xml`), `negative.log`;
synthesis reports (`cell_count.rpt`, `yosys.log`) under `flow/build/synth/`.

## One file list

`rtl/baseband.f` is the only place a Verilog source list is written down. The
whole file is the `baseband_top` list that `verilator -f`, `flow/synth/synth.tcl`
and `flow/synth/profile.sh` read directly; its `# block: <name>` comments group
the same paths into the per-block lists that each block's lint and each
`run_*.py` compile, through one parser, `verification/rtl_sources.py`:

```
python3 verification/rtl_sources.py le1m_rx          # the block's paths
python3 verification/rtl_sources.py --check          # the list is complete
```

The Makefile reads it as a generated `verilator -f` file list under
`flow/build/filelists/` (never hand-edited); the benches import
`block_sources(name)`. So a block's membership is declared once: adding,
renaming or moving an RTL file is one edit, in `rtl/baseband.f`.

The parser has its own tests: `make parser-test` runs
`verification/tests/` (pure Python, no EDA tools needed), and CI runs it in
the `flow` workflow's `test-lint` job.

## Pins

| What | Pin | Where |
|---|---|---|
| cocotb | 2.0.1 | `requirements.txt` |
| Icarus Verilog | 13.0 | `flow/versions.mk` |
| Verilator | 5.050 | `flow/versions.mk` |
| Yosys | 0.67 | `flow/versions.mk` |
| OpenROAD (later P&R only; recorded, not run) | 26Q3-1510-g6cb3f2b704 | `flow/versions.mk` |
| sky130 PDK (`sky130_fd_sc_hd`) | `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` | `flow/versions.mk` |

`make` fails with a message naming the tool on a missing tool or version
mismatch. The PDK is read from `$CIEL_HOME/ciel/sky130/versions/<rev>/`
(default `~/.ciel`); `make synth` fails if that pinned revision's Liberty file
is absent rather than using any other. Fetch it with
`pip install ciel && ciel enable --pdk-family sky130 <rev>`.

## CI

`.github/workflows/flow.yml` runs `make test test-negative test-le1m-rx test-le1m-rx-negative test-le1m-tx test-le1m-tx-negative test-oqpsk test-oqpsk-negative test-top test-top-negative test-top-latency test-top-latency-negative test-fallback-16mhz test-fallback-16mhz-negative lint ALLOW_TOOL_DRIFT=1` (apt tool versions differ
from the pins, so mismatches are warnings there; local runs must match). Its
`test-lint` job installs only Icarus Verilog and Verilator: synthesis is
not run in CI (it needs the full PDK fetch, which this workflow does not
perform), and `ALLOW_TOOL_DRIFT=1` only downgrades a version mismatch, so
the targets above must not require the Yosys executable. Run `make
synth-check` locally.

## LE 1M TX replay

`verification/le1m_tx/` replays reference-model traces against `rtl/le1m_tx/`
(decision 0007: shared traces, exact equality, first mismatch reported with
file, sample index and field). `make test-le1m-tx` replays the committed
golden trace plus packets generated by `sim/model/le1m_tx.py --out` into
`flow/build/le1m_tx/` (channels 37/38/39 and a data channel, header-only and
empty PDUs, the 257-octet maximum, access addresses with LSB 0 and 1, a
non-default CRC init). `make test-le1m-tx-negative` corrupts one expected
`txdev` record and fails unless the replay rejects it with a
`first mismatch ... expected=` report. `make lint` also lints the new RTL.
The model is not run inside the simulator. The `txact` fall is recorded at the
4-clock slot index (last word index + 2), since no strobe occurs in the
trailing slot.

## klt functional-verification evidence (issue #202)

`verification/fv/` is the T1 item-5 functional-evidence layer: the same
benches this README documents, run through `klt functional-verification`
so their per-test verdicts exist as committed JSON reports the block
manifest cites (`manifests/reports/fv/`, one per bench in the item-9
inventory plus the section-3 latency checks, with a recorded negative
control for each). `suite.py` is the one bench table;
`make_requests.py` derives every request's RTL sources from
`rtl/baseband.f` through `rtl_sources.py` (never a second file list);
the `bench_*.py` wrappers perform the pre-step of the four
stimulus-generating runners (le1m_tx, le1m_rx, oqpsk_tx/rx) and re-export
the unmodified benches; `check_reports.py` re-validates the committed
reports. `make fv-reports` regenerates everything; `make fv-requests-check`
and `make fv-check` (both part of `make lint`) guard against file-list and
report drift. The runbook, including how stale evidence is caught and what
the RTL-digest pin does and does not detect at the pinned klt, lives in
`manifests/README.md`.
