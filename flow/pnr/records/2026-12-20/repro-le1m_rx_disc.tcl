# Small-block reproduction: the klt stage sequence on the leaf module
# le1m_rx_disc (3,163 cells) alone, taken from the checked route input.
# Run from the checkout root with the pinned tools and PDK_ROOT exported
# (the directory containing sky130A, as in flow/pnr/run.sh):
#   flow/pnr/run.sh prepare
#   OPENROAD_PDK_ROOT="$PDK_ROOT" openroad -threads 4 -exit flow/pnr/records/2026-12-20/repro-le1m_rx_disc.tcl
# OPENROAD_PDK_ROOT carries the same directory through container wrappers.
# The standalone run used layer adjustment 0.2, clock met3-met5 and
# -droute_end_iter 64. Pin access ran within detailed_route, after global_route.
# Historical scratch was /tmp/pnr39/disc_full.

set pdk_root [expr {[info exists ::env(PDK_ROOT)] ? $::env(PDK_ROOT) : $::env(OPENROAD_PDK_ROOT)}]
set pdk [file join $pdk_root sky130A]
set out [file normalize flow/build/pnr/repro-le1m_rx_disc]
set top le1m_rx_disc
set util 40
set density 0.6
set adj 0.2
set sig met1-met5
set clkrange met3-met5
set enditer 64
set pa ""
set pa_skip 0
set dr ""
set post ""
set netlist [file normalize flow/build/pnr/route_input/baseband_top_route_input.v]

# Small-block reproduction of the klt stage sequence on one leaf module.
# The defaults below are from the standalone probe.
set top        [expr {[info exists top] ? $top : "le1m_rx_disc"}]
set util       [expr {[info exists util] ? $util : 40}]
set density    [expr {[info exists density] ? $density : 0.6}]
set adj        [expr {[info exists adj] ? $adj : 0.2}]
set sig        [expr {[info exists sig] ? $sig : "met1-met5"}]
set clkrange   [expr {[info exists clkrange] ? $clkrange : "met3-met5"}]
set enditer    [expr {[info exists enditer] ? $enditer : 2}]
set pa         [expr {[info exists pa] ? $pa : ""}]
set pa_skip    [expr {[info exists pa_skip] ? $pa_skip : 0}]
set dr         [expr {[info exists dr] ? $dr : ""}]
set post       [expr {[info exists post] ? $post : ""}]
set hooks      [expr {[info exists hooks] ? $hooks : 1}]
set pdk        $::pdk

file mkdir $out
read_liberty $pdk/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
read_lef $pdk/libs.ref/sky130_fd_sc_hd/techlef/sky130_fd_sc_hd__nom.tlef
read_lef $pdk/libs.ref/sky130_fd_sc_hd/lef/sky130_fd_sc_hd.lef
read_verilog $netlist
link_design $top
set_cmd_units -time ns -capacitance pF
create_clock -name clk -period 31.25 [get_ports clk]

initialize_floorplan -utilization $util -aspect_ratio 1.0 -core_space 10.0 -site unithd
make_tracks
tapcell -distance 14 -tapcell_master sky130_fd_sc_hd__tapvpwrvgnd_1
add_global_connection -net {VDD} -inst_pattern {.*} -pin_pattern {^VDD$} -power
add_global_connection -net {VDD} -inst_pattern {.*} -pin_pattern {VPWR}
add_global_connection -net {VDD} -inst_pattern {.*} -pin_pattern {VPB}
add_global_connection -net {VSS} -inst_pattern {.*} -pin_pattern {^VSS$} -ground
add_global_connection -net {VSS} -inst_pattern {.*} -pin_pattern {VGND}
add_global_connection -net {VSS} -inst_pattern {.*} -pin_pattern {VNB}
global_connect
set_voltage_domain -name {CORE} -power {VDD} -ground {VSS}
define_pdn_grid -name {grid} -voltage_domains {CORE} -pins {met5}
add_pdn_stripe -grid {grid} -layer {met1} -width {0.48} -pitch {5.44} -offset {0.0} -followpins
add_pdn_stripe -grid {grid} -layer {met4} -width {1.6} -pitch {27.14} -offset {13.57}
add_pdn_stripe -grid {grid} -layer {met5} -width {1.6} -pitch {27.2} -offset {13.6}
add_pdn_connect -grid {grid} -layers {met1 met4}
add_pdn_connect -grid {grid} -layers {met4 met5}
pdngen

place_pins -hor_layers met3 -ver_layers met2
set_wire_rc -layer met2
global_placement -density $density -routability_driven -timing_driven -random_seed 1
estimate_parasitics -placement
repair_design
repair_timing
detailed_placement

set_wire_rc -layer met2
estimate_parasitics -placement
clock_tree_synthesis -root_buf sky130_fd_sc_hd__buf_4 -buf_list sky130_fd_sc_hd__buf_4 -sink_clustering_enable -obstruction_aware
estimate_parasitics -placement
repair_timing -hold
detailed_placement
write_db $out/cts.odb

if {$adj ne "none"} {
  set_global_routing_layer_adjustment [expr {[info exists adjrange] ? $adjrange : $sig}] $adj
}
if {$clkrange ne "none"} {
  set_routing_layers -signal $sig -clock $clkrange
} else {
  set_routing_layers -signal $sig
}
if {!$pa_skip} {
  if {$pa ne ""} {
    eval pin_access $pa
  } elseif {!$hooks} {
    pin_access
  }
}
global_route -verbose -congestion_report_file $out/congestion.rpt

set drargs [list -output_drc $out/drc.rpt -output_maze $out/maze.log -or_seed 1 -droute_end_iter $enditer]
if {$dr ne ""} { set drargs [concat $drargs $dr] }
eval detailed_route {*}$drargs

write_db $out/route.odb
if {$post ne ""} { eval $post }
puts "REPRO_DONE"
