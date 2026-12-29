# sky130-ble-baseband

A digital baseband for 2.4 GHz low-power radios on the
[SkyWater sky130](https://github.com/google/skywater-pdk) open PDK — a
Bluetooth Low Energy LE 1M GFSK modem and an IEEE 802.15.4 O-QPSK modem,
with the time-critical lower MAC / link-layer functions in hardware —
designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the
open-source digital flow: cocotb + Icarus for verification, Yosys for
synthesis, OpenROAD for place-and-route.

**In CM-A link-level simulation, all four graded LE 1M rows meet the BER
and packet-loss targets at 16 dB Eb/N0. The 802.15.4 receiver misses the
PER target at 5 dB SNR.** The full sweeps are recorded in the
[LE 1M results](sim/results/2026-11-15-8bdc8843f6f8/ber.json) and the
[802.15.4 results](sim/results/2026-11-14-1564a0ec0cfb/per.json).
**The routed top misses the 32 MHz setup target at both slow corners.**
The multi-corner STA is recorded in the [STA record](flow/sta/README.md).

**Built agent-native.** Every specification, decision record, testbench, and
line of documentation here is produced by AI agents working from a ratified
spec and an append-only evidence trail — not human-authored work that agents
merely assisted with. Verification is the product: every claim traces to a
recorded result. Where the agents hit friction with the open-source tooling —
most often [klayout-tools](https://github.com/2AMLogic/klayout-tools) — that
friction is filed as a public issue against the tool itself, so the fix
benefits everyone using sky130, not just this repo.

## Why this block, on this node

A radio baseband is a digital block whose correctness is statistical. The
modem is judged by bit- and packet-error rates under noise, frequency
offset and timing drift, not by a single expected output — so the
verification has to be a link-level simulation with a channel model, and
the RTL has to match a reference receiver bit-exactly so that the
statistics computed on the model hold for the hardware.

Both physical layers are low symbol rate (LE 1M is 1 Msym/s; 802.15.4 at
2.4 GHz is 2 Mchip/s), so the datapath fits comfortably in sky130 standard
cells. The difficulty is elsewhere: synchronization, frequency-offset
tolerance, and hard real-time turnaround (the LE inter-frame space is
150 µs; 802.15.4 turnaround is 12 symbol periods) that the hardware must
meet with no software in the loop.

## Scope

- **In scope**: LE 1M GFSK modulator and demodulator; 802.15.4 2.4 GHz
  O-QPSK spreader and despreader; preamble/access-address/SFD detection;
  CRC (CRC-24 for LE, the 16-bit FCS for 802.15.4); LE data whitening;
  packet framing; hardware timers for inter-frame turnaround and automatic
  acknowledgement; a register and FIFO interface to a host.
- **Not in scope**: the RF front end, ADC, DAC or synthesizer — this repo
  specifies the digital interface to them (I/Q sample format and rate, AGC
  hooks, TX modulation output) and stops; the upper link layer and the
  protocol stacks, which run as software on a host.
- **Not claimed**: any qualification, certification or standards
  compliance. See `CLAUDE.md` for what may be said.

## Target specification (RATIFIED, revision 1 — see [spec/](spec/README.md), issue #2)

| Parameter | Target | Fallback | Stretch |
|---|---|---|---|
| PHYs | LE 1M GFSK + 802.15.4 O-QPSK | LE 1M only | LE 2M |
| RX input | 8 Msps complex I/Q, ≤ 8-bit | 4 Msps | — |
| LE 1M demod | BER ≤ 1e-3 and packet loss ≤ 1 % at Eb/N0 ≤ 16 dB | Same limits at ≤ 18 dB | Same limits at ≤ 14 dB |
| 802.15.4 demod | PER < 1 % (20-octet PSDU) at SNR ≤ 5 dB in 2 MHz | Same limit at ≤ 7 dB | Same limit at ≤ 3 dB |
| Turnaround | meets LE T_IFS and 802.15.4 turnaround with margin, in hardware | — | — |
| Clock (all sky130_fd_sc_hd corners) | 32 MHz | 16 MHz | — |
| Signoff | DRC + LVS clean | — | — |

Error rates are simulated on a stated channel model and are labelled as
simulated.

Maturity ladder: spec ratified → reference receiver meets error-rate targets
in link-level simulation → RTL bit-exact against the reference → turnaround
timing verified → layout DRC/LVS-clean → timing closed across corners →
shuttle seat → measured silicon.

The integrated RTL passes the modem trace-replay benches and the MAC, host
interface and top-level cocotb benches. The turnaround bench records
digital latency in simulated clock cycles at 32 MHz. Hierarchical synthesis produces the mapped
top-level netlist for layout and physical timing analysis, and the full top
is placed and routed. Static timing analysis of the routed design at the
six Used corners (simulated) passes at the four typical and fast corners and
misses setup at `ss_n40C_1v60` and `ss_100C_1v60`, on the 802.15.4
correlator path; timing is not closed across corners.
See the [latency record](verification/top/latency_record.md),
[synthesis status](flow/synth/README.md), the
[layout record](layout/README.md) and the [STA record](flow/sta/README.md).

## Repo layout

```
spec/          ratified spec + decision records
rtl/           modems, framing, CRC/whitening, timers, host interface
verification/  cocotb testbenches; RTL vs. reference bit-exactness
sim/           link-level reference model, channel model, BER/PER sweeps
layout/        GDS + DRC/LVS reports (klayout-tools driven)
measurements/  silicon characterization (empty until tape-out)
flow/          synthesis, place-and-route and STA scripts; tool/PDK version pins
manifests/     block manifest, tier-verdict record, hygiene attestation
```

## Reproduce every result

Cold start: `make venv` (Python dependencies), plus Icarus, Verilator and
Yosys on `PATH`; details and pinned versions in
[verification/README.md](verification/README.md).

| Result | Command | Detail |
|---|---|---|
| Whole flow (block and top benches, negative controls, lint, synthesis, model tests) | `make` | [verification/README.md](verification/README.md) |
| Top-level integration bench and its negative control | `make test-top test-top-negative` | [verification/README.md](verification/README.md) |
| Measured L_rx / L_tx / L_dig and spread vs timing-and-area section 3 (simulated, RTL, 32 MHz, cycle counts) | `make test-top-latency test-top-latency-negative` | [verification/top/latency_record.md](verification/top/latency_record.md) |
| 16 MHz clock fallback: TX cadence, deadlines and latency (simulated, RTL; no 16 MHz route or STA) | `make test-fallback-16mhz test-fallback-16mhz-negative` | [verification/top/latency_record.md](verification/top/latency_record.md) |
| Synthesis and stored netlist freshness check | `make synth`, `make synth-check` | [flow/synth/README.md](flow/synth/README.md) |
| Multi-corner STA at the six Used corners and the section-2 constraints (simulated) | `make sta-estimate`; `make sta` on the routed DEF | [flow/sta/README.md](flow/sta/README.md) |
| Reference-model tests (channel, LE 1M RX, LE 1M TX) | `make sim-test` | [sim/README.md](sim/README.md) |
| TX model tests with CRC negative control | `make model-test` | [sim/README.md](sim/README.md) |
| BER and PER sweep harnesses, quick checks | `make sim-quick` | [sim/README.md](sim/README.md) |
| Full LE 1M BER and packet-loss sweep (simulated) | `.venv/bin/python sim/sweep/ber_sweep.py` | [Run parameters and results](sim/README.md) |
| Full 802.15.4 PER sweep (simulated) | `.venv/bin/python sim/sweep/per_sweep.py` | [Run parameters and results](sim/README.md) |
| Tier verdict and hygiene attestation | see [manifests/README.md](manifests/README.md) | [manifests/README.md](manifests/README.md) |

## License

Apache License 2.0 — see [LICENSE](LICENSE).
