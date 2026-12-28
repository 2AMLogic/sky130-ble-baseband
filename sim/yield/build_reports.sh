#!/usr/bin/env bash
# Rebuild the item-6 `klt yield` reports from the committed sweep counts:
#     sim/yield/build_reports.sh
# Needs git, uv and cargo. The released yield extension cannot read count
# entries (2AMLogic/klayout-tools#11109), so it is built from the source commit
# in sim/yield/pins.json, in a throwaway environment. Host tools are untouched.
set -euo pipefail
cd "$(dirname "$0")/../.."

pin() { python3 -c 'import json,sys; print(json.load(open("sim/yield/pins.json"))[sys.argv[1]])' "$1"; }
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

git clone -q --depth 1 --branch "$(pin yield_source_tag)" "$(pin yield_source_repo)" "$work/src" 2>/dev/null
got="$(git -C "$work/src" rev-parse HEAD)"
[ "$got" = "$(pin yield_source_commit)" ] \
    || { echo "ERROR: tag resolves to $got, not the pinned commit" >&2; exit 1; }
uv venv -q "$work/venv"
uv pip install -q -p "$work/venv/bin/python" \
    "klayout-tools==$(pin klayout_tools)" "maturin==$(pin maturin)"
VIRTUAL_ENV="$work/venv" CARGO_TARGET_DIR="$work/target" CARGO_BUILD_JOBS=2 \
    "$work/venv/bin/maturin" develop --release --locked -q \
    -m "$work/src/native/yield/Cargo.toml"
klt="$work/venv/bin/klt"

# klt exit codes: 0 = every criterion met, 3 = at least one not met.
grade() {
    local rc=0
    "$klt" yield "$1" --format json > "$2" || rc=$?
    [ "$rc" -eq 0 ] || [ "$rc" -eq 3 ] || { echo "ERROR: klt yield $1 exited $rc" >&2; exit 1; }
}

python3 sim/yield/count_docs.py --write
mkdir -p manifests/reports/yield sim/yield/controls
for row in $(python3 -c 'import sys; sys.path.insert(0, "sim/yield"); import count_docs; print(*count_docs.ROWS)'); do
    grade "sim/yield/$row.counts.json" "manifests/reports/yield/$row.json"
done
grade sim/yield/controls/strict_limit.counts.json sim/yield/controls/strict_limit.report.json
python3 sim/yield/count_docs.py --check
