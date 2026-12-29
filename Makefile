# Single entry point for the verification / lint / synthesis flow.
#   make            -> all: check-tools, test, test-negative, test-le1m-rx, test-le1m-rx-negative, lint, synth,
#                      model-test, parser-test, test-le1m-tx, test-le1m-tx-negative, test-oqpsk, test-oqpsk-negative,
#                      test-top, test-top-negative, test-top-latency, test-top-latency-negative
#                      (test/test-negative/lint include the rtl/host and rtl/mac benches)
# `make synth` produces flow/synth/baseband_top_netlist.v.
# `make synth-check` regenerates it and checks the artifact-store digest.
# Cold start: see verification/README.md. ALLOW_TOOL_DRIFT=1 downgrades tool
# version mismatches to warnings (CI only; local runs must match the pins).

include flow/versions.mk

BUILD    := flow/build/model
TOP      := flow/build/top
SYNTH_BUILD := flow/build/synth
NETLIST  := flow/synth/baseband_top_netlist.v
LIBREC   := flow/synth/liberty_record.txt
RTL_LIST := rtl/baseband.f
# Per-block source lists are sections of $(RTL_LIST), read by the one parser the
# Python benches also use. $(FLISTS)/<block>.f is a generated `verilator -f`
# file list: never hand-edit one, and never hand-keep a second copy of a block's
# files here (issue #118).
RTL_SOURCES := verification/rtl_sources.py
FLISTS   := flow/build/filelists
LE1M_TX_BUILD := flow/build/le1m_tx
LE1M_RX  := flow/build/le1m_rx
OQPSK    := flow/build/oqpsk
VENV     := .venv
PYTHON   ?= $(VENV)/bin/python
CIEL_HOME?= $(HOME)/.ciel
PDK_ROOT ?= $(CIEL_HOME)/ciel/$(PDK_FAMILY)/versions/$(PDK_REV)
LIB_FILE := $(PDK_ROOT)/$(PDK_VARIANT)/libs.ref/$(STD_CELL_LIB)/lib/$(STD_CELL_LIB)__$(LIB_CORNER).lib

.PHONY: test-fallback-16mhz test-fallback-16mhz-negative all venv check-synth-tool check-verif-tools check-tools check-pdk check-rtl-list check-tool-pins fv-requests fv-requests-check fv-reports fv-check fv-post-layout-inputs fv-post-layout-sdf fv-post-layout-run fv-post-layout-pilot fv-post-layout-record fv-post-layout-check sta sta-estimate sta-record sta-check test test-negative lint synth clean model-test parser-test host-test host-test-negative host-lint test-le1m-rx test-le1m-rx-negative test-le1m-tx test-le1m-tx-negative test-oqpsk test-oqpsk-negative test-top test-top-negative test-top-latency test-top-latency-negative synth-check mac-test mac-test-negative mac-lint

all: check-tools test test-negative test-le1m-rx test-le1m-rx-negative lint synth model-test parser-test test-le1m-tx test-le1m-tx-negative test-oqpsk test-oqpsk-negative test-top test-top-negative test-top-latency test-top-latency-negative

venv:
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -r requirements.txt

# need_tool <exe> <expected version prefix> <version command>
define need_tool
@command -v $(1) >/dev/null || { echo "ERROR: required tool '$(1)' not found on PATH"; exit 1; }
@v="$$($(3) 2>&1 | grep -o -m1 '$(2)[0-9.]*' | head -1)"; \
 case "$$v" in $(2)*) ;; *) echo "$(if $(ALLOW_TOOL_DRIFT),WARNING,ERROR): $(1) version mismatch: want $(2)*, got '$$v' (pins: flow/versions.mk)"; $(if $(ALLOW_TOOL_DRIFT),true,exit 1);; esac
endef

# negative_control <build dir> <perturb env assignment> <runner> <log path> \
#   <right-reason grep pattern> <min count> <error label> <pass why> <ok label> <ok why>
# The single copy of the guard every negative-control target runs: the bench
# must FAIL under its perturb env var, and for the stated right reason (at
# least <min count> matching log lines). <pattern> and <min count> are shell
# expressions (quoted literals or expansions from fv_negative_control); a comma
# would split the $(call) argument list.
define negative_control
mkdir -p $(1); \
if $(2) $(3) >$(4) 2>&1; then \
  echo "ERROR: $(7) negative control passed; $(8)"; exit 1; \
else \
  pat=$(5); min=$(6); \
  n=$$(grep -c -- "$$pat" $(4) || true); \
  if [ "$$min" -gt 1 ]; then \
    [ -n "$$n" ] && [ "$$n" -ge "$$min" ] || { echo "ERROR: $(7) negative control failed for the wrong reason ($$n $$pat reports of $$min); see $(4)"; exit 1; }; \
  else \
    [ -n "$$n" ] && [ "$$n" -ge 1 ] || { echo "ERROR: $(7) negative control failed for the wrong reason; see $(4)"; exit 1; }; \
  fi; \
  echo "$(9) negative control OK ($(10))"; fi
endef

# fv_negative_control <build dir> <perturb env assignment> <runner> <log path> \
#   <suite negative group> <error label> <pass why> <ok label> <ok why>
# Reads the right-reason pattern and minimum match count from verification/fv/suite.py
# so the live Make targets and check_reports.py enforce one declaration.
define fv_negative_control
spec=$$($(PYTHON) $(FV)/suite.py --negative-criteria $(5)) || exit 1; \
$(call negative_control,$(1),$(2),$(3),$(4),"$${spec#* }","$${spec%% *}",$(6),$(7),$(8),$(9))
endef

check-synth-tool:
	$(call need_tool,yosys,$(YOSYS_VERSION),yosys -V)

# The simulator-side preflight every standalone RTL test, lint and
# functional-replay target runs first (issue #365): check-tools minus the
# Yosys probe, which only synthesis needs. ALLOW_TOOL_DRIFT=1 downgrades a
# version mismatch, never a missing executable.
check-verif-tools:
	$(call need_tool,iverilog,$(ICARUS_VERSION),iverilog -V)
	$(call need_tool,verilator,$(VERILATOR_VERSION),verilator --version)
	@test -x $(PYTHON) || { echo "ERROR: $(PYTHON) missing; run 'make venv'"; exit 1; }
	@$(PYTHON) -c 'import cocotb; assert cocotb.__version__=="$(shell sed -n 's/^cocotb==//p' requirements.txt)", cocotb.__version__' \
	  || { echo "ERROR: cocotb version mismatch (pin: requirements.txt)"; exit 1; }
	@command -v openroad >/dev/null && echo "openroad: $$(openroad -version | head -1) (pin for later P&R: $(OPENROAD_VERSION))" \
	  || echo "note: openroad not on PATH (only needed for later P&R; pin $(OPENROAD_VERSION))"

# The full preflight (`make all`): the synthesis tool pin plus check-verif-tools.
check-tools: check-synth-tool check-verif-tools
check-pdk:
	@test -f "$(LIB_FILE)" || { echo "ERROR: pinned PDK $(PDK_REV) liberty not found: $(LIB_FILE)"; \
	  echo "Fetch it: pip install ciel && ciel enable --pdk-family $(PDK_FAMILY) $(PDK_REV)"; exit 1; }

test: check-verif-tools host-test
	$(MAKE) mac-test

# The tests must FAIL when an expectation is wrong; invert the exit status.
test-negative: check-verif-tools host-test-negative
	$(MAKE) mac-test-negative

# LE 1M RX RTL: shared stimulus replayed through cocotb + Icarus, compared with
# sim/model/le1m_rx.py by sample index (decision 0007). Vectors are regenerated
# from the case table in verification/le1m_rx/cases.py.
test-le1m-rx: check-verif-tools
	$(PYTHON) verification/le1m_rx/run_le1m_rx.py $(CURDIR)/$(LE1M_RX)/sim

# A perturbed expectation must be rejected, and for the right reason: the
# mismatch report carries `expected=`.
test-le1m-rx-negative: check-verif-tools
	@$(call fv_negative_control,$(LE1M_RX),LE1M_RX_NEGATIVE=1,$(PYTHON) verification/le1m_rx/run_le1m_rx.py $(CURDIR)/$(LE1M_RX)/sim_neg nominal_noiseless,$(LE1M_RX)/negative.log,le1m_rx,le1m_rx,the replay does not detect a broken expectation,le1m_rx,perturbed expectation was rejected)

# 802.15.4 O-QPSK RTL (rtl/oqpsk): TX words and RX trace taps replayed through
# cocotb + Icarus against sim/model/oqpsk_{tx,rx}.py by sample index (decision
# 0007), including the committed golden traces. The RX top shares four LE 1M RX
# stages (the channel FIR, discriminator, CORDIC and moving sum); the
# `# block: oqpsk_rx` section of rtl/baseband.f names them.
test-oqpsk: check-verif-tools
	$(PYTHON) verification/oqpsk/run_oqpsk.py $(CURDIR)/$(OQPSK)/sim

# A perturbed expectation must be rejected by each half, and for the right
# reason: the mismatch report carries `expected=`.
test-oqpsk-negative: check-verif-tools
	@for half in "tx payload3" "rx psdu1_no_fcs"; do set -- $$half; \
	  $(call fv_negative_control,$(OQPSK),OQPSK_NEGATIVE=1,$(PYTHON) verification/oqpsk/run_oqpsk.py $(CURDIR)/$(OQPSK)/sim_neg_$$1 $$1 $$2,$(OQPSK)/negative_$$1.log,oqpsk_$$1,oqpsk $$1,the replay does not detect a broken expectation,oqpsk $$1,perturbed expectation was rejected); \
	done

# A .v on disk that $(RTL_LIST) does not declare would be linted by nothing
# and synthesised into nothing; a declared path that is missing breaks both.
check-rtl-list:
	@python3 $(RTL_SOURCES) --check

# The klayout-tools pin literals in the re-attest runbook (manifests/README.md)
# must match the version .github/workflows/signoff.yml installs; a drifting
# runbook documents the wrong build (issue #171, cost recorded in #148).
check-tool-pins:
	@python3 verification/tool_pins.py --check

# klt functional-verification evidence for T1 item 5's functional half
# (issue #202): requests generated from rtl/baseband.f, reports + negative
# controls committed under manifests/reports/fv. Pure-Python checks, so lint
# can carry them; fv-reports is the (slow, simulator-backed) regeneration.
FV := verification/fv
FV_REQUESTS := manifests/requests/fv
POST_LAYOUT_REQUESTS := manifests/requests/post-layout
POST_LAYOUT_PILOT ?= top_le1m_tx
POST_LAYOUT_PILOT_BUDGET ?= 3600

fv-requests:
	@$(PYTHON) $(FV)/make_requests.py --out $(FV_REQUESTS)

fv-requests-check:
	@$(PYTHON) $(FV)/make_requests.py --check

fv-reports: check-verif-tools fv-requests
	@$(FV)/run_suite.sh

fv-check:
	@$(PYTHON) $(FV)/check_reports.py

# T1 item 7: the integrated top bench re-run on the item-2 routed gate-level
# netlist with the SDF exported from the routed database back-annotated
# (issue #44). inputs, sdf and run need the pinned OpenROAD, the PDK and the
# artifact broker; record publishes the reports, the record and the item-7
# citation; check is pure Python and refuses an unannotated, failed, skipped,
# stale or wrongly-bound piece of evidence. It joins lint and the signoff job
# with the evidence itself (manifests/README.md, "Post-layout functional
# verification"); until then the record under flow/pnr/records is the status.
fv-post-layout-inputs:
	@$(FV)/run_post_layout.sh inputs

fv-post-layout-sdf:
	@$(FV)/run_post_layout.sh sdf

fv-post-layout-run: fv-requests
	@$(FV)/run_post_layout.sh run

fv-post-layout-pilot: fv-requests
	@$(FV)/run_post_layout.sh pilot $(POST_LAYOUT_REQUESTS)/$(POST_LAYOUT_PILOT).json $(POST_LAYOUT_PILOT_BUDGET)

fv-post-layout-record:
	@$(FV)/run_post_layout.sh record

fv-post-layout-check:
	@python3 $(FV)/check_post_layout.py

$(FLISTS)/%.f: $(RTL_LIST) $(RTL_SOURCES)
	python3 $(RTL_SOURCES) --out $@ $*

# T1 item 5, timing half: standalone multi-corner STA on the routed top
# (flow/sta) at the six Used corners and the section-2 constraints. `sta` is
# the signoff run on the routed DEF and `sta-estimate` the netlist estimate on
# the as-built netlist; both fetch their artifact through the artifact broker
# and need the pinned OpenROAD. `sta-record STEM=routed|estimate` publishes a
# completed run as item-5 evidence. sta-check is pure Python (no klt, no PDK)
# and runs in lint; the signoff CI job runs it too.
sta:
	flow/sta/run.sh sta

sta-estimate:
	flow/sta/run.sh estimate

sta-record:
	flow/sta/run.sh record "$(STEM)"

sta-check:
	@flow/sta/run.sh check

LINT_BLOCKS := le1m_tx le1m_rx oqpsk_tx oqpsk_rx

lint: check-verif-tools check-rtl-list check-tool-pins fv-requests-check fv-check sta-check host-lint $(addprefix $(FLISTS)/,$(addsuffix .f,$(LINT_BLOCKS)))
	verilator --lint-only -Wall --top-module baseband_top -f $(RTL_LIST)
	verilator --lint-only -Wall --top-module le1m_tx -f $(FLISTS)/le1m_tx.f
	verilator --lint-only -Wall --top-module le1m_rx -f $(FLISTS)/le1m_rx.f
	verilator --lint-only -Wall --top-module oqpsk_tx -f $(FLISTS)/oqpsk_tx.f
	verilator --lint-only -Wall --top-module oqpsk_rx -f $(FLISTS)/oqpsk_rx.f
	$(MAKE) mac-lint

# Keep ABC's readline command echo on one line even under a long TMPDIR.
# With TERM=dumb the pinned Yosys otherwise waits forever for that echo.
define run_synth
mkdir -p $(1)
SYNTH_TOP=baseband_top SYNTH_LIST=$(RTL_LIST) SYNTH_LIB=$(LIB_FILE) SYNTH_OUT=$(1) SYNTH_NETLIST=$(2) \
  COLUMNS=1000 yosys -q -l $(1)/yosys.log -c flow/synth/synth.tcl
@{ echo "pdk_rev: $(PDK_REV)"; echo "liberty: $(STD_CELL_LIB)__$(LIB_CORNER).lib"; echo "corner: $(LIB_CORNER)"; \
   echo "liberty_sha256: $$(sha256sum "$(LIB_FILE)" | cut -d' ' -f1)"; echo "yosys: $$(yosys -V)"; } > $(3)
@grep -q sky130_fd_sc_hd $(2) || { echo "ERROR: netlist has no sky130_fd_sc_hd cells"; exit 1; }
endef

synth: check-synth-tool check-pdk
	$(call run_synth,$(SYNTH_BUILD),$(NETLIST),$(LIBREC))
	@echo "synth OK: $(NETLIST), $(LIBREC); reports in $(SYNTH_BUILD)/"

synth-check: check-synth-tool check-pdk
	$(call run_synth,$(SYNTH_BUILD)/fresh,$(SYNTH_BUILD)/fresh/netlist.v,$(SYNTH_BUILD)/fresh/liberty_record.txt)
	@python3 flow/synth/check_artifact.py flow/synth/netlist-artifact.json $(SYNTH_BUILD)/fresh/netlist.v
	@if test -e "$(NETLIST)"; then cmp "$(NETLIST)" $(SYNTH_BUILD)/fresh/netlist.v; fi
	@cmp $(LIBREC) $(SYNTH_BUILD)/fresh/liberty_record.txt
	@echo "synth-check OK: reproduced the stored netlist and liberty record"

# Integration bench (verification/top): baseband_top with every sub-block, APB in,
# samples / tx words at the front-end pins.
test-top: check-verif-tools
	$(PYTHON) verification/top/run_top.py $(CURDIR)/$(TOP)/sim

# Each test perturbs one expected value; the run must fail with `expected=`.
test-top-negative: check-verif-tools
	@mkdir -p $(TOP)
	@$(PYTHON) verification/top/run_top.py $(CURDIR)/$(TOP)/sim_neg --check-negative >$(TOP)/negative.log 2>&1 || { tail -20 $(TOP)/negative.log; exit 1; }
	@tail -1 $(TOP)/negative.log

# The 16 MHz clock fallback (decision 0013): the LE 1M TX replay on the 2-clock
# grid, then the integrated-top and latency benches with the top elaborated at
# CLK_MHZ=16 and the L_DIG values of verification/top/top_config.py, a 62.5 ns
# clock and one rx_valid per two clocks. RTL simulation only; fallback timing
# closure (route, SPEF, STA) is not shown by these.
FB := flow/build/fallback16
FB_TOP := TOP_CLK_MHZ=16 $(PYTHON) verification/top/run_top.py
FB_LAT := TOP_CLK_MHZ=16 $(PYTHON) verification/top/run_latency.py

test-fallback-16mhz: check-verif-tools
	LE1M_TX_SAMPLE_CLKS=2 $(PYTHON) verification/le1m_tx/run_le1m_tx.py $(CURDIR)/$(FB)/le1m_tx
	$(FB_TOP) $(CURDIR)/$(FB)/top
	$(FB_LAT) $(CURDIR)/$(FB)/latency

# Each must fail for its stated reason: a perturbed expectation (LE TX replay,
# top, latency), the old 4-clock LE divider (cadence, words intact), and the
# default elaboration under the fallback bench (configuration).
test-fallback-16mhz-negative: check-verif-tools
	@$(call fv_negative_control,$(FB),LE1M_TX_NEGATIVE=1 LE1M_TX_SAMPLE_CLKS=2,$(PYTHON) verification/le1m_tx/run_le1m_tx.py $(CURDIR)/$(FB)/le1m_tx_neg,$(FB)/le1m_tx_negative.log,le1m_tx,16 MHz LE 1M TX,the replay does not detect a wrong expected word,16 MHz le1m_tx,corrupted txdev record was rejected)
	@env -u PYTEST_CURRENT_TEST $(FB_TOP) $(CURDIR)/$(FB)/top_neg --check-negative >$(FB)/top_negative.log 2>&1 || { tail -20 $(FB)/top_negative.log; exit 1; }
	@tail -1 $(FB)/top_negative.log
	@$(call fv_negative_control,$(FB),LATENCY_NEGATIVE=1,$(FB_LAT) $(CURDIR)/$(FB)/latency_neg latency_le1m,$(FB)/latency_negative.log,top_latency,16 MHz top-latency,the bench does not detect an exceeded bound,16 MHz top-latency,tightened bound was rejected)
	@$(call negative_control,$(FB),TOP_CADENCE_NEGATIVE=1,$(FB_TOP) $(CURDIR)/$(FB)/cadence_neg top_le1m_tx top_le1m_response,$(FB)/cadence_negative.log,'tx_valid spacing (clk): got=.4. expected=.2.',2,16 MHz cadence,the cadence check does not detect the 4-clock LE divider,16 MHz cadence,4-clock LE divider was rejected)
	@$(call negative_control,$(FB),TOP_ELAB_DEFAULT=1,$(FB_TOP) $(CURDIR)/$(FB)/elab_neg top_le1m_tx,$(FB)/elab_negative.log,'configuration CLK_MHZ: got=32 expected=16',1,16 MHz configuration,the bench accepts the default elaboration,16 MHz configuration,default elaboration was rejected)

# Latency bench (issue #122): L_rx / L_tx / L_dig and their spread over the
# shared stimulus at baseband_top, checked against the timing-and-area
# section 3 bounds at 32 MHz. Writes <build dir>/latency.json; the committed
# evidence is verification/top/latency_record.md.
test-top-latency: check-verif-tools
	$(PYTHON) verification/top/run_latency.py $(CURDIR)/$(TOP)/latency

# A tightened bound (LE L_dig below the measured minimum) must FAIL, and for
# the right reason: the bound report carries `expected=`. The negative run
# executes the LE test only (the tightened bound lives there).
test-top-latency-negative: check-verif-tools
	@$(call fv_negative_control,$(TOP),LATENCY_NEGATIVE=1,$(PYTHON) verification/top/run_latency.py $(CURDIR)/$(TOP)/latency_neg latency_le1m,$(TOP)/latency_negative.log,top_latency,top-latency,the bench does not detect an exceeded bound,top-latency,tightened bound was rejected)

# Host interface (rtl/host/): APB registers, FIFOs, interrupts, timestamps.
HOST_BUILD := flow/build/host

host-test: check-verif-tools
	$(PYTHON) verification/host/run_host.py $(CURDIR)/$(HOST_BUILD)/sim

# A broken expectation (W1C on a disabled INT_STATUS bit) must FAIL the bench.
host-test-negative: check-verif-tools
	@$(call fv_negative_control,$(HOST_BUILD),HOST_NEGATIVE=1,$(PYTHON) verification/host/run_host.py $(CURDIR)/$(HOST_BUILD)/sim_neg,$(HOST_BUILD)/negative.log,host,host,the test does not detect a broken expectation,host,broken expectation was rejected)

host-lint: check-verif-tools $(FLISTS)/host.f
	verilator --lint-only -Wall --top-module host_top -f $(FLISTS)/host.f

clean:
	rm -rf flow/build

# Reference-model tests plus the CRC negative control. Pure Python: no
# simulator, so no check-tools. The positive suite is sim-test's (its one
# definition, so `make sim-test model-test` runs it once); the CRC negative
# control must FAIL the CRC known-answer test.
model-test: sim-test
	@mkdir -p $(BUILD)
	@$(call negative_control,$(BUILD),CRC_NEGATIVE=1,$(PYTHON) -m pytest -q sim/tests -k crc24_kat,$(BUILD)/model_negative.log,'crc24 KAT mismatch',1,model,the CRC known-answer test does not detect a flipped init,model,flipped CRC init was rejected)

# The file-list parser's own tests (verification/tests, issue #147) plus the
# CI workflow YAML parse-validity check (issue #172). Pure Python: no
# simulator and no PDK, so no check-tools. The parser gates check-rtl-list
# and every generated per-block list, so a regression here fails in the same
# CI job (flow) as the lint it would break.
parser-test:
	$(PYTHON) -m pytest -q verification/tests

# sim/: CM-A channels, integer LE 1M and 802.15.4 receivers, BER and PER sweeps (needs numpy, pytest from `make venv`)
.PHONY: sim-test sim-quick

sim-test:
	$(PYTHON) -m pytest -q sim/tests

sim-quick:
	$(PYTHON) sim/sweep/ber_sweep.py --quick --out $(CURDIR)/flow/build/sim/ber.json
	$(PYTHON) sim/sweep/per_sweep.py --quick --out $(CURDIR)/flow/build/sim/per.json

# LE 1M TX RTL: cocotb replay of the model's traces (golden + generated packets),
# bit-exact per decision 0007. The negative control corrupts one expected txdev
# record, so the replay must FAIL with a `first mismatch ... expected=` report.
test-le1m-tx: check-verif-tools
	$(PYTHON) verification/le1m_tx/run_le1m_tx.py $(CURDIR)/$(LE1M_TX_BUILD)/sim

test-le1m-tx-negative: check-verif-tools
	@$(call fv_negative_control,$(LE1M_TX_BUILD),LE1M_TX_NEGATIVE=1,$(PYTHON) verification/le1m_tx/run_le1m_tx.py $(CURDIR)/$(LE1M_TX_BUILD)/sim_neg,$(LE1M_TX_BUILD)/negative.log,le1m_tx,LE 1M TX,the replay does not detect a wrong expected word,le1m_tx,corrupted txdev record was rejected)

# rtl/mac/: lower-MAC timers, trigger, auto-ACK, address filters (issue #51).
# Cycle-count benches at the 32 MHz target counts and the 16 MHz fallback counts.
MAC_BUILD := flow/build/mac

mac-test: check-verif-tools
	@mkdir -p $(MAC_BUILD)
	@for mhz in 32 16; do \
	  PYTHONPATH=verification/mac $(PYTHON) verification/mac/run_mac.py $(CURDIR)/$(MAC_BUILD)/sim $$mhz >$(MAC_BUILD)/mac$$mhz.log 2>&1 \
	    || { grep -E 'FAIL|Error|failed' $(MAC_BUILD)/mac$$mhz.log | tail -20; echo "ERROR: mac benches failed at $$mhz MHz; see $(MAC_BUILD)/mac$$mhz.log"; exit 1; }; \
	  grep -E '^(cocotb mac @|MEASURED)' $(MAC_BUILD)/mac$$mhz.log; \
	done

# Same benches with wrong cycle-budget expectations (MAC_NEGATIVE=1); must fail.
mac-test-negative: check-verif-tools
	@$(call fv_negative_control,$(MAC_BUILD),MAC_NEGATIVE=1,PYTHONPATH=verification/mac $(PYTHON) verification/mac/run_mac.py $(CURDIR)/$(MAC_BUILD)/sim_neg 32,$(MAC_BUILD)/negative.log,mac,mac,the cycle-budget tests do not detect a wrong expectation,mac,wrong cycle budgets were rejected)

mac-lint: check-verif-tools $(FLISTS)/mac.f
	@mods=$$(python3 $(RTL_SOURCES) --modules mac) || exit 1; \
	 for m in $$mods; do verilator --lint-only -Wall --top-module $$m -f $(FLISTS)/mac.f || exit 1; done; \
	 echo "mac lint OK"
