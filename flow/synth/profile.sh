#!/usr/bin/env bash
# Bounded per-module Yosys cost profile (generic `synth`, no liberty mapping).
#
#   flow/synth/profile.sh [-t SECONDS] [-o OUTDIR] [-n] [module ...]
#
# Runs `synth -top <m>` (no -flatten) on every module in rtl/baseband.f, one at a
# time (sequential on purpose: shared worker), each under a hard `timeout`
# (default 600 s). Writes OUTDIR/profile.json (default flow/synth/records/<date>/,
# suffixed `-noabc` under -n so the two variants do not overwrite each other).
# Never runs the flat flow. A row is status ok | timeout | error; cell/flop
# counts are generic post-`synth` counts and are not timing claims.
#
# `-n` appends `-noabc` to `synth -top <m>`, skipping the generic ABC pass; each
# row records which variant it was under `noabc`. The default (no -n)
# behaviour, `synth.tcl` and `make synth` are unchanged.
#
# Yosys runs with `-t` and `-d`, so the per-module log under OUTDIR/logs/ is
# usable for locating a stall:
#   -t  timestamps every log line, so a run killed by `timeout` still shows
#       which pass it was in (the only evidence available for a timeout).
#   -d  prints a ranked per-pass timing table -- but at exit only, so a killed
#       run has none; it serves the runs that finish.
# `-t` also prefixes the `stat` output, which is stripped before the cell/flop
# awk below (otherwise every count parses as null).
#
# `/usr/bin/time` wraps `timeout`, not the reverse: inside it, `timeout` kills
# `time` before it writes its summary, so a timed-out run records no peak RSS
# (the committed 2026-11-06 .time file is 0 bytes). `time` passes the child's
# exit status through, so the rc 124/137 timeout detection is unaffected.
# If /usr/bin/time is absent (batch images without GNU time), the wrapper is
# skipped and peak RSS records null instead of failing every row.
#
# Rows are `own` cost only for leaf modules. For a module with children
# (`has_children: true`) `synth -top` also synthesizes the children, so its cost
# includes theirs: do not add parent and child rows together.
set -u
cd "$(dirname "$0")/../.."
TMO=600
OUT=
ROUTE=plain
while getopts "t:o:n" o; do
  case $o in
    t) TMO=$OPTARG ;;
    o) OUT=$OPTARG ;;
    n) ROUTE=noabc ;;
    *) exit 2 ;;
  esac
done
shift $((OPTIND-1))

case "$ROUTE" in plain) SUFFIX="" ;; noabc) SUFFIX=-noabc ;; esac
[ -n "$OUT" ] || OUT=flow/synth/records/$(date -u +%Y-%m-%d)$SUFFIX
mkdir -p "$OUT/logs"
LIST=rtl/baseband.f
TIMEV=/usr/bin/time
[ -x "$TIMEV" ] || TIMEV=

files=$(grep -v '^[[:space:]]*\(#\|$\)' "$LIST")
# the `read_verilog -sv <f>; ` list every -p string opens with: constant for the
# whole run, so built once (leading blank kept: each read follows the last `;`)
READS=""
for f in $files; do READS="$READS read_verilog -sv $f; "; done
# module name = file basename (verified by `hierarchy` in each run)
if [ $# -gt 0 ]; then
  mods="$*"
else
  mods=$(for f in $files; do basename "$f" .v; done)
fi

read_cmd() { # <module> -> full yosys -p string for the selected route
  # The module name is filled through a printf %s, so it reaches yosys literally.
  local m=$1
  if [ "$ROUTE" = noabc ]; then
    printf '%shierarchy -check -top %s; synth -top %s -noabc' "$READS" "$m" "$m"
  else
    printf '%shierarchy -check -top %s; synth -top %s' "$READS" "$m" "$m"
  fi
}

run_yosys() { # log tl -> one bounded yosys run of $CMDBUF
  # The `/usr/bin/time -v` wrapper sits directly around `timeout`.
  # Sets rc, wall (s), rss (peak kB, null without time) and status
  # (ok | timeout | error) for the caller.
  local log=$1 tl=$2 start
  local cmd=()
  if [ -n "$TIMEV" ]; then cmd+=("$TIMEV" -v -o "$tl"); fi
  cmd+=(timeout -k 5 "$TMO" yosys -q -t -d -l "$log" -p "$CMDBUF")
  start=$(date +%s.%N)
  "${cmd[@]}" >/dev/null 2>&1
  rc=$?
  wall=$(awk -v a="$start" -v b="$(date +%s.%N)" 'BEGIN{printf "%.1f", b-a}')
  rss=$(awk -F: '/Maximum resident set size/{gsub(/ /,"",$2); print $2}' "$tl" 2>/dev/null); rss=${rss:-null}
  if [ $rc -eq 124 ] || [ $rc -eq 137 ]; then status=timeout
  elif [ $rc -eq 0 ]; then status=ok; else status=error; fi
}

parse_stat() { # stat file -> "cells flops" (generic $_DFF* / $_DLATCH*)
  local st=$1
  sed 's/^\[[0-9][0-9]*\.[0-9][0-9]*\] //' "$st" | awk '
    /=== design hierarchy ===/ {c=""; f=0}
    /^ +[0-9]+ +cells$/ {c=$1}
    $1 ~ /^[0-9]+$/ && $2 ~ /^\$_.*(DFF|DLATCH)/ {f+=$1}
    END {print (c==""?"null":c), f+0}'
}

emit_json_rows() { # row strings -> one line each, every row but the last with a trailing comma
  local n=$# i=0 r
  for r in "$@"; do i=$((i+1)); if [ $i -lt $n ]; then echo "$r,"; else echo "$r"; fi; done
}

# ---------------------------------------------------------------- route runs
rows=()
for m in $mods; do
  log="$OUT/logs/$m.log"; tl="$OUT/logs/$m.time"
  CMDBUF="$(read_cmd "$m"); tee -o $OUT/logs/$m.stat stat"
  run_yosys "$log" "$tl"
  cells=null; flops=null
  if [ $status = ok ] && [ -f "$OUT/logs/$m.stat" ]; then
    read -r cells flops < <(parse_stat "$OUT/logs/$m.stat")
  fi
  [ "$status" = error ] && echo "profile: $m: error (see $log)" >&2
  rows+=("    {\"module\": \"$m\", \"status\": \"$status\", \"wall_s\": $wall, \"peak_rss_kb\": $rss, \"cells\": $cells, \"flops\": $flops, \"noabc\": $([ "$ROUTE" = noabc ] && echo true || echo false), \"route\": \"$ROUTE\", \"timeout_s\": $TMO}")
done
{
  echo "{"
  echo "  \"tool\": \"$(yosys -V)\","
  echo "  \"command\": \"$(case $ROUTE in
    plain) echo 'synth -top <module> (generic, no -flatten, no liberty)' ;;
    noabc) echo 'synth -top <module> -noabc (generic, no -flatten, no liberty)' ;;
  esac)\","
  echo "  \"timeout_s\": $TMO,"
  echo "  \"noabc\": $([ "$ROUTE" = noabc ] && echo true || echo false),"
  echo "  \"route\": \"$ROUTE\","
  echo "  \"liberty\": \"null\","
  echo "  \"note\": \"cells/flops are totals over the module and everything it instantiates; parent rows include their children\","
  echo "  \"rows\": ["
  emit_json_rows "${rows[@]}"
  echo "  ]"
  echo "}"
} > "$OUT/profile.json"
echo "wrote $OUT/profile.json"
