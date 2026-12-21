#!/usr/bin/env bash
# Post-layout functional verification of the routed baseband_top (T1 item 7,
# issue #44): retrieve the item-2 route outputs, export an SDF from the routed
# database, re-run the integrated top bench on the gate-level netlist with the
# SDF back-annotated, and publish the klt functional-verification evidence.
#
#   run_post_layout.sh inputs    netlist + routed database from the artifact store (checked
#                                against the route-outputs receipt), PDK cell models, OpenRCX rules
#   run_post_layout.sh sdf       OpenROAD: extract the detailed-route SPEF, read it, write the SDF
#   run_post_layout.sh requests  regenerate manifests/requests/post-layout/
#   run_post_layout.sh run       klt functional-verification on every post-layout request
#   run_post_layout.sh control   every top test on the routed netlist at zero delay, one process each (the control)
#   run_post_layout.sh record    validate the runs, publish the reports and the record under
#                                manifests/reports/post-layout/, cite item 7, regenerate the verdict
#   run_post_layout.sh check     the committed evidence; no OpenROAD, klt, PDK or simulator
#
# Runs use flow/build/post-layout/ for scratch. Publication archives the export
# scripts, transcript and run logs under flow/pnr/records/<date>-sdf-<run>/.
# Tools are the flow/versions.mk pins and the
# klayout-tools signoff pin; PDK_ROOT overrides the PDK root. The pinned
# OpenROAD runs in a container that sees only the checkout, the PDK root and
# /tmp, so every path the Tcl receives is absolute and inside the checkout.
set -eu

cd "$(dirname "$0")/../.."

# The klt pin below is scanned by verification/tool_pins.py and must equal the
# version .github/workflows/signoff.yml installs.
KLT_PIN="klayout-tools==0.10.0"
COCOTB="$(sed -n 's/^cocotb==//p' requirements.txt)"
NUMPY="$(sed -n 's/^numpy==//p' requirements.txt)"
RECEIPT=flow/pnr/records/2026-12-20/attempt9-route-outputs-artifact.json
MANIFEST=manifests/sky130-ble-baseband.json
SCRATCH=flow/build/post-layout
REQUESTS=manifests/requests/post-layout
REPORTS=manifests/reports/post-layout
NETLIST=flow/build/pnr/out/baseband_top.v
ODB=flow/build/pnr/out/baseband_top_route.odb
SDF=$SCRATCH/baseband_top.sdf
SPEF=$SCRATCH/baseband_top.spef
export PDK_ROOT=${PDK_ROOT:-$HOME/.ciel/ciel/sky130/versions/$(sed -n 's/^PDK_REV *:= *//p' flow/versions.mk)}

klt() { uvx --python 3.12 --from "$KLT_PIN" --with "cocotb==$COCOTB" --with "numpy==$NUMPY" klt "$@"; }
die() { echo "ERROR: $*" >&2; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
mk() { sed -n "s/^$1 *:= *//p" flow/versions.mk; }
# icarus_preflight: the simulator on PATH is the flow/versions.mk pin, checked
# before any expensive run starts (the report's engine_version is checked again
# at publication, against the same pin).
icarus_preflight() {
    local want got
    want=$(mk ICARUS_VERSION)
    command -v iverilog >/dev/null || die "iverilog not on PATH"
    got=$(iverilog -V 2>&1 | grep -o -m1 'version [0-9][0-9.]*' | head -1 | cut -d' ' -f2)
    [ "$got" = "$want" ] || die "iverilog is not the flow/versions.mk pin: want $want, got '$got'"
}
VARIANT=$(mk PDK_VARIANT)
LIBNAME=$(mk STD_CELL_LIB)
CORNER=$(mk LIB_CORNER)
LIB=$PDK_ROOT/$VARIANT/libs.ref/$LIBNAME/lib/${LIBNAME}__${CORNER}.lib
MODELS=$PDK_ROOT/$VARIANT/libs.ref/$LIBNAME/verilog

# artifact <name>: the bytes RECEIPT names under that repository-relative name,
# from the artifact store unless a file on disk already hashes to them.
artifact() {
    local name=$1 want
    want=$(python3 -c 'import json, sys; name = sys.argv[2]
entries = [e for e in json.load(open(sys.argv[1]))["entries"] if e.get("name") == name]
assert len(entries) == 1, name
print(entries[0]["sha256"])' "$RECEIPT" "$name")
    if [ -f "$name" ] && [ "$(sha "$name")" = "$want" ]; then
        echo "$name: on disk, matches $RECEIPT"
        return
    fi
    mkdir -p "$(dirname "$name")"
    klt artifact get "$RECEIPT#$want" -o "$name" --force \
        || die "cannot fetch $name from the artifact store; 'flow/pnr/run.sh route' regenerates it"
    [ "$(sha "$name")" = "$want" ] || die "$name is not the bytes $RECEIPT names"
    echo "$name: retrieved through the artifact broker, SHA-256 verified"
}

inputs() {
    python3 flow/pnr/pdk_check.py "$PDK_ROOT/$VARIANT" "$VARIANT" "$(mk PDK_REV)"
    artifact flow/build/pnr/out/baseband_top.v
    artifact flow/build/pnr/out/baseband_top_route.odb
    mkdir -p "$SCRATCH/pdk"
    cp "$MODELS/primitives.v" "$MODELS/sky130_fd_sc_hd.v" "$SCRATCH/pdk/"
    echo "cell models: $SCRATCH/pdk/{primitives,sky130_fd_sc_hd}.v from $MODELS"
}

sdf() {
    local version records=$SCRATCH/sdf_export
    OPENROAD_REAL=$(command -v openroad) || die "openroad not on PATH"
    version=$("$OPENROAD_REAL" -version | head -1 | tr -d '[:space:]')
    [ "$version" = "$(mk OPENROAD_VERSION | tr -d '[:space:]')" ] || die "openroad is not the flow/versions.mk pin: $version"
    inputs
    mkdir -p "$records" "$SCRATCH"
    ROOT_ABS=$(pwd)
    cat > "$records/sdf_export_env.tcl" <<EOF
set ::SDF_EXPORT_ODB $ROOT_ABS/$ODB
set ::SDF_EXPORT_LIB $LIB
set ::SDF_EXPORT_RULES $ROOT_ABS/flow/pnr/rcx_patterns.rules
set ::SDF_EXPORT_OUT $ROOT_ABS/$SCRATCH
set ::SDF_EXPORT_PERIOD 31.25
set ::SDF_EXPORT_CORNER $CORNER
EOF
    cp flow/pnr/sdf_export.tcl "$records/sdf_export.tcl"
    printf 'source %s/sdf_export_env.tcl\nsource %s/sdf_export.tcl\n' "$ROOT_ABS/$records" "$ROOT_ABS/$records" > "$records/sdf_export_run.tcl"
    rm -f "$SDF" "$SPEF"
    "$OPENROAD_REAL" -exit -no_splash "$records/sdf_export_run.tcl" > "$records/sdf_export.log" 2>&1 \
        || { tail -20 "$records/sdf_export.log" >&2; die "OpenROAD SDF export failed; transcript in $records/sdf_export.log"; }
    [ -s "$SDF" ] && [ -s "$SPEF" ] || die "OpenROAD wrote no SDF or SPEF under $SCRATCH"
    echo "SDF: $SDF ($(stat -c %s "$SDF") bytes, sha256 $(sha "$SDF")) from $SPEF ($(stat -c %s "$SPEF") bytes)"
    echo "transcripts: $records/"
}

requests() {
    mkdir -p "$REQUESTS"
    ${PYTHON:-.venv/bin/python} verification/fv/make_requests.py --check >/dev/null \
        || ${PYTHON:-.venv/bin/python} verification/fv/make_requests.py
    echo "requests: $REQUESTS/"
}

# run_one <request> <name> <wanted exit>: one klt functional-verification run.
run_one() {
    local req=$1 name=$2 want=$3 rc=0
    local oracle
    rm -rf "$SCRATCH/$name"
    # The bench, harness and trace oracles this run executes: digested when it
    # starts and again when it ends; an edit in between voids the run.
    oracle=$(python3 verification/fv/check_post_layout.py --oracle)
    klt functional-verification "$req" -o "$SCRATCH/$name" --format json \
        > "$SCRATCH/reports/$name.json" 2> "$SCRATCH/reports/$name.error.json" || rc=$?
    echo "$rc" > "$SCRATCH/reports/$name.rc"
    if [ "$(python3 verification/fv/check_post_layout.py --oracle)" = "$oracle" ]; then
        echo "$oracle" > "$SCRATCH/reports/$name.oracle"
    else
        rm -f "$SCRATCH/reports/$name.oracle"
        echo "ERROR: $name: the bench or oracle files changed during the run" >&2
        rc=99
        echo "$rc" > "$SCRATCH/reports/$name.rc"
    fi
    if [ "$rc" -ne "$want" ]; then
        echo "ERROR: $name exited $rc (wanted $want); see $SCRATCH/$name/ and $SCRATCH/reports/$name.error.json" >&2
        tail -5 "$SCRATCH/reports/$name.error.json" >&2 || true
    else
        echo "$name: exit $rc, report $SCRATCH/reports/$name.json"
    fi
}

# run: every request under $REQUESTS, POST_LAYOUT_JOBS at a time (default 10:
# one Icarus process per test of the top bench); a positive must exit 0, a
# negative 3 (status "fail"). Raw reports go to $SCRATCH/reports/, the runs'
# trees to $SCRATCH/<name>/.
run() {
    local req name jobs=${POST_LAYOUT_JOBS:-10} bad=0 rc
    [ -s "$SDF" ] || die "no SDF at $SDF; run 'run_post_layout.sh sdf' first"
    icarus_preflight
    mkdir -p "$SCRATCH/reports"
    rm -f "$SCRATCH"/reports/*.rc "$SCRATCH"/reports/*.oracle
    for req in "$REQUESTS"/*.json; do
        name=$(basename "$req" .json)
        case "$req" in *.negative.json) want=3 ;; *) want=0 ;; esac
        run_one "$req" "$name" "$want" &
        while [ "$(jobs -rp | wc -l)" -ge "$jobs" ]; do wait -n; done
    done
    wait
    for req in "$REQUESTS"/*.json; do
        name=$(basename "$req" .json)
        rc=$(cat "$SCRATCH/reports/$name.rc")
        case "$req" in *.negative.json) want=3 ;; *) want=0 ;; esac
        [ "$rc" -eq "$want" ] || bad=$((bad + 1))
    done
    [ "$bad" -eq 0 ] || die "$bad post-layout run(s) did not give their wanted exit status"
}

# control_one <request dir> <test>: one zero-delay run of one test.
control_one() {
    local dir=$1 test=$2 rc=0
    klt functional-verification "$dir/requests/$test.json" -o "$dir/out/$test" --format json \
        > "$dir/reports/$test.json" 2> "$dir/reports/$test.err" || rc=$?
    echo "$rc" > "$dir/reports/$test.rc"
    [ "$rc" -eq 0 ] && echo "zero-delay control $test: passed" \
        || echo "ERROR: zero-delay control $test exited $rc; see $dir/out/$test/ and $dir/reports/$test.err" >&2
}

# control: every test of the top bench on the routed netlist at zero delay,
# one process each, no SDF -- the control the attempt record keeps beside the
# annotated runs. Scratch request documents under flow/build/.
control() {
    local dir=$SCRATCH/zero_delay test jobs=${POST_LAYOUT_JOBS:-10}
    [ -s "$NETLIST" ] || die "no netlist at $NETLIST; run 'run_post_layout.sh inputs' first"
    icarus_preflight
    mkdir -p "$dir/requests" "$dir/reports"
    ${PYTHON:-.venv/bin/python} - "$dir" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, "verification/fv")
import suite
d = Path(sys.argv[1]).resolve()
for b in suite.POST_LAYOUT:
    req = suite.post_layout_request(b, relative_to=d / "requests")
    del req["options"]["sdf"]
    (d / "requests" / f"{b['name']}.json").write_text(json.dumps(req, indent=2) + "\n")
PY
    rm -f "$dir"/reports/*.rc
    for test in $(${PYTHON:-.venv/bin/python} -c 'import sys; sys.path.insert(0, "verification/fv")
import suite; print(" ".join(b["name"] for b in suite.POST_LAYOUT))'); do
        control_one "$dir" "$test" &
        while [ "$(jobs -rp | wc -l)" -ge "$jobs" ]; do wait -n; done
    done
    wait
    bad=$(cat "$dir"/reports/*.rc | grep -vc "^0$" || true)
    [ "$bad" -eq 0 ] || die "$bad zero-delay control(s) failed"
    echo "zero-delay controls: $dir/reports/"
}

# record: publish the complete evidence (every request reported), or with
# --attempt record what finished of an incomplete attempt; nothing is cited.
record() {
    ${PYTHON:-.venv/bin/python} verification/fv/publish_post_layout.py "$@"
}

check() {
    python3 verification/fv/check_post_layout.py
}

case "${1:-}" in
    inputs) inputs ;;
    sdf) sdf ;;
    requests) requests ;;
    run) run ;;
    control) control ;;
    record) shift; record "$@" ;;
    check) check ;;
    *) die "usage: verification/fv/run_post_layout.sh {inputs|sdf|requests|run|control|record [--attempt]|check}" ;;
esac
