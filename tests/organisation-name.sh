#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Lufox Digital GmbH
#
# Our GitHub organisation is lufox-digital (formerly netresearch). Every line
# that runs, fetches or installs something uses the current name. Prose, history
# and package names of other registries (npm, Packagist) are not affected, and
# evals may quote the former name as a wrong answer.
set -uo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2

org='netresearch/'
name='[A-Za-z0-9._-]+'
pattern="(uses|repository|repo|[A-Z_]+_REPO): *[\"']?(https://github\.com/)?${org}"
pattern+="|(ghcr\.io|raw\.githubusercontent\.com)/${org}"
pattern+="|${org}${name}/\.github/workflows/${name}@"
pattern+="|(install-plugin|marketplace add|git clone|skills add) +(https://)?(github\.com/)?${org}"
pattern+="|(-R|--repo) +${org}|gh [a-z]+ [a-z]+ +${org}|github:${org}|org:${org%/}"

hits="$(git grep -nE "$pattern" -- . ':!CHANGELOG.md' ':!docs' ':!tests' ':!*evals.json')"
case $? in
    0)
        echo "FAIL these lines run, fetch or install something under the former organisation name:"
        echo "$hits"
        exit 1
        ;;
    1) echo "ok   every address that runs, fetches or installs something uses the current name" ;;
    *)
        echo "FAIL git grep did not run"
        exit 2
        ;;
esac
