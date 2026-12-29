// Negative control for the 16 MHz TX cadence check (decision 0013, check 3):
// put the 4-clock LE 1M divider back into a 16 MHz build. The tx_dev words are
// unchanged; only their spacing is wrong, so the cadence assertion must fail.
module cadence_negative;
    defparam baseband_top.u_txp.u_le.SAMPLE_CLKS = 2'd0;
endmodule
