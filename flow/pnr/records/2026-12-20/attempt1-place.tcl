read_db /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_floorplan.odb
read_liberty /home/ubuntu/.ciel/ciel/sky130/versions/f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
set_dont_use {sky130_fd_sc_hd__lpflow_*}
set_dont_use {sky130_fd_sc_hd__probe*}
set_cmd_units -time ns -capacitance pF
create_clock -name clk -period 31.25 [get_ports clk]
place_pins -hor_layers met3 -ver_layers met2
set_wire_rc -layer met2
global_placement -density 0.6 -routability_driven -timing_driven -random_seed 1
estimate_parasitics -placement
repair_design
repair_timing
detailed_placement
report_worst_slack_metric -setup
report_tns_metric -setup
report_worst_slack_metric -hold
report_design_area_metrics
report_fmax_metric
report_power_metric
puts "===KLT_SETUP_VIOLATIONS_BEGIN==="
report_check_types -max_delay -recovery -clock_gating_setup -violators -format end
puts "===KLT_SETUP_VIOLATIONS_END==="
puts "===KLT_HOLD_VIOLATIONS_BEGIN==="
report_check_types -min_delay -removal -clock_gating_hold -violators -format end
puts "===KLT_HOLD_VIOLATIONS_END==="
write_def /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top.place.def
write_db /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/out/baseband_top_place.odb
