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
#   run_post_layout.sh control [NAME...]  the top tests (every one, or the named ones) on the routed netlist at
#                                zero delay, one process each (the control)
#   run_post_layout.sh pilot REQUEST [BUDGET]
#                                one annotated request, one worker in a session of its own, stopped
#                                BUDGET seconds (default and at most 3600) after the simulator launches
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
KLT_PIN="klayout-tools==0.10.15"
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

# klt 0.10.15 reports a git-ignored input as external, with no path
# (klayout-tools#9460), and the report could then not be published. An
# intent-to-add entry makes each scratch input a repository path without
# committing it. The entries go in a copy of the index kept in the invocation
# directory: the STA and LVS drivers declare the same netlist under separate
# locks, and the checkout's index may hold entries staged by whoever runs this.
# Arguments: <invocation dir> <path>...
declare_inputs() {
    local index private=$PWD/$1/git-index
    shift
    index=$(git rev-parse --path-format=absolute --git-path index)
    # -p: a newer index mtime would hide same-second edits from git.
    if [ -f "$index" ]; then cp -p -- "$index" "$private"; fi
    export GIT_INDEX_FILE="$private"
    git add --force --intent-to-add -- "$@"
}

# The files every post-layout request reads as sources.
GL_SOURCES=("$NETLIST" "$SCRATCH/pdk/primitives.v" "$SCRATCH/pdk/sky130_fd_sc_hd.v")

# Capture the bench identity before publishing the request's start marker.
# At completion, .oracle confirms the digest still matches the starting files.
run_one() {
    local dir=$1 req=$2 name=$3 want=$4 kind=$5 rc=0
    local oracle out=$dir/$name err=$dir/reports/$name.error.json
    if [ "$kind" = control ]; then
        out=$dir/out/$name
        err=$dir/reports/$name.err
    fi
    oracle=$(python3 verification/fv/check_post_layout.py --oracle)
    echo "$oracle" > "$dir/reports/$name.oracle.start"
    cp "$req" "$dir/reports/$name.request.json"
    sha "$dir/reports/$name.request.json" > "$dir/reports/$name.request.tmp"
    mv "$dir/reports/$name.request.tmp" "$dir/reports/$name.request.sha256"
    klt functional-verification "$req" -o "$out" --format json \
        > "$dir/reports/$name.json" 2> "$err" || rc=$?
    if [ "$(python3 verification/fv/check_post_layout.py --oracle)" = "$oracle" ]; then
        echo "$oracle" > "$dir/reports/$name.oracle"
    else
        echo "ERROR: $name: the bench or oracle files changed during the run" >> "$err"
        rc=99
    fi
    echo "$rc" > "$dir/reports/$name.rc.tmp"
    mv "$dir/reports/$name.rc.tmp" "$dir/reports/$name.rc"
    if [ "$rc" -ne "$want" ]; then
        echo "ERROR: $name exited $rc (wanted $want); see $out/ and $err" >&2
        tail -5 "$err" >&2 || true
    else
        echo "$name: exit $rc, report $dir/reports/$name.json"
    fi
}

# An annotated positive must exit 0, a negative 3 (status "fail").
expected_exit() {
    case "$1:$2" in
        run:*.negative) echo 3 ;;
        *) echo 0 ;;
    esac
}

# Schedule the selected requests and check every scheduled exit, including a
# missing result when a worker dies. Each invocation starts with empty reports.
run_requests() {
    local dir=$1 kind=$2 req name rc jobs=${POST_LAYOUT_JOBS:-10} bad=0
    local -A expected=()
    [[ "$jobs" =~ ^[1-9][0-9]*$ ]] || die "POST_LAYOUT_JOBS must be a positive integer"
    shift 2
    for req in "$@"; do
        name=$(basename "$req" .json)
        expected[$name]=$(expected_exit "$kind" "$name")
        run_one "$dir" "$req" "$name" "${expected[$name]}" "$kind" &
        while [ "$(jobs -rp | wc -l)" -ge "$jobs" ]; do wait -n || true; done
    done
    wait
    for name in "${!expected[@]}"; do
        rc=$(cat "$dir/reports/$name.rc" 2>/dev/null) || rc=missing
        if [ "$rc" != "${expected[$name]}" ]; then
            echo "ERROR: $kind $name exit status: $rc (wanted ${expected[$name]})" >&2
            bad=$((bad + 1))
        fi
    done
    [ "$bad" -eq 0 ] || die "$bad $kind request(s) did not give their wanted exit status"
}

run() {
    local dir
    [ -s "$SCRATCH/sdf_export/export.json" ] || die "no export receipt; run 'run_post_layout.sh sdf' first"
    [ -s "$SDF" ] || die "no SDF at $SDF; run 'run_post_layout.sh sdf' first"
    dir=$(new_invocation run)
    icarus_preflight
    declare_inputs "$dir" "${GL_SOURCES[@]}" "$SDF"
    run_requests "$dir" run "$REQUESTS"/*.json
}

# pilot: one request, one worker, a finite budget counted from the launch of
# the simulator. The worker leads its own session, so the budget stops the
# tool and the simulator together. reports/<name>.pilot.json keeps the stage
# marks as first observed in that session, the simulator's CPU time and memory
# once a minute, the exit status and the input identities.
pilot() {
    local req=$1 budget=${2:-3600} dir name klt_version
    [ -s "$SCRATCH/sdf_export/export.json" ] || die "no export receipt; run 'run_post_layout.sh sdf' first"
    [ -s "$SDF" ] || die "no SDF at $SDF; run 'run_post_layout.sh sdf' first"
    [ -f "$req" ] || die "no request $req"
    [[ "$budget" =~ ^[1-9][0-9]*$ ]] && [ "$budget" -le 3600 ] || die "the budget is 1..3600 seconds"
    dir=$(new_invocation run)
    icarus_preflight
    klt_version=$(klt --version) || die "cannot run the pinned $KLT_PIN"
    name=$(basename "$req" .json)
    declare_inputs "$dir" "${GL_SOURCES[@]}" "$SDF"
    export KLT_PIN COCOTB NUMPY
    export -f run_one klt sha
    exec python3 verification/fv/pilot_post_layout.py "$dir" "$req" "$(expected_exit run "$name")" \
        "$budget" "$klt_version" "$SCRATCH/sdf_export/export.json"
}

# control [NAME...]: every test of the top bench, or the named tests, on the
# routed netlist at zero delay, one process each, no SDF -- the control the
# attempt record keeps beside the annotated runs. Scratch request documents
# under flow/build/.
control() {
    local dir
    [ -s "$NETLIST" ] || die "no netlist at $NETLIST; run 'run_post_layout.sh inputs' first"
    dir=$(new_invocation control)
    icarus_preflight
    mkdir -p "$dir/requests"
    declare_inputs "$dir" "${GL_SOURCES[@]}"
    ${PYTHON:-.venv/bin/python} - "$dir" "$@" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, "verification/fv")
import suite
d = Path(sys.argv[1]).resolve()
selected = set(sys.argv[2:])
unknown = selected - {b["name"] for b in suite.POST_LAYOUT}
assert not unknown, f"not top tests of suite.POST_LAYOUT: {sorted(unknown)}"
for b in suite.POST_LAYOUT:
    if selected and b["name"] not in selected:
        continue
    req = suite.post_layout_request(b, relative_to=d / "requests")
    del req["options"]["sdf"]
    (d / "requests" / f"{b['name']}.json").write_text(json.dumps(req, indent=2) + "\n")
PY
    run_requests "$dir" control "$dir"/requests/*.json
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
    inputs|sdf|run|control|pilot)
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
    control) shift; control "$@" ;;
    pilot) shift; pilot "$@" ;;
    record) shift; record "$@" ;;
    check) check ;;
    *) die "usage: verification/fv/run_post_layout.sh {inputs|sdf|requests|run|control|pilot REQUEST [BUDGET]|record [--attempt]|check}" ;;
esac
