#!/usr/bin/env bash
# Collect one LVS shard and make its completed run available to run.sh record.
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
echo "Collecting $group into $out"
python3 ../2am/infra/aws/repo-script-submit.py --collect "$group" --out "$out"

completed="$out/s00/files/flow/build/lvs/completed"
if [[ ! -d "$completed" ]]; then
    echo "Missing completed LVS run under $out/s00/files/flow/build/lvs" >&2
    exit 1
fi
mkdir -p flow/build/lvs
# Link the whole run at once. An existing completed path must never absorb
# files from a different shard, including on a retry after a partial download.
ln --symbolic --relative --no-target-directory "$completed" flow/build/lvs/completed
