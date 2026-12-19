#!/usr/bin/env bash
# Spot repo-script entry point. Request these outputs when submitting:
#   flow/synth/baseband_top_netlist.v  flow/synth/liberty_record.txt
#   flow/build/synth/cell_count.rpt    flow/build/synth/time.txt
# The attested flow requires a batch image matching flow/versions.mk.
set -euo pipefail
mkdir -p flow/build/synth
make check-synth-tool
if ! make check-pdk; then
    python3 -m pip install --quiet ciel
    ciel enable --pdk-family sky130 "$(sed -n 's/^PDK_REV *:= *//p' flow/versions.mk)"
fi
exec /usr/bin/time -v -o flow/build/synth/time.txt make synth SYNTH_MODE=minmap
