<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: Lufox Digital GmbH -->

# Publishing a generated site to GitHub Pages (and org-data collectors)

Lessons from shipping a nightly workflow that inventories an organization's repos and publishes a generated dashboard to GitHub Pages. Two classes of failure that a `200 OK` and a green build both hide.

## Hidden rate limits break the workflow and the deploy

A workflow that walks an org (per-repo file probes + issue/PR counts) exhausts limits that are separate from the familiar 5,000/hour user quota:

- **`GITHUB_TOKEN` installation limit — ~1,000 requests/hour, scoped to the repository the workflow runs in** (where the token is issued — *not* a separate quota per target repo you query). This is the token Actions injects, *distinct* from a PAT's 5,000/hr user limit. A collector that spends ~15 `GET /repos/{repo}/contents/{path}` probes per repo across ~100 target repos burns ~1,500 calls against that single budget and exhausts it — after which the **`deploy-pages` step 403s** ("API rate limit exceeded for installation") even though it makes one call. The build job starves the deploy job because they share the one installation quota.
- **Search API primary limit — 30 requests/minute (authenticated).** `GET /search/issues` for open-issue/PR/stale counts hits this within the first minute across a large org, and rate-limited responses come back as **403 that looks like "no data"** — counts silently become `null`/0 and the dashboard shows wrong numbers with a green build.

### Fixes

- **File presence: one `git/trees` call per repo, not N `contents` probes.** `GET /repos/{owner}/{repo}/git/trees/{ref}?recursive=1` returns the whole file listing in one request; test for `README`/`CODEOWNERS`/`SECURITY`/etc. against that set. ~3 calls/repo instead of ~15.
- **Counts: GraphQL, not the Search API.** One GraphQL sweep over `organization.repositories` returning `issues(states:OPEN){totalCount}` and `pullRequests(states:OPEN){totalCount}` is accurate for every repo and spends a handful of the 5,000-point/hour GraphQL budget. For stale-PR counts use `pullRequests(states:OPEN, first:100, orderBy:{field:UPDATED_AT, direction:ASC}){nodes{updatedAt}}` — `orderBy` takes an `IssueOrder` **object** (`{field,direction}`), not a bare enum; ASC lets you stop once past the cutoff, and you must paginate (or cap and flag) for repos with >100 open PRs or the count is silently low.
- **Retry only what's transient.** Retry 5xx and secondary-rate-limit responses (they carry `Retry-After`); let the primary Search limit fast-degrade to `null` rather than blocking. One flaky response should not abort a run whose output is written only at the end.
- **Budget the run.** Keep a full collection under ~1,000 REST calls so the shared installation token survives the `deploy-pages` job in the same workflow.

## Not every 403 is a rate limit — classify before reacting

A collector meets three different 403s, and they need opposite responses. Read the headers rather than the status code:

| 403 | Signal | Response |
|---|---|---|
| Primary rate limit | `x-ratelimit-remaining: 0` | Transient. Back off or degrade. |
| Secondary rate limit | `retry-after` present, *or* only the body says `"secondary rate limit"` | Transient. Honour `retry-after`. |
| Permission | Neither of the above; body names the cause (`Resource not accessible by integration`) | **Not** transient. Retrying burns the run and hides the cause. |

The secondary limit is the trap: it does **not** zero `x-ratelimit-remaining`, so `remaining == 0` alone misfiles it as a permission error and aborts a run that should have waited. And `retry-after` is sufficient but not necessary — [the docs](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) only say it *may* be present — so the body is the last resort:

```python
def is_rate_limited(response):
    if response.headers.get("X-RateLimit-Remaining") == "0":
        return True
    if "Retry-After" in response.headers:
        return True
    return "secondary rate limit" in response.text.lower()
```

**Diagnostic: a sibling endpoint that still works disproves a rate limit in one step.** A budget is token-wide, so it cannot spare one endpoint and starve another. When `/stargazers` 403s on all 278 repos but `/forks` never fails once, on the same token in the same run, the cause is per-endpoint permission — no header reading required.

### Stargazers and subscribers are admin/collaborator-only (since 2026-06-30)

[GitHub restricted](https://github.blog/changelog/2026-06-30-upcoming-access-restrictions-to-public-api-endpoints-and-ui-views/) `GET /repos/{o}/{r}/stargazers` and `GET /repos/{o}/{r}/subscribers` to each repo's admins and collaborators — they were being scraped to harvest user data. `GET /users/{u}/subscriptions` is deprecated and returns empty. The UI views `/stargazers`, `/stargazers/you_know` and `/watchers` are restricted too; `/network/dependents` is not.

- **The names need write access to the code.** GitHub's [permission list](https://docs.github.com/en/rest/authentication/permissions-required-for-fine-grained-personal-access-tokens) has both endpoints under "Contents" with the access `write` (read on 2026-12-26). A workflow token or a fine-grained PAT with less gets a 403. `Metadata: read` is refused too (measured on 2026-12-24 with a workflow token), although the pages of the two endpoints name it. With `contents: write`, the workflow token reads the names of its own repository only.
- **Do not create a token for the names in a job that only reads.** Such a token can change the code of every repository it covers. A collector rarely needs the names. These sources need only `Metadata: read`, so the workflow's own token is enough for public repositories:
  - the current count: `stargazers_count` in `GET /orgs/{org}/repos`, no extra request per repository;
  - new stars per day: `GET /repos/{o}/{r}/stargazers/history`, one entry per week with `week` (Unix time), `total` and `days` (7 counts from Sunday). the days are not UTC days;
  - forks: `GET /repos/{o}/{r}/forks` with `created_at` and the owner.
- **The status code differs by token type:** an Actions token gets `403`; a user PAT gets **`404`** on repos where it is not a collaborator (GitHub hides existence rather than admitting the block). Don't read that 404 as "repo gone".

## A systemic error must abort; only per-item errors may degrade

"Retry only what's transient" (above) has a corollary: a collector that catches every error per repo, keeps the last known state and exits `0` reports **"0 new"** — indistinguishable from a genuine quiet period. A star-notification collector hid a total outage this way for 9+ days across ~900 runs; nobody was watching a green check that said `Found: 0 star(s)`.

- **Auth failures (401/403-permission) are systemic, never per-item.** Raise a distinct exception that the per-item handler cannot catch, so the job goes red with an actionable annotation:
  ```python
  class AuthError(Exception): ...          # not a RequestException
  ...
  except requests.exceptions.RequestException:   # per-repo, may degrade
      return None
  ```
- **Read the token with a default, and check it.** `os.environ["TOKEN"]` raises `KeyError` before any handler is installed; worse, Actions sets a *missing* secret to the **empty string**, so the variable exists and the failure is a silent 401. `os.environ.get("TOKEN", "")` plus an explicit emptiness check catches both.
- **A green run proves nothing on its own — assert on the failure count.** `Found: 0 star(s)` with 0 failed fetches is real; with 556 failed fetches it is an outage.
- **Compare the size of the population with the previous run.** The failure count cannot show that the run looked at the wrong things. After an organisation rename, a placeholder organisation can hold the old name: `GET /orgs/{old}/repos` then answers 200 with the placeholder's repositories instead of redirecting. A star collector that kept the old name got a list of 1 repository, the day before of 294, and was green on 19 days in a row without a message. When the workflow runs in the organisation that it reads, take the owner from `github.repository_owner`. In every case, fail before the scan when the listing holds fewer than half of the repositories in the saved state. Leave the saved state untouched in that case, or the next run accepts the small list as its baseline.

### Report what a collector missed

To list the events of a gap after the collector works again, take each kind from the source that has a date. Read all pages of each endpoint (`gh api --paginate`) before you filter by time:

1. Find both ends in the channel that the reader sees, not in the run list, because the runs were green. The start is the end of the period of the last message before the gap. The end is the start of the period of the first message after it.
2. Stars: `GET /repos/{o}/{r}/stargazers` with `Accept: application/vnd.github.star+json` returns `starred_at`, oldest first. The request needs a token with write access to the code, for example the `gh` login of an owner on their own machine. Without one, use `/stargazers/history` from the section above: it gives a count per day, and its days are not UTC days, so the count for a gap stays an estimate.
3. Forks: `created_at` from `GET /repos/{o}/{r}/forks`.
4. Dependents: GitHub gives no date. Compare the saved states (the collector's artifact) from before and after the gap, and map the old organisation name to the new one first, or every own repository looks new.
5. Check the stars: the saved count before the gap, plus the new stars, minus the saved count after the gap, gives the number of removed stars. A star that was given and removed inside the gap appears in none of these numbers, and a new star that was removed after the gap makes the result too small. Name both limits in the report.

### Cross-run state: `dawidd6/action-download-artifact` matches any branch

Collectors persist state between runs by uploading an artifact and pulling it back with `dawidd6/action-download-artifact`. Its `branch` input has **no default**, so it takes the latest successful run of the workflow on *any* branch. A `workflow_dispatch` test on a feature branch therefore loads (and its upload then becomes) production state. Convenient for testing a fix against real data; set `branch:` explicitly if you need isolation.

## Serve a Pages site's assets same-origin, built in CI

A Pages demo that loads its own HTML through a CDN that mirrors GitHub breaks in ways a green build does not show:

- **jsDelivr serves `.html` as `text/plain`.** `cdn.jsdelivr.net/gh/<owner>/<repo>@<ref>/page.html` answers `200` with `content-type: text/plain; charset=utf-8` (measured 2026-11-20; JavaScript from the same CDN comes back as `application/javascript`). An iframe or modal loaded from there displays the page's source. JS and CSS libraries are unaffected.
- **rawgit.com was shut down in 2019.** A `rawgit.com` URL still in a page has been broken since then.

Serve the site's own files from the Pages origin instead. Do not get there by committing the build output into the Pages source directory (a built `docs/` beside the app's sources): every built page then duplicates its source, and a copy-paste detector such as SonarCloud's reports that as new duplication on every PR that touches the copied pages. Build in CI and deploy the artifact. The netresearch/.github reusables `pages-build.yml` (checkout, toolchain, build, artifact upload) and `pages-deploy.yml` (Pages packaging and deployment) split that into two calls:

```yaml
on:
  push:
    branches: [main]
  pull_request:

permissions: {}

jobs:
  build:
    uses: lufox-digital/.github/.github/workflows/pages-build.yml@main
    permissions:
      contents: read
    with:
      setup-node: true
      pre-build-command: npm ci
      build-command: npm run build
      artifact-path: dist
  deploy:
    # Name the event that may publish: a PR builds, only main deploys.
    if: github.event_name == 'push'
    needs: build
    # One deployment at a time, and never cancel one in progress.
    concurrency:
      group: pages
      cancel-in-progress: false
    uses: lufox-digital/.github/.github/workflows/pages-deploy.yml@main
    permissions:
      pages: write
      id-token: write
      contents: read
    with:
      artifact-path: ./dist
```

Both halves default the artifact name to `github-pages-site`. A site that ships dotfiles (`.nojekyll`, `.well-known/`) needs `include-hidden-files: true` on both calls. A project site is served under `/<repo>/`, so a generator whose base defaults to `/` (Vite) emits asset URLs outside it; the build half exports the deployed base as `PAGES_BASE_PATH` while `configure-pages` is on (its default), so pass it, for example `build-command: npm run build -- --base "$PAGES_BASE_PATH/"`. Then, in this order:

1. Set the Pages source to GitHub Actions: `gh api -X PUT repos/OWNER/REPO/pages -f build_type=workflow` (`-X POST` with the same field when Pages is not enabled yet). The build half runs `actions/configure-pages` by default and needs Pages enabled.
2. Remove the committed build output from the index (`git rm -r --cached docs/`) and list the build directory in `.gitignore`, in the PR that adds the workflow.
3. The first deployment runs only after the merge to `main`. Read the `deploy` job's conclusion, then verify the rendered page as described next.

## A Pages "200 OK" is not proof the page rendered

For a **JS-rendered** page (data embedded in the HTML, DOM built client-side), `curl` returning `200` with the correct `<title>` proves nothing — the body can be blank. Real incident: a `String.prototype.replace(placeholder, json)` bug (replaces only the first of two identical tokens) shipped `window.{…json…} = __PLACEHOLDER__;` — a syntax error, blank dashboard, green build, 200 response.

- **Verify by rendering, not by status.** Render headless and assert DOM population (a KPI value, a table row), e.g. `google-chrome --headless --dump-dom --virtual-time-budget=5000 <url>` then grep the post-JS DOM; or drive one interaction with Playwright and assert zero console errors.
- **Don't read deploy success from a Pages endpoint 404.** There is no `GET /repos/{o}/{r}/pages/deployments` list endpoint (it 404s); list deployments via `GET /repos/{o}/{r}/deployments`, or just trust the `deploy` job's own conclusion.

## Verify a workflow edit actually landed before claiming it

A silent editor failure (edit reported an error, never retried) left GitHub Actions pinned to old `@v4`/`@v3` majors while the summary claimed "SHA-pinned." The **CI annotation** (`Node.js 20 is deprecated…`) exposed it — the pass/fail status did not.

- After editing action versions/pins, read the run's **annotations** and the committed workflow file — do not claim "pinned/updated" from a green check alone. See the "CI Annotations" section in `references/security-config.md`.
