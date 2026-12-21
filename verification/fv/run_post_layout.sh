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
# Each run/control invocation has its own directory under flow/build/post-layout/.
# The latest-run and latest-control pointers identify the current output trees.
# Publication archives the export
# receipt, scripts, transcript and run logs under flow/pnr/records/<date>-sdf-<run>/.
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
SDF=$SCRATCH/baseband_top.sdf
export PDK_ROOT=${PDK_ROOT:-$HOME/.ciel/ciel/sky130/versions/$(sed -n 's/^PDK_REV *:= *//p' flow/versions.mk)}

klt() { uvx --python 3.12 --from "$KLT_PIN" --with "cocotb==$COCOTB" --with "numpy==$NUMPY" klt "$@"; }
die() { echo "ERROR: $*" >&2; exit 1; }
sha() {
    local sum
    sum=$(sha256sum "$1") || return 1
    echo "${sum%% *}"
}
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
    local openroad
    openroad=$(command -v openroad) || die "openroad not on PATH"
    mkdir -p "$SCRATCH"
    inputs
    python3 verification/fv/export_sdf.py "$openroad" "$PDK_ROOT"
}

requests() {
    mkdir -p "$REQUESTS"
    ${PYTHON:-.venv/bin/python} verification/fv/make_requests.py --check >/dev/null \
        || ${PYTHON:-.venv/bin/python} verification/fv/make_requests.py
    echo "requests: $REQUESTS/"
}

# Each invocation owns its output tree. Publish the pointer only after its
# identity is written; an interrupted retry cannot expose the preceding run's
# files. The shared input lock keeps the export and sources stable during runs.
new_invocation() {
    local kind=$1 dir
    set -e
    dir=$(mktemp -d "$SCRATCH/$kind.XXXXXXXX")
    mkdir -p "$dir/reports"
    sha256sum "$NETLIST" "$SCRATCH/pdk/primitives.v" "$SCRATCH/pdk/sky130_fd_sc_hd.v" > "$dir/sources.sha256"
    if [ "$kind" = run ]; then
        sha "$SCRATCH/sdf_export/export.json" > "$dir/export.sha256"
        sha "$SDF" > "$dir/sdf.sha256"
    fi
    echo "$dir" > "$dir/latest"
    mv -f "$dir/latest" "$SCRATCH/latest-$kind"
    echo "$dir"
}

# run_one <dir> <request> <name> <wanted exit>: one klt functional-verification run.
run_one() {
    local dir=$1 req=$2 name=$3 want=$4 rc=0
    local oracle
    # The bench, harness and trace oracles this run executes: digested when it
    # starts and again when it ends; an edit in between voids the run.
    oracle=$(python3 verification/fv/check_post_layout.py --oracle)
    cp "$req" "$dir/reports/$name.request.json"
    sha "$dir/reports/$name.request.json" > "$dir/reports/$name.request.tmp"
    mv "$dir/reports/$name.request.tmp" "$dir/reports/$name.request.sha256"
    klt functional-verification "$req" -o "$dir/$name" --format json \
        > "$dir/reports/$name.json" 2> "$dir/reports/$name.error.json" || rc=$?
    if [ "$(python3 verification/fv/check_post_layout.py --oracle)" = "$oracle" ]; then
        echo "$oracle" > "$dir/reports/$name.oracle"
    else
        echo "ERROR: $name: the bench or oracle files changed during the run" >> "$dir/reports/$name.error.json"
        rc=99
    fi
    echo "$rc" > "$dir/reports/$name.rc.tmp"
    mv "$dir/reports/$name.rc.tmp" "$dir/reports/$name.rc"
    if [ "$rc" -ne "$want" ]; then
        echo "ERROR: $name exited $rc (wanted $want); see $dir/$name/ and $dir/reports/$name.error.json" >&2
        tail -5 "$dir/reports/$name.error.json" >&2 || true
    else
        echo "$name: exit $rc, report $dir/reports/$name.json"
    fi
}

# run: every request under $REQUESTS, POST_LAYOUT_JOBS at a time (default 10:
# one Icarus process per test of the top bench); a positive must exit 0, a
# negative 3 (status "fail"). Raw reports go to $dir/reports/, the runs'
# trees to $dir/<name>/, for the current invocation.
run() {
    local dir req name jobs=${POST_LAYOUT_JOBS:-10} bad=0 rc
    [ -s "$SCRATCH/sdf_export/export.json" ] || die "no export receipt; run 'run_post_layout.sh sdf' first"
    [ -s "$SDF" ] || die "no SDF at $SDF; run 'run_post_layout.sh sdf' first"
    dir=$(new_invocation run)
    icarus_preflight
    for req in "$REQUESTS"/*.json; do
        name=$(basename "$req" .json)
        case "$req" in *.negative.json) want=3 ;; *) want=0 ;; esac
        run_one "$dir" "$req" "$name" "$want" &
        while [ "$(jobs -rp | wc -l)" -ge "$jobs" ]; do wait -n; done
    done
    wait
    for req in "$REQUESTS"/*.json; do
        name=$(basename "$req" .json)
        rc=$(cat "$dir/reports/$name.rc")
        case "$req" in *.negative.json) want=3 ;; *) want=0 ;; esac
        [ "$rc" -eq "$want" ] || bad=$((bad + 1))
    done
    [ "$bad" -eq 0 ] || die "$bad post-layout run(s) did not give their wanted exit status"
}

# control_one <request dir> <test>: one zero-delay run of one test.
control_one() {
    local dir=$1 test=$2 rc=0
    cp "$dir/requests/$test.json" "$dir/reports/$test.request.json"
    sha "$dir/reports/$test.request.json" > "$dir/reports/$test.request.tmp"
    mv "$dir/reports/$test.request.tmp" "$dir/reports/$test.request.sha256"
    klt functional-verification "$dir/requests/$test.json" -o "$dir/out/$test" --format json \
        > "$dir/reports/$test.json" 2> "$dir/reports/$test.err" || rc=$?
    echo "$rc" > "$dir/reports/$test.rc.tmp"
    mv "$dir/reports/$test.rc.tmp" "$dir/reports/$test.rc"
    [ "$rc" -eq 0 ] && echo "zero-delay control $test: passed" \
        || echo "ERROR: zero-delay control $test exited $rc; see $dir/out/$test/ and $dir/reports/$test.err" >&2
}

# control: every test of the top bench on the routed netlist at zero delay,
# one process each, no SDF -- the control the attempt record keeps beside the
# annotated runs. Scratch request documents under flow/build/.
control() {
    local dir test jobs=${POST_LAYOUT_JOBS:-10}
    [ -s "$NETLIST" ] || die "no netlist at $NETLIST; run 'run_post_layout.sh inputs' first"
    dir=$(new_invocation control)
    icarus_preflight
    mkdir -p "$dir/requests"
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

# Serialize mutations to the shared route, models and SDF. Attempt publication
# takes the same shared lock, allowing a snapshot of an in-progress invocation.
case "${1:-}" in
    inputs|sdf|run|control)
        mkdir -p "$SCRATCH"
        exec 9>"$SCRATCH/inputs.lock"
        case "$1" in inputs|sdf) flock -x 9 ;; *) flock -s 9 ;; esac
        ;;
esac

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
