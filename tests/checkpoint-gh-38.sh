#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Lufox Digital GmbH
#
# tests/checkpoint-gh-38.sh — behavioural tests for checkpoint GH-38 in
# skills/github-project/checkpoints.yaml (a workflow that calls the shared
# pr-quality.yml listens to ready_for_review).
#
# The script body is read out of checkpoints.yaml, never retyped here, so a
# change to the checkpoint is what these cases test. Each case builds a
# throwaway directory with the given workflow files, runs the body
# inside it with bash, and compares the exit code: 0 = pass, 1 = fail.
# Requires bash, awk, and python3 with PyYAML.

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECKPOINTS="$(cd "$HERE/.." && pwd)/skills/github-project/checkpoints.yaml"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

fail=0
count=0

# Body of the `pattern: |` block of one checkpoint id, de-indented by the six
# spaces every body line carries in checkpoints.yaml.
block_body() {
    awk -v want="$1" '
        /^  - id:/ { id = $3; inblock = 0; next }
        id != want { next }
        /^    (pattern|command):[[:space:]]*\|[-+]?[[:space:]]*$/ { inblock = 1; next }
        inblock && /^      / { sub(/^      /, ""); print; next }
        inblock && /^[[:space:]]*$/ { print ""; next }
        inblock { inblock = 0 }
    ' "$CHECKPOINTS"
}

BODY="$(block_body GH-38)"
if [ -z "$BODY" ]; then
    echo "FAIL: no command body found for GH-38 in $CHECKPOINTS"
    exit 1
fi

# check <name> <expected exit> [<file> <content>]... — writes the files into a
# fresh directory and runs the checkpoint body there.
check() {
    local name="$1" want="$2"
    shift 2
    local dir="$WORK/case$count"
    mkdir -p "$dir"
    while [ "$#" -ge 2 ]; do
        mkdir -p "$dir/$(dirname "$1")"
        printf '%s\n' "$2" > "$dir/$1"
        shift 2
    done
    local got
    (cd "$dir" && bash -c "$BODY" >/dev/null 2>&1)
    got=$?
    count=$((count + 1))
    if [ "$got" = "$want" ]; then
        echo "  ok   $name (exit $got)"
    else
        echo "  FAIL $name: want exit $want, got $got"
        fail=1
    fi
}

CALL='jobs:
  q:
    uses: lufox-digital/.github/.github/workflows/pr-quality.yml@main'
on() { printf 'on:\n  %s:\n    types: [%s]\n%s' "$1" "$2" "$CALL"; }
F=.github/workflows/pr-quality.yml

echo "GH-38: the caller of pr-quality.yml listens to ready_for_review"

# --- passing ---------------------------------------------------------------
check "listed on pull_request" 0 "$F" "$(on pull_request 'opened, synchronize, reopened, ready_for_review')"
check "listed on pull_request_target, one type per line" 0 "$F" "on:
  pull_request_target:
    types:
      - opened
      - ready_for_review
$CALL"
check "no workflow calls it" 0 .github/workflows/ci.yml "$(printf 'on: pull_request\njobs:\n  a:\n    runs-on: x')"
check "no workflow at all" 0 README.md '# x'
check "a workflow that is only called itself and names the event in an expression" 0 "$F" "on:
  workflow_call:
concurrency:
  group: q-\${{ github.event.pull_request.number }}
$CALL"
check "the workflow of the same name in skill-repo-skill, which approves drafts" 0 "$F" "on:
  pull_request_target:
    types: [opened, synchronize, reopened]
jobs:
  q:
    uses: lufox-digital/skill-repo-skill/.github/workflows/pr-quality.yml@main"
for key in auto-approve-maintainers '"auto-approve-maintainers"'; do
    check "a caller that switches the approval off with $key" 0 "$F" "on: pull_request
$CALL
    with:
      $key: false"
done
check "a file that is no YAML" 0 "$F" "on: [pull_request
$CALL"
check "a list of types is one string" 0 "$F" "on:
  pull_request:
    types: ready_for_review
$CALL"

# --- failing ---------------------------------------------------------------
check "two calls, and only one switches the approval off" 1 "$F" "on: pull_request
$CALL
  r:
    uses: lufox-digital/.github/.github/workflows/pr-quality.yml@main
    with:
      auto-approve-maintainers: false"
check "the word as the name of a branch" 1 "$F" "on:
  pull_request:
    branches: [ready_for_review]
$CALL"
check "types without it" 1 "$F" "$(on pull_request 'opened, synchronize, reopened')"
check "no types, so the default ones" 1 "$F" "$(printf 'on:\n  pull_request:\n%s' "$CALL")"
check "only in a comment" 1 "$F" "$(on pull_request 'opened] # [ready_for_review')"
check "a call from another file with .yaml, pinned" 1 .github/workflows/checks.yaml "on: [pull_request]
jobs:
  q:
    uses: lufox-digital/.github/.github/workflows/pr-quality.yml@0123 # main"
check "the word only in a condition of another job" 1 "$F" "on:
  pull_request:
$CALL
  other:
    if: github.event.action != 'ready_for_review'"
check "one good caller does not cover a second one" 1 \
    .github/workflows/a.yml "$(on pull_request 'ready_for_review')" \
    .github/workflows/b.yml "$(on pull_request 'opened')"

echo "---- $count cases, failures: $fail"
exit "$fail"
