# Icarus intermodpath insertion on a bit-select-driven output (issue #44 pilot)

```sh
iverilog -g2012 -gspecify -ginterconnect -s top -o a.vvp repro.v cells.v && vvp -n a.vvp
```

Add one of the defines below to the compile command to run a variant.

| build | net between the two cells | result |
|-------|---------------------------|--------|
| (none) | `wire [3:0] ev;`, driver `.Y(ev[3])`, load `.B1(ev[3])` | `VPI error: Could not insert intermodpath!` then `SDF ERROR: repro.sdf:11: Could not find intermodpath!` |
| `-DSCALAR` | a scalar wire | annotated |
| `-DW00` | `wire [0:0] ev;` | annotated |
| `-DSECOND` | `wire [3:0] ev;` with `ev[0]` driven by a second cell | annotated |

`repro.sdf` holds the one entry that fails in the routed `baseband_top`:
`(INTERCONNECT u_host\/_6_.Y u_host\/u_irq\/_093_.B1 (0.008:0.008:0.008) (0.008:0.008:0.008))`,
a `sky130_fd_sc_hd__nand3_1` output that is the only driver of a bit of a
four-bit vector and feeds one `sky130_fd_sc_hd__a21o_2` input. The cell models
here are three behavioural gates with specify blocks, so the reproducer needs
no PDK. Measured with Icarus Verilog 13.0 (stable).

The full routed design holds 162 other one-load, non-zero-delay interconnects
whose source drives the only driven bit of a multi-bit vector, and they
annotate without the diagnostic, so the shape above is one that is sufficient
for the failure, not yet the condition that is necessary for it.
