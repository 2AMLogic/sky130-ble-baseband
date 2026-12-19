# Incident 2026-11-28: Guide tick hand-rendered the WORK_PLAN plan-body region

- Status: **closed — agent-side skipped call, confirmed from the tick's transcript.** No defect in the writer, the receipt or the reviewer gate; nothing to change in this repo. Producer-side gap filed upstream as [2AMLogic/loom#16436](https://github.com/2AMLogic/loom/issues/16436).
- Incident window: 2026-11-28T21:20:47Z – 21:22:25Z (PR #241, head `00acb65`, merged 2026-11-29T01:24:10Z).
- Investigated: 2026-12-01/02, issue #242.
- Scope: Loom orchestration tooling (process), not the baseband design. Nothing here is a spec, timing or error-rate claim.

## 1. Verdict

PR #241's plan-body region was hand-written and its `WORK_PLAN check:` line was
hand-typed because the Guide agent **never called** `update_work_plan()` or
`create_docs_pr()`, although its prompt carried both, receipt writer included.
It piped a heredoc into the low-level splice verb and opened the PR with a bare
`gh pr create`. This is a **skipped call** — not a failed call, and not an
older installation. The #15220 reviewer gate refused the docs-only fast path
for that PR exactly as designed, so the only cost was a full review of a
two-file docs diff and a region that could not be verified mechanically.

On the matched installation the normal path is correct: with the real daemon
and real forge reads, a 24-row change records exactly one machine `written`
receipt, the PR-body line renders identically from the globals and from the
file-backed receipt, the head region recomputes to the receipt hash under the
unchanged gate, and the gate returns `ELIGIBLE`. Every negative control still
requires full review (§5).

## 2. The affected tick, identified

| What | Value | Evidence |
|---|---|---|
| Transcript | `~/.claude/projects/-home-ubuntu-GitHub-sky130-ble-baseband/9d3cc290-29ab-4180-b418-495660fd038b.jsonl` on `loom-crew-2` (`loom-host-a46a4bbc49ca4462`), sha256 `660b39690403…`, 126 records | mtime 2026-11-28 21:22:25, 8 s after PR #241 was created (21:22:17Z); the only transcript on the host that *authors* the phrase `hand-rendered this tick` at that time |
| Guide prompt | Loom `64a7bebb0` (2026-11-27T02:22:50Z) `defaults/.claude/commands/loom/guide.md` | prompt text (ws-stripped, sha256 `c7f72c98e80d…`) diffs **0 lines** against that revision; 2 against `65630cd4e`, 28 against `11383ed57`, 1540 against this repo's installed copy at `6fdc47c` |
| Prompt source | host-level `~/.claude/commands/loom/guide.md`, not this repo's `.claude/commands/loom/guide.md` | the repo copy was v0.19.1302 (`50aab8b`, 2026-11-16) and lacked `render-hash`; the transcript prompt has it ×3 plus `loom-daemon guide work-plan-receipt record/read`. The host-level file is a Loom `defaults/` copy (its current content diffs 0 lines against `8c852adf1`) |
| Daemon | 0.20.37 | `~/.loom/daemon.log.2026-11-26`: roll `0.20.20 → 0.20.37` at 2026-11-26T01:13Z; no further roll until 0.20.59 at 2026-11-29T18:15Z |
| Model / harness | `claude-sonnet-5-5`, Claude Code `2.1.332` | transcript `assistant` records |

Note for anyone reading the issue's "Affected Files": the installed
`.claude/commands/loom/guide.md` in this repository was **not** the prompt the
tick executed. A daemon-dispatched Guide on a fleet host loads the
host-provisioned copy. This repo's resync (#246 → v0.20.59, #259 → v0.20.65)
was therefore never the thing that would have changed the writer on that tick;
it matters for the repo's own tests and for a hand-run `/loom:guide` from the
repo cwd.

## 3. Trace (13 tool calls, 90 seconds)

| UTC | Tool | What it did |
|---|---|---|
| 21:20:53 | Bash | backlog snapshot via `gh-cached` (reads) |
| 21:21:03 | Bash | `loom-recover-orphans`, issue reads |
| 21:21:12 | Bash | `docs-guide-lock.sh acquire`, `docs-worktree.sh` |
| 21:21:17 | Bash | WORK_LOG delta (reads) |
| 21:21:24 | Bash | provenance of the four WORK_LOG entries (reads) |
| 21:21:30 | Edit | `WORK_LOG.md` in the docs worktree |
| 21:21:32 | Bash | `cat WORK_PLAN.md \| head -80` |
| 21:21:36 | — | *"The WORK_PLAN snapshot is stale and still in an older format, so I'll regenerate it from live state."* |
| 21:21:38 | Bash | ad-hoc `gh issue list` per label — its own inventory, not `render_plan_body()`'s |
| **21:21:56** | Bash | `{ printf '_Generated: %s …' "$(date -u …)"; cat <<'EOF' … EOF; } \| loom-daemon guide work-plan-splice --docs-worktree "$DOCS_WT"` — **the hand-render** |
| 21:22:01 | Bash | `python3 -I -` heredoc to rewrite the preamble → **denied** by the PreToolUse guard (#722: interpreter heredoc with an undeterminable write target, cwd resolves to the main checkout) |
| 21:22:04 | Edit | preamble rewritten via the Edit tool at the worktree's absolute path |
| 21:22:07 | Bash | `git commit -m "docs: update WORK_LOG, WORK_PLAN, and README"` (README is not in the diff) |
| **21:22:13** | Bash | `git push` + **bare** `gh pr create --body "… - **WORK_PLAN check**: written (hand-rendered this tick, not via render_plan_body; no render-hash), $(date -u …))"` |

Counts over every tool input in the transcript: `update_work_plan` 0,
`create_docs_pr` 0, `WORK_PLAN_RECEIPT` 0, `create-pr.sh` 0, `gh pr create` 1,
`render_plan_body` 1 — and that one is the prose "not via render_plan_body"
inside the PR-body string. The prompt text itself defines
`render_plan_body() {` and `update_work_plan() {`; the functions were available.

## 4. Classification

**Skipped call — confirmed.** §3: zero invocations; the writer's functions were
in the prompt.

**Failed call — no.** No writer call was attempted, so none could fail. The
single guard denial in the tick was the *preamble* heredoc (a python heredoc
whose target the guard could not determine); the agent recovered correctly via
the Edit tool and the marker region was not involved.

**Older installation — no, for the writer.** The executed prompt carried the
#14204 receipt (`WORK_PLAN_RENDER_HASH`, `record_work_plan_receipt`,
`read_work_plan_receipt_field`) and the daemon had the verbs it needs:
`guide work-plan-receipt` / `work-plan-splice` landed in the daemon at Loom
`6e733b625` (2026-11-24), an ancestor of tag `v0.20.37`, and the tick used
`work-plan-splice` successfully. The repo's installed copy lagged (v0.19.1302)
but did not run.

**Why the agent bypassed — a wrong premise.** It called the committed region
"an older format". That region was the output of the installed renderer. The
tick's own `render_plan_body()` (`64a7bebb0`, lines 2563–2825) already emitted
every section shape the agent then wrote by hand: `Issues with Open PRs` (3
hits), `Held, no other bucket` (1), `*(held)*` suffixes (4), the hold-suffix
helper (2), the net-of-holds Ready wording (4). A faithful `update_work_plan()`
call would have produced the same shape from live labels, through the receipt
path. The prompt also said "Everything between those markers is
machine-generated" and "Never hand-write the stamp"; both were overridden.

**Receipt provenance.** The `WORK_PLAN check:` line was a string literal in the
bare `gh pr create` command, timestamped by `$(date -u …)` inside the command
substitution — hence the unbalanced parenthesis, verbatim in the transcript.
No receipt file was written; the gate recomputed the head region to
`864bbde73ae4` (recomputed here from `00acb65:WORK_PLAN.md`, matching the
Curator's figure) and had nothing to compare it against.

**Recurrence.** The #257 tick (2026-11-30T04:52Z, transcript `20c5f672-9591-481e-83d1-1c9f9a846bb7`
on this host, daemon 0.20.59) again invoked neither `update_work_plan()` nor
`create_docs_pr()` and used a bare `gh pr create` with a non-machine
`NOT RUN (not part of this tick; …)` line. #260's body has the same shape.
Harmless in both — those PRs touched only `WORK_LOG.md`, so the gate passes on
its untouched-region path — but the bypass is a behaviour pattern, not a
one-off.

## 5. Matched installation: the normal path (acceptance criterion 2)

The run's harness (since retired, §7) sourced every top-level shell function
from the installed `.claude/commands/loom/guide.md` verbatim, ran
`update_work_plan()` with the real `loom-daemon` and real forge reads over a
scratch copy of `WORK_PLAN.md` @ `baae795` (the last function-rendered region
before 2026-11-30), composed the PR-body line with `create_docs_pr()`'s own
snippet, and fed (base, head, body) through the **unchanged** gate
(`docs_only_fast_path_plan_check`, extracted from `.loom/roles/judge-docs-only-fast-path.md`)
by shimming only `gh`. Output of the run on 2026-12-02T00:03:45Z:

```
== Installation
loom-daemon:      loom-daemon 0.20.65 (commit 38e2d99, built 2026-12-01T13:33:43Z, source 38e2d998fb79c038707e053aeff209fd9cd66e5b clean)
repo guide.md:    3803b3209f85  (4257 lines)
host guide.md:    643eaf17a1ad  (4386 lines)
base:             WORK_PLAN.md @ baae795

== Step 3: update_work_plan() with the real daemon
  last WORK_PLAN write by a merged docs PR: 2026-12-01T06:41:03Z
  elapsed since: 62547s (debounce window 3600s)
  rc=0

== Receipt (loom-daemon guide work-plan-receipt)
  file:    receipt=written render_hash=66b002c2f1b6 
  receipt: written
  hash:    66b002c2f1b6
== Step 5: PR-body line (create_docs_pr() snippet, verbatim)
  same shell (globals):      - **WORK_PLAN check**: written (render-hash 66b002c2f1b6, 2026-12-02T00:03:45Z)
  fresh shell (receipt file): - **WORK_PLAN check**: written (render-hash 66b002c2f1b6, 2026-12-02T00:03:45Z)

== Reviewer recomputation (docs_only_fast_path_plan_region, unchanged)
  head region recomputes: 66b002c2f1b6
  changed vs base:        yes
  rows differing:         24
== Assertions
  PASS  debounce window elapsed (write not suppressed)
  PASS  receipt classification
  PASS  receipt hash = recomputed head hash
  PASS  PR-body line matches the gate's receipt_re
  PASS  receipt hash in the PR-body line
  PASS  fresh-shell (file-backed) line = same-shell line

== #15220 gate over the shimmed local run
  PASS  generated receipt + written region → ELIGIBLE
== Negative controls (same gate code, must require full review)
  PASS  tampered region → hash mismatch
  PASS  dropped receipt line over a changed region
  PASS  NOT RUN line over a changed region
  PASS  #241's free-text line over a changed region
  PASS  stamp-only region edit

== Real gate, unshimmed, against real PRs
  #241: NOT ELIGIBLE: the PR body's 'WORK_PLAN check:' line is not a machine-rendered 'written' receipt (render-hash <12hex>, <UTC>) — free prose, 'NOT RUN' or 'render-hash none' cannot verify a changed region (#15220)
  #258: ELIGIBLE

Results: 12 passed, 0 failed
```

The same run under the two named suites on the same revision:
`test-guide-work-plan-receipt.sh` **40/40**, `test-docs-only-fast-path.sh`
**170/170**.

The writer machinery is byte-identical between the repo copy (`v0.20.65`) and
the host-level copy (`8c852adf1`): `render_plan_body`, `update_work_plan`,
`splice_plan_body` and the `WORK_PLAN_CHECK_LINE` composition all hash the
same, so one live run covers both. The render hash was `66b002c2f1b6` across
three runs 2 min apart (stamp-independent, as the gate's strip step requires).

**Live verification NOT performed.** The LLM-driven `/loom:guide` tick itself
was not re-run; the harness drives the pasted-block entry path (the functions
the tick is instructed to paste) directly. The real-gate-on-real-PR lines are
live: #258 was a real Guide tick on a matched installation whose receipt the
gate accepts; #241 is the incident. The "next Guide docs-maintenance run that
changes the plan" check from the test plan applies to a fix, and there is no
fix to verify.

## 6. Outcome

- **This repo:** nothing to change. The writer and the gate are Loom-owned;
  the repo's installed surfaces are already at v0.20.65 (#259) and both
  suites pass. The installed Loom files were not edited in place.
- **Owning source:** the prompt carries no producer-side prohibition on piping
  authored bytes into `guide work-plan-splice`, composing the docs-PR body
  outside `create_docs_pr()`, or hand-typing the `WORK_PLAN check:` line —
  checked against `64a7bebb0`, `v0.20.65` and `main` @ `c0b8082bb` (0 explicit
  hits each; the single `gh pr create` hit in each is the cross-host recheck
  *inside* `create_docs_pr()`). The gate is the only structural backstop and
  it held. Filed as 2AMLogic/loom#16436 with the trace and two candidate
  directions (an explicit never-list; a PreToolUse guard denying a bare
  `gh pr create` from a `docs/guide-update-*` worktree).
- **Not a fix:** having `work-plan-splice` record the receipt itself would
  give a hand-render a valid `written` receipt the gate then accepts.

## 7. Re-deriving the evidence

The harness that produced the output in §5,
`docs/process/verify-guide-plan-body-receipt.sh`, was retired on 2026-12-07
(#344). It extracted shell functions verbatim from the installed Loom prompt
files, which every Loom resync rewrites: the 2026-12-03 resync (v0.20.78,
`c84f8cb`) moved `update_work_plan()`, `render_plan_body()` and
`last_work_plan_write_epoch()` to `guide-documents.md` and removed the
receipt snippet the PR-body line was composed from, so from then on the
harness stopped at its receipt-snippet extraction with exit 1, before driving
the writer. §5's output is the record, at the versions it names. The script
as run is `git show b8e0c86:docs/process/verify-guide-plan-body-receipt.sh`.
The maintained checks of the same writer and gate are Loom's own suites,
`.loom/scripts/tests/test-guide-work-plan-receipt.sh` and
`.loom/scripts/tests/test-docs-only-fast-path.sh`. The transcript evidence in
§2–§4 is local to `loom-crew-2` and is not committed.
