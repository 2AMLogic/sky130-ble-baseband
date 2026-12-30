#!/usr/bin/env bash
# Place-and-route driver for baseband_top (T1 item 2).
#
#   flow/pnr/run.sh prepare    item-1 netlist, checked against its receipt -> tie-mapped route input
#   flow/pnr/run.sh route      prepare, `klt place-and-route flow/pnr/request.json`, then the OASIS
#   flow/pnr/run.sh reproduce  route from clean scratch, then compare with the committed evidence
#   flow/pnr/run.sh check      no OpenROAD: fresh route input vs the committed report, stream vs envelope
#   flow/pnr/run.sh attest     commit the scratch run's stream and report; mint the item-2 envelope
#
# Everything generated lands under flow/build/pnr/ (gitignored), which is where
# request.json's relative paths point. Tools are the flow/versions.mk pins and
# the klayout-tools signoff pin; PDK_ROOT overrides the PDK root,
# OPENROAD_THREADS the pinned OpenROAD thread count (default 8). The OpenROAD
# shim in flow/pnr/bin/ pins that count and sources
# flow/pnr/global_route_hook.tcl before every stage script klt generates.
#
# The committed stream is OASIS. The engine's GDS (174 MB) is bound to the
# report by digest at route completion and stays in the scratch; flow/pnr/
# to_oasis.py converts it in the pinned KLayout (16.5 MB), reads it back and
# proves it holds the same layout. KLAYOUT_PYTHON names the interpreter that
# provides the pinned KLayout module; unset, uvx installs both pins.
set -euo pipefail
cd "$(dirname "$0")/../.."

# The klt pin below is scanned by verification/tool_pins.py and must equal the
# version .github/workflows/signoff.yml installs.
KLT_PIN="klayout-tools==0.10.15"
# report_check.py also reads this pin for conversion and validation.
KLAYOUT_PIN="0.30.14"
RECEIPT=flow/synth/netlist-artifact.json
LIBREC=flow/synth/liberty_record.txt
REQUEST=flow/pnr/request.json
REPORT=manifests/reports/pnr.json
ENVELOPE=manifests/item2-attestation.json
MANIFEST=manifests/sky130-ble-baseband.json
STREAM=layout/baseband_top.oas
SCRATCH=flow/build/pnr
ITEM1=$SCRATCH/item1/baseband_top_netlist.v
PREP=$SCRATCH/route_input
ROUTE_INPUT=$PREP/baseband_top_route_input.v
OUT=$SCRATCH/out

mk() { sed -n "s/^$1 *:= *//p" flow/versions.mk; }
VARIANT=$(mk PDK_VARIANT)
REVISION=$(mk PDK_REV)
LIBNAME=$(mk STD_CELL_LIB)
export PDK_ROOT=${PDK_ROOT:-$HOME/.ciel/ciel/sky130/versions/$REVISION}
LIB=$PDK_ROOT/$VARIANT/libs.ref/$LIBNAME/lib/${LIBNAME}__$(mk LIB_CORNER).lib

klt() { uvx --from "$KLT_PIN" --with "klayout==$KLAYOUT_PIN" klt "$@"; }
die() { echo "ERROR: $*" >&2; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }

pins() {
    python3 flow/pnr/pdk_check.py "$PDK_ROOT/$VARIANT" "$VARIANT" "$REVISION"
    [ -f "$LIB" ] || die "pinned liberty not found: $LIB"
    [ "$(sha "$LIB")" = "$(sed -n 's/^liberty_sha256: //p' "$LIBREC")" ] || die "$LIB is not the liberty recorded in $LIBREC"
    [ "$(yosys -V)" = "$(sed -n 's/^yosys: //p' "$LIBREC")" ] || die "yosys is not the build recorded in $LIBREC: $(yosys -V)"
}

item1() {
    if [ -f "$ITEM1" ] && python3 flow/synth/check_artifact.py "$RECEIPT" "$ITEM1" 2>/dev/null; then
        echo "item-1 netlist: $ITEM1 (cached, matches the receipt)"
        return
    fi
    mkdir -p "$(dirname "$ITEM1")"
    rm -f "$ITEM1"
    if klt artifact get "$RECEIPT" -o "$ITEM1"; then
        echo "item-1 netlist: retrieved through the artifact broker"
    else
        echo "item-1 netlist: regenerating with make synth"
        make synth SYNTH_BUILD=$SCRATCH/synth NETLIST=$SCRATCH/synth/netlist.v LIBREC=$SCRATCH/synth/liberty_record.txt
        cmp "$LIBREC" "$SCRATCH/synth/liberty_record.txt"
        cp "$SCRATCH/synth/netlist.v" "$ITEM1"
    fi
    python3 flow/synth/check_artifact.py "$RECEIPT" "$ITEM1"
}

prepare() {
    pins
    item1
    rm -rf "$PREP"
    mkdir -p "$PREP"
    PREP_LIB=$LIB PREP_ITEM1=$ITEM1 PREP_OUT=$PREP PREP_NETLIST=$PREP/baseband_top_tied.v \
        yosys -q -l $PREP/prepare.log -c flow/pnr/prepare.ys
    # OpenSTA's Verilog reader rejects `signed` on a declaration (STA-0171) and
    # no Yosys pass clears it; in a mapped netlist it carries no logic.
    sed -E 's/^([[:space:]]*(input|output|inout|wire|reg|logic)[[:space:]]+)signed[[:space:]]+/\1/' \
        "$PREP/baseband_top_tied.v" > "$ROUTE_INPUT"
    python3 flow/pnr/check_route_input.py "$ITEM1" "$ROUTE_INPUT" \
        "$PREP/stat_item1.txt" "$PREP/stat_route_input.txt" "$PREP/cell_ports.json" > "$PREP/route_input.json"
    echo "route input: $ROUTE_INPUT"
    echo "  sha256 $(sha "$ROUTE_INPUT"), $(stat -c %s "$ROUTE_INPUT") bytes"
}

route() (
    OPENROAD_REAL=$(command -v openroad) || die "openroad not on PATH"
    version=$("$OPENROAD_REAL" -version | head -1 | tr -d '[:space:]')
    [ "$version" = "$(mk OPENROAD_VERSION | tr -d '[:space:]')" ] || die "openroad is not the flow/versions.mk pin: $version"
    prepare
    if [ -e "$OUT" ] && [ -n "$(ls -A "$OUT")" ]; then
        die "$OUT is not empty; move it aside first (klt keeps prior evidence)"
    fi
    export OPENROAD_REAL
    export OPENROAD_THREADS=${OPENROAD_THREADS:-8}
    PATH="$PWD/flow/pnr/bin:$PATH"
    echo "klt place-and-route: $OPENROAD_THREADS OpenROAD threads, error output in $SCRATCH/pnr.error.json"
    local rc=0
    # The router resolves paths relative to the request. Keep a private copy
    # beside it so edits during a long run cannot change the reported digest.
    run_request=$(mktemp "${REQUEST%.json}.XXXXXXXX.json")
    trap 'rm -f -- "$run_request"' EXIT
    cp "$REQUEST" "$run_request"
    klt place-and-route "$run_request" --pdk "$VARIANT" --pdk-root "$PDK_ROOT" --format json \
        > "$SCRATCH/pnr.json" 2> "$SCRATCH/pnr.error.json" || rc=$?
    [ "$rc" -eq 0 ] || { cat "$SCRATCH/pnr.error.json" >&2; die "klt place-and-route exited $rc"; }
    python3 flow/pnr/report_check.py "$SCRATCH/pnr.json" "$(sha "$ROUTE_INPUT")" \
        --request "$run_request" --record-stream "$OUT/baseband_top.gds"
)

reproduce() {
    route
    python3 flow/pnr/report_check.py "$SCRATCH/pnr.json" "$(sha "$ROUTE_INPUT")" --compare "$REPORT" --stream "$STREAM"
}

check() {
    prepare
    klt place-and-route "$REQUEST" --pdk "$VARIANT" --pdk-root "$PDK_ROOT" --check "$REPORT"
    python3 flow/pnr/report_check.py "$REPORT" "$(sha "$ROUTE_INPUT")" --stream "$STREAM"
    python3 flow/pnr/evidence_check.py "$STREAM" "$ENVELOPE" "$MANIFEST" "$REPORT"
}

# Commit the scratch run's stream and report, mint the item-2 envelope that
# binds the stream by hash, cite it in the block manifest and regenerate the
# verdict of record. REGENERATED_HASH (sha256 of an independent `route` run's
# OASIS stream) adds the regeneration claim to the envelope.
attest() {
    [[ -f "$SCRATCH/pnr.json" && -f "$OUT/baseband_top.gds" ]] || die "run 'flow/pnr/run.sh route' first"
    prepare
    klt place-and-route "$REQUEST" --pdk "$VARIANT" --pdk-root "$PDK_ROOT" --check "$SCRATCH/pnr.json"
    python3 flow/pnr/attest.py "$KLT_PIN" "$(sha "$ROUTE_INPUT")" "$SCRATCH" \
        "$REPORT" "$STREAM" "$ENVELOPE" "$MANIFEST" manifests/sky130-ble-baseband.signoff.json
}

case "${1:-}" in
    prepare) prepare ;;
    route) route ;;
    reproduce) reproduce ;;
    check) check ;;
    attest) attest ;;
    *) die "usage: flow/pnr/run.sh {prepare|route|reproduce|check|attest}" ;;
esac
