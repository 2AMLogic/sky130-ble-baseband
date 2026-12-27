#!/usr/bin/env bash
# Collect one LVS shard. Stdout is the downloaded completed/ directory alone, for
# `run.sh record DIR`. Nothing is written to flow/build/lvs/, the local driver's.
set -euo pipefail
cd "$(dirname "$0")/../.."

if [[ $# != 1 || ! $1 =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]]; then
    echo "usage: flow/lvs/collect-batch.sh GROUP" >&2
    exit 2
fi
group=$1
batch=flow/build/lvs-batch
mkdir -p "$batch"
out=$(mktemp -d "$batch/$group.XXXXXX")
echo "Collecting $group into $out" >&2
python3 ../2am/infra/aws/repo-script-submit.py --collect "$group" --out "$out" >&2

completed="$out/s00/files/flow/build/lvs/completed"
if [[ ! -d "$completed" ]]; then
    echo "Missing completed LVS run under $out/s00/files/flow/build/lvs" >&2
    exit 1
fi
printf '%s\n' "$completed"
