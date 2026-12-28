read_db /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_place.odb
read_liberty /home/ubuntu/.ciel/ciel/sky130/versions/f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
set_dont_use {sky130_fd_sc_hd__lpflow_*}
set_dont_use {sky130_fd_sc_hd__probe*}
set_cmd_units -time ns -capacitance pF
create_clock -name clk -period 31.25 [get_ports clk]
set_wire_rc -layer met2
estimate_parasitics -placement
set _klt_cts_seq_sinks [llength [all_registers -clock [get_clocks {clk}]]]
if {$_klt_cts_seq_sinks > 0} {
clock_tree_synthesis -root_buf sky130_fd_sc_hd__buf_4 -buf_list sky130_fd_sc_hd__buf_4 -sink_clustering_enable -obstruction_aware
estimate_parasitics -placement
repair_timing -hold
} else {
puts "klt place-and-route: clock clk has no sequential (registered) fanout -- skipping clock_tree_synthesis (see issue #1506)"
}
detailed_placement
write_def /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top.cts.def
report_worst_slack_metric -setup
report_tns_metric -setup
report_worst_slack_metric -hold
report_design_area_metrics
report_fmax_metric
report_power_metric
report_clock_skew_metric -setup
puts "===KLT_SETUP_VIOLATIONS_BEGIN==="
report_check_types -max_delay -recovery -clock_gating_setup -violators -format end
puts "===KLT_SETUP_VIOLATIONS_END==="
puts "===KLT_HOLD_VIOLATIONS_BEGIN==="
report_check_types -min_delay -removal -clock_gating_hold -violators -format end
puts "===KLT_HOLD_VIOLATIONS_END==="
write_db /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_cts.odb
