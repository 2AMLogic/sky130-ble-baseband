"""The clock configuration the verification/top benches run at (decision 0013).

`TOP_CLK_MHZ` is 32 (the target, the default) or 16 (the clock fallback). The
RTL is built at its default parameters at 32 MHz and with `CLK_MHZ`,
`LE_L_DIG_CYCLES` and `OQ_L_DIG_CYCLES` overridden at 16 MHz; the values are
declared here once, for the runners and for the benches' own check of what was
elaborated. `TOP_LE_L_DIG_CYCLES` / `TOP_OQ_L_DIG_CYCLES` override them for a
calibration run. Standard library only.

`TOP_ELAB_DEFAULT=1` (negative control) builds the default top while the bench
expects the 16 MHz configuration.
"""

import os

# Shared by the live top runner and the functional-verification checker.
TOP_NEGATIVE_CRITERIA = ("TOP_NEGATIVE", r"^injected expectation: ", 10)

CLK_MHZ = int(os.environ.get("TOP_CLK_MHZ", "32"))

# clk per 8 Msps sample slot: the RX strobe grid and the TX word cadence
SAMPLE_CLKS = {32: 4, 16: 2}[CLK_MHZ]

# The 16 MHz fire-early compensation (decision 0010: L_rx + L_tx), derived from
# `make test-fallback-16mhz` (verification/top/latency_record.md). The 15.4 value
# is below the measured L_dig minimum (44) so no ACK starts before 192 us.
FALLBACK_L_DIG = {"LE_L_DIG_CYCLES": 62, "OQ_L_DIG_CYCLES": 42}


def expected_parameters():
    """The parameters the top must have been elaborated with; {} at 32 MHz."""
    if CLK_MHZ == 32:
        return {}
    return {"CLK_MHZ": CLK_MHZ,
            **{k: int(os.environ.get(f"TOP_{k}", v)) for k, v in FALLBACK_L_DIG.items()}}


def build_parameters():
    """What the runner passes to the simulator at elaboration."""
    return {} if os.environ.get("TOP_ELAB_DEFAULT") == "1" else expected_parameters()
