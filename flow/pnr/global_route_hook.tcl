# Global-route settings klt 0.9.2's request cannot carry
# (2AMLogic/klayout-tools#10008). flow/pnr/bin/openroad sources this before
# each stage script klt generates; it acts only where a script calls
# `global_route`, which is the route stage.
#
# The three calls are OpenROAD-flow-scripts' own sky130hd sequence at the
# image flow/versions.mk pins (scripts/global_route.tcl and
# flow/platforms/sky130hd/fastroute.tcl): `pin_access` before the global
# route, a 20 % capacity reduction on every signal layer so the detailed
# router has room to follow the guides, and clock nets on met3-met5. The
# stage's stdout carries the banner below, so a report can be read for it.

if {[info commands ::klt_global_route] eq ""} {
    rename ::global_route ::klt_global_route
}

proc ::global_route {args} {
    puts "KLT_FLOW_GLOBAL_ROUTE_HOOK pin_access adjustment=met1-met5:0.2 signal=met1-met5 clock=met3-met5"
    pin_access
    set_global_routing_layer_adjustment met1-met5 0.2
    set_routing_layers -signal met1-met5 -clock met3-met5
    uplevel 1 ::klt_global_route {*}$args
}
