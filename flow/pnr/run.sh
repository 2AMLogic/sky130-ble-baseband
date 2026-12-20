#!/usr/bin/env bash
# Place-and-route driver for baseband_top (T1 item 2).
#
#   flow/pnr/run.sh prepare    item-1 netlist, checked against its receipt -> tie-mapped route input
#   flow/pnr/run.sh route      prepare, then `klt place-and-route flow/pnr/request.json`
#   flow/pnr/run.sh reproduce  route from clean scratch, then compare with the committed evidence
#   flow/pnr/run.sh check      no OpenROAD: fresh route input vs the committed report, stream vs envelope
#   flow/pnr/run.sh attest     commit the scratch run's stream and report; mint the item-2 envelope
#
# Everything generated lands under flow/build/pnr/ (gitignored), which is where
# request.json's relative paths point. Tools are the flow/versions.mk pins and
# the klayout-tools signoff pin; PDK_ROOT overrides the PDK root,
# OPENROAD_THREADS the pinned OpenROAD thread count (default 8).
set -euo pipefail
cd "$(dirname "$0")/../.."

# The klt pin below is scanned by verification/tool_pins.py and must equal the
# version .github/workflows/signoff.yml installs.
KLT_PIN="klayout-tools==0.9.2"
RECEIPT=flow/synth/netlist-artifact.json
LIBREC=flow/synth/liberty_record.txt
REQUEST=flow/pnr/request.json
REPORT=manifests/reports/pnr.json
ENVELOPE=manifests/item2-attestation.json
MANIFEST=manifests/sky130-ble-baseband.json
STREAM=layout/baseband_top.gds
SCRATCH=flow/build/pnr
ITEM1=$SCRATCH/item1/baseband_top_netlist.v
PREP=$SCRATCH/route_input
ROUTE_INPUT=$PREP/baseband_top_route_input.v
OUT=$SCRATCH/out

mk() { sed -n "s/^$1 *:= *//p" flow/versions.mk; }
VARIANT=$(mk PDK_VARIANT)
LIBNAME=$(mk STD_CELL_LIB)
export PDK_ROOT=${PDK_ROOT:-$HOME/.ciel/ciel/sky130/versions/$(mk PDK_REV)}
LIB=$PDK_ROOT/$VARIANT/libs.ref/$LIBNAME/lib/${LIBNAME}__$(mk LIB_CORNER).lib

klt() { uvx --from "$KLT_PIN" klt "$@"; }
die() { echo "ERROR: $*" >&2; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }

pins() {
    [ -f "$LIB" ] || die "pinned liberty not found: $LIB"
    [ "$(sha "$LIB")" = "$(sed -n 's/^liberty_sha256: //p' "$LIBREC")" ] || die "$LIB is not the liberty recorded in $LIBREC"
    [ "$(yosys -V)" = "$(sed -n 's/^yosys: //p' "$LIBREC")" ] || die "yosys is not the build recorded in $LIBREC: $(yosys -V)"
    [ "$(openroad -version | head -1 | tr -d '[:space:]')" = "$(mk OPENROAD_VERSION | tr -d '[:space:]')" ] || die "openroad is not the flow/versions.mk pin: $(openroad -version | head -1)"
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
        "$PREP/stat_item1.txt" "$PREP/stat_route_input.txt" > "$PREP/route_input.json"
    echo "route input: $ROUTE_INPUT"
    echo "  sha256 $(sha "$ROUTE_INPUT"), $(stat -c %s "$ROUTE_INPUT") bytes"
}

route() {
    prepare
    if [ -e "$OUT" ] && [ -n "$(ls -A "$OUT")" ]; then
        die "$OUT is not empty; move it aside first (klt keeps prior evidence)"
    fi
    OPENROAD_REAL=$(command -v openroad) || die "openroad not on PATH"
    export OPENROAD_REAL
    export OPENROAD_THREADS=${OPENROAD_THREADS:-8}
    PATH="$PWD/flow/pnr/bin:$PATH"
    echo "klt place-and-route: $OPENROAD_THREADS OpenROAD threads, error output in $SCRATCH/pnr.error.json"
    local rc=0
    klt place-and-route "$REQUEST" --pdk "$VARIANT" --pdk-root "$PDK_ROOT" --format json \
        > "$SCRATCH/pnr.json" 2> "$SCRATCH/pnr.error.json" || rc=$?
    [ "$rc" -eq 0 ] || { cat "$SCRATCH/pnr.error.json" >&2; die "klt place-and-route exited $rc"; }
    python3 flow/pnr/report_check.py "$SCRATCH/pnr.json" "$(sha "$ROUTE_INPUT")"
}

reproduce() {
    route
    python3 flow/pnr/report_check.py "$SCRATCH/pnr.json" --compare "$REPORT" --stream "$STREAM"
}

check() {
    prepare
    klt place-and-route "$REQUEST" --pdk "$VARIANT" --pdk-root "$PDK_ROOT" --check "$REPORT"
    python3 flow/pnr/evidence_check.py "$STREAM" "$ENVELOPE" "$MANIFEST"
}

# Commit the scratch run's stream and report, mint the item-2 envelope that
# binds the stream by hash, cite it in the block manifest and regenerate the
# verdict of record. REGENERATED_HASH (sha256 of an independent `route` run's
# stream) adds the regeneration claim to the envelope.
attest() {
    [[ -f "$SCRATCH/pnr.json" && -f "$OUT/baseband_top.gds" ]] || die "run 'flow/pnr/run.sh route' first"
    cp "$OUT/baseband_top.gds" "$STREAM"
    cp "$SCRATCH/pnr.json" "$REPORT"
    local claim=()
    [ -z "${REGENERATED_HASH:-}" ] || claim=(--generator "flow/pnr/run.sh route" --regenerated-hash "$REGENERATED_HASH")
    klt signoff --attest 2 --input "$STREAM" "${claim[@]}" -o "$ENVELOPE"
    python3 - "$ENVELOPE" "$MANIFEST" <<'PY'
import json, sys
envelope, manifest = sys.argv[1:]
bound = json.load(open(envelope))["provenance"]["input"]["content_hash"]
doc = json.load(open(manifest))
doc["evidence"]["2"] = {"file": envelope, "content_hash": bound}
with open(manifest, "w") as fh:
    json.dump(doc, fh, indent=2)
    fh.write("\n")
PY
    local rc=0
    klt signoff --manifest "$MANIFEST" --format json > manifests/sky130-ble-baseband.signoff.json || rc=$?
    [ "$rc" -eq 3 ] || [ "$rc" -eq 0 ] || die "klt signoff exited $rc"
    python3 flow/pnr/evidence_check.py "$STREAM" "$ENVELOPE" "$MANIFEST"
    echo "verdict of record regenerated (klt signoff exit $rc)"
}

case "${1:-}" in
    prepare) prepare ;;
    route) route ;;
    reproduce) reproduce ;;
    check) check ;;
    attest) attest ;;
    *) die "usage: flow/pnr/run.sh {prepare|route|reproduce|check|attest}" ;;
esac
