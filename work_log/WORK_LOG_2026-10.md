# Work Log Archive — 2026-10

Sections moved byte-for-byte from [WORK_LOG.md](../WORK_LOG.md) by `loom-daemon work-docs archive`.

### 2026-10-23

- **PR #32**: feat(sim): integer LE 1M TX reference model, trace format, model-test
- **Issue #30** (closed): sim: fixed-point LE 1M TX reference model (PDU to whitened, CRC'd, Gaussian-shaped tx_dev words) and the golden-trace file format of decision 0007
- **PR #33**: feat(sim): CM-A channel, integer LE 1M receiver and seeded BER sweep
- **Issue #31** (closed): sim: CM-A channel model and a fixed-point non-coherent LE 1M receiver with a seeded BER sweep harness (Clopper-Pearson stop rule)

### 2026-10-21

- **PR #27**: Bump Repo Skills 0.24.3 -> 0.24.7
- **PR #13**: ci: add T1 block manifest and klt signoff freshness workflow
- **Issue #4** (closed): Commit a T1 block manifest and a klt signoff CI job (T1 item 10)

### 2026-10-20

- **PR #26**: build: point package.json test/lint/check scripts at Makefile targets
- **Issue #22** (closed): Make package.json placeholder scripts honest: test/lint/check:ci always exit 0
- **PR #17**: feat(flow): pinned cocotb, lint and Yosys smoke flow on a placeholder LFSR
- **Issue #3** (closed): Bring up the digital flow on a placeholder: cocotb + Icarus, lint, Yosys to sky130_fd_sc_hd (T1 item 9 groundwork)
### 2026-10-18
- **PR #21**: docs(spec): ratify spec revision 1 with timing, L_dig, area and bit-exactness
- **PR #20**: docs(spec): clarify host-interface interrupt gating, add ERR_STATUS and TX_LENGTH
- **PR #19**: docs(spec): renumber decision records into one 0001-0006 sequence
- **Issue #2** (closed): Draft and ratify the target spec
- **Issue #9** (closed): Spec: timing/area across corners, bit-exactness decision, ratification
- **Issue #15** (closed): spec: host-interface interrupt masking wording and unlisted status bits
- **Issue #18** (closed): Simplify spec decisions: colliding 0001/0002 numbers and split indexes
### 2026-10-17

- **PR #16**: docs(spec): add 4 Msps RX fallback to modelling-choices table
- **PR #10**: docs(spec): lower-MAC split decision record and host interface
- **PR #12**: docs(spec): add front-end interface tables and turnaround budget
- **PR #11**: docs(spec): add target spec table, channel model and decision records
- **PR #1**: chore(loom): Install Loom 0.19.1180
- **Issue #14** (closed): spec: RX input sample-rate fallback (4 Msps) in decision 0001 has no row in target-spec
- **Issue #8** (closed): Spec: lower-MAC hardware/software split decision and host interface
- **Issue #7** (closed): Spec: RX/TX front-end interface signal tables and turnaround budget
- **Issue #6** (closed): Spec: PHYs, demodulator targets, channel model and demod architecture
