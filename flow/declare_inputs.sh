# shellcheck shell=bash
# Private-index declaration of git-ignored inputs, sourced by flow/lvs/run.sh,
# flow/sta/run.sh and verification/fv/run_post_layout.sh.
#
# klt 0.10.15 reports a git-ignored input as external, with no path
# (klayout-tools#9460), and nothing could then name or re-hash it. An
# intent-to-add entry makes a scratch input a repository path without
# committing it. The entries go in a copy of the index: the drivers declare the
# same netlist under separate locks, and the checkout's index may hold entries
# staged by whoever runs them.

# declare_inputs_at INDEX PATH...: copy the active index to INDEX (absolute),
# export it as GIT_INDEX_FILE and declare each PATH there. INDEX is the
# caller's to remove.
declare_inputs_at() {
    local index private=$1
    shift
    index=$(git rev-parse --path-format=absolute --git-path index)
    # -p: a newer index mtime would hide same-second edits from git.
    if [ -f "$index" ]; then cp -p -- "$index" "$private"; fi
    export GIT_INDEX_FILE="$private"
    git add --force --intent-to-add -- "$@"
}

# declare_inputs PATH...: the same in a temporary directory that the shell's
# EXIT trap removes. It replaces any EXIT trap the caller holds.
declare_inputs() {
    RUN_INDEX=$(mktemp -d)
    trap 'rm -rf -- "$RUN_INDEX"' EXIT
    declare_inputs_at "$RUN_INDEX/index" "$@"
}
