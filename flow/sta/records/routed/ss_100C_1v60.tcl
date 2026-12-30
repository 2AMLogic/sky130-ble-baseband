read_lef /home/ubuntu/.ciel/ciel/sky130/versions/f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7/sky130A/libs.ref/sky130_fd_sc_hd/techlef/sky130_fd_sc_hd__nom.tlef
read_lef /home/ubuntu/.ciel/ciel/sky130/versions/f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7/sky130A/libs.ref/sky130_fd_sc_hd/lef/sky130_fd_sc_hd.lef
read_def /home/ubuntu/GitHub/sky130-ble-baseband/.loom/worktrees/issue-41/flow/build/pnr/out/baseband_top.def
read_liberty /home/ubuntu/.ciel/ciel/sky130/versions/f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__ss_100C_1v60.lib
set_cmd_units -time ns -capacitance pF
create_clock -name clk -period 31.25 [get_ports clk]
set_propagated_clock [get_clocks clk]
set_clock_uncertainty -setup 0.25 [get_clocks clk]
puts "===KLT_STA_CLOCK_LATENCY_BEGIN==="
catch {report_clock_latency -digits 6} klt_clock_latency_msg
puts "===KLT_STA_CLOCK_LATENCY_END==="
puts "===KLT_STA_CLOCK_SINK_COUNT_BEGIN==="
if {[catch {
        set klt_sink_clks [get_clocks clk]
        if {[llength $klt_sink_clks] != 1} {
            error "get_clocks did not name exactly one clock"
        }
        llength [all_registers -clock $klt_sink_clks -clock_pins]
    } klt_sink_msg]} {
        puts "KLT_STA_CLOCK_SINK_COUNT_ERROR [string map [list \n { } \t { }] $klt_sink_msg]"
    } else {
        puts "KLT_STA_CLOCK_SINK_COUNT $klt_sink_msg"
    }
puts "===KLT_STA_CLOCK_SINK_COUNT_END==="
report_worst_slack_metric -setup
report_worst_slack_metric -hold
report_tns_metric -setup
report_tns_metric -hold
report_fmax_metric
report_power_metric
puts "===KLT_STA_POWER_GROUPS_BEGIN==="
catch {report_power -format json} klt_group_report_error
puts "===KLT_STA_POWER_GROUPS_END==="
report_clock_skew_metric -setup
puts "===KLT_STA_SETUP_VIOLATIONS_BEGIN==="
report_check_types -max_delay -recovery -clock_gating_setup -violators -format end
puts "===KLT_STA_SETUP_VIOLATIONS_END==="
puts "===KLT_STA_HOLD_VIOLATIONS_BEGIN==="
report_check_types -min_delay -removal -clock_gating_hold -violators -format end
puts "===KLT_STA_HOLD_VIOLATIONS_END==="
set klt_path_pins [dict create]
proc klt_note_path_pins {path_end} {
    foreach side {startpoint endpoint} {
        catch {
            set pin [get_property $path_end $side]
            dict set ::klt_path_pins [get_full_name $pin] $pin
        }
    }
}
puts "===KLT_STA_WORST_PATHS_BEGIN==="
if {[catch {
    foreach klt_path_side {max min} {
        foreach klt_pe [find_timing_paths -path_delay $klt_path_side -group_path_count 1 -endpoint_path_count 1] {
            puts "PATH\t$klt_path_side\t[$klt_pe check_role]\t[$klt_pe slack]\t[get_full_name [get_property $klt_pe startpoint]]\t[get_full_name [get_property $klt_pe endpoint]]"
            klt_note_path_pins $klt_pe
        }
    }
} klt_worst_path_error]} {
    puts "ERROR\t[string map [list \n { } \t { }] $klt_worst_path_error]"
}
puts "===KLT_STA_WORST_PATHS_END==="
proc klt_register_net {pin registers} {
    if {[$pin is_top_level_port]} { return "" }
    set cell [get_cells -of_objects $pin]
    if {![dict exists $registers [get_full_name $cell]]} { return "" }
    set nets {}
    set used {}
    foreach out [get_pins -of_objects $cell] {
        if {[get_property $out direction] ne "output"} { continue }
        set net [lindex [get_nets -quiet -of_objects $out] 0]
        if {$net eq "" || $net eq "NULL"} { continue }
        lappend nets $net
        if {[llength [get_pins -quiet -of_objects $net]] > 1 || [llength [get_ports -quiet -of_objects $net]] > 0} {
            lappend used $net
        }
    }
    if {[llength $nets] > 1} { set nets $used }
    if {[llength $nets] != 1} { return "" }
    return [get_full_name [lindex $nets 0]]
}
puts "===KLT_STA_REGISTER_NETS_BEGIN==="
catch {
    set klt_registers [dict create]
    if {[dict size $klt_path_pins] > 0} {
        foreach klt_register [all_registers -cells] {
            dict set klt_registers [get_full_name $klt_register] 1
        }
    }
    dict for {klt_pin_name klt_pin} $klt_path_pins {
        if {![catch {klt_register_net $klt_pin $klt_registers} klt_net] && $klt_net ne ""} {
            puts "NET\t$klt_pin_name\t$klt_net"
        }
    }
}
puts "===KLT_STA_REGISTER_NETS_END==="
set_cmd_units -time ns -capacitance pF
puts "===KLT_STA_MAX_SLEW_BEGIN==="
set klt_elec_rep {}
if {[catch {
  sta::redirect_string_begin
  report_check_types -max_slew -violators -digits 5
  set klt_elec_rep [sta::redirect_string_end]
} klt_elec_msg]} {
  catch {sta::redirect_string_end}
  puts "KLT_ELECTRICAL_UNSUPPORTED"
} else {
  foreach klt_elec_line [split $klt_elec_rep "\n"] {
    puts $klt_elec_line
    if {[string match "*(VIOLATED)*" $klt_elec_line]} {
      if {[catch {lindex $klt_elec_line 0} klt_elec_pin]} {
        set klt_elec_pin [lindex [split [string trim $klt_elec_line]] 0]
      }
      set klt_elec_obj [get_pins -quiet $klt_elec_pin]
      if {[llength $klt_elec_obj]} {
        set klt_elec_net [get_nets -quiet -of_objects $klt_elec_obj]
        set klt_elec_net_name [expr {[llength $klt_elec_net] ? [get_full_name $klt_elec_net] : $klt_elec_pin}]
      } else {
        set klt_elec_net_name $klt_elec_pin
      }
      puts "KLT_ELECTRICAL_NET $klt_elec_pin $klt_elec_net_name"
    }
  }
  puts "KLT_ELECTRICAL_OK"
}
puts "===KLT_STA_MAX_SLEW_END==="
puts "===KLT_STA_MAX_SLEW_CENSUS_BEGIN==="
set klt_census_rep {}
if {[catch {
  sta::redirect_string_begin
  report_check_types -max_slew -max_count 2147483647 -no_line_splits -digits 5
  set klt_census_rep [sta::redirect_string_end]
  unset -nocomplain klt_limited
  array set klt_limited {}
  set klt_in_rows 0
  foreach klt_line [split $klt_census_rep "\n"] {
    set klt_line [string trim $klt_line]
    if {$klt_line eq ""} {
      continue
    }
    set klt_fields [lsearch -all -inline -not -exact [split $klt_line] {}]
    set klt_is_row [expr {[lindex $klt_fields end] in {(MET) (VIOLATED)}}]
    if {!$klt_in_rows} {
      if {$klt_is_row} {
        error "limit census: unreadable report row"
      }
      set klt_in_rows [regexp {^-+$} $klt_line]
      continue
    }
    if {!$klt_is_row || [llength $klt_fields] != 5} {
      error "limit census: unreadable report row"
    }
    foreach klt_number [lrange $klt_fields end-3 end-1] {
      if {![string is double -strict $klt_number]} {
        error "limit census: unreadable report row"
      }
    }
    set klt_key [lindex $klt_fields 0]
    set klt_limited($klt_key) 1
  }
  if {!$klt_in_rows && [string trim $klt_census_rep] ne ""} {
    error "limit census: unreadable report row"
  }
  set klt_population 0
  set klt_unlimited 0
  set klt_skipped 0
  set klt_unlimited_sample {}
  foreach klt_pin [concat [get_pins -hierarchical *] [::sta::get_ports_or_pins *]] {
    set klt_name [get_full_name $klt_pin]
    incr klt_population
    if {[::sta::is_ideal_clock $klt_pin]} {
      incr klt_skipped
      continue
    }
    if {![info exists klt_limited($klt_name)]} {
      incr klt_unlimited
      if {[llength $klt_unlimited_sample] < 5} {
        lappend klt_unlimited_sample $klt_name
      }
    }
  }
  set klt_limited_count [array size klt_limited]
  if {$klt_limited_count + $klt_unlimited + $klt_skipped != $klt_population} {
    error "limit census does not add up: $klt_limited_count + $klt_unlimited + $klt_skipped != $klt_population"
  }
  puts "KLT_LIMIT_CENSUS population=$klt_population limited=$klt_limited_count unlimited=$klt_unlimited skipped=$klt_skipped"
  foreach klt_name $klt_unlimited_sample { puts "KLT_LIMIT_UNLIMITED $klt_name" }
} klt_census_msg]} {
  catch {sta::redirect_string_end}
  puts "KLT_LIMIT_CENSUS_UNSUPPORTED"
} else {
  puts "KLT_LIMIT_CENSUS_OK"
}
puts "===KLT_STA_MAX_SLEW_CENSUS_END==="
puts "===KLT_STA_MAX_CAP_BEGIN==="
set klt_elec_rep {}
if {[catch {
  sta::redirect_string_begin
  report_check_types -max_capacitance -violators -digits 5
  set klt_elec_rep [sta::redirect_string_end]
} klt_elec_msg]} {
  catch {sta::redirect_string_end}
  puts "KLT_ELECTRICAL_UNSUPPORTED"
} else {
  foreach klt_elec_line [split $klt_elec_rep "\n"] {
    puts $klt_elec_line
    if {[string match "*(VIOLATED)*" $klt_elec_line]} {
      if {[catch {lindex $klt_elec_line 0} klt_elec_pin]} {
        set klt_elec_pin [lindex [split [string trim $klt_elec_line]] 0]
      }
      set klt_elec_obj [get_pins -quiet $klt_elec_pin]
      if {[llength $klt_elec_obj]} {
        set klt_elec_net [get_nets -quiet -of_objects $klt_elec_obj]
        set klt_elec_net_name [expr {[llength $klt_elec_net] ? [get_full_name $klt_elec_net] : $klt_elec_pin}]
      } else {
        set klt_elec_net_name $klt_elec_pin
      }
      puts "KLT_ELECTRICAL_NET $klt_elec_pin $klt_elec_net_name"
    }
  }
  puts "KLT_ELECTRICAL_OK"
}
puts "===KLT_STA_MAX_CAP_END==="
puts "===KLT_STA_MAX_CAP_CENSUS_BEGIN==="
set klt_census_rep {}
if {[catch {
  sta::redirect_string_begin
  report_check_types -max_capacitance -max_count 2147483647 -no_line_splits -digits 5
  set klt_census_rep [sta::redirect_string_end]
  unset -nocomplain klt_limited
  array set klt_limited {}
  set klt_in_rows 0
  foreach klt_line [split $klt_census_rep "\n"] {
    set klt_line [string trim $klt_line]
    if {$klt_line eq ""} {
      continue
    }
    set klt_fields [lsearch -all -inline -not -exact [split $klt_line] {}]
    set klt_is_row [expr {[lindex $klt_fields end] in {(MET) (VIOLATED)}}]
    if {!$klt_in_rows} {
      if {$klt_is_row} {
        error "limit census: unreadable report row"
      }
      set klt_in_rows [regexp {^-+$} $klt_line]
      continue
    }
    if {!$klt_is_row || [llength $klt_fields] != 5} {
      error "limit census: unreadable report row"
    }
    foreach klt_number [lrange $klt_fields end-3 end-1] {
      if {![string is double -strict $klt_number]} {
        error "limit census: unreadable report row"
      }
    }
    set klt_key [lindex $klt_fields 0]
    set klt_limited($klt_key) 1
  }
  if {!$klt_in_rows && [string trim $klt_census_rep] ne ""} {
    error "limit census: unreadable report row"
  }
  set klt_population 0
  set klt_unlimited 0
  set klt_skipped 0
  set klt_unlimited_sample {}
  foreach klt_pin [concat [get_pins -hierarchical *] [::sta::get_ports_or_pins *]] {
    set klt_name [get_full_name $klt_pin]
    incr klt_population
    if {[::sta::is_ideal_clock $klt_pin] || ![$klt_pin is_driver] || [::sta::pin_sim_logic_value $klt_pin] in {0 1}} {
      incr klt_skipped
      continue
    }
    if {![info exists klt_limited($klt_name)]} {
      incr klt_unlimited
      if {[llength $klt_unlimited_sample] < 5} {
        lappend klt_unlimited_sample $klt_name
      }
    }
  }
  set klt_limited_count [array size klt_limited]
  if {$klt_limited_count + $klt_unlimited + $klt_skipped != $klt_population} {
    error "limit census does not add up: $klt_limited_count + $klt_unlimited + $klt_skipped != $klt_population"
  }
  puts "KLT_LIMIT_CENSUS population=$klt_population limited=$klt_limited_count unlimited=$klt_unlimited skipped=$klt_skipped"
  foreach klt_name $klt_unlimited_sample { puts "KLT_LIMIT_UNLIMITED $klt_name" }
} klt_census_msg]} {
  catch {sta::redirect_string_end}
  puts "KLT_LIMIT_CENSUS_UNSUPPORTED"
} else {
  puts "KLT_LIMIT_CENSUS_OK"
}
puts "===KLT_STA_MAX_CAP_CENSUS_END==="
puts "===KLT_STA_MIN_PULSE_BEGIN==="
set klt_elec_rep {}
if {[catch {
  sta::redirect_string_begin
  report_check_types -min_pulse_width -violators -digits 5
  set klt_elec_rep [sta::redirect_string_end]
} klt_elec_msg]} {
  catch {sta::redirect_string_end}
  puts "KLT_ELECTRICAL_UNSUPPORTED"
} else {
  foreach klt_elec_line [split $klt_elec_rep "\n"] {
    puts $klt_elec_line
    if {[string match "*(VIOLATED)*" $klt_elec_line]} {
      if {[catch {lindex $klt_elec_line 0} klt_elec_pin]} {
        set klt_elec_pin [lindex [split [string trim $klt_elec_line]] 0]
      }
      set klt_elec_obj [get_pins -quiet $klt_elec_pin]
      if {[llength $klt_elec_obj]} {
        set klt_elec_net [get_nets -quiet -of_objects $klt_elec_obj]
        set klt_elec_net_name [expr {[llength $klt_elec_net] ? [get_full_name $klt_elec_net] : $klt_elec_pin}]
      } else {
        set klt_elec_net_name $klt_elec_pin
      }
      puts "KLT_ELECTRICAL_NET $klt_elec_pin $klt_elec_net_name"
    }
  }
  puts "KLT_ELECTRICAL_OK"
}
puts "===KLT_STA_MIN_PULSE_END==="
puts "===KLT_STA_MIN_PULSE_CENSUS_BEGIN==="
set klt_census_rep {}
if {[catch {
  sta::redirect_string_begin
  report_check_types -min_pulse_width -max_count 2147483647 -no_line_splits -digits 5
  set klt_census_rep [sta::redirect_string_end]
  unset -nocomplain klt_limited
  array set klt_limited {}
  set klt_in_rows 0
  foreach klt_line [split $klt_census_rep "\n"] {
    set klt_line [string trim $klt_line]
    if {$klt_line eq ""} {
      continue
    }
    set klt_fields [lsearch -all -inline -not -exact [split $klt_line] {}]
    set klt_is_row [expr {[lindex $klt_fields end] in {(MET) (VIOLATED)}}]
    if {!$klt_in_rows} {
      if {$klt_is_row} {
        error "limit census: unreadable report row"
      }
      set klt_in_rows [regexp {^-+$} $klt_line]
      continue
    }
    if {!$klt_is_row || [llength $klt_fields] != 6} {
      error "limit census: unreadable report row"
    }
    foreach klt_number [lrange $klt_fields end-3 end-1] {
      if {![string is double -strict $klt_number]} {
        error "limit census: unreadable report row"
      }
    }
    set klt_key [lindex $klt_fields 0]
    if {[lindex $klt_fields 1] ni {(low) (high)}} {
      error "limit census: unreadable report row"
    }
    append klt_key " " [lindex $klt_fields 1]
    set klt_limited($klt_key) 1
  }
  if {!$klt_in_rows && [string trim $klt_census_rep] ne ""} {
    error "limit census: unreadable report row"
  }
  set klt_population 0
  set klt_unlimited 0
  set klt_skipped 0
  set klt_unlimited_sample {}
  foreach klt_pin [concat [get_pins -hierarchical *] [::sta::get_ports_or_pins *]] {
    set klt_has_clock [llength [get_property $klt_pin clocks]]
    if {!$klt_has_clock && ![get_property $klt_pin is_register_clock]} {
      continue
    }
    set klt_clock_end 0
    foreach klt_vertex [$klt_pin vertices] {
      set klt_is_end 1
      set klt_arc_iter [$klt_vertex out_edge_iterator]
      while {[$klt_arc_iter has_next]} {
        set klt_arc [$klt_arc_iter next]
        set klt_role [$klt_arc role]
        if {($klt_role eq "wire" || $klt_role eq "combinational")
            && ![$klt_arc is_disabled_constraint]
            && ![$klt_arc is_disabled_cond_default]
            && ![$klt_arc is_disabled_loop]} {
          set klt_is_end 0
        }
      }
      $klt_arc_iter finish
      if {$klt_is_end} {
        set klt_clock_end 1
      }
    }
    if {!$klt_clock_end} {
      continue
    }
    incr klt_population 2
    if {!$klt_has_clock} {
      incr klt_skipped 2
      continue
    }
    set klt_name [get_full_name $klt_pin]
    foreach klt_edge {low high} {
      set klt_key "$klt_name ($klt_edge)"
      if {![info exists klt_limited($klt_key)]} {
        incr klt_unlimited
        if {[llength $klt_unlimited_sample] < 5} {
          lappend klt_unlimited_sample $klt_key
        }
      }
    }
  }
  set klt_limited_count [array size klt_limited]
  if {$klt_limited_count + $klt_unlimited + $klt_skipped != $klt_population} {
    error "limit census does not add up: $klt_limited_count + $klt_unlimited + $klt_skipped != $klt_population"
  }
  puts "KLT_LIMIT_CENSUS population=$klt_population limited=$klt_limited_count unlimited=$klt_unlimited skipped=$klt_skipped"
  foreach klt_name $klt_unlimited_sample { puts "KLT_LIMIT_UNLIMITED $klt_name" }
} klt_census_msg]} {
  catch {sta::redirect_string_end}
  puts "KLT_LIMIT_CENSUS_UNSUPPORTED"
} else {
  puts "KLT_LIMIT_CENSUS_OK"
}
puts "===KLT_STA_MIN_PULSE_CENSUS_END==="
puts "===KLT_STA_MIN_PERIOD_BEGIN==="
set klt_elec_rep {}
if {[catch {
  sta::redirect_string_begin
  report_check_types -min_period -violators -digits 5
  set klt_elec_rep [sta::redirect_string_end]
} klt_elec_msg]} {
  catch {sta::redirect_string_end}
  puts "KLT_ELECTRICAL_UNSUPPORTED"
} else {
  foreach klt_elec_line [split $klt_elec_rep "\n"] {
    puts $klt_elec_line
    if {[string match "*(VIOLATED)*" $klt_elec_line]} {
      if {[catch {lindex $klt_elec_line 0} klt_elec_pin]} {
        set klt_elec_pin [lindex [split [string trim $klt_elec_line]] 0]
      }
      set klt_elec_obj [get_pins -quiet $klt_elec_pin]
      if {[llength $klt_elec_obj]} {
        set klt_elec_net [get_nets -quiet -of_objects $klt_elec_obj]
        set klt_elec_net_name [expr {[llength $klt_elec_net] ? [get_full_name $klt_elec_net] : $klt_elec_pin}]
      } else {
        set klt_elec_net_name $klt_elec_pin
      }
      puts "KLT_ELECTRICAL_NET $klt_elec_pin $klt_elec_net_name"
    }
  }
  puts "KLT_ELECTRICAL_OK"
}
puts "===KLT_STA_MIN_PERIOD_END==="
puts "===KLT_STA_MIN_PERIOD_CENSUS_BEGIN==="
set klt_census_rep {}
if {[catch {
  sta::redirect_string_begin
  report_check_types -min_period -max_count 2147483647 -no_line_splits -digits 5
  set klt_census_rep [sta::redirect_string_end]
  unset -nocomplain klt_limited
  array set klt_limited {}
  set klt_in_rows 0
  foreach klt_line [split $klt_census_rep "\n"] {
    set klt_line [string trim $klt_line]
    if {$klt_line eq ""} {
      continue
    }
    set klt_fields [lsearch -all -inline -not -exact [split $klt_line] {}]
    set klt_is_row [expr {[lindex $klt_fields end] in {(MET) (VIOLATED)}}]
    if {!$klt_in_rows} {
      if {$klt_is_row} {
        error "limit census: unreadable report row"
      }
      set klt_in_rows [regexp {^-+$} $klt_line]
      continue
    }
    if {!$klt_is_row || [llength $klt_fields] != 5} {
      error "limit census: unreadable report row"
    }
    foreach klt_number [lrange $klt_fields end-3 end-1] {
      if {![string is double -strict $klt_number]} {
        error "limit census: unreadable report row"
      }
    }
    set klt_key [lindex $klt_fields 0]
    set klt_limited($klt_key) 1
  }
  if {!$klt_in_rows && [string trim $klt_census_rep] ne ""} {
    error "limit census: unreadable report row"
  }
  set klt_population 0
  set klt_unlimited 0
  set klt_skipped 0
  set klt_unlimited_sample {}
  foreach klt_pin [concat [get_pins -hierarchical *] [::sta::get_ports_or_pins *]] {
    set klt_has_clock [llength [get_property $klt_pin clocks]]
    if {!$klt_has_clock && ![get_property $klt_pin is_register_clock]} {
      continue
    }
    set klt_clock_end 0
    foreach klt_vertex [$klt_pin vertices] {
      set klt_is_end 1
      set klt_arc_iter [$klt_vertex out_edge_iterator]
      while {[$klt_arc_iter has_next]} {
        set klt_arc [$klt_arc_iter next]
        set klt_role [$klt_arc role]
        if {($klt_role eq "wire" || $klt_role eq "combinational")
            && ![$klt_arc is_disabled_constraint]
            && ![$klt_arc is_disabled_cond_default]
            && ![$klt_arc is_disabled_loop]} {
          set klt_is_end 0
        }
      }
      $klt_arc_iter finish
      if {$klt_is_end} {
        set klt_clock_end 1
      }
    }
    if {!$klt_clock_end} {
      continue
    }
    incr klt_population 1
    if {!$klt_has_clock} {
      incr klt_skipped 1
      continue
    }
    set klt_name [get_full_name $klt_pin]
    if {![info exists klt_limited($klt_name)]} {
      incr klt_unlimited
      if {[llength $klt_unlimited_sample] < 5} {
        lappend klt_unlimited_sample $klt_name
      }
    }
  }
  set klt_limited_count [array size klt_limited]
  if {$klt_limited_count + $klt_unlimited + $klt_skipped != $klt_population} {
    error "limit census does not add up: $klt_limited_count + $klt_unlimited + $klt_skipped != $klt_population"
  }
  puts "KLT_LIMIT_CENSUS population=$klt_population limited=$klt_limited_count unlimited=$klt_unlimited skipped=$klt_skipped"
  foreach klt_name $klt_unlimited_sample { puts "KLT_LIMIT_UNLIMITED $klt_name" }
} klt_census_msg]} {
  catch {sta::redirect_string_end}
  puts "KLT_LIMIT_CENSUS_UNSUPPORTED"
} else {
  puts "KLT_LIMIT_CENSUS_OK"
}
puts "===KLT_STA_MIN_PERIOD_CENSUS_END==="
puts "===KLT_STA_CONSTRAINT_COMPLETENESS_BEGIN==="
if {[catch {
    set klt_cc_inputs [all_inputs]
    puts "CHECK\tinput_ports_hex\t[llength $klt_cc_inputs]"
    foreach klt_cc_port $klt_cc_inputs {
        set klt_cc_name [get_full_name $klt_cc_port]
        puts "ITEM\tinput_ports_hex\t[binary encode hex [encoding convertto utf-8 $klt_cc_name]]"
    }
} klt_cc_error]} {
    puts "ERROR\tinput_ports_hex\t[string map [list \n { } \t { }] $klt_cc_error]"
}
foreach {klt_cc_check klt_cc_flags} {unconstrained_endpoints {0 0 0 0 1 0 0} unclocked_registers {0 0 0 1 0 0 0}} {
    if {[catch {
        set klt_cc_pins {}
        foreach klt_cc_record [sta::check_timing_cmd {*}$klt_cc_flags] {
            lappend klt_cc_pins {*}[lrange $klt_cc_record 1 end]
        }
        puts "CHECK\t$klt_cc_check\t[llength $klt_cc_pins]"
        foreach klt_cc_pin [lrange $klt_cc_pins 0 19] {
            puts "ITEM\t$klt_cc_check\t[string map [list \n { } \t { }] $klt_cc_pin]"
        }
    } klt_cc_error]} {
        puts "ERROR\t$klt_cc_check\t[string map [list \n { } \t { }] $klt_cc_error]"
    }
}
puts "===KLT_STA_CONSTRAINT_COMPLETENESS_END==="
