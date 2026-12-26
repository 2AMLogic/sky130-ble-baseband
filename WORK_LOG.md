# Work Log

Chronological record of merged PRs and closed issues, maintained by the Guide
triage role. Newest first.

## Archives

- [2026-10](work_log/WORK_LOG_2026-10.md)

## Entries

### 2026-12-26
- **PR #402**: chore(loom): resync installed Loom to v0.20.186

### 2026-12-25
- **PR #401**: chore(loom): resync installed Loom to v0.20.184
- **PR #397**: Grade the seven item 6 rows with klt yield count entries
- **Issue #395** (closed): Grade the seven item 6 rows with klt yield count entries now that klayout-tools#9989 is closed

### 2026-12-24
- **PR #392**: chore(loom): resync installed Loom to v0.20.176

### 2026-12-23
- **PR #390**: refactor(fv): remove unused zero-delay control and reports dir
- **Issue #389** (closed): Remove the unused zero_delay_control_request and POST_LAYOUT_REPORTS_DIR from verification/fv/suite.py

### 2026-12-22
- **PR #387**: chore(loom): resync installed Loom to v0.20.165
- **PR #385**: chore(loom): resync installed Loom to v0.20.164

### 2026-12-21
- **PR #383**: docs: refresh the roadmap to 2026-12-21
- **PR #382**: docs(lvs): record the klt 0.10.0 signoff run and its measured stages
- **PR #381**: feat(fv): add a bounded single-request pilot to the post-layout flow
- **PR #380**: refactor: share signoff staging and grading between STA and LVS
- **PR #377**: feat(fv): add the post-layout SDF flow and the gate-level top harness
- **PR #378**: feat(lvs): add the item-4 LVS driver, request and evidence checker
- **PR #376**: feat(sta): publish and cite the routed-DEF six-corner STA report
- **Issue #379** (closed): Share signoff staging and grading between STA and LVS publishers

### 2026-12-20
- **PR #375**: chore(signoff): bump the klayout-tools pin to 0.10.0 and refresh its evidence
- **PR #374**: feat(sta): add multi-corner STA flow and cite the six-corner estimate
- **PR #370**: feat(pnr): commit the routed baseband_top as OASIS with the item-2 evidence
- **PR #369**: docs(pnr): record the first completed full-top route
- **PR #368**: fix(pnr): hand the OpenROAD shim's hook to the engine on standard input
- **PR #367**: feat(pnr): apply the platform's global-route settings through the OpenROAD shim
- **PR #366**: chore: drop the Yosys prerequisite from RTL test and lint targets
- **PR #364**: feat(pnr): add place-and-route driver and route-attempt evidence
- **Issue #372** (closed): Bump the klayout-tools pin to 0.10.0 so the routed-DEF klt sta signoff run completes
- **Issue #39** (closed): T1 item 2 (layout): committed OpenROAD place-and-route flow and routed GDS of the baseband top
- **Issue #365** (closed): Remove the Yosys prerequisite from RTL test and lint CI

### 2026-12-19
- **PR #360**: feat: declare item 6 coverage gaps for BER and PER sweeps
- **Issue #37** (closed): T1 item 1 (design sources): baseband RTL (LE 1M TX/RX first, then 802.15.4, framing, timers, host interface) and its synthesized sky130_fd_sc_hd netlist
- **Issue #52** (closed): T1 item 1f: baseband top, real synthesis script, committed sky130_fd_sc_hd netlist, item-1 attestation
- **Issue #43** (closed): T1 item 6 (Monte Carlo): LE 1M BER and 802.15.4 PER rows as seeded, sized campaigns with negative controls (802.15.4 reference model included)
- **Issue #57** (closed): T1 item 6c: klt yield evidence for BER/PER rows, spec_rows declaration, signoff regenerated
- **PR #359**: feat(synth): deliver the hierarchical baseband netlist and item-1 evidence
- **Issue #72** (closed): baseband_top flat synthesis does not complete in 45 min (blocks item 1 netlist)

### 2026-12-17
- **PR #357**: Bump Repo Skills 0.26.1 -> 0.29.20

### 2026-12-16
- **PR #356**: chore(loom): resync installed Loom to v0.20.144
- **PR #354**: chore(loom): resync installed Loom to v0.20.136

### 2026-12-13
- **PR #353**: chore(loom): resync installed Loom to v0.20.125

### 2026-12-08
- **PR #351**: chore(loom): resync installed Loom to v0.20.112
- **PR #350**: chore(loom): resync installed Loom to v0.20.108

### 2026-12-07
- **PR #349**: ci: parallelize flow test-lint targets across 4 groups
- **PR #348**: chore(loom): resync installed Loom to v0.20.103
- **PR #347**: chore(synth): retire the issue-201 trial harness from profile.sh
- **Issue #340** (closed): Retire the issue-201 synthesis trial harness (routes-batch.sh, profile.sh -d and -r noabc_*): answered, still drawing fixes
- **PR #346**: docs(process): retire the dead guide plan-body receipt harness
- **Issue #344** (closed): Retire docs/process/verify-guide-plan-body-receipt.sh: dead since the v0.20.78 resync, still cited as the #242 record's re-derivation path
- **PR #343**: chore(loom): resync installed Loom to v0.20.101
- **PR #339**: fix(top): share the host timestamp counter with mac_trigger
- **Issue #320** (closed): Share host_timestamp counter with mac_trigger in baseband_top to remove duplicate 37-bit counter and 2-cycle skew
- **PR #341**: ci: run the reference-model pytest suite once per CI event
- **Issue #330** (closed): Run the reference-model pytest suite once per CI event

### 2026-12-06
- **Issue #333** (closed): PR #301 cannot go green (required checks never dispatched) and has wedged the Guide docs lane since 2026-12-02

### 2026-12-05
- **PR #337**: chore(loom): resync installed Loom to v0.20.92
- **PR #336**: chore(loom): resync installed Loom to v0.20.87

### 2026-12-04
- **PR #334**: chore(loom): resync installed Loom to v0.20.84

### 2026-12-03
- **PR #331**: fix(synth): build profiler route commands with literal liberty paths
- **PR #328**: fix(synth): keep newline-containing route report paths whole in the jq merge
- **PR #326**: fix(synth): merge only the route reports routes-batch.sh produced
- **PR #324**: chore(loom): resync installed Loom to v0.20.78
- **PR #311**: perf: share RX integration and sample history across PHYs
- **PR #322**: refactor(rtl): share one rx_fir between the LE 1M and 802.15.4 receivers
- **PR #321**: fix: refuse a repeated point when merging sweep shards
- **PR #299**: perf(rtl): shrink redundant state in oqpsk_rx_sync, bb_rx_adapt, rx_moving_sum, le1m_gauss and le1m_frame
- **PR #308**: perf(le1m_rx): select the le1m_rx_pkt symbol samples from one indexed 57-bit word
- **PR #317**: test: check every rejected BER shard merge leaves no report
- **PR #315**: test(top): check ACK wait across an empty 802.15.4 host TX
- **Issue #329** (closed): Pass Liberty paths literally when building profiler route commands
- **Issue #327** (closed): Preserve newline-containing ROUTES_OUT paths when merging synthesis profiles
- **Issue #325** (closed): Merge only the synthesis route reports produced by the current batch
- **Issue #306** (closed): Share PHY-exclusive rx_moving_sum and rx_sample_hist across LE 1M and 802.15.4 RX in baseband_top
- **Issue #318** (closed): Unify le1m_rx_fir and oqpsk_rx_fir into one shared PHY-exclusive rx_fir in baseband_top
- **Issue #319** (closed): Simplify BER shard validation to check each grid point exactly once
- **Issue #285** (closed): Shrink oqpsk_rx_sync history, fold le1m_gauss/le1m_frame, share PHY-exclusive regs in bb_rx_adapt, and drop duplicate sum in rx_moving_sum
- **Issue #300** (closed): Simplify LE 1M RX history selection to one indexed sample triplet
- **Issue #316** (closed): Share the BER shard rejection assertion across 13 call sites
- **Issue #294** (closed): Cover 802.15.4 host TX ACK-wait arming and zero-length frames in the top bench

### 2026-12-02
- **PR #302**: refactor(rtl): narrow RX CORDIC, 3-mul discriminator, fold FIR taps
- **PR #304**: perf: replace LE 1M sync negators with XOR trees and narrow pkt
- **PR #313**: test: verify synth profiler stat edge cases through the CLI
- **PR #310**: docs: describe the O-QPSK preamble detection rule
- **PR #314**: test(host): exercise RX rollback across FIFO wrap near full
- **PR #305**: test(top): add LE 1M SCAN_REQ / CONNECT_IND own-address filter bench
- **PR #283**: perf(bb_tx_path): stream 802.15.4 host TX from the FIFO, abort on mid-frame flush
- **PR #303**: perf(oqpsk): stride-4 sliding magnitude sum, balanced correlator tree, and scalar score/step outputs in oqpsk_rx_corr
- **PR #295**: refactor: share one RX strobe loop between block and top benches
- **PR #291**: perf(top): share one discriminator and CORDIC between the LE 1M and 802.15.4 receivers
- **Issue #281** (closed): Narrow le1m_rx_cordic pipeline, use 3-mul Gauss in le1m_rx_disc, and fold symmetric taps in both RX FIRs
- **Issue #297** (closed): Drop 40 negators/linear chains in le1m_rx_sync and narrow residual 32/44-bit arithmetic in le1m_rx_pkt
- **Issue #312** (closed): Drop Bash source extraction from synthesis profiler tests
- **Issue #309** (closed): rtl/README.md still describes the O-QPSK preamble history as 385 plain registers
- **Issue #307** (closed): Remove the redundant RX FIFO pointer walk from the host rollback bench
- **Issue #298** (closed): Add top-level integration test for LE 1M SCAN_REQ / CONNECT_IND AdvA own-address filter boundary
- **Issue #279** (closed): Drop 125-octet tbuf copy buffer and constant ACK flops in bb_tx_path by streaming oqpsk_tx from host_fifo
- **Issue #296** (closed): Replace 31-tap msum tree, drop ghp reset, balance correlator adders, and eliminate prev_vec/o_vec in oqpsk_rx_corr and oqpsk_rx_pkt
- **Issue #292** (closed): Share the RX sample driver between block replay and top-level latency benches
- **Issue #287** (closed): Share one PHY-exclusive le1m_rx_disc and le1m_rx_cordic front end across LE 1M and 802.15.4 RX in baseband_top
- **PR #290**: perf(le1m_rx): drop 614 redundant flops and the duplicate x1639 multiply in le1m_rx_pkt
- **Issue #288** (closed): Drop 614 redundant flip-flops (tb_buf, e_* shadows, crc_rx, pdu_end, a_r) and duplicate *1639 multiplier in le1m_rx_pkt
- **PR #280**: perf(oqpsk): share despreader sums and narrow timing history
- **Issue #277** (closed): Share 4-tap sums, drop negated 8..15 correlators, and collapse cv1/cv2 in oqpsk_rx_corr and oqpsk_rx_pkt
- **PR #276**: perf(le1m_rx): narrow metric widths and drop hx/metrics copies
- **Issue #275** (closed): Narrow 32-bit metric arithmetic, drop 5,947-bit hx/metrics value copies, and fold duplicate corr add/sub ALUs in le1m_rx_sync
- **PR #274**: fix(fv): share negative-control criteria between Make and checker
- **Issue #272** (closed): Share negative-control failure criteria between Make and the FV report checker
- **PR #270**: test(le1m_rx): cover access addresses with a negative pattern sum
- **Issue #265** (closed): test(le1m_rx): no bench case reaches a negative pattern_sum access address
- **PR #266**: perf(le1m_rx): narrow datapath widths and hist selects in le1m_rx_pkt
- **Issue #263** (closed): Narrow oversized 64/48/32-bit arithmetic, duplicate dk multiplier, and 32-bit hist_at selects in le1m_rx_pkt
- **PR #261**: docs(process): add Guide plan-body hand-render incident record and receipt verification harness
- **Issue #242** (closed): Guide docs-maintenance tick hand-rendered the WORK_PLAN plan-body region instead of calling render_plan_body

### 2026-12-01

- **PR #259**: chore(loom): resync installed Loom to v0.20.65

### 2026-11-30

- **PR #246**: chore(loom): resync installed Loom to v0.20.59
- **PR #256**: refactor(verification): in-process checker tests, no scratch copies
- **PR #254**: fix(verification): drop the stale "also used by verification/top" clause from the oqpsk modulate alias comment
- **PR #252**: refactor: dedupe baseband_top bench control flow onto top_env
- **PR #250**: refactor: dedupe LE 1M TX replay harness onto shared trace helpers
- **Issue #255** (closed): Drop 39 redundant subprocess spawns, copytree churn, and scratch-dir writes in verification/tests and make_requests
- **Issue #253** (closed): verification/oqpsk/cases.py:52 comment claims verification/top uses the modulate alias; after #252 it does not
- **Issue #251** (closed): Dedupe baseband_top bench helpers onto top_env, drop cross-bench oqpsk.cases import, and prune dead args
- **Issue #249** (closed): Dedupe LE 1M TX case setup, in-process trace generation, and cocotb trace compare

### 2026-11-29

- **PR #233**: fix(fv): reject a non-string error_message as a shape problem, not a traceback
- **Issue #232** (closed): check_reports.py: non-string error_message on a negative control still aborts with a traceback
- **PR #237**: refactor: share one yosys runner and filelist read list in profile.sh
- **PR #239**: test: run the tiny BER-sweep fixture in-process, drop a duplicate run
- **PR #244**: fix(loom): feed config tiers to jq on stdin to avoid MAX_ARG_STRLEN
- **Issue #236** (closed): Dedupe bounded Yosys runner and filelist loops in flow/synth/profile.sh
- **Issue #238** (closed): Drop 6 redundant subprocess spawns in test_ber_sweep.tiny and fold duplicate derived-SHA shard run
- **Issue #243** (closed): config-resolver.sh jq --argjson merge exceeds MAX_ARG_STRLEN: create-issue.sh exits 126 on this host

### 2026-11-28

- **PR #235**: refactor(sim): share the PER sweep with the fine O-QPSK receiver
- **PR #231**: refactor(fv): dedupe envelope checks and host configs, guard malformed reports
- **Issue #234** (closed): Dedupe oqpsk_sensitivity_budget.run_point_fine through per_sweep.run_point and drop dead seed computation
- **Issue #229** (closed): Dedupe verification/fv report shape/host-path checks and host config table

### 2026-11-26

- **PR #226**: test: share one default quick BER run across three sweep tests
- **Issue #225** (closed): Reuse the first quick BER run across three CLI tests

### 2026-11-24

- **PR #213**: ci(signoff): grade against the checklist bundled in the pinned klt release
- **Issue #126** (closed): Drop the vendored design-evidence-tiers.md: it is byte-identical to the pinned klt wheel's own copy

### 2026-11-23

- **PR #220**: fix: refuse non-object shard and stop_rule in merge_shards
- **PR #217**: fix: report non-object FV reports as named problems
- **PR #205**: feat(synth): record ABC-stall diagnosis and add SYNTH_MODE=minmap route
- **Issue #219** (closed): merge_shards: a non-object shard raises AttributeError instead of the documented MergeError
- **Issue #210** (closed): envelope_check: a JSON envelope that is not an object aborts the gate with a traceback instead of a named ::error
- **Issue #201** (closed): Synthesis: find a mapping route that finishes on oqpsk_rx_corr and le1m_rx_sync (bounded trials; the stall is at the generic-synth ABC step)
- **PR #216**: refactor(sim): share the last duplicate model helpers across PHYs
- **PR #215**: fix: gitignore loom-daemon account-ranking.codex state file
- **PR #212**: chore: drop dead ngspice-flow rules, reports negation from .gitignore
- **PR #209**: feat(signoff): self-retiring FV provenance exemption + host-path check in envelope gate
- **Issue #214** (closed): Dedupe the remaining un-shared helpers in sim/model/ and drop dead traces.format_record
- **Issue #211** (closed): .loom/account-ranking.codex is untracked daemon state outside the loom-managed .gitignore block: check-main-clean.sh exits 3 on a clean main
- **Issue #208** (closed): Make signoff.yml FV provenance exemption self-retiring and check for absolute host paths
- **Issue #132** (closed): .gitignore: drop dead ngspice-flow rules and the dead flow/*/reports negation

### 2026-11-22

- **PR #207**: feat(verification): klt functional-verification evidence for the bit-exact suite, cited for T1 item 5
- **Issue #202** (closed): T1 item 5a: klt functional-verification reports for the bit-exact RTL suite, cited in the manifest

### 2026-11-20

- **Issue #38** (closed): T1 item 9 (testbenches shipped): 0007 trace-replay cocotb benches (RTL vs model, bit-exact) and a testbench inventory attested with klt signoff --attest 9

### 2026-11-19

- **PR #177**: fix(top): retune LE_L_DIG_CYCLES to the group-delay-corrected air end (139 -> 74)
- **Issue #145** (closed): Decide the LE air-end reference convention: LE_L_DIG_CYCLES=139 vs measured L_dig 69-78 clk

### 2026-11-18

- **PR #195**: fix: refuse shards missing provenance fields instead of silent fallbacks
- **Issue #143** (closed): ber_sweep --merge: provenance fields fall back silently instead of refusing (prng falsy, missing-key sentinel)
- **PR #194**: test: pin worst_packet_loss in the BER row summary and its absence in the PER one
- **PR #191**: feat: conjunctive packet-loss bound on the ratified LE 1M BER row
- **Issue #192** (closed): sim: no test pins worst_packet_loss in the BER row summary — dropping it is silent
- **Issue #156** (closed): Ratified LE criteria bound BER but not packet loss after decision 0009
- **PR #190**: fix: declare channel and model sys.path entries in test_per_sweep so it collects alone
- **PR #119**: refactor(sim): one copy of the sweep CLI, stop rule, row verdict and report envelope
- **Issue #188** (closed): sim/tests/test_per_sweep.py cannot be collected alone: it inherits sys.path from a sibling test module
- **Issue #116** (closed): Dedupe the BER/PER sweep drivers: one copy of the CLI, stop rule, row verdict and report envelope
- **PR #187**: ci: add merge_group trigger to the required-check workflows
- **PR #151**: fix(sim): LE BER charges only the bits the receiver returned (decision 0009)
- **Issue #186** (closed): Merge queue: add the merge_group trigger to the required-check workflow(s)
- **Issue #133** (closed): LE 1M RX: BER is worst at ZERO carrier offset and non-monotonic in Eb/N0, which is why le1m_cfo misses 1e-3

### 2026-11-17

- **PR #185**: test: add CI workflow YAML parse-validity check to parser-test
- **PR #184**: chore(loom): resync installed Loom to v0.19.1306
- **PR #183**: docs: note definition 1's stale §3 quotation in the latency record
- **Issue #181** (closed): latency_record.md definition 1 quotes section 3's pre-0010 rationale (`L_tx + T_settle`)
- **Issue #172** (closed): No CI check validates .github/workflows/*.yml, so a broken workflow presents as a required context that never reports

### 2026-11-16

- **PR #180**: ci: fail signoff envelope-list derivation errors instead of passing silently
- **PR #176**: docs(verification): call the 15.4 lead axis a second jitter alignment, not a timing phase
- **PR #175**: chore(loom): resync installed Loom to v0.19.1302
- **PR #174**: docs: retract the subadditivity justification in the latency record
- **PR #173**: lint: tie the runbook klayout-tools pin literals to signoff.yml's pin
- **PR #170**: build: convert test-top-latency-negative to the negative_control define
- **PR #169**: ci: fail signoff job when an envelope's provenance.klt_version mismatches the installed klt
- **PR #168**: spec: replace 0010's faulty T_IFS-tolerance aside with the ratified 1 µs bound
- **PR #167**: manifests: inventory rtl_sources.py and state the item-9 listing rule
- **PR #155**: docs: scope manifests README re-attest guidance by trigger
- **PR #120**: docs: roadmap as of 2026-11-13
- **Issue #179** (closed): signoff guard: envelope-list derivation failure exits 0 (silent pass) instead of failing the step
- **Issue #178** (closed): Tighten the latency-matrix axis wording: rewrap verification/README.md:58 and drop the shared "arrival-phase" umbrella
- **Issue #171** (closed): CI does not check manifests/README.md's klayout-tools pin against signoff.yml's
- **Issue #166** (closed): Follow-on: test-top-latency-negative still hand-rolls the negative-control guard (eighth bench, not using the negative_control define)
- **Issue #165** (closed): latency_record.md: the subadditivity justification for enforcing spread(L_dig) is wrong and contradicts ratified 0010
- **Issue #164** (closed): spec: 0010's subadditivity paragraph overstates the T_IFS comparison ("outside the whole T_IFS tolerance")
- **Issue #162** (closed): 15.4 latency matrix: modulate(lead=) is not a timing-phase axis; the record says it is
- **Issue #158** (closed): item-9 inventory: verification/rtl_sources.py is tracked-tree-present but unlisted — the inventory's 'every file except README' property is broken
- **Issue #148** (closed): Committed item-10 attestation was produced by an unpinned klt dev build (0.9.2.dev1029) while CI and manifests/README.md pinned klayout-tools to the 0.8.0 release
- **Issue #136** (closed): manifests/README.md: say what to regenerate when a hygiene artifact changes (not the inventory)

### 2026-11-15

- **PR #161**: build: dedupe the seven negative-control recipes into one negative_control define
- **PR #160**: fix(manifests): regenerate item-9 attestation envelope (main signoff red since #127)
- **PR #159**: docs(manifests): record item-9 inventory scope decision for sim/ benches
- **PR #157**: test: cover every rtl_sources.py rejection path, fix --check traceback
- **PR #154**: docs(synth): document record-log scoping convention and measured footprint cost
- **PR #152**: spec: L_tx starts at the TX-command strobe, jitter column bounds spread(L_dig)
- **PR #149**: sim: measure the O-QPSK PER sensitivity budget (issue #137)
- **PR #144**: feat(verification): measure L_rx/L_tx/L_dig and spread at baseband_top vs section 3
- **PR #140**: rtl: share one rx_moving_sum between the LE 1M and O-QPSK RX chains
- **Issue #163** (closed): manifests/README.md item-9 scope record misattributes verification/rtl_sources.py to PR #141 (it was #127)
- **Issue #153** (closed): main: klt signoff CI red — item-9 attestation drifted when #127 merged (merge skew with #129)
- **Issue #147** (closed): verification/rtl_sources.py has no automated test: the one file-list parser's rejection paths are hand-run only
- **Issue #146** (closed): spec/timing-and-area.md section 3: name the L_tx reference point and the jitter column's quantity (editorial, decision 0008)
- **Issue #142** (closed): Item-9 inventory scope: sim/ reference-model and channel-model benches are not inventoried or in the attested cold start
- **Issue #137** (closed): 802.15.4 reference receiver is ~4 dB short of the ratified PER row (needs 9 dB for PER < 1 %, spec says 5 dB)
- **Issue #135** (closed): Bound the committed footprint of flow/synth records logs
- **Issue #128** (closed): Dedupe the seven negative-control recipes in the Makefile into one define
- **Issue #125** (closed): Dedupe the RX moving-sum integrator: le1m_rx_integ and oqpsk_rx_integ are one parameterized module written twice
- **Issue #122** (closed): Measure L_rx / L_tx and their spread over the shared stimulus at baseband_top, checked against spec section 3
- **PR #141**: docs: correct README maturity-ladder position and regenerate item-10 attestation
- **Issue #124** (closed): README "Current position" still says "No block RTL yet"; correct it and re-attest item 10
- **PR #138**: sim: commit the full-caps 802.15.4 PER sweep evidence and its run record
- **Issue #56** (closed): T1 item 6b: 802.15.4 CM-A source and seeded PER sweep with negative control
- **PR #134**: test(sim): commit the full LE 1M BER sweep, run as five Spot batch shards
- **Issue #55** (closed): T1 item 6a: committed full LE 1M BER sweeps (all rows, CM-A) with negative control
- **PR #129**: feat(manifests): attest T1 item 9 from the committed testbenches
- **Issue #121** (closed): T1 item 9a: testbench inventory and `klt signoff --attest 9` for the benches on main
- **PR #127**: build: derive every per-block RTL source list from rtl/baseband.f
- **Issue #118** (closed): Derive the per-block RTL source lists from rtl/baseband.f: five file lists are hand-kept in two places each

### 2026-11-14

- **PR #131**: feat(synth): timestamp profile.sh logs and record the dominant pass per leaf
- **Issue #123** (closed): Record per-pass Yosys timing for oqpsk_rx_corr and le1m_rx_sync, with and without the generic ABC pass
- **PR #115**: refactor(sim): share CM-A stages 4/6/7 between both channel models
- **Issue #114** (closed): Share the CM-A resample/noise/AGC/quantize tail between cm_a.py and cm_a_oqpsk.py (one copy of the declared channel model)

### 2026-11-12

- **PR #111**: Bump Repo Skills 0.25.10 -> 0.26.1

### 2026-11-07

- **PR #109**: Bump Repo Skills 0.25.1 -> 0.25.10

### 2026-11-06

- **PR #107**: perf(oqpsk): compute 8 correlators and negate for m+8 in oqpsk_rx_corr
- **Issue #106** (closed): oqpsk_rx_corr: compute 8 correlators and negate for m+8, bit-exact, and re-profile

### 2026-11-05

- **PR #103**: feat(synth): add bounded per-module Yosys profile and SYNTH_MODE=hier
- **Issue #101** (closed): Add a hierarchical synthesis mode and record per-module Yosys cost to shrink #72

### 2026-11-01

- **PR #98**: Bump Repo Skills 0.24.7 -> 0.25.1

### 2026-10-31

- **PR #96**: feat(sim): 802.15.4 CM-A source and seeded PER sweep

### 2026-10-28

- **PR #93**: feat(sim): shard the LE 1M BER sweep by row and add a validating merge
- **Issue #92** (closed): BER sweep: shard-ready harness and merge step for Spot runs (#55)
- **PR #90**: feat(host): drop address-filter-rejected RX packets via FIFO rollback
- **Issue #73** (closed): Spec decision: RX packets rejected by the address filter cannot be dropped from the FIFO

### 2026-10-27

- **PR #88**: refactor: share vector materialisation and noise-only stimulus across the RX case modules
- **Issue #87** (closed): Dedupe write_vectors and noise-only stimulus across LE 1M and O-QPSK cases.py
- **PR #86**: refactor: share the cocotb build/run/verdict sequence across verification runners
- **Issue #85** (closed): Simplify: share cocotb runner boilerplate across verification run_*.py
- **PR #84**: refactor: share the cocotb RX stimulus driver between LE 1M and O-QPSK benches
- **Issue #80** (closed): Dedupe the cocotb RX Harness shared by LE 1M and O-QPSK replay testbenches
- **PR #79**: refactor: share the ideal O-QPSK modulator via sim/model/oqpsk_tx
- **Issue #77** (closed): Dedupe the ideal-modulator stimulus generator shared by O-QPSK model tests and RTL replay
- **PR #78**: refactor: share cocotb trace compare and RX load_case in traces.py
- **Issue #71** (closed): Dedupe cocotb trace compare across replay testbenches
- **PR #74**: feat(top): baseband_top integration, glue and top-level bench
- **PR #68**: ci: run LE 1M TX replay and negative control in flow.yml
- **Issue #67** (closed): ci: run test-le1m-tx and its negative control in flow.yml
- **PR #66**: feat: 802.15.4 O-QPSK TX and RX RTL with bit-exact trace replay
- **Issue #54** (closed): T1 item 1c: 802.15.4 O-QPSK TX/RX RTL (spread, shape, despread, SFD, FCS) bit-exact with the model
- **PR #63**: feat(rtl): add APB host interface with FIFOs, interrupts and timestamps
- **Issue #50** (closed): T1 item 1d: host interface RTL (APB4 register map, TX/RX FIFOs, descriptor FIFO, interrupts, timestamp)
- **PR #64**: feat(rtl): bit-exact LE 1M TX path with cocotb trace replay
- **Issue #48** (closed): T1 item 1a: LE 1M TX RTL (whitening, CRC-24, framing, Gaussian shaping to tx_dev) bit-exact with le1m_tx.py
- **PR #62**: docs: refresh README status, add reproduce section, attest repo hygiene
- **Issue #46** (closed): T1 item 10 (repo hygiene): README status, reproduction steps for every result, hygiene inventory attested with klt signoff --attest 10
- **PR #61**: feat(rtl): LE 1M RX path bit-exact with the integer reference receiver
- **Issue #53** (closed): T1 item 1b: LE 1M RX RTL (non-coherent demod, AA correlation, de-whitening, CRC-24 check) bit-exact with le1m_rx.py
- **PR #59**: feat(sim): integer 802.15.4 O-QPSK TX/RX reference models and golden traces
- **Issue #49** (closed): sim: fixed-point 802.15.4 O-QPSK TX/RX reference model, golden traces and loopback tests
- **PR #58**: feat(mac): add lower-MAC timers, trigger, auto-ACK and address filters
- **Issue #51** (closed): T1 item 1e: hardware timers (T_IFS, 15.4 turnaround/ACK-wait), timed trigger, auto-ACK and address filtering RTL

