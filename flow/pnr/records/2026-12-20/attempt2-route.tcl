read_db /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_cts.odb
read_liberty /home/ubuntu/.ciel/ciel/sky130/versions/f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
set_dont_use {sky130_fd_sc_hd__lpflow_*}
set_dont_use {sky130_fd_sc_hd__probe*}
set_cmd_units -time ns -capacitance pF
create_clock -name clk -period 31.25 [get_ports clk]
set_routing_layers -signal met2-met5
global_route -verbose -congestion_report_file /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_route_congestion.rpt
file delete -force /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_route_pass_0_drc.rpt /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_route_pass_0_maze.log
utl::push_metrics_stage "route_pass:0__{}"
detailed_route -output_drc /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_route_pass_0_drc.rpt -output_maze /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_route_pass_0_maze.log -or_seed 1
utl::pop_metrics_stage
repair_antennas sky130_fd_sc_hd__diode_2
file delete -force /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_route_drc.rpt /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_route_maze.log
detailed_route -output_drc /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_route_drc.rpt -output_maze /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_route_maze.log -or_seed 1
puts "===KLT_ANTENNA_VIOLATIONS_BEGIN==="
check_antennas
puts "===KLT_ANTENNA_VIOLATIONS_END==="
puts "===KLT_ROUTING_COMPLETENESS_BEGIN==="
set klt_block [ord::get_db_block]
set klt_total 0
set klt_unrouted 0
foreach klt_net [$klt_block getNets] {
  if {[$klt_net getSigType] ne "SIGNAL"} continue
  set klt_pins [expr {[llength [$klt_net getITerms]] + [llength [$klt_net getBTerms]]}]
  if {$klt_pins < 2} continue
  incr klt_total
  if {[$klt_net getWire] eq "NULL"} { incr klt_unrouted }
}
puts "KLT_ROUTING_COMPLETENESS signal_nets=$klt_total unrouted=$klt_unrouted"
puts "===KLT_ROUTING_COMPLETENESS_END==="
filler_placement {sky130_fd_sc_hd__fill_1 sky130_fd_sc_hd__fill_2 sky130_fd_sc_hd__fill_4 sky130_fd_sc_hd__fill_8}
global_connect
estimate_parasitics -global_routing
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
write_def /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top.def
write_verilog /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top.v -remove_cells {sky130_fd_sc_hd__tapvpwrvgnd_1 sky130_fd_sc_hd__fill_1 sky130_fd_sc_hd__fill_2 sky130_fd_sc_hd__fill_4 sky130_fd_sc_hd__fill_8}
write_db /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_route.odb
