# shellcheck shell=bash
# Route-output retrieval shared by the LVS, STA and post-layout drivers. Sourced
# by their `inputs` functions, from the repository root; the caller defines
# `klt` (its pinned wrapper), `die` and `sha`.

# route_artifact <receipt> <name>: the bytes <receipt> names under that
# repository-relative name, from the artifact store unless a file on disk
# already hashes to them. The receipt must name it exactly once.
route_artifact() {
    local receipt=$1 name=$2 want
    want=$(python3 -c 'import json, sys
receipt, name = sys.argv[1:]
entries = [e for e in json.load(open(receipt))["entries"] if e.get("name") == name]
if len(entries) != 1:
    sys.exit(f"ERROR: {receipt} names {name} {len(entries)} times, expected once")
print(entries[0]["sha256"])' "$receipt" "$name")
    if [ -f "$name" ] && [ "$(sha "$name")" = "$want" ]; then
        echo "$name: on disk, matches $receipt"
        return
    fi
    mkdir -p "$(dirname "$name")"
    klt artifact get "$receipt#$want" -o "$name" --force \
        || die "cannot fetch $name from the artifact store; 'flow/pnr/run.sh route' regenerates it"
    [ "$(sha "$name")" = "$want" ] || die "$name is not the bytes $receipt names"
    echo "$name: retrieved through the artifact broker, SHA-256 verified"
}
