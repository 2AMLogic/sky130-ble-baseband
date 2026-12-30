#!/usr/bin/env bash
# LVS driver for the routed baseband_top (T1 item 4).
#
#   flow/lvs/run.sh inputs    as-built netlist from the artifact store, checked against its receipt
#   flow/lvs/run.sh lvs       inputs, pins, `klt lvs flow/lvs/request.json`: the signoff run
#   flow/lvs/run.sh record [DIR]
#                             publish a completed run: report, record, citation, verdict of record;
#                             DIR is a collected completed/ directory, else the local one
#   flow/lvs/run.sh verdict   regenerate the verdict of record the way CI grades it, without flow/build/
#   flow/lvs/run.sh check     no klt or PDK: the committed evidence against the request, receipts and manifest
#   flow/lvs/run.sh verify    inputs, then `klt lvs --check` on the committed report
#
# Run outputs land under flow/build/lvs/ and flow/lvs/.klt/lvs/. Tools are the
# flow/versions.mk pins and the klayout-tools signoff pin with the KLayout pin
# flow/pnr/run.sh names; PDK_ROOT overrides the PDK root. The layout is the
# committed stream, layout/baseband_top.oas. The reference is the as-built
# netlist of the route that wrote it: it lives in the artifact store under the
# route-outputs receipt, and `inputs` writes it to the path the request names.
# `check` reads the committed report and never the netlist, so the signoff CI
# job runs it without the artifact store; `verify` re-hashes both of the
# committed report's inputs through klt and needs them on disk.
set -euo pipefail
cd "$(dirname "$0")/../.."

# The klt pin below is scanned by verification/tool_pins.py and must equal the
# version .github/workflows/signoff.yml installs.
KLT_PIN="klayout-tools==0.10.15"
KLAYOUT_PIN=$(sed -n 's/^KLAYOUT_PIN="\([^"]*\)"$/\1/p' flow/pnr/run.sh)
REQUEST=flow/lvs/request.json
SCRATCH=flow/build/lvs
COMPLETED=$SCRATCH/completed
NETLIST=flow/build/pnr/out/baseband_top.v
REPORT=manifests/reports/lvs/baseband_top.json
export PDK_ROOT=${PDK_ROOT:-$HOME/.ciel/ciel/sky130/versions/$(sed -n 's/^PDK_REV *:= *//p' flow/versions.mk)}
# klt expands $PDK_ROOT in the request before resolving paths against flow/lvs/.
[[ $PDK_ROOT = /* ]] || PDK_ROOT="$PWD/$PDK_ROOT"

klt() { uvx --from "$KLT_PIN" --with "klayout==$KLAYOUT_PIN" klt "$@"; }
die() { echo "ERROR: $*" >&2; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
mk() { sed -n "s/^$1 *:= *//p" flow/versions.mk; }
lvs_py() { python3 -c 'import sys; sys.path.insert(0, "flow/lvs"); import lvs_check; print(getattr(lvs_check, sys.argv[1]))' "$1"; }
digest() { python3 -c 'import sys; sys.path.insert(0, "flow/lvs"); import lvs_check; print(lvs_check.receipt_digest(sys.argv[1]))' "$1"; }

# artifact <name>: the bytes the route-outputs receipt names under that
# repository-relative name, from the artifact store unless a file on disk
# already hashes to them.
artifact() {
    local name=$1 want
    want=$(digest "$name")
    if [ -f "$name" ] && [ "$(sha "$name")" = "$want" ]; then
        echo "$name: on disk, matches the route-outputs receipt"
        return
    fi
    mkdir -p "$(dirname "$name")"
    klt artifact get "$(lvs_py RECEIPT)#$want" -o "$name" --force \
        || die "cannot fetch $name from the artifact store; 'flow/pnr/run.sh route' regenerates it"
    [ "$(sha "$name")" = "$want" ] || die "$name is not the bytes the route-outputs receipt names"
    echo "$name: retrieved through the artifact broker, SHA-256 verified"
}

inputs() {
    artifact "$NETLIST"
}

pins() {
    local variant lib spice lef
    variant=$(mk PDK_VARIANT)
    lib=$(mk STD_CELL_LIB)
    python3 flow/pnr/pdk_check.py "$PDK_ROOT/$variant" "$variant" "$(mk PDK_REV)"
    spice="$PDK_ROOT/$variant/libs.ref/$lib/spice/$lib.spice"
    [ -f "$spice" ] \
        || die "the library's pin-order source is not under $PDK_ROOT"
    [ "$(sha "$spice")" = "$(lvs_py PIN_ORDER_SHA256)" ] || die "unexpected pin-order SPICE file: $spice"
    lef="$PDK_ROOT/$variant/libs.ref/$lib/lef/$lib.lef"
    [ "$(sha "$lef")" = "$(lvs_py LEF_SHA256)" ] || die "unexpected library LEF: $lef"
    echo "pins OK: $PDK_ROOT/$(mk PDK_VARIANT), open_pdks $(mk PDK_REV)"
}

# klt 0.10.15 reports a git-ignored input as external, with no path
# (klayout-tools#9460), and nothing could then name or re-hash it. An
# intent-to-add entry makes the receipt-verified scratch input a repository
# path without committing it. It goes in a copy of the index private to this
# run: the STA and LVS drivers declare the same netlist under separate locks,
# and the checkout's index may hold entries staged by whoever runs this.
declare_inputs() {
    local index
    index=$(git rev-parse --path-format=absolute --git-path index)
    RUN_INDEX=$(mktemp -d)
    trap 'rm -rf -- "$RUN_INDEX"' EXIT
    # -p: a newer index mtime would hide same-second edits from git.
    if [ -f "$index" ]; then cp -p -- "$index" "$RUN_INDEX/index"; fi
    export GIT_INDEX_FILE="$RUN_INDEX/index"
    git add --force --intent-to-add -- "$@"
}

lvs() {
    local rc=0 request_sha started finished
    mkdir -p "$SCRATCH"
    exec 9>>"$SCRATCH/publish.lock"
    flock -x 9
    inputs
    pins
    rm -rf "$COMPLETED"
    request_sha=$(sha "$REQUEST")
    python3 flow/lvs/publish.py "$KLT_PIN" "$KLAYOUT_PIN" execution "$request_sha" > "$SCRATCH/execution.json"
    declare_inputs "$NETLIST"
    started=$(date -u +%s)
    klt lvs "$REQUEST" --format json --progress \
        > "$SCRATCH/baseband_top.json" 2> "$SCRATCH/baseband_top.stderr.log" || rc=$?
    finished=$(date -u +%s)
    if [ "$rc" -lt 0 ] || [ "$rc" -gt 4 ] || [ ! -s "$SCRATCH/baseband_top.json" ]; then
        echo "ERROR: klt lvs $REQUEST exited $rc after $((finished - started)) s; its progress output is in $SCRATCH/baseband_top.stderr.log" >&2
        exit 1
    fi
    [ "$(sha "$REQUEST")" = "$request_sha" ] || die "$REQUEST changed during the run"
    python3 flow/lvs/lvs_check.py "$SCRATCH/baseband_top.json"
    mkdir -p "$COMPLETED"
    printf '%s\n' "$((finished - started))" > "$COMPLETED/elapsed_s"
    mv "$SCRATCH/execution.json" "$SCRATCH/baseband_top.json" "$SCRATCH/baseband_top.stderr.log" "$COMPLETED/"
    echo "klt lvs exited $rc after $((finished - started)) s; both verdicts match, report retained under $COMPLETED"
}

case "${1:-}" in
    inputs) inputs ;;
    lvs) lvs ;;
    record) python3 flow/lvs/publish.py "$KLT_PIN" "$KLAYOUT_PIN" publish "${@:2}" ;;
    verdict) python3 flow/lvs/publish.py "$KLT_PIN" "$KLAYOUT_PIN" verdict ;;
    check) python3 flow/lvs/lvs_check.py "$REPORT" --manifest --record ;;
    verify)
        inputs
        klt lvs --check "$REPORT" ;;
    *) die "usage: flow/lvs/run.sh {inputs|lvs|record [DIR]|verdict|check|verify}" ;;
esac
