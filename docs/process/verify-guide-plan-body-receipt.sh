#!/usr/bin/env bash
# verify-guide-plan-body-receipt.sh — re-derives the evidence for #242.
#
# Drives the Guide's normal WORK_PLAN writer the way the Guide prompt does:
# every top-level shell function is extracted verbatim from the installed
# .claude/commands/loom/guide.md and sourced, then update_work_plan() runs
# with the REAL loom-daemon (guide work-plan-splice / work-plan-receipt) and
# REAL forge reads, against an isolated scratch copy of WORK_PLAN.md whose
# region is stale, so the render is a substantive change. The PR-body receipt
# line is then composed with create_docs_pr()'s own snippet, and (base, head,
# body) are fed through the UNCHANGED #15220 reviewer gate
# (docs_only_fast_path_plan_check, .loom/roles/judge-docs-only-fast-path.md)
# by shimming only `gh`. The same gate code is driven over negative controls:
# #241's free-text receipt, a tampered head region, a dropped receipt line and
# a `NOT RUN` line over a changed region — each must require full review. The
# real gate is also run unshimmed against the real PRs #241 and #258.
#
# Writes only inside one mktemp -d directory. No push, no PR, no label edit.
#
# Usage: docs/process/verify-guide-plan-body-receipt.sh [base-rev]
#   base-rev  revision whose WORK_PLAN.md is the stale base (default: the
#             merge of #248, the last function-rendered region before 11-30)
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
GUIDE="$REPO_ROOT/.claude/commands/loom/guide.md"
GATE_DOC="$REPO_ROOT/.loom/roles/judge-docs-only-fast-path.md"
BASE_REV="${1:-baae795}"
REPO_SLUG="$(gh repo view --json nameWithOwner --jq .nameWithOwner 2>/dev/null)" \
  || REPO_SLUG="2AMLogic/sky130-ble-baseband"
HOST_GUIDE="${HOME}/.claude/commands/loom/guide.md"

SCRATCH="$(mktemp -d)" || exit 9
trap 'rm -rf "$SCRATCH"' EXIT
FUNCS="$SCRATCH/funcs.sh"
GATE="$SCRATCH/gate.sh"
SHIM_DIR="$SCRATCH/shim"
mkdir -p "$SHIM_DIR"

extract_functions() {
  awk '/^[a-zA-Z_][a-zA-Z0-9_]*\(\) \{$/{f=1} f{print} /^}$/{f=0}' "$1"
}
extract_range() {
  awk -v a="$2" -v b="$3" 'index($0, a) == 1 {f=1} f {print} f && index($0, b) == 1 {f=0}' "$1"
}

extract_functions "$GUIDE" > "$FUNCS" || exit 9
extract_range "$GATE_DOC" 'docs_only_fast_path_plan_region() {' '}' > "$GATE"
extract_range "$GATE_DOC" 'docs_only_fast_path_plan_check() {' '}' >> "$GATE"
bash -n "$FUNCS" || { echo "FAIL: extracted Guide functions do not parse"; exit 1; }
bash -n "$GATE"  || { echo "FAIL: extracted gate functions do not parse"; exit 1; }
grep -q '^docs_only_fast_path_plan_check() {$' "$GATE" \
  || { echo "FAIL: docs_only_fast_path_plan_check not found in $GATE_DOC"; exit 1; }

extract_range "$GUIDE" '  local wp_receipt=' '  WORK_PLAN_CHECK_LINE=' > "$SCRATCH/step5.sh"
grep -q 'WORK_PLAN_CHECK_LINE=' "$SCRATCH/step5.sh" \
  || { echo "FAIL: create_docs_pr() receipt snippet not found in $GUIDE"; exit 1; }

cat > "$SHIM_DIR/gh" <<'SH'
#!/usr/bin/env bash
case "$*" in
  *'--json url'*)                       printf '%s\n' "$SHIM_REPO" ;;
  *'pr diff'*)                          cat "$SHIM_DIFF" ;;
  *'baseRefOid,headRefOid'*)            printf '%s\t%s\n' "$SHIM_BASE_SHA" "$SHIM_HEAD_SHA" ;;
  *'--json body'*)                      cat "$SHIM_BODY" ;;
  *"contents/WORK_PLAN.md?ref=$SHIM_BASE_SHA"*) cat "$SHIM_BASE" ;;
  *"contents/WORK_PLAN.md?ref=$SHIM_HEAD_SHA"*) cat "$SHIM_HEAD" ;;
  *) echo "shim gh: unexpected call: $*" >&2; exit 2 ;;
esac
SH
chmod +x "$SHIM_DIR/gh"

PASS=0; FAIL=0
expect() {
  local label=$1 want=$2 got=$3
  if [[ "$got" == "$want" ]]; then
    echo "  PASS  $label"; PASS=$((PASS+1))
  else
    echo "  FAIL  $label"; echo "        want: $want"; echo "        got:  $got"; FAIL=$((FAIL+1))
  fi
}

export SHIM_REPO="$REPO_SLUG"
export SHIM_BASE_SHA=1111111111111111111111111111111111111111
export SHIM_HEAD_SHA=2222222222222222222222222222222222222222

git -C "$REPO_ROOT" show "$BASE_REV:WORK_PLAN.md" > "$SCRATCH/base" || exit 9
cp "$SCRATCH/base" "$SCRATCH/WORK_PLAN.md"

echo "== Installation"
echo "loom-daemon:      $(loom-daemon --version 2>&1 | head -1)"
echo "repo guide.md:    $(sha256sum < "$GUIDE" | cut -c1-12)  ($(wc -l < "$GUIDE") lines)"
if [ -f "$HOST_GUIDE" ]; then
  echo "host guide.md:    $(sha256sum < "$HOST_GUIDE" | cut -c1-12)  ($(wc -l < "$HOST_GUIDE") lines)"
fi
echo "base:             WORK_PLAN.md @ $BASE_REV"
echo

echo "== Step 3: update_work_plan() with the real daemon"
GH_READ="gh"
_ghc="$REPO_ROOT/.loom/scripts/gh-cached"
if [[ -x "$_ghc" ]] && "$_ghc" --version >/dev/null 2>&1; then GH_READ="$_ghc"; fi
eval "$(grep -m1 '^GUIDE_DOCS_PR_EXCLUDE=' "$GUIDE")"
DEBOUNCE_SECS="${LOOM_WORK_PLAN_DEBOUNCE_SECS:-$(jq -r '.guide.docsMaintenance.workPlanDebounceSecs // 3600' "$REPO_ROOT/.loom/config.json" 2>/dev/null)}"
[ -n "$DEBOUNCE_SECS" ] || DEBOUNCE_SECS=3600
LAST_WRITE_EPOCH="$(cd "$REPO_ROOT" && GH_READ="$GH_READ" DOCS_WT="$SCRATCH" GUIDE_REPO="$REPO_SLUG" \
  GUIDE_DOCS_PR_EXCLUDE="$GUIDE_DOCS_PR_EXCLUDE" \
  bash -c 'source "$1"; last_work_plan_write_epoch' _ "$FUNCS")"
if [ -z "$LAST_WRITE_EPOCH" ] || [ "$LAST_WRITE_EPOCH" -le 0 ]; then
  echo "FAIL: last_work_plan_write_epoch() returned '$LAST_WRITE_EPOCH' (debounce gate would be skipped)"; exit 1
fi
echo "  last WORK_PLAN write by a merged docs PR: $(date -u -d "@$LAST_WRITE_EPOCH" '+%Y-%m-%dT%H:%M:%SZ')"
echo "  elapsed since: $(( $(date -u +%s) - LAST_WRITE_EPOCH ))s (debounce window ${DEBOUNCE_SECS}s)"
ELAPSED=$(( $(date -u +%s) - LAST_WRITE_EPOCH ))
(
  cd "$REPO_ROOT" || exit 9
  # shellcheck disable=SC1090,SC1091,SC2034
  source "$FUNCS"
  compose_receipt_line() {
    # shellcheck disable=SC1091
    source "$SCRATCH/step5.sh"
  }
  # Consumed by the sourced Guide functions.
  # shellcheck disable=SC2034
  DOCS_WT="$SCRATCH" GUIDE_REPO="$REPO_SLUG" WORK_PLAN_RECEIPT="NOT RUN"
  update_work_plan > "$SCRATCH/step3.out" 2>&1
  echo "$?" > "$SCRATCH/step3.rc"
  compose_receipt_line
  printf '%s\n' "$WORK_PLAN_CHECK_LINE" > "$SCRATCH/pr-line"
)
rc="$(cat "$SCRATCH/step3.rc")"
sed 's/^/  /' "$SCRATCH/step3.out"
echo "  rc=$rc"
[ "$rc" = 0 ] || { echo "FAIL: update_work_plan() did not write (rc=$rc)"; exit 1; }
cp "$SCRATCH/WORK_PLAN.md" "$SCRATCH/head"
echo
echo "== Receipt (loom-daemon guide work-plan-receipt)"
echo "  file:    $(tr '\n' ' ' < "$SCRATCH/.loom-work-plan-receipt")"
RECEIPT="$(loom-daemon guide work-plan-receipt read --docs-worktree "$SCRATCH" --field receipt)"
HASH="$(loom-daemon guide work-plan-receipt read --docs-worktree "$SCRATCH" --field render_hash)"
echo "  receipt: $RECEIPT"
echo "  hash:    $HASH"
echo "== Step 5: PR-body line (create_docs_pr() snippet, verbatim)"
echo "  same shell (globals):      $(cat "$SCRATCH/pr-line")"
fresh_line="$(cd "$REPO_ROOT" && DOCS_WT="$SCRATCH" WORK_PLAN_RECEIPT="NOT RUN" bash -c '
  source "$1"; compose() { source "$1"; }; compose "$2"; printf "%s\n" "$WORK_PLAN_CHECK_LINE"' _ "$FUNCS" "$SCRATCH/step5.sh")"
echo "  fresh shell (receipt file): $fresh_line"
echo

echo "== Reviewer recomputation (docs_only_fast_path_plan_region, unchanged)"
region_hash() {
  local r b
  r="$(printf '%s\n' "$(cat "$1")" | docs_only_fast_path_plan_region)" || return 1
  b="$(printf '%s\n' "$r" | sed -e '1{/^_Generated: .* (snapshot; compare against live labels)_$/d;}')"
  printf '%s\n' "$b" | { sha256sum 2>/dev/null || shasum -a 256; } 2>/dev/null | cut -c1-12
}
# shellcheck disable=SC1090
source "$GATE"
echo "  head region recomputes: $(region_hash "$SCRATCH/head")"
echo "  changed vs base:        $([ "$(sed -e '1{/^_Generated/d;}' <(docs_only_fast_path_plan_region < "$SCRATCH/base"))" != "$(sed -e '1{/^_Generated/d;}' <(docs_only_fast_path_plan_region < "$SCRATCH/head"))" ] && echo yes || echo no)"
echo "  rows differing:         $(diff <(docs_only_fast_path_plan_region < "$SCRATCH/base" | sed '1{/^_Generated/d;}') <(docs_only_fast_path_plan_region < "$SCRATCH/head" | sed '1{/^_Generated/d;}') | grep -c '^[<>]')"
echo "== Assertions"
receipt_re='^- \*\*WORK_PLAN check\*\*: written \(render-hash ([0-9a-f]{12}), [0-9TZ:-]+\)$'
expect "debounce window elapsed (write not suppressed)" "yes" \
  "$([ "$ELAPSED" -ge "$DEBOUNCE_SECS" ] && echo yes || echo no)"
expect "receipt classification" "written" "$RECEIPT"
expect "receipt hash = recomputed head hash" "$HASH" "$(region_hash "$SCRATCH/head")"
expect "PR-body line matches the gate's receipt_re" "match" \
  "$([[ "$(cat "$SCRATCH/pr-line")" =~ $receipt_re ]] && echo match || echo no)"
expect "receipt hash in the PR-body line" "$HASH" "$(sed -E 's/.*render-hash ([0-9a-f]{12}),.*/\1/' "$SCRATCH/pr-line")"
expect "fresh-shell (file-backed) line = same-shell line" "$(cat "$SCRATCH/pr-line")" "$fresh_line"
echo

export SHIM_BASE="$SCRATCH/base"
export SHIM_HEAD="$SCRATCH/head"
make_diff() {
  { printf 'diff --git a/WORK_PLAN.md b/WORK_PLAN.md\n'
    diff -u "$SHIM_BASE" "$1" | sed '1,2d'; } > "$SCRATCH/diff"
}
export SHIM_DIFF="$SCRATCH/diff"

run_gate() {
  make_diff "$1"
  SHIM_HEAD="$1" SHIM_BODY="$2" PATH="$SHIM_DIR:$PATH" \
    bash -c 'source "$0"; docs_only_fast_path_plan_check 1' "$GATE"
}

echo "== #15220 gate over the shimmed local run"
printf '<!-- loom:docs-only-fast-path -->\n## Summary\n\n%s\n' "$(cat "$SCRATCH/pr-line")" > "$SCRATCH/body"
expect "generated receipt + written region → ELIGIBLE" "ELIGIBLE" "$(run_gate "$SCRATCH/head" "$SCRATCH/body")"

echo "== Negative controls (same gate code, must require full review)"
sed '/^<!-- guide:plan-body:end -->$/i - **#999999**: a row no renderer emitted' "$SCRATCH/head" > "$SCRATCH/head.tampered"
expect "tampered region → hash mismatch" \
  "NOT ELIGIBLE: WORK_PLAN render-hash mismatch — PR body claims '$HASH', the head region recomputes '$(region_hash "$SCRATCH/head.tampered")' (#15220)" \
  "$(run_gate "$SCRATCH/head.tampered" "$SCRATCH/body")"

grep -v 'WORK_PLAN check' "$SCRATCH/body" > "$SCRATCH/body.dropped"
expect "dropped receipt line over a changed region" \
  "NOT ELIGIBLE: PR body carries 0 'WORK_PLAN check:' lines where exactly one is required (#15220)" \
  "$(run_gate "$SCRATCH/head" "$SCRATCH/body.dropped")"

sed 's/^- \*\*WORK_PLAN check\*\*: .*/- **WORK_PLAN check**: NOT RUN (render-hash none, 2026-12-01T00:00:00Z)/' "$SCRATCH/body" > "$SCRATCH/body.notrun"
expect "NOT RUN line over a changed region" \
  "NOT ELIGIBLE: the PR body's 'WORK_PLAN check:' line is not a machine-rendered 'written' receipt (render-hash <12hex>, <UTC>) — free prose, 'NOT RUN' or 'render-hash none' cannot verify a changed region (#15220)" \
  "$(run_gate "$SCRATCH/head" "$SCRATCH/body.notrun")"

sed "s/^- \*\*WORK_PLAN check\*\*: .*/- **WORK_PLAN check**: written (hand-rendered this tick, not via render_plan_body; no render-hash), 2026-11-28T21:22:16Z)/" "$SCRATCH/body" > "$SCRATCH/body.hand"
expect "#241's free-text line over a changed region" \
  "NOT ELIGIBLE: the PR body's 'WORK_PLAN check:' line is not a machine-rendered 'written' receipt (render-hash <12hex>, <UTC>) — free prose, 'NOT RUN' or 'render-hash none' cannot verify a changed region (#15220)" \
  "$(run_gate "$SCRATCH/head" "$SCRATCH/body.hand")"

cp "$SCRATCH/base" "$SCRATCH/head.stamponly"
sed -i "s/^_Generated: .*/_Generated: 2026-12-01T00:00:00Z (snapshot; compare against live labels)_/" "$SCRATCH/head.stamponly"
expect "stamp-only region edit" \
  "NOT ELIGIBLE: stamp-only edit to the WORK_PLAN guide:plan-body region — update_work_plan() records 'current' and never writes one (#15220)" \
  "$(run_gate "$SCRATCH/head.stamponly" "$SCRATCH/body")"
echo

echo "== Real gate, unshimmed, against real PRs"
for pr in 241 258; do
  echo "  #$pr: $(docs_only_fast_path_plan_check "$pr")"
done
echo
echo "Results: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
