<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: Lufox Digital GmbH -->

# Retiring a Repository

A repository nobody consumes is retired, not upgraded. Measure the consumers
**before** the first upgrade step — the result decides which of the two
tasks you are doing. (Observed 2026-09-24 on `netresearch/deploy-rst`: the
default-branch rename, three rulesets and a template-sync PR were all done
before the consumer count — 29 downloads in total, 0 per month, 0
dependents — turned the task into an archive.)

Before you upgrade one repository or migrate a fleet, measure two things for each
one: who uses it, and what it adds to its base. An image, a package or a workflow
that only wraps its base and adds nothing is not upgraded. Move its users to the base
first, then retire it with the steps below.

## 1. Measure the consumers

```bash
# Packagist: downloads and dependent packages (Composer packages)
curl -s "https://packagist.org/packages/VENDOR/NAME.json" \
  | jq '{downloads: .package.downloads, dependents: .package.dependents}'

# Org-internal references — REST search, not `gh search code`
# (see multi-repo-operations.md § "Never enumerate by content with gh search code")
gh api --paginate "search/code?q=%22VENDOR/NAME%22+org:OWNER&per_page=100" \
  --jq '.items[] | "\(.repository.name)|\(.path)"' | sort -u
```

A hit list that contains only the repository itself is the known-positive
baseline: the index covers the repository, and nothing else references it.
An empty list proves nothing — the search may simply have failed.

Check the runtime premise too: a tool whose integration target is gone (for
example a SOAP client for a server product the organisation replaced with
the cloud edition) has no users to find, whatever the numbers say.

## 2. Mark the package as abandoned

For a Composer package, add the flag to `composer.json` on the default
branch:

```json
"abandoned": true
```

(or `"abandoned": "vendor/replacement"` to name a successor). Packagist
reads the flag from the default branch and marks the **whole package**
abandoned, including tagged versions that predate the change — no Packagist
login and no "Abandon" button needed.

Add a notice at the top of the README. In an `.rst` README use bold text
between `----` transitions — GitHub renders RST admonitions as plain text
(see `repository-structure.md`).

### When the package continues under a new name

Two repositories are involved. The repository with the history gets the new name
and carries the new package. A second repository, which Packagist reads for the
former package, keeps the former `name` in its `composer.json`. Steps 2 to 5 of
this page apply only to that second repository. Never archive the repository of
the new package.

Work in this order:

1. A person with a Packagist account submits the repository of the new package. If
   you have no account, ask for this step and wait. A release workflow that checks
   Packagist fails without the package.
2. Push a branch and read
   `https://repo.packagist.org/p2/vendor/new-name~dev.json`. The new commit shows
   that Packagist updates by itself.
3. Tag the first release under the new name.
4. Test the switch with the published packages, in a project that has the former
   package.
5. Mark the former package as abandoned with `"abandoned": "vendor/new-name"` and
   archive its repository.

**The new name also lists the old tags.** Packagist reads every tag of the
repository for the new package, also tags whose `composer.json` has the former
name. If the new version declares a `conflict` with the former package, `composer
require vendor/new-name` without a version takes the newest old tag. That
installs the old code a second time beside the former package. The abandoned
notice leads users there, because it names the replacement without a version.
Observed in December 2026 with `netresearch/nr-http-guard`, which continues as
`lufox/lf-http-guard`: Composer installed 0.2.1 under the new name and ended with
"registered extension key … but this key was already set".

So the release notes, the README of the former package and the upgrade guide give
the commands with the version. `X.Y.Z` is the first version released under the new
name, written in full. It must be higher than every tag with the former name. With
`^1.2` for a first version 1.2.2, Composer can still take the former tag 1.2.1:

```bash
composer remove --no-update vendor/old-name
composer require --no-update vendor/new-name:^X.Y.Z
composer update vendor/new-name
```

If the update fails because another package is locked at an older version, repeat
the last command with `--with-all-dependencies`. It can also update other packages.

## 3. Merge, then let CI settle

Merge the change, then wait until every workflow run on the merge commit
has completed and passed. Pin the SHA, so a run for an older commit cannot
stand in for the last one; the archived repository then ends on a known
green state.

```bash
SHA=$(git rev-parse origin/main)
gh run list -R OWNER/REPO --commit "$SHA" \
  --json name,status,conclusion --jq '.[] | "\(.name): \(.status)/\(.conclusion)"'
```

## 4. Archive

```bash
gh repo archive OWNER/REPO --yes
gh api repos/OWNER/REPO --jq .archived     # true
```

## 5. Verify the registry — past its cache

`packagist.org/packages/VENDOR/NAME.json` is served from a cache and can
report `"abandoned": null` for several minutes after the update. The
Composer v2 metadata reflects the change first:

```bash
curl -s "https://repo.packagist.org/p2/VENDOR/NAME~dev.json" \
  | jq '[.packages["VENDOR/NAME"][] | {version, abandoned}]'
curl -s "https://packagist.org/packages/VENDOR/NAME.json?nocache=$(date +%s)" \
  | jq '.package.abandoned'
```

A `null` on the first read is a cache hit, not a missing flag — re-read
with the cache-buster before telling anyone to click anything.
