read_db /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/exp/out/baseband_top_cts.odb
read_liberty /home/ubuntu/.ciel/ciel/sky130/versions/f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
set_dont_use {sky130_fd_sc_hd__lpflow_*}
set_dont_use {sky130_fd_sc_hd__probe*}
set_cmd_units -time ns -capacitance pF
create_clock -name clk -period 31.25 [get_ports clk]
pin_access
set_global_routing_layer_adjustment met1-met5 0.2
set_routing_layers -signal met1-met5 -clock met3-met5
global_route -verbose -congestion_report_file /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/exp/grt/x2-congestion.rpt
utl::push_metrics_stage "route_pass:0__{}"
detailed_route -output_drc /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/exp/grt/x2-drc.rpt -output_maze /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/exp/grt/x2-maze.log -drc_report_iter_step 1 -or_seed 1
utl::pop_metrics_stage
write_db /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-39/flow/build/pnr/exp/grt/x2-route.odb
puts "X2_DONE"
