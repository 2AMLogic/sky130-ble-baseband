# Post-route SDF export for baseband_top (T1 item 7, issue #44).
#
# Run by verification/fv/run_post_layout.sh sdf through the pinned OpenROAD:
#
#   openroad -exit -no_splash flow/pnr/sdf_export.tcl
#
# with the Tcl variables the driver's prologue sets (sdf_export_env.tcl, kept
# with the run's record; every path absolute, because the pinned OpenROAD runs
# inside a container that mounts only the checkout, the PDK root and /tmp):
#
#   SDF_EXPORT_ODB      the item-2 routed database (flow/pnr receipt)
#   SDF_EXPORT_LIB      the sky130_fd_sc_hd Liberty of the SDF corner
#   SDF_EXPORT_RULES    the OpenRCX rules of the PDK (rcx_patterns.rules)
#   SDF_EXPORT_OUT      output directory for baseband_top.spef / baseband_top.sdf
#   SDF_EXPORT_PERIOD   the clock period in ns (31.25 = the ratified 32 MHz)
#   SDF_EXPORT_CORNER   the OpenRCX corner name (a label only)
#
# The SDF is written in the session that read the extracted SPEF, so its
# delays are the characterised cell arcs of the Liberty corner plus the
# detailed-route wire parasitics; see klt place-and-route's "SDF export"
# (post_route_sdf, 2AMLogic/klayout-tools#1002) for the same sequence.

foreach var {ODB LIB RULES OUT PERIOD CORNER} {
    if {![info exists ::SDF_EXPORT_$var]} {
        puts "ERROR: SDF_EXPORT_$var is not set; run through verification/fv/run_post_layout.sh sdf"
        exit 1
    }
}
set odb    $::SDF_EXPORT_ODB
set lib    $::SDF_EXPORT_LIB
set rules  $::SDF_EXPORT_RULES
set out    $::SDF_EXPORT_OUT
set period $::SDF_EXPORT_PERIOD
set corner $::SDF_EXPORT_CORNER
file mkdir $out
set spef [file join $out baseband_top.spef]
set sdf  [file join $out baseband_top.sdf]

read_db $odb
read_liberty $lib
set_cmd_units -time ns -capacitance pF

# spec/timing-and-area.md section 2: one clock, 0.25 ns setup uncertainty,
# propagated through the routed clock tree.
create_clock -name clk -period $period [get_ports clk]
set_clock_uncertainty -setup 0.25 [get_clocks clk]
set_propagated_clock [get_clocks clk]

puts "===SDF_EXPORT_DESIGN_BEGIN==="
puts "instances [llength [get_cells *]]"
puts "nets [llength [get_nets *]]"
puts "===SDF_EXPORT_DESIGN_END==="

define_process_corner -ext_model_index 0 $corner
extract_parasitics -ext_model_file $rules
write_spef $spef

read_spef $spef
puts "===SDF_EXPORT_ANNOTATION_BEGIN==="
report_parasitic_annotation -report_unannotated
puts "===SDF_EXPORT_ANNOTATION_END==="

write_sdf -divider . -include_typ $sdf

puts "===SDF_EXPORT_TIMING_BEGIN==="
puts "setup_worst_slack_ns [sta::worst_slack -max]"
puts "hold_worst_slack_ns [sta::worst_slack -min]"
puts "setup_tns_ns [sta::total_negative_slack -max]"
puts "hold_tns_ns [sta::total_negative_slack -min]"
puts "setup_violators [sta::endpoint_violation_count max]"
puts "hold_violators [sta::endpoint_violation_count min]"
report_checks -path_delay max -format full_clock_expanded -fields {slew cap input_pins nets fanout} -digits 4
report_checks -path_delay min -format full_clock_expanded -fields {slew cap input_pins nets fanout} -digits 4
report_clock_skew_metric -setup
report_clock_skew_metric -hold
puts "===SDF_EXPORT_TIMING_END==="
