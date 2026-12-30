#!/usr/bin/env bash
# Standalone multi-corner STA on the routed baseband_top (T1 item 5,
# spec/timing-and-area.md section 2).
#
#   flow/sta/run.sh inputs    routed DEF and as-built netlist from the artifact store, checked against their receipt
#   flow/sta/run.sh sta       inputs, pins, klt sta flow/sta/request.json on the routed DEF: the signoff run
#   flow/sta/run.sh estimate  inputs, pins, klt sta flow/sta/estimate.json on the as-built netlist
#   flow/sta/run.sh record    publish a completed run: report, record, citation, verdict of record
#                             (record STEM, or record STEM --failed NAME for a run klt did not complete)
#   flow/sta/run.sh verdict   regenerate the verdict of record the way CI grades it, without flow/build/
#   flow/sta/run.sh check     no OpenROAD, klt or PDK: the committed evidence against the requests, receipt and manifest
#
# Everything generated lands under flow/build/sta/ (gitignored) and klt's own
# run tree flow/sta/.klt/, which every run starts clean. Tools are the
# flow/versions.mk pins and the klayout-tools signoff pin; PDK_ROOT overrides
# the PDK root. `record` and `check` need no engine: the signoff CI job runs
# `check` on bare Python.
set -euo pipefail
cd "$(dirname "$0")/../.."

# The klt pin below is scanned by verification/tool_pins.py and must equal the
# version .github/workflows/signoff.yml installs.
KLT_PIN="klayout-tools==0.10.15"
MANIFEST=manifests/sky130-ble-baseband.json
SCRATCH=flow/build/sta
LOGS=flow/sta/.klt
export PDK_ROOT=${PDK_ROOT:-$HOME/.ciel/ciel/sky130/versions/$(sed -n 's/^PDK_REV *:= *//p' flow/versions.mk)}

klt() { uvx --from "$KLT_PIN" klt "$@"; }
die() { echo "ERROR: $*" >&2; exit 1; }
sha() { sha256sum "$1" | cut -d' ' -f1; }
mk() { sed -n "s/^$1 *:= *//p" flow/versions.mk; }
VARIANT=$(mk PDK_VARIANT)
# The receipt, the Liberty record and the requests are sta_check.py's constants.
sta() { python3 -c 'import sys; sys.path.insert(0, "flow/sta"); import sta_check; print(getattr(sta_check, sys.argv[1]))' "$1"; }
RECEIPT=$(sta RECEIPT)
LIBERTIES=$(sta LIBERTIES)
digest() { python3 -c 'import sys; sys.path.insert(0, "flow/sta"); import sta_check; print(sta_check.receipt_digest(sys.argv[1]))' "$1"; }
# request_of <stem>: the committed request a stem names (routed -> flow/sta/request.json).
request_of() { python3 -c 'import sys; sys.path.insert(0, "flow/sta"); import sta_check; print(sta_check.REQUESTS[sys.argv[1]])' "$1"; }

# artifact <name>: the bytes RECEIPT names under that repository-relative name,
# from the artifact store unless a file on disk already hashes to them.
artifact() {
    local name=$1 want
    want=$(digest "$name")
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
    artifact flow/build/pnr/out/baseband_top.def
    artifact flow/build/pnr/out/baseband_top.v
}

pins() {
    python3 flow/pnr/pdk_check.py "$PDK_ROOT/$VARIANT" "$VARIANT" "$(mk PDK_REV)"
    OPENROAD_REAL=$(command -v openroad) || die "openroad not on PATH"
    version=$("$OPENROAD_REAL" -version | head -1 | tr -d '[:space:]')
    [ "$version" = "$(mk OPENROAD_VERSION | tr -d '[:space:]')" ] || die "openroad is not the flow/versions.mk pin: $version"
    mkdir -p "$SCRATCH"
    python3 flow/sta/liberties.py "$PDK_ROOT/$VARIANT" "$(mk PDK_REV)" > "$SCRATCH/liberties.json"
    if [ -f "$LIBERTIES" ]; then
        cmp "$LIBERTIES" "$SCRATCH/liberties.json" || die "the six Used Liberty files are not those $LIBERTIES records"
    fi
    echo "pins OK: openroad $version, $VARIANT $(mk PDK_REV), six Liberty files as $LIBERTIES records"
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

run() { # <stem>
    local stem=$1 request request_sha rc=0 failed="$SCRATCH/$1.failed" completed="$SCRATCH/$1.completed"
    local execution="$SCRATCH/$1.execution.json"
    request=$(request_of "$stem")
    mkdir -p "$SCRATCH"
    # klt writes both requests' sessions beside the requests. Serialize runs
    # with publication until the current run has its own transcripts.
    exec 9>>"$SCRATCH/publish.lock"
    flock -x 9
    inputs
    pins
    rm -rf "$LOGS" "$failed" "$completed"
    request_sha=$(sha "$request")
    python3 -c 'import json, sys; sys.path.insert(0, "flow/sta"); import publish
print(json.dumps(publish.execution_metadata(sys.argv[1], sys.argv[2]), indent=2))' \
        "$KLT_PIN" "$version" > "$execution"
    declare_inputs flow/build/pnr/out/baseband_top.def flow/build/pnr/out/baseband_top.v
    klt sta "$request" --pdk "$VARIANT" --pdk-root "$PDK_ROOT" --format json \
        > "$SCRATCH/$stem.json" 2> "$SCRATCH/$stem.error.json" || rc=$?
    if [ "$rc" -ne 0 ]; then
        if [ -d "$LOGS/sta" ]; then
            mv "$LOGS/sta" "$failed"
            printf '%s\n' "$request_sha" > "$failed/request.sha256"
            mv "$execution" "$failed/execution.json"
        fi
        echo "ERROR: klt sta $request exited $rc (any engine logs under $failed/, error in $SCRATCH/$stem.error.json):" >&2
        python3 -c 'import json, sys
text = open(sys.argv[1]).read()
try:
    message = str((json.loads(text).get("error") or {}).get("message", text))
except ValueError:
    message = text  # an uncaught exception in klt: a traceback, not an error document
print("\n".join(message.splitlines()[-3:]))' "$SCRATCH/$stem.error.json" >&2
        exit "$rc"
    fi
    [ "$(sha "$request")" = "$request_sha" ] || die "$request changed during the $stem run"
    python3 flow/sta/sta_check.py "$SCRATCH/$stem.json" --request "$request"
    mv "$LOGS/sta" "$completed"
    printf '%s\n' "$request_sha" > "$completed/request.sha256"
    sha "$SCRATCH/$stem.json" > "$completed/report.sha256"
    mv "$execution" "$completed/execution.json"
}

check() {
    local stem report cited
    cited=$(python3 -c 'import sys; sys.path.insert(0, "flow/sta"); import sta_check
print(sta_check.sta_citation(sys.argv[1])["file"])' "$MANIFEST")
    [ -f "$cited" ] || die "missing cited STA report: $cited"
    stem=${cited##*/}
    stem=${stem%.json}
    python3 flow/sta/sta_check.py "$cited" --request "$(request_of "$stem")" \
        --manifest "$MANIFEST" --record "flow/sta/records/$stem/record.json"
    for stem in routed estimate; do
        report=manifests/reports/sta/$stem.json
        [[ "$report" != "$cited" && -f "$report" ]] || continue
        python3 flow/sta/sta_check.py "$report" --request "$(request_of "$stem")"
    done
}

case "${1:-}" in
    inputs) inputs ;;
    sta) run routed ;;
    estimate) run estimate ;;
    record) shift
        case "${1:-}" in routed|estimate) ;; *) die "usage: flow/sta/run.sh record {routed|estimate} [--failed NAME]" ;; esac
        python3 flow/sta/publish.py "$KLT_PIN" "$@" ;;
    verdict) python3 flow/sta/publish.py "$KLT_PIN" verdict ;;
    check) check ;;
    *) die "usage: flow/sta/run.sh {inputs|sta|estimate|record|verdict|check}" ;;
esac
