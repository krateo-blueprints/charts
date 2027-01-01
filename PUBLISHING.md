# How every krateo-blueprints chart is published

This is the one publishing standard for every chart in the krateo-blueprints organisation. Diego
decided it on 2026-11-07. A repository that publishes charts follows it. Anything it doesn't cover
is decided here first and then applied everywhere, never repository by repository.

The rules that can be checked are checked by `publish-chart.yaml`, so a caller that ignores them
fails its release instead of publishing something wrong.

## Why there is a standard

On 2026-11-07, the Marketplace was installing OpenStack 0.2.0 when GHCR held 0.3.36, and
`openstack-nova-operator-kog` 0.1.0, an architecture its team had deleted. About 25 repositories
pushed only to GHCR, and the Marketplace never saw them. The 11 that did call the publisher all
fell back to an org token that had stopped authenticating, and nothing has entered the index since
2026-10-09. The publisher also created one GitHub release per chart in each caller, and five
callers' "Latest" ended up on a single chart. Two published archives carried a CompositionDefinition
pinned to a version other than their own (gcp 0.1.5 shipping 0.1.0, azure 0.1.3 shipping 0.1.0).
No release reported any of this.

## The standard

1. **Every chart is packaged once and published twice, with the same bytes.**
   - **GHCR:** first, at `oci://ghcr.io/krateo-blueprints/charts/<name>:<version>`. Every chart in
     this organisation publishes to that registry and no other.
   - **The index here:** second, by `publish-chart.yaml`. A chart that is in GHCR and not in the
     index is not published, because the Marketplace installs from the index and nothing
     re-resolves it against GHCR.

   A chart nobody has cleared to be public is outside this rule: its GHCR package stays private
   and it is not indexed. Indexing makes a chart public (rule 5), so leaving it out is a decision,
   and the release says so. krateo-selfservice-blueprint's tenant charts are an example.

   GHCR is the source of truth, so what goes to the index is the archive GHCR holds, not a second
   package. A repository that packages its own charts hands the archives it pushed. A repository
   on the shared `krateo-platformops/.github` `release-oci.yaml` pulls each chart back from GHCR
   after that workflow runs. That covers a version the workflow skipped because it was already
   published identically: a fresh `helm package` would have new mtimes and different bytes.
   One exception: a repository that packages its own charts and publishes a version a second time
   pushes the new package to GHCR, while the index keeps the stored one (rule 7). The files are the
   same then, the bytes aren't.

   **How the Marketplace picks versions** (Diego, 2026-11-07): the live index leads. For any chart
   whose newest version lists a `https://github.com/krateo-blueprints/<repo>` URL in `sources:`,
   the portal shows the live index's versions first, newest first. The catalog snapshot bundled in
   `krateo-marketplace-catalog` is the fallback: it serves offline and air-gapped installs, and
   names the live index doesn't have. So a chart without that `sources:` entry never updates in
   the Marketplace, however often it is published.

2. **The channel follows from the content, not from preference.**
   - **`blueprints`:** a chart with `values.schema.json` and a CompositionDefinition. These are the
     Marketplace's charts.
   - **`pages`:** a chart with `values.schema.json` and a CompositionDefinition whose `Chart.yaml`
     declares `annotations: krateo.io/kind: page-set`, meaning a set of portal pages installed by
     the Composer. It is published and installable like a blueprint, but the Marketplace doesn't
     list it. Diego decided on 2026-11-07 that page sets stay off the Marketplace.
   - **`operators`:** every other chart, such as operators, KOGs without a CompositionDefinition,
     and helper or CRD charts.

   `krateo.io/kind: outcome` (rule 17) marks a blueprint the Marketplace lists. It doesn't change the
   channel: an outcome is a blueprint and is in `blueprints`.

   **A page set must declare itself.** A chart that is a page set MUST carry
   `annotations: krateo.io/kind: page-set` in its `Chart.yaml`, and it must ship a
   CompositionDefinition and `values.schema.json` like any other pages chart: this publisher
   defines a page set as exactly that, and nothing else (no name, no suffix) makes a chart one.
   Its entry is written to `pages/index.yaml` on gh-pages, served at
   `https://krateo-blueprints.github.io/charts/pages/index.yaml`; that file does not exist until
   the first page set is published, and a made-up channel is likewise a 404.

   A caller that lets release-oci derive the channel (`index_channel: auto`) gets this, in this
   order, per chart:
   1. no CompositionDefinition for the chart: `operators`, whatever its annotations say;
   2. otherwise `krateo.io/kind: page-set`: `pages`;
   3. otherwise: `blueprints`.
   So the annotation is only read for a chart that has a CompositionDefinition. An annotated page
   set without one is derived as `operators`, and a page set with a CompositionDefinition but
   without the annotation is derived as `blueprints`, where the Marketplace lists it. A repository
   that ships page sets must annotate them or set `index_channel: pages` explicitly; the
   annotation is the thing to rely on with `auto`. The publisher's content gate refuses a chart
   sent to a channel other than the one its content implies. The derivation is release-oci's own
   behaviour in krateo-platformops/.github, not this repository's; its `derive: chart=<name>
   channel=<channel> evidence=<no-cd|page-set|cd>` log lines and per-chart `{channel, evidence}`
   output are the audit trail for what each chart was derived as.

   The publisher refuses a chart sent to any channel other than its own. The caller passes one
   `channel:` per call, and the publisher's refusal arrives after the GHCR push, so the caller's
   release must check each chart's channel itself, before pushing anything. A repository with
   charts of more than one kind uploads one artifact per channel and calls the publisher once per
   channel.

3. **A blueprint or page-set archive is self-describing.** The archive must contain, at its root:
   - `values.schema.json`;
   - `compositiondefinition.yaml`, whose `spec.chart.url` is
     `oci://ghcr.io/krateo-blueprints/charts/<name>` and whose `spec.chart.version` is the
     chart's own version.

   A blueprint may also ship a topology ConfigMap, `templates/krateo-topology.yaml` (rule 23). It
   is optional, and a chart without it is conformant.

   `Chart.yaml` must have an absolute https `icon` and a non-empty `keywords` list. The
   Marketplace turns `keywords` into filter chips, so they must be words a user would filter by:
   the domain (`openstack`, `dns`, `events`) and the kind (`blueprint`, `controller`). Words true of
   every chart (`krateo`, `helm`, `chart`) make a chip that filters nothing, so leave them out.

   Every chart, in every channel, lists the repository that builds it in `Chart.yaml` `sources:`,
   as `https://github.com/<owner>/<repo>`, next to any upstream projects. That entry is what makes a
   chart appear and update in the Marketplace (rule 1). That is
   how a pinned chart is traced back to the commit and CI run that built it (the installer's
   `check-pin-ci`).

   A chart meant to be pinned as an installer component must also meet the installer's component
   contract in krateo-platformops/installer. For example, a closed `values.schema.json` declares
   `global`, which is injected at install. That contract is the installer's to version, so it is
   referenced here and not copied. A publish can't catch a missing `global`: `helm lint` validates
   `values.yaml`, which has none. Copy the stamped CompositionDefinition into the chart directory
   before `helm package`, then check the archive itself: `helm package` succeeds whether the file
   is there or not.

4. **A chart's version and its CompositionDefinition's version are one number, and the release
   proves it.** The publisher refuses a CompositionDefinition whose version isn't the chart's. A
   repository's own release must also refuse a chart whose version doesn't match the version it
   claims to release. Which shape that takes depends on how the repository versions its charts:
   - **Charts that version together (the default):** the committed files carry `CHART_VERSION`,
     the release stamps it from the git tag, and tag, chart and CompositionDefinition are all one
     number.
   - **Charts that version independently:** this applies where a chart's version is a served API
     version that other charts depend on. For example, `kubernetes-cluster` names
     `composition.krateo.io/v0-6-3`, which must equal `baremetal-host` 0.6.3. Stamping every chart
     from one tag would re-point and stop serving versions for charts that didn't change. These
     repositories commit literal versions, and their release refuses any chart whose
     CompositionDefinition, or any dependent apiVersion reference, disagrees with it
     (openstack-ironic-operator-kog's `check-examples`).
   - **Charts whose author tool writes the version:** the Blueprint Composer writes a literal
     version and merging releases it. builder-scaffold's release refuses a tag, a `Chart.yaml` and
     a CompositionDefinition that differ.

   An unguarded literal is how 0.2.0 and 0.1.0 outlived every later release.

5. **Tarballs are stored in this repository's Releases.** There is one release per
   `<name>-<version>`, created with `--latest=false`, and its notes record the publishing
   repository. Because this repository is public, a chart from a private repository still
   downloads.
   - **Publishing makes a chart public.** That includes one from a private repository, so publish
     only what may be public.
   - **The caller's release page is never touched.**

6. **One owner per chart name.** The first repository to publish a name owns it. Before it writes
   anything, the publisher refuses another repository's version of that name and refuses to
   overwrite a stored version. It finds the owner from, in order: the entry's `krateo.io/source-repo`
   annotation; this repository's release notes for that version; the repository named in the
   entry's URL; the first organisation repository in the entry's `sources`.
   - **Renamed repositories keep their names.** A recorded owner is compared by its current name on
     GitHub, so a rename needs no change to what is already published, and **no version is bumped only
     to correct `krateo.io/source-repo`**: the next real release carries the new name.
   - **Unresolved names:** 37 names from the 2026 backfill resolve to none of these. The first
     repository to publish one after this standard claims it, and the release notes record the
     claim, so it resolves from then on.
   - **Disputes:** if the wrong repository claims a name, it is fixed here, by hand, in the
     release notes, never by publishing over it.

7. **One token: the org secret `CHARTS_PUBLISH_TOKEN`.** It is a classic PAT with `repo` scope,
   visible to all repositories, and it has no fallback. `RELEASE_FEED_TOKEN` is for the
   release-notes feed and is never used for the index. The publisher checks that the token can
   write here before it does anything else, so a dead token fails at the first step with a message
   that says so. It reads GitHub's answer, so a used-up request limit isn't reported as a bad token:
   only HTTP 401 is. With the hourly limit used up, the step fails at once, names the reset time and
   says that the token was not checked; run the failed jobs again after that. A secondary limit is
   retried for at most two minutes. A server or network error also says the token was not checked.
   Nothing is published in any of these cases. A caller's own token check gates its GHCR push: the push job depends on the check.
   Making only the publisher call depend on it changes nothing, because that call already runs after
   the push. A check that also reads the packaged archives can't simply be moved in front; split it
   into a token check before the push and an archive check after packaging. The check tests the same
   secret the caller passes to the publisher, and its shape as well as its presence: a token with
   whitespace in it is refused before the push. That's the only check that runs before anything is
   pushed (openstack-ironic-operator-kog, krateo-arubacloud-provider-kog#54). Never print the
   value. With no valid token, a release produces nothing, not
   even the GHCR artifact. When dropping an old fallback, change both places: a check left on
   `CHARTS_PUBLISH_TOKEN || RELEASE_FEED_TOKEN` validates a token the publish no longer sends, and
   nothing fails to warn you.

   The publisher also refuses a token containing whitespace or a control character, usually a
   trailing newline from piping into `gh secret set`. Such a token authenticates, then breaks any
   use that builds a URL from it, so no check of whether the token works can see the problem. In
   github-provider-kog's 0.7.6 run, the publisher's own write check passed with that value and the
   clone failed two steps later, in the same job. It never puts the token in a URL; git authenticates through `gh`'s credential
   helper. Checking before the push is a mitigation, not a guarantee: the publisher can still fail
   after a caller's GHCR push. A half-published version is not lost and needs no new
   version number. Publishing again is safe: the store leaves a complete package alone and
   writes only what is missing (a failed write is tried up to five times), the index merge keeps
   existing entries, and an unchanged index is not committed. What counts is the files inside, compared
   as `chart-version-guard` does for GHCR: the time in a lock file and the commit in the annotations may
   differ, and the stored package then stays. **Other contents under a published version are refused:**
   raise the version. If the run says that the stored package can't be read, delete that file and run the
   job again:
   `gh release delete-asset <chart>-<version> <chart>-<version>.tgz --repo krateo-blueprints/charts`.
   How to publish again depends on
   where the cause was:
   - **Outside the publisher**, such as the secret: re-run the failed publisher job.
   - **In the publisher:** re-running the job reuses the old pin, so it fails the same way. Re-pin
     the caller to the fixed publisher on `main`, then run the release again for the same version:
     `workflow_dispatch`, or re-push the tag. The GHCR push skips an identical version, and the
     index then receives it.

8. **The release isn't done until the Marketplace can install it.** The publisher reads the served
   `index.yaml` until every chart it published is listed at its version, then installs each one
   anonymously with `helm pull --repo`, the path the Marketplace uses. If either check fails, the
   release fails. Callers don't need their own check.

9. **Every reusable workflow a repository calls is pinned by full commit SHA, with what that commit
   is in a comment, and Dependabot upgrades it.** For example:
   `publish-chart.yaml@<40-character sha> # 1.1.0`. This covers the publisher, `release-preflight.yaml`
   and `pinned-uses.yaml` here, and every other repository's reusable workflow, for example
   krateo-platformops/.github's `lint-docs.yaml`, `release-notes.yaml`, `security.yml`, `release-oci.yaml`
   and `component-image-build.yaml`.

   A movable ref, whether a branch like `main` or a tag like `1`, lets whoever moves it run code in
   every caller at once, with whatever the caller passes or grants. The publisher receives
   `CHARTS_PUBLISH_TOKEN`, an org-wide write token; `release-oci.yaml` runs with `packages: write`;
   `security.yml` runs with `security-events: write`. A movable ref also changes a caller's CI with no
   commit in the caller, so a green run can't be reproduced. A SHA can't move. On 2026-11-18, 136
   reusable `uses:` in 51 repositories were movable, the publisher itself `@main` in 12 (#20).
   - **The comment:** `# X.Y.Z`, the tag that commit carries, is the preferred form, because
     Dependabot advances it. `# main YYYY-MM-DD`, the date of a commit on the publisher's `main`,
     exists only for a publisher with no tags.
     - **Why it is transitional:** `# main YYYY-MM-DD` is for a publisher with no tags. Dependabot cannot
       advance such a pin, so it is transitional: a repository on this form is waiting on its publisher
       to tag, and moves to `# X.Y.Z` when it does. The dated pins are then replaced, not kept as a second
       way to pin. krateo-platformops/.github is tagged from `1.0.0`, so pin `# 1.0.0`.
     - **Resolve with `^{}`:** an annotated tag is resolved with `^{}` both when pinning and when
       reviewing a pin.
     - **Rewrite the explanation too:** a caller whose comment explains the dated form ("no tags yet")
       now holds a stale explanation. The re-pin rewrites that comment as well as the commit.
     krateo-platformops/.github published its first tag, `1.0.0`, on 2026-11-18. The annotated tag
     object is `0b109bb3f15f1f80d97c0aa1f1dcae6eb070fbeb`, and it peels to
     `e1d3e99215e80ae56eca4a67e9e061b2c73168b8`, the merge of its #64 (#23). So:
     - the preferred form for it is now `# 1.0.0`, so a `# main YYYY-MM-DD` pin into it moves to
       `# X.Y.Z`. At `e1d3e99` the change is the comment alone;
     - resolve the tag with `^{}`, both when pinning and when reviewing a pin. `refs/tags/1.0.0` is the
       tag object `0b109bb…`, not the commit, and comparing a pin against it shows a false mismatch;
     - Dependabot advances the pin from there;
     - `pinned-uses.yaml` still accepts the dated form, but prints a notice for every dated pin into
       a tagged repository and counts them in its summary.
   - **A deliberate float is recorded at the line, dated, with its reason.** A repository may choose
     to follow an org-owned reusable workflow's branch instead of a commit. It says so where it
     happens, either inline:

     ```yaml
         uses: krateo-platformops/.github/.github/workflows/security.yml@main # floating: 2026-11-07 <reason>
     ```

     or, for a rationale longer than a line, with the marker alone and the reason as the comment block
     immediately above the `uses:` line, inside the same job, with no blank line between:

     ```yaml
         # <reason, as many lines as it needs>
         uses: krateo-platformops/.github/.github/workflows/release-notes.yaml@main # floating: 2026-11-07
     ```

     `pinned-uses.yaml` treats this as a third comment form, beside `# X.Y.Z` and `# main YYYY-MM-DD`,
     and accepts it only when what it can verify holds. It refuses:
     - a missing or impossible date (the date makes a float's age visible);
     - no reason, inline or in the block above;
     - an owner outside the org-owned list (`krateo-platformops`, `krateo-blueprints`), since nobody
       floats code someone else controls;
     - the publisher, `krateo-blueprints/charts/.github/workflows/publish-chart.yaml`, which receives
       `CHARTS_PUBLISH_TOKEN` and is always pinned;
     - `floating` on a 40-hex pin, which is meaningless;
     - a tag or an abbreviated SHA. With no network lookup, a ref that looks like a version (`1`,
       `1.1.0`, `v7`) or is 7 to 39 hex characters reads as one, so a branch named like that is
       refused.

     Each accepted float is printed with its file, line, date and reason. The summary line always
     reads `P not pinned, F floating, I cross-org secrets inherit`, so a float is never hidden behind
     a bare "0 not pinned". A float gets no Dependabot pull request, by definition: it moves whenever
     the branch does. (Diego, for openstack-nova-operator-kog, 2026-11-07, reaffirmed 2026-11-18:
     nova floats its krateo-platformops/.github workflows at `main`; the publisher stays pinned.)
   - **Enforced, not described:** every repository calls `pinned-uses.yaml` from its lint, pinned the
     same way. It refuses any non-local `uses:` of a reusable workflow whose ref is not 40 hex
     characters with one of those two comments, unless it is a recorded float as above:

     ```yaml
       pinned-uses:
         uses: krateo-blueprints/charts/.github/workflows/pinned-uses.yaml@<sha> # 1.2.0
     ```

     Local workflows (`./...`) move with the caller's own commit and are not checked. Actions
     (`owner/repo@ref`, such as `actions/checkout`) are out of this rule's scope (#20, decided
     2026-11-18), except the shared chart-push action, which rule 14 pins the same way and
     `pinned-uses.yaml` checks.
   - **Inside shared reusables too.** A caller that pins a reusable by SHA freezes only that file's
     text. A reusable that calls another workflow or action at `@main` still changes under every
     pinned caller with no commit in any of them. The github-provider-kog and azuredevops-provider-kog
     sessions found this independently on 2026-11-18, in krateo-platformops/.github's
     `release-oci.yaml`. So a reusable pins everything it calls by commit, transitively:
     - **Order:** leaves first, then their callers. A pinned commit must contain what it pins.
     - **Bumped together:** internal calls are pinned inside the file and bumped together (Diego).
     - **No float:** a reusable never floats, so `pinned-uses.yaml` refuses a recorded float in any
       file with `on: workflow_call`.
     - **Enforcement:** this repository's reusables are checked by its own `this-repository` job.
       krateo-platformops/.github checks its internal calls with its own `test-internal-pins.yaml`
       (krateo-platformops/.github#60).
   - **Secrets cross organisations by name, never by `inherit`.** `secrets: inherit` passes nothing
     to a reusable workflow owned by another organisation, and nothing reports it: the called
     workflow reads each secret as empty. krateo-platformops/.github's `release-notes.yaml` then
     skips every step and reports success, so openstack-keystone-operator-kog 0.4.1 and 0.4.2
     shipped without notes while the org secret was set (openstack-keystone-operator-kog#33,
     krateo-platformops/.github#57). Pass each secret the reusable declares under `secrets:` by name.
     `pinned-uses.yaml` refuses an uncommented `secrets: inherit` on any `uses:` whose owner is not
     the caller's; a comment that mentions it is fine, and so is `inherit` within one organisation.
   - **Releases here:** tags are plain semver with no `v` prefix (the organisation's convention), and
     each release is cut as a tag such as `1.0.0` on `main`.
   - **Pin the commit, not the tag object.** Release tags are annotated, so `git ls-remote` on
     `refs/tags/1.0.0` and the GitHub tags page give the tag object's SHA (for `1.0.0`,
     `54acb674…`), and Actions won't run a workflow pinned to it. Take the commit with
     `git ls-remote https://github.com/krateo-blueprints/charts 'refs/tags/1.0.0^{}'`. For `1.0.0`
     that is `a2d63ba50e138b17f678528d6d6be3afef48715a`.
   - **Upgrades:** every caller has `.github/dependabot.yml` with the `github-actions` ecosystem, so a
     new release of a tagged reusable workflow arrives as a reviewed pull request in each repository
     rather than silently. That is how a fix like #5 or #6 still reaches everyone. A `# main
     YYYY-MM-DD` pin has no tag for Dependabot to follow; it is moved by hand, deliberately.
     - **Dependabot's cooldown:** Dependabot applies a default 3-day cooldown to version updates. With
       this repository's release cadence (several tags on some days), a caller is often moved only to the
       newest version older than 3 days, not the newest. Being a few minors behind can be the automation
       working, not a reason to hand-bump. Security updates skip the cooldown, but only when Dependabot
       security updates are enabled ([REPOSITORY.md](REPOSITORY.md) R9).
     Three lessons from moving these pins (openstack-ironic-operator-kog, 2026-11-18):
     - **Record the command, not the output.** A pin's SHA appears exactly once, on its `uses:` line.
       The defect is a comment line holding a **40-hex SHA equal to a `uses:` pin's SHA in the same
       file**, for example the pinned `1e6210ab…` repeated in a comment above it
       (openstack-ironic-operator-kog `release-chart.yaml:287` before its #126). Dependabot does not
       update that copy, so it goes stale on the next bump. Short references to commits that nothing
       pins (a measurement baseline, a history note, an upstream ref) are provenance, and they're
       welcome. The test is `^\s*(?:-\s+)?uses:\s*\S+@([0-9a-f]{40})\b` over the file's
       uncommented lines for its pins, then a comment's 40-hex match counts only if it is in that set.
       A copy of the pin is replaced by how to re-resolve it:

       ```yaml
           # Resolve with: git ls-remote https://github.com/krateo-blueprints/charts 'refs/tags/X.Y.Z^{}'
           uses: krateo-blueprints/charts/.github/workflows/publish-chart.yaml@<sha> # X.Y.Z
       ```

       That command prints nothing in three cases: the tag is gone, the repository is the wrong one,
       or the network failed. The openstack-nova-operator-kog session first asked
       krateo-platformops/.github for charts tags. So run the control first: `git ls-remote --tags
       <repo> | wc -l` must be greater than 0 before an empty answer is read as "no such tag".

     - **Annotated tags need `^{}`.** The number of `^{}` rows in `git ls-remote --tags <repo>` is the number
       of annotated tags: `git ls-remote --tags <repo> | grep -c '\^{}'` shows whether a repository has any.
       Both krateo-blueprints/charts (12 on 2026-11-18, its releases `1.0.0` to `1.4.3`, among 1553 distinct
       tags) and krateo-platformops/.github (its `1.0.0`) tag releases annotated, so for them always resolve
       with `^{}`. Count tags as distinct tags, without the `^{}` rows: charts listed 1565 rows, 1553 tags
       plus 12 peel rows.

     - **The prose agrees with the pin.** A comment that says which version a pin is names the version on
       the pin's `# X.Y.Z`. krateo-arubacloud-provider-kog before its #99 said "Pinned to the commit tag
       1.0.2 points at" 33 lines above a `# 1.4.2` pin, and openstack-nova-operator-kog before its #197 said
       "adopted at charts 1.3.0, whose tag peels to this commit" above one. Neither was a pin copy: the
       copy rule above compares SHAs, and these named a version. `pinned-uses.yaml` checks it from 1.4.4
       (Diego, 2026-11-18, measured over all 104 repositories first):
       - **Scope by structure, not by distance.** Good provenance is long: aruba's sat 33 lines above its
         pin, nova's release-tag table 54. A job-level `uses:` is read with its job block, a step-level one
         with its step block, each with the comment run directly above it.
       - **Only a sentence that refers to the pin.** "this commit", "this pin", "pinned here" and
         "verified here" bind the sentence; a bare "pinned to" or "points at" binds its own clause. A
         phrase quoted in `"..."` or backticks is a mention: a fix that quotes the sentence it removed
         passes.
       - **Only versions of the pinned thing.** A version counts when it is a tag of the pinned
         repository, listed with `git ls-remote --tags`. The repository's own chart version is not one.
         A failed or empty listing fails the check as a measurement error (exit 2).
       - **A version belongs to the repository named with it.** Numbers coincide across repositories:
         charts and krateo-platformops/.github both have a `1.0.0`. A version is attributed to the repository
         named explicitly nearest it in its sentence, else last before it in its paragraph, else the pinned
         one. Explicitly means a `github.com/owner/repo` URL, or `owner/repo` for one of the two orgs or an
         owner the file pins from, not a file name. So a charts table ending "1.0.3 <- pinned here" over a
         krateo-platformops/.github `# 1.0.3` pin disagrees by referent, and so does charts 1.0.0 over its
         `# 1.0.0` (the openstack-nova-operator-kog session). A bare word such as "charts" is not read as a
         repository, because it is a common noun as often as a name.
       - **History is fine when it names the pin.** `1.0.1 lost a race, 1.0.3 <- pinned here` over
         `# 1.0.3` agrees. Over `# 1.4.3` it does not: move the marker with the pin.
       - **Not read:** inline (end-of-line) comments, pins whose comment holds no version (`# main
         YYYY-MM-DD`, a recorded float), and `action.yml` files. Another product's version that equals a
         tag of the pinned repository is compared as though it were the pin's unless its repository is named
         explicitly; reword it if it is flagged. A repository named only by a bare word is not attributed.
         A deictic phrase followed by a past-tense verb ("This pin sat at 1.0.4 ...") is read as history and
         binds nothing, so a false past-tense claim is not caught: "This pin was moved to 1.0.2 in #12" over
         a `# 1.4.3` pin passes when it never happened (a test case records this limit).

     - **Exclusion is not grouping.** The defect is charts pins excluded from a group **and** in no
       group of their own. An exclusion paired with a dedicated charts group is the fixed state.
       Excluding `krateo-blueprints/charts*` from a Dependabot group,
       so that charts pins are reviewed separately, makes each charts pin its own pull request. Merged
       one at a time, they drift apart, and the repository pins two charts versions. Use a dedicated
       group instead, so all of a repository's charts pins move together in one pull request:

       ```yaml
       version: 2
       updates:
         - package-ecosystem: github-actions
           directory: /
           schedule:
             interval: weekly
           groups:
             krateo-charts:
               patterns:
                 - "krateo-blueprints/charts*"
             krateo-platformops:
               patterns:
                 - "krateo-platformops/.github*"
       ```

     - **For `publish-chart.yaml`, compare the contract, not the diff size.** It is on the release
       path, and a broken contract shows up only when a tag is pushed. Before moving its pin, compare
       `on.workflow_call` at both SHAs: its `inputs` (names, `required`, types) and its `secrets`. Read
       the file at each SHA, for example `gh api -H 'Accept: application/vnd.github.raw'
       'repos/krateo-blueprints/charts/contents/.github/workflows/publish-chart.yaml?ref=<sha>'`. A
       small diff can still add a required input, and a large one may change none.

10. **Released commits passed lint.** The caller's release refuses a commit with no successful lint
    run. That check belongs to the caller's workflow, because only the caller knows its own lint.

11. **A blueprint declares who can see it, and whoever registers it grants that.** The portal's
    Blueprints page shows a user only the CompositionDefinitions in namespaces where they may
    `list compositiondefinitions.core.krateo.io` (krateo-platformops/portal#261). The grant belongs
    in the CompositionDefinition's namespace, which only the registrar knows. The blueprint's own
    chart renders in each instance's namespace, after an instance exists, so it can't make the
    grant. A blueprint declares its reader groups (default `admins` and `devs`, the portal's
    `blueprints-page.readerGroups`), and the grant comes from:
    - **the installer**, for catalog blueprints, through the component's `readerGroups`, which
      renders a Role and RoleBinding in the definition's namespace;
    - **a manifest published beside the CompositionDefinition**, for manual registration.
      krateo-openstack-blueprint's `portal-visibility-rbac.yaml` is an example.

12. **A release runs the repository's own preflight before it publishes anything.** Some
    preconditions only the repository can state, such as a fixture in `examples/` that names the
    version being released, which nothing stamps. Written as a comment, such a precondition gets
    missed: openstack-neutron-operator-kog's example Composition named `v0-1-0` through 0.1.1. So:
    - **The hook:** a repository that has such a precondition ships it as an executable
      `hack/release-preflight`. It receives the version being released as `$1`, and a non-zero exit
      refuses the release.
    - **The call:** every release calls this repository's reusable `release-preflight.yaml` as a job
      of its own, pinned like the publisher (rule 9). The job that pushes to GHCR declares `needs:`
      on it, so every later step does too. A refusal then stamps, pushes, indexes and releases
      nothing, and needs no new version number.
    - **The version, before anything else:** the job first checks the version against rule 13's pattern,
      `^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$`, and refuses anything else, hook or no hook.
      - **Why it runs here:** publish-chart refuses the same versions, but at index time, after the
        caller's GHCR push. A version only publish-chart refused would be pushed and never indexed, the
        half-state this preflight exists to prevent.
      - **Found by:** github-provider-kog#111. Its own earlier check, `^[0-9]+\.[0-9]+\.[0-9]+$`, accepted
        `0.015.0`. A repository's own version check is never looser than this one.
      - **One pattern:** it is byte-identical in `release-preflight.yaml` and `publish-chart.yaml`, and
        `test/release-preflight/run-cases.py` fails if the two differ.
    - **Repositories without the hook:** the version check still runs; otherwise the job passes and says
      so, so every repository can call it unconditionally.
    - **A hook that can't run:** a `hack/release-preflight` that exists but is not an executable
      file fails the job. A lost executable bit would otherwise skip the guard exactly when it was
      meant to run.
    - **What the hook gets:** the caller's checkout at the commit that triggered the release, read-only
      contents permission, no secrets.

    ```yaml
      preflight:
        uses: krateo-blueprints/charts/.github/workflows/release-preflight.yaml@<sha> # 1.1.0
        with:
          version: ${{ github.ref_name }}

      release:
        needs:
          - preflight   # and the token check (rule 7)
    ```

    - **A preflight that runs only for a release** (a workflow that also runs on pushes to `main`, or
      publishes pre-releases) is skipped on the other runs, and the pushing job must still run then.
      List the results it accepts; `needs.release-preflight.result != 'failure'` would also accept
      `cancelled` (the openstack-ironic-operator-kog session, 2026-11-18):

      ```yaml
          if: ${{ !cancelled() && (needs.release-preflight.result == 'success' || needs.release-preflight.result == 'skipped') }}
      ```

13. **Pre-releases are never indexed.** The publisher refuses any chart whose version is not a
    plain `X.Y.Z`: no `v`, no leading zeros, no `-prerelease`, no `+build`. Every channel is
    covered. An index entry is never removed, and the Marketplace offers the live index's versions
    newest first, so a pre-release that got in would be offered to users permanently.

    A repository may still publish pre-releases to GHCR, at the same
    `oci://ghcr.io/krateo-blueprints/charts/<name>` path, to verify a commit before tagging it.
    krateo-openstack-blueprint's `prerelease.yaml` does this, at `X.Y.Z-main.g<sha7>`. Such a
    workflow doesn't call this publisher and doesn't hold `CHARTS_PUBLISH_TOKEN`. Helm resolves an
    OCI chart with no `--version` to the newest version that isn't a pre-release, so it installs a
    pre-release only when someone asks for that exact version.

    A release that is never indexed may itself be a pre-release: krateo-platformops/.github's
    `release-oci` passes `allow-prerelease: true` to `release-preflight.yaml` exactly when its
    `index_channel` is `none`. The preflight then also accepts `X.Y.Z-<pre-release>` (SemVer 2.0: each
    identifier numeric without a leading zero, or alphanumeric with a letter or hyphen; still no
    `+build`). An indexed release never sets it, and the index gate refuses a pre-release anyway.

    The same pattern is checked twice:
    - **First, before any push:** `release-preflight.yaml` (rule 12) refuses the release version
      before the caller's GHCR push, unless the release is never indexed and the version is a
      well-formed pre-release.
    - **Second, at index time:** a pre-release handed to the publisher by mistake fails the content
      gate before anything is stored.

    Both use one pattern, kept byte-identical by a test. Measured on 2026-11-18, all 3,186 entries in the `blueprints` and `operators` indexes
    were already plain `X.Y.Z`, so the rule refuses nothing that has ever been published.

14. **Every chart is pushed through one shared action, which survives GHCR's tag race.** GHCR
    sometimes accepts a chart's manifest PUT and then answers 404 to the GET by digest that helm's
    Tag step makes about a second later:

    ```
    Error: failed to perform "Tag" on destination: sha256:<digest>: not found
    ```

    The push fails and leaves an untagged manifest behind. On 2026-11-13 this failed portal 1.8.115
    and 1.8.116. On 2026-11-18 it failed the keycloak operator KOG 0.11.0 release and
    krateo-blueprints/rabbitmq-operator-blueprint's pre-release run 44279368853. A bare `helm push`
    has nothing between that error and a red release, and a per-repository copy of the fix drifts.
    So there is one implementation (Diego, 2026-11-18): krateo-platformops/.github's `chart-push`
    action, the one `release-oci.yaml` already pushes through.
    - **The action:** a workflow pushes each packaged chart with
      `krateo-platformops/.github/.github/actions/chart-push`, in push mode or locate mode. It is pinned like a reusable
      workflow (rule 9), by full commit SHA with the tag in a comment, `# X.Y.Z`.
      krateo-platformops/.github is tagged since `1.0.0` (#23), so Dependabot advances the pin, and
      the transitional `# main YYYY-MM-DD` is no longer needed. It is never floated, because it
      receives the caller's registry write credentials:

      ```yaml
          - name: Push the chart
            id: push
            uses: krateo-platformops/.github/.github/actions/chart-push@e1d3e99215e80ae56eca4a67e9e061b2c73168b8 # 1.0.0
            with:
              chart: dist/<name>-<version>.tgz
              repository: oci://ghcr.io/krateo-blueprints/charts
              registry-username: ${{ github.actor }}
              registry-password: ${{ secrets.GITHUB_TOKEN }}
      ```

      Credentials are inputs passed by name, never through `secrets: inherit`, which carries nothing
      across organisations (rule 9). The action refuses an empty input before anything is sent, logs
      in with the token on stdin, and outputs the pushed manifest digest as `digest`. The caller
      sets up helm and grants `packages: write`.

      **Locate mode** is for a loop over several charts in one step. With no inputs, the action only
      outputs the path of its `push.sh`, and the loop runs that script once per chart. Push mode and
      locate mode run the same `push.sh`. `release-oci.yaml` pushes each chart this way:

      ```yaml
          - name: Locate the shared chart push
            id: chart-push
            uses: krateo-platformops/.github/.github/actions/chart-push@e1d3e99215e80ae56eca4a67e9e061b2c73168b8 # 1.0.0
          - name: Push every chart
            env:
              CHART_PUSH: ${{ steps.chart-push.outputs.path }}
              REGISTRY_USERNAME: ${{ github.actor }}       # push.sh's read-back, after helm registry login
              REGISTRY_PASSWORD: ${{ secrets.GITHUB_TOKEN }}
            run: |
              for tgz in dist/*.tgz; do
                bash "${CHART_PUSH}" "$tgz" oci://ghcr.io/krateo-blueprints/charts
              done
      ```

      `e1d3e99215e80ae56eca4a67e9e061b2c73168b8` is tag `1.0.0` of krateo-platformops/.github,
      the merge of its #64, committed 2026-11-18. Its chart-push is the one #63 left:
      - #59 brought the digest-safe retry;
      - #61 took the last `| head -n1` reads out of it;
      - #63 moved the read-back's credentials and Bearer token off curl's command line onto its stdin.

      A pin at `653ac1e`, #63's merge, runs the same files. At `1.0.0`, `push.sh` has sha256
      `e291264346502fac37f1df85d7c48d8794193b489c5d3ef84c7c7f583f317b03` and `action.yml`
      `3ee0aca665b798c37da7179cd23a2b2d84f7da3990eac1a538d46e75b01bffce`. The example names a commit
      so it can be copied as is; pin the newest commit that changed the action.
    - **What it retries:** that exact error and nothing else. It waits, polling up to 10 times 3 s
      apart, until the registry serves bytes that hash to the digest, then pushes the same untouched
      archive again. helm takes the manifest's created time from the archive's modification time
      (v3.19.0 and v4), so the second push has the same digest. If it reports another digest, the
      push fails rather than leave the tag on a manifest other than the one first pushed. Any other
      error fails at once, and so does a digest still not served after the last poll. The action
      and its tests (the 7 cases and 6 mutants it was written with) live in
      krateo-platformops/.github, not here.
    - **Shared reusables too:** a reusable workflow that pushes charts for its callers pushes through
      the same action, pinned the same way. `release-oci.yaml`'s pin is krateo-platformops/.github#60,
      together with every other internal call there (rule 9, inside shared reusables).
    - **No bare push:** a `helm push` or `oras push` in any workflow is refused. `pinned-uses.yaml`
      checks this beside rule 9, so every repository that already runs it from its lint is checked
      with no new job. It refuses every line that runs either command; a line that is a YAML or shell
      comment is not a push. The check reads one line at a time, in shell terms (1.15.1):
      - **The rule in one sentence:** the word pair `helm push` or `oras push` in the code of a line,
        outside comments and quoted strings, wherever it stands, so every wrapper (`xargs`, `parallel`,
        `watch`, `flock`, `sudo -u x`, `find -exec`, `timeout`, `env`) is covered.
      - **Prose is not a push** (before 1.15.1 it was refused): a pair inside quotes, such as
        `die "helm push failed"` or an `echo` message, and a trailing comment such as
        `# helm push writes it as "_"`. A `$(...)` or backtick substitution is code even inside double
        quotes, and so is the script string of `sh -c`, `bash -c` (dash, ksh, zsh, `-lc`, `-ec`),
        `eval`, and a YAML-quoted one-line `run: "..."`, which are read again by the same rules.
        **Unquoted prose** that names the pair (`echo helm push`, a YAML `name: helm push the chart`)
        is a finding; quote the text.
      - **Not seen:** a push through a variable (`$HELM push`), a quoted string that spans lines, and a
        push by `curl`.
      - **The action itself is exempt, and only it.** Its implementation cannot route through itself,
        so when the caller is krateo-platformops/.github the files under `.github/actions/chart-push/`
        are not findings. In any other repository that path is checked like the rest.
      - **Scripts are read too.** It reads every workflow file, and also every `*.sh`, `*.mk` and
        `Makefile` anywhere in the checkout. So a push inside a script or a make target a workflow runs
        is refused like one in a `run:` block. A heredoc line counts as live, since it runs.
        krateo-openstack-blueprint's `hack/publish-charts.sh` passed 1.4.0 that way, until 1.4.1
        closed the gap.
        - In a script, use locate mode: `bash "${CHART_PUSH}" <tgz> <oci repo>`, with CHART_PUSH
          exported from the action's `path` output.
        - **By shebang too (1.4.4):** any other file whose first line is a shell shebang
          (`^#!.*\b(ba|da|k|z)?sh\b`) is read, whatever its name. Rule 12's own hook,
          `hack/release-preflight`, has no extension; the openstack-ironic-operator-kog session planted a
          bare push in it and 1.4.3 reported "0 bare chart push(es), 13 script(s) scanned". A python
          shebang is not shell, so a Python file that prints the words is not read.
        - Other files are not read: a Python script that runs it, or a push through a variable
          (`$HELM push`). Such pushes are replaced by the action, not hidden from the check. A `.py` is
          left out because a comment-line filter would count docstring prose as code, and the 2026-11-18
          scan of all 103 repositories found no `.py` that runs helm.
        - The summary line counts the scripts scanned, so "0 script(s)" shows when there was
          nothing to read.
      - **Scope (decided by the owner):** this rule governs publishing a chart to a registry that
        callers pull from. Out of scope: (a) non-chart OCI artifacts, such as an `oras push` of an
        index, a database or an SBOM; (b) raw-API pushes to a throwaway test registry inside a test.
        A test that pushes a chart with helm still goes through the chart-push action in locate mode;
        the checker has no test or path exclusion. To implement (a), `helm push` is always a chart
        push, and an `oras push` is one unless its whole command (backslash-continuation lines
        joined) positively declares a non-Helm artifact: `--artifact-type <X>` with no `vnd.cncf.helm`
        in X, or every file argument carrying an explicit `:<mediatype>`; and, either way, no `--config`
        value or file type containing `vnd.cncf.helm` and no argument ending in `.tgz`. Anything else,
        a bare variable file included, is a chart push: doubt is a finding. A finding names the line
        where `oras push` starts. A push by `curl` is not detected.

15. **A chart's schema documents no default that values.yaml does not apply.** Krateo's
    core-provider generates a chart's CRD from `values.schema.json`, so a Composition gets the
    schema's `default`. `helm install` never applies a schema default; it uses `values.yaml`. When
    the two disagree at one path, the same chart behaves differently installed as a Composition and
    installed with helm. openstack-nova-operator-kog 0.1.10 had `restdefinitions.quota.enabled` with
    schema default `false` and `values.yaml` `true` (krateo-platformops/core-provider#686).
    core-provider will take defaults from `values.yaml`; this rule still refuses the drift at PR
    time, so the schema never documents a default nobody applies.
    - **The check:** for every path reachable through `properties` that declares a `default`,
      `values.yaml` must hold the same value, compared by type and value (`true` is not `"true"`,
      `true` is not `1`, `1` is `1.0`), objects and arrays deeply. A path with a default and no key in
      `values.yaml` fails too: neither helm nor core-provider applies it, so put it in `values.yaml`
      or take it out of the schema. A `values.yaml` key with no schema default is fine. The literal
      `CHART_VERSION` placeholder (rule 4) is a string like any other and equal placeholders are equal.
    - **What is not compared:** local `$ref` (`#/definitions/...`, `#/$defs/...`) is resolved. A
      default under `items`, `oneOf`, `anyOf`, `allOf`, `additionalProperties`, `patternProperties`,
      `if`, `then`, `else` or `not` is listed as "not compared" and never fails: which element or branch
      it describes is not decided here, and guessing would fail charts for the wrong reason.
    - **An empty input fails:** a chart with no `values.schema.json`, and a directory with no chart,
      are errors, not skips. A chart that is not installed as a Composition does not call the check on
      itself.
    - **Calling it:** `chart-defaults.yaml`, pinned like any reusable (rule 9), with
      `working-directory` set to a chart or to a tree of charts. It reads files only; PyYAML is
      installed with `pip install --require-hashes`, so the download is pinned like the workflow.
    - **Rolling it out:** `enforce` (default `true`) fails the job on drift. `enforce: false`
      reports drift, and a chart with no `values.schema.json`, as `::warning::` annotations on the
      schema file and passes, for a repository that has drift today. GitHub does not allow
      `continue-on-error` on a job that calls a reusable, so the mode is an input. A directory with
      no chart still fails in both modes, because an empty input never passes. A repository calls it
      warn-only while it has drift, fixes the paths, and then drops `enforce: false`.
    - **Tests:** `test-chart-defaults.yaml` with must-pass and must-fail charts, the nova 0.1.10
      shape among them, the warn-only cases, two real `uses:` calls (enforcing on an aligned chart,
      warn-only on the nova shape), and each rule block replaced in turn.

16. **Agent prompts and krateo-agentiko charts are never indexed.** The index is public (rule 5), and
    Diego's rule (2026-12-01) is that agent prompts are never public. `index-gate`'s `gate.sh` refuses,
    in every channel, a chart that:
    - **carries a prompt file:** any archive member named `prompts*.yaml`, `prompts*.yml` or
      `prompts*.md`, at any depth (a vendored subchart counts);
    - **defines an Agent with a prompt:** a `.yaml`, `.yml` or `.tpl` member with a document whose
      top-level `kind:` is `Agent` and which has a `systemMessage` or `systemMessageFrom` key. This is a
      text check of the archive, not a render. The CustomResourceDefinition of Agent is not refused;
    - **comes from krateo-agentiko:** the publishing repository, or any of `Chart.yaml` `sources`,
      `home` or the `krateo.io/source-repo` annotation, is in the `krateo-agentiko` organisation.

    The refusal names the chart and the files, never the content. An empty input fails, as for every
    rule of the gate. **One exception to "What is never done" below:** on 2026-12-01 Diego removed
    15 chart versions from the index, with their archives. A chart refused by this rule is removed,
    not superseded -- whether it is refused for an agent prompt or as part of the krateo-agentiko
    agent stack. **Four of the fifteen carry no prompt and no Agent with a `systemMessage`**:
    kagent 0.1.4 ships only upstream sample Agents, and kagent-crds 0.1.3, fetch-mcp-server 0.1.1
    and clickhouse-mcp-server 0.1.7 carry neither. They are removed under the krateo-agentiko
    ground alone, which is sufficient by itself; do not read the list as evidence that every entry
    carried a prompt.
    - `blueprints`: krateo-autopilot 0.1.28, kagent 0.1.4, fetch-mcp-server 0.1.1,
      clickhouse-mcp-server 0.1.7, krateo-ansible-to-operator-agent 0.1.4,
      krateo-code-analysis-agent 0.1.4, krateo-tf-provider-to-operator-agent 0.1.4,
      krateo-tf-to-helm-agent 0.1.4.
    - `operators`: kagent-crds 0.1.3, krateo-authn-agent 0.1.7, krateo-clickstack-agent 0.1.6,
      krateo-core-provider-agent 0.1.8, krateo-frontend-agent 0.1.6, krateo-installer-agent 0.1.12,
      krateo-snowplow-agent 0.1.7.

17. **The Marketplace lists outcomes, and an outcome says so with `krateo.io/kind: outcome`.** The
    product owner decided on 2026-12-14 that the Marketplace lists only outcomes: a blueprint that
    delivers a working result from its install form alone, or that declares and checks what it needs
    first (rule 21). A blueprint that is neither is still published and installable, and the
    Marketplace doesn't list it, the way page sets are not listed (rule 2).
    - **One axis, no second marker:** the mark is a VALUE of `krateo.io/kind`, not a new key.
      `kind` already answers "what sort of thing is this" and already routes index channels, so a
      separate `krateo.io/outcome: "true"` would be a second answer to the same question that could
      disagree with the first. The values are `page-set` (rule 2), `outcome`, `operator` and `definitions` (rule 25). A chart without
      the annotation is a blueprint that is not listed. The values are also in
      `vocabulary/marketplace.yaml`: a value is added here and to that file in the same change, and
      test/vocabulary/run.py enforces it.
    - **What an outcome must carry:** `krateo.io/kind: outcome`, plus `krateo.io/category` in the
      closed vocabulary (rule 18), `krateo.io/maturity` (rule 19), plus any `krateo.io/requires-*` it needs
      (rule 21). An outcome missing one is a blueprint that is not listed, and the release says
      which key. `krateo.io/creates` (rule 20) is authored in the count form and held to the render by the
      repository's own check. An outcome whose `creates` is absent (unknown) is still listed, and the
      portal shows "unknown", never zero and never "creates nothing".
    - **`krateo.io/display-name: <title>`, for every chart.** The title the Marketplace shows for the chart (read by the portal from a version after 1.8.314, which does not read it yet): one line of
      plain text, at most 60 characters, no Markdown (no backtick, asterisk, link, heading, list start or angle
      bracket). Without it the portal shows the chart's name. It is the same key that namespaces carry in
      Kubernetes; the two are not related. The check refuses a title that is longer, on several lines or Markdown for a
      chart of kind `operator` or `outcome`, and warns when it is missing. For every other kind it only warns about a
      bad title and says nothing when there is none. A missing title is a warning that names the chart and the key; it is
      not a refusal, so a chart published before this rule can be published again unchanged. When the warning
      becomes a refusal is a date of its own, agreed with the teams that own the charts (as with rule 26); the check
      cannot tell a first publication of a name from a republication, so it does not refuse a new chart either. Measured on 2026-12-23: the 86 titles in the
      Chart.yaml files of the organisation's repositories are all at most 45 characters and hold no Markdown, so no
      existing chart breaks the rule.
    - **`operator` and `definitions` route nothing.** `operator` marks a chart that installs a controller and is
      what the Marketplace's Operators list reads; `definitions` marks a pack of CRDs and is not listed next
      to it (rule 25). The channel stays derived: a chart with no CompositionDefinition goes to `operators`
      whatever its `kind` says, so the annotation can never send a chart somewhere the derivation would not.
    - **Channel routing is explicit.** An outcome is still a blueprint for channel purposes: it has
      a CompositionDefinition and `values.schema.json`, so it goes to `blueprints` (rule 2). The
      derivation's order becomes: no CompositionDefinition, `operators`; `page-set`, `pages`;
      `outcome` or no kind, `blueprints`. An unknown `kind` value should be refused by release-oci
      and not silently treated as a blueprint. release-oci's `index_channel: auto` must name `outcome` in its derivation and in its
      `evidence=` output, and this repository's index gate already sends a chart with that value to
      `blueprints` (test/index-gate/run-rules.py has the case). The change to release-oci is owned
      by its maintainer in krateo-platformops/.github, not here.
    - **How the metadata reaches the Marketplace:** the Marketplace catalog snapshot is rebuilt on
      every release (decided 2026-12-14), from the index entries, so annotations reach the snapshot
      through that rebuild with no step of their own. A chart published before this rule has none
      of these annotations and so is not an outcome until its next release carries them. Index
      entries are never edited (see "What is never done").

18. **"What you need" is a closed vocabulary: `krateo.io/category`.** The Marketplace groups
    outcomes by what a person needs, not by which cloud or operator provides it. There is no `job`
    key; `category` is that axis. The values are:

    | Value | A person needs |
    |---|---|
    | `virtual-machine` | a machine to log in to or run something on |
    | `kubernetes-cluster` | a cluster to deploy to |
    | `database` | a database |
    | `storage` | somewhere to keep files or volumes |
    | `network` | connectivity: a network, a gateway, a DNS name |
    | `identity` | a sign-in service for people and applications |
    | `environment` | a whole working place made of several of the above |

    A value is added to this table and to `vocabulary/marketplace.yaml` in the same change; the test
    in test/vocabulary/run.py enforces it.

    - **Closed:** an outcome whose `category` is not one of these is refused. A new value is added
      here first, in a reviewed change, and then used, so two publishers never invent two
      spellings of one need. `environment` is for a blueprint that creates a set; it does not
      replace the specific value when one thing is created.
    - **What is in use today** (measured 2026-12-14 on the latest version of each of the 819 charts
      in `blueprints/index.yaml`): 313 charts carry a category and 506 carry none. The values are
      `compute` (79 charts), `network` (68), `application` (48), `database` (46), `security` (31),
      `observability` (20), `storage` (20) and `generator` (1, krateo-oasgen-provider).
    - **Migration:** `database`, `storage` and `network` are real and keep their spelling and
      meaning. `compute` becomes `virtual-machine` for a chart that creates a machine; the other
      `compute` charts (autoscaling policies, inference profiles) answer no "what you need" and have
      no value in the new vocabulary. `application`, `observability`, `security` and `generator`
      have no equivalent and are not needs. Where the vocabulary applies is the point: **only to
      outcomes (rule 17).** A chart that is not an outcome keeps whatever it has; the Marketplace
      doesn't list it and doesn't read it. The first release of a chart that becomes an outcome
      sets a value from the table. Nothing already indexed is edited, so the old values stay in
      the old versions.
    - **`kubernetes-cluster` has no chart today.** It exists because the approved jobs are these, and
      the first outcome to need it uses it. `identity` was added for the first sign-in and identity
      provider blueprint to be listed in the Marketplace.

19. **`krateo.io/maturity` is `alpha`, `beta` or `stable`, unchanged.** The product owner decided
    to keep it as it is. It is how ready the chart is, and not how well supported or certified (rule 22).
    One chart's latest version, openstack-monitoring, carries `experimental`, which is outside the
    set; it is not an outcome today, so nothing is refused, and an outcome must use one of the
    three.
    The set is also in `vocabulary/marketplace.yaml`, changed together with this rule and checked by
    test/vocabulary/run.py.

    **The level in the Marketplace comes from a recorded test, not from the chart.** The author writes the level they aim for; the Marketplace list
    writes the one that was proven, with the day of the test (`krateo.io/tested-on`) and the last valid day (`krateo.io/tested-until`, UTC).
    - **alpha**: every automatic check passes, and the published package was installed through Krateo in a test cluster and removed again.
    - **beta**: also created, used and deleted once on the real cloud. For a blueprint that needs no cloud: its result was really used in the test
      cluster, for example by signing in, or by writing data and reading it back. The test record says what was done; installing and removing
      alone stays alpha.
    - **stable**: that real run is repeated for every new version and every operator update, started by someone other than the author.
      The test record names who wrote the version and who started the run, as a person or a session. A shared GitHub account proves neither.
    - **Lost** when a repeated test fails or the last one is older than 90 days. The entry then stays visible, marked as expired.
    - **Without a test there is no level, and the chart is not in the list.** Operators follow the same rule.
    - **"Removed" means nothing is left except what the README names as kept,** such as a database's last backup or an operator's definitions.
      The whole cluster is compared before and after, and the comparison has to find a planted object first.
    - **A level belongs to one package,** by version and digest. A newer version has none until it's tested; the list keeps the tested one.
    - This is not certification (rule 22).

20. **`krateo.io/creates` is written by the author in the count form, and a check in the author's repository holds
    it to the render.** It is the list a person reads before pressing install, and the portal reads only this
    form. Nothing stamps it at publish: the author writes it, and CI fails when it and the render disagree, so it
    cannot rot unseen.
    - **Where:** `Chart.yaml`, under `annotations`. Helm copies chart annotations into the index, so the
      index entry carries it.
    - **Grammar:** a YAML block scalar, one line per distinct `<group>/<Kind>`, each line
      `<count> <group>/<Kind>` (count first, one space, count at least 1). For example:

      ```yaml
      annotations:
        krateo.io/creates: |-
          1 apps/Deployment
          1 core/Service
          1 github.krateo.io/Repository
      ```

      `group` is the API group of `apiVersion` with the version stripped (the core group is
      written `core`), because versions move with the chart (rule 4). `Kind` is the `kind` as
      rendered. Lines are sorted by the `<group>/<Kind>` string, byte-wise (`LC_ALL=C`), and not
      by count and not by locale collation; the count does not take part in the order.
    - **No description text.** A line that is not in this form (for example `group/Kind: some text`)
      is dropped by the portal, which then shows "unknown" for the whole list. A description can't be
      derived from a render, so it would rot: an explanation of each kind belongs in the chart's README.
    - **The check:** the repository holds the annotation to a render in its lint workflow and fails on
      a kind rendered and not declared, declared and not rendered, a different count, a malformed,
      duplicate or unsorted line, and an empty render (a check that found nothing must not read as a
      match). The common template is `templates/check_creates.py`: copy it to `hack/` of the chart's
      repository (`check_creates.py CHART_YAML RENDER_YAML`, with `--self-test` run first). Its own
      test is the workflow test-creates. Beside it, `templates/check_marketplace.py CHART_YAML
      vocabulary/marketplace.yaml` holds `krateo.io/kind`, category, maturity and `runs-on` to the vocabulary
      (rules 17, 18, 19 and 24); a repository fetches the vocabulary at a pinned commit, never from a branch.
    - **The render the check holds it to:** the render with every input set, counted over the objects
      the chart can make: a chart whose defaults render nothing (a required value, a switch off) is
      checked on a fixture that names every optional input, and a chart with several worlds counts the
      union of them. Documents carrying a `helm.sh/hook` annotation are excluded, because they are not
      what an install leaves behind.
    - **Absent is unknown.** A chart that does not declare the key is shown by the portal as
      "unknown", never as zero and never as "creates nothing". Declare it only when the check can hold
      it; a wrong list is worse than none.
    - **What it doesn't cover:** what a controller creates in turn from a rendered resource is not
      in the render. The install test (rule 22) is what observes that.

21. **`krateo.io/requires-*` declares what must exist first, in a small defined vocabulary, and a
    checker that ships is exercised.** An outcome that needs something from the installation says
    so in a form the portal can check, so a person finds out before installing and not from a
    failed Composition. The forms are:
    - **`krateo.io/requires-<name>: '<range>'`**: a Helm chart is installed at a version in the range,
      for example `krateo.io/requires-cert-manager: '>= 1.14.0, < 2.0.0'` (cert-manager's controller
      Deployment carries `app.kubernetes.io/name: cert-manager` and `helm.sh/chart: cert-manager-v1.14.5`;
      read from its chart's templates). This is the form in use today. A key that ends in `-crd`
      (`requires-oasgen-provider-crd`) is the version of a CRD pack, not a component: the portal lists it as
      declared and does not check it. How the portal finds a component:
      - **Any Helm chart, Krateo's or not.** `<name>` is the value of the label
        `app.kubernetes.io/name` on a Deployment of the chart, which is not always the chart's own
        name. Write the name the Deployment carries.
      - **The version** is read from the Deployment's `helm.sh/chart` label (the part after the chart
        name), and when there is none from `app.kubernetes.io/version`. Only `major.minor.patch`
        counts: a pre-release suffix (`-rc.1`) is ignored, so `1.2.3-rc.1` is read as `1.2.3`.
      - **The range** is one or more comparisons separated by commas, each `<operator><version>`
        with the operators `>=`, `>`, `<=`, `<`, `=` and `!=` (`==` too, and a leading `v` is allowed),
        for example `'>= 1.11.0, < 2.0.0'`. Anything else (`^1.2`, `~1.2`, `1.x`, `2.0.0 || 3.0.0`, a
        range separated by spaces instead of commas) is shown as "range not understood".
      - **It is read with the access of the person looking.** The portal lists Deployments as that
        person, so a tenant who may not read the namespace the chart is installed in sees "not found
        here", the same as for a chart that is absent. Give a `requires-<name>-reason` that says what
        the chart is for, so the person can tell someone with access.
      - **It informs and never protects.** The portal shows the answer; nothing stops an install. A
        blueprint that needs a field from a newer CRD must refuse, or fail visibly, by itself.
    - **`krateo.io/requires-crd: <plural>.<group>[, <plural>.<group>]`**: each CustomResourceDefinition
      is present and Established. The names are the ones `kubectl get crd` writes.
    - **`krateo.io/requires-namespace: <name>[, <name>]`**: each namespace exists. A name is a lowercase
      DNS label.
    - **`krateo.io/requires-provider: <plural>.<group>[, <plural>.<group>]`**: for each kind, at least
      one object of the kind is Ready (condition `Ready=True`). It is how a provider's configuration
      object reports that the provider is usable, and it names a kind, never an object or a controller.
    - **`krateo.io/requires-target: <target>`**: a target is connected, such as a cloud account or
      cluster the blueprint will create things in. The values of `<target>` are listed here when the
      first checker for one ships; a key is not added to this vocabulary without its checker.
    - **`krateo.io/requires-<x>-reason: <one plain sentence>`**, for every form above
      (`requires-crd-reason`, `requires-namespace-reason`, `requires-provider-reason`,
      `requires-<name>-reason`): why the blueprint needs it, shown beside the requirement.
      Give one when the need is not obvious.
    - **Reserved words.** `krateo.io/requires-crd`, `requires-namespace`, `requires-provider` and
      `requires-target` are the reserved forms (`requires-target` is reserved and unused, see below).
      Every other `krateo.io/requires-<x>` key names a chart `<x>`. That form is open, so a key can
      never be "unknown", and publish only warns about a near miss, because a chart named `crds` or
      `targets` may exist. But the portal reads `requires-crds`, `requires-namespaces`,
      `requires-providers` and the other plurals as a near miss ("not understood, did you mean ..."),
      so a requirement on a chart with such a name would never be checked: do not name a chart `crds`,
      `namespaces`, `providers` or `targets`. The price of the
      reserved words is that a chart called `crd`, `namespace`, `provider` or `target`, and a chart
      whose name ends in `-reason`, can't be named in a requirement: its key would be read as the
      reserved form or as a reason. Name such a chart differently before another chart depends on it.
    - **What the portal answers, from portal version 1.8.314.** The portal checks
      every requirement with the access of the person looking at the page, so an answer can differ
      from one person to another. It never reads a Secret.

      | Requirement | Answers |
      |---|---|
      | `requires-<name>` | **met** (a Deployment runs a version in the range); **not met** (found, no version satisfies it; the versions found are listed); **not found here** (no Deployment the person may read carries the name); **could not be read** (the list failed and nothing was found); **range not understood**. |
      | `requires-crd` | **found and Established**, or **not found here**, which means the CRD is absent, not Established, or not readable by this person: the page cannot tell these apart today. |
      | `requires-namespace` | **found**; **not found here**, only when the person may read that namespace and it is absent; **can not be checked with your access**, when the person may not read it. |
      | `requires-provider` | **N ready** (at least one object is Ready); **found, none Ready**; **not found here** (the API group answered "not found", or no API version of it serves the kind); **can not be checked with your access** (the kind is served but the person's list of it was refused or failed, or the first page held no Ready object and there are more; also when reading the API group or its kinds failed for any reason other than "not found", such as a 5xx, a timeout or a refusal: a failed read is never reported as missing). |

      "Can not be checked with your access" is not reported as "missing", with one exception: `requires-crd`
      cannot tell an absent CRD from one the person may not read, and says "not found here" for both. An absent
      namespace and a refused read look the same to the person. It is not a failure of the blueprint and never
      blocks an install; it says that this page cannot tell, and that someone with access to the
      object can. A requirement named `<x>-crd` (for example `requires-oasgen-provider-crd`) is the
      version of a CRD pack and is listed as declared, not checked.
    - **A value or key the portal does not understand is shown, never dropped.** A name that is not
      valid for its form, or a near miss (`requires-crds`, `requires-namespaces`,
      `requires-providers`), is listed as "not understood", with the word it likely meant. Publish
      refuses the value (below) before the portal ever sees it.
    - **Publish validates the value, not the key.** It refuses a value that cannot be valid for its
      form: a `requires-crd` or `requires-provider` element that is not `<plural>.<group>`, a
      `requires-namespace` element that is not a lowercase DNS label, an empty element (a stray or
      trailing comma), and a value that is not a string. For a `requires-<name>` requirement it refuses
      only a value that cannot be a version range under any reading, that is, one with no numeric
      version component (for example `pods.v1` under `krateo.io/requires-crds`). It does not
      validate the full range grammar: Helm's Masterminds constraints admit `>=1.2.3 <2.0.0`,
      `^1.2`, `1.x`, `2.0.0 || 3.0.0` and prereleases, and a false refusal blocks a legitimate
      publish while a false accept only fails later, at install. What the portal reads is the
      narrower grammar above: a range that publish accepts and the portal cannot read is published
      and shown there as "range not understood", so write the comma form.
    - **A near-miss of a reserved word is a warning, not a failure.** When a key is a case,
      separator or plural variant of a reserved word (`requires-CRD`, `requires_crd`, `requires-crds`,
      `requires-namespaces`, `requires-providers`, `requires-targets`), publish warns and names the
      key it likely meant. The value is still judged by its own form, so `requires-crds: a.example.io`
      is refused as a version range and warned about.
    - **A `requires-<name>` whose name is no chart or component we know gets a warning.** The key names a chart, so a
      key such as `requires-operator` (meant as "an operator is needed") would be read by the portal as a chart called
      `operator` and shown as "not found here". Publish warns when `<name>` (for a pack key `requires-<name>-crd`, the
      name before `-crd`) is in neither `vocabulary/known-charts.txt` nor `vocabulary/third-party-charts.txt`. The first
      is generated: the charts of the Marketplace indexes, every first-class chart of a public repository of
      krateo-platformops and krateo-blueprints, and every component such a chart names in `provides-component` (in
      `requires-<name>-crd` the name is that component, not a chart), refreshed weekly by the workflow `refresh-known-charts`, which opens a
      pull request when something changed. The second is kept by hand for charts that are not ours (cert-manager,
      kyverno), one reason per line. The check reads only these two files, never the network, so the same commit gives
      the same answer on every day; a file that is missing or has no entry fails the check. It is a warning, not a
      refusal: a chart that is real but not yet in the list is listed at the next refresh. The refresh pull request is
      opened by a workflow, so GitHub starts no checks on it: whoever reviews it (the repository's maintainers, as for
      any change) closes and reopens it once. It lists the names it adds and the names it removes separately, because a
      removed name turns every chart that requires it yellow; the next weekly run closes an unmerged one and opens a
      new one, so it does not lie around.
    - **"These cloud APIs must be enabled" can't be declared today.** There is no form for it, and a
      key such as `krateo.io/requires-gcp-apis` is not one: it names a chart called `gcp-apis` and is
      refused at publish for having no version. Say it in the blueprint's description.
    - **`requires-target` is refused at publish while its vocabulary is empty.** The message says
      why: the form is reserved, and no target value has shipped with its checker yet.
    - **Where it runs.** One implementation, the `requires-check` action
      (`.github/actions/requires-check/check.py`), run by the release pipeline's preflight before
      packaging. A repository runs the same action in a pull request; the grammar is never
      implemented twice. It prints each chart it read and how many annotations, and finding no
      chart at all is a failure, so "no findings" and "never ran" differ.
    - **Never "a Secret is present".** The portal reads through RESTActions, and a RESTAction never
      reads a Secret. A requirement that can only be checked by reading one is checked by a
      connected target or a CRD that stands for it, or is not declared.
    - **A checker is exercised in CI and fails loudly.** The answer of a check has three values,
      met, unmet and could-not-check (no permission, API unreachable, nothing to inspect). The
      portal never shows could-not-check as met or as "no findings". "No findings" and "never ran"
      must be distinguishable in the output: a checker that finds nothing prints that it looked and
      at what, and one that did not run says so and fails. CI runs each checker against a fixture
      where the requirement is met, one where it is unmet, and one where it can't be checked, and
      requires three different answers. A checker that cannot be made to fail is a checker that
      has not been shown to work.
    - **A CRD pack's version, `krateo.io/requires-<name>-crd: '<range>'`,** is read against the version the
      pack's CRDs carry (rule 25). The key is a `requires-<name>` key whose `-crd` ending says the range is that of
      the definitions of the component `<name>` (the same `<name>` as in `provides-component`). A key ending in `-crds` is a near miss: publish warns and names the key it likely meant. A pack range
      the portal would not read (comparisons separated by commas, each an operator then a version) is warned too.

22. **Certification has two levels in the catalog and a third that belongs to an installation.**
    Nothing about certification lives in `Chart.yaml`, and release-oci stamps nothing for it. The
    ordering makes that impossible: the stamp happens before packaging, while the digest and the
    attestation exist only after the push. A `Chart.yaml` that carries any certification key is
    refused at publish.
    - **Krateo certified.** A chart is certified when both of these hold for the exact digest being
      certified:
      1. **Provenance:** it was published from a Krateo-owned repository (an organisation in rule 9's
         owner list) and its OCI manifest carries `org.opencontainers.image.source` and
         `org.opencontainers.image.revision`, the repository and the commit that built it.
      2. **A real install test, per release digest:** the chart at that digest, installed as a
         Composition on a real cluster through the same path the Marketplace uses, reaches Ready
         with its outputs filled, and, when deleted, leaves nothing behind: no resource of the
         composition, namespaced or cluster-scoped, in the cluster. A `helm template` or a schema
         check is not this test. A new release is a new digest and is tested again.
      Certified blueprints are supported indefinitely, so there is no support window and no
      support record.
    - **Community.** Everything else. A community chart is published, installable and, if it is an
      outcome, listed; it makes no claim about its own quality.
    - **Approved here** is a third level that belongs to an installation, not to a chart: the
      installation's own onboarding gates decide it for its own catalog. It is outside this
      standard and is named only so the two are not confused. A chart never carries it.
    - **Certification is a catalog fact, not a chart annotation.** It records that the chart was
      certified at publish time, and it is written during the catalog rebuild once the
      digest-bound attestation exists. The Marketplace catalog snapshot (the bundled ConfigMap) is
      rebuilt on every release. At each rebuild, for every entry, the rebuild verifies an
      attestation attached as an OCI referrer to the chart's manifest digest. The attestation must
      be in-toto style, bound to that digest, resolvable, and verifiable offline against a
      published identity, and its predicate must record the install-test outcome (install, Ready
      with outputs, delete, nothing left behind) and the chart digest it ran against. The
      predicate type is to be agreed and is not pinned here. Only when all of that holds does the
      rebuild write `certified: "true"` on that catalog entry. The value is exactly `"true"`: no
      tier, no date. Charts carrying any certification key are refused.
    - **Two withdrawals, kept apart.** **Certification is withdrawn** by withdrawing the
      attestation: if it is withdrawn or fails verification, the next rebuild does not write
      `certified`, and the chart stays listed and installable. An immutable chart annotation could
      never be revoked; a catalog value is recomputed each time. **A chart version is withdrawn**
      by its publisher removing it from the registry index: the next rebuild drops its catalog
      entry entirely. The catalog tooling never edits index entries in either case (see "What is
      never done").
    - **Guidance:** when a blueprint's install test no longer holds, withdraw the attestation. Do
      not remove a working chart from the index over a badge.
    - **Where readers look:** portal readers take `certified` from the catalog entry, never from
      `Chart.yaml` or the index annotations. They take `creates` from the index annotations
      (inherited from `Chart.yaml`). The two live in different places.
    - **Blueprint contract v2** adherence is a separate, optional fact about a chart, declared and
      checked on its own. It is not a criterion of either level.

23. **A blueprint may ship a topology: a labelled ConfigMap. This rule is optional.** The blueprint
    builder produces it, and the portal draws a graph of a composition only when one is available.
    A chart without the ConfigMap is fully conformant, the portal shows no graph for it, and
    nothing in rules 1-22 changes for it.
    - **The ConfigMap:** `templates/krateo-topology.yaml`, a ConfigMap labelled
      `krateo.io/topology: "true"`, whose data key `topology.json` holds JSON (the portal reads it with jq, which has no YAML
      parser), as a block scalar:

      ```yaml
      data:
        topology.json: |
          {
            "nodes": [
              {"id": "db", "label": "Database"},
              {"id": "app"}
            ],
            "edges": [
              {"from": "app", "to": "db", "relation": "dependsOn"}
            ]
          }
      ```

      `label` is optional.

      **Recommended, not required:** build the graph as ordinary template values and render it with
      `toJson`, so helm produces valid JSON and the gate is only a backstop:

      ```yaml
      {{- $topology := dict
            "nodes" (list (dict "id" "db" "label" "Database") (dict "id" "app"))
            "edges" (list (dict "from" "app" "to" "db" "relation" "dependsOn")) }}
      data:
        topology.json: {{ toJson $topology | quote }}
      ```

      The `| quote` is required, not stylistic: without it the value renders as a YAML mapping, not a string.
    - **Binding is by annotation:** the resource templates of a node carry
      `krateo.io/topology-node: <id>`.
    - **What reads it:** the portal reads the labelled ConfigMap and the annotated resources of the
      composition. It finds the ConfigMap among the composition's managed resources (its own
      children), never by label across the namespace, so two compositions in one namespace never
      mix graphs. The `krateo.io/topology: "true"` label only selects the topology ConfigMap from
      that composition's own children. Nothing is written to the composition's status.
    - **One per world:** a world's render has at most one ConfigMap labelled
      `krateo.io/topology: "true"`. More than one in a world fails the publish.
    - **`relation` is deliberately open.** It is free text, and the portal treats it as a label,
      not a type. The recommended words, for consistency, are `dependsOn`, `exposes`, `mounts`,
      `configures` and `owns`.
    - **Self-edges and cycles are legal.** An edge with `from` equal to `to`, and a cycle of edges,
      are not rejected.
    - **Publish-time validation is a requirement on the shared release pipeline** (release-oci in
      krateo-platformops/.github, owned by its maintainer), not something this repository
      implements, and it is not implemented yet. The ConfigMap is a template, so its data can be
      read reliably only from the rendered output. Every check therefore runs where the render
      exists, in the image gate, beside the `krateo.io/creates` census (rule 20), and the gate runs
      the topology checks before its image probing, so a bad file fails early in the job. When the
      ConfigMap is present, every check is made **per world**: each world's rendered topology
      ConfigMap against that world's own rendered annotations. A chart without worlds has one
      render. Every finding names the world and the item.
      - **Fails the publish:** one of four distinct failures, each with its own message: (a) the labelled
        ConfigMap does not render or parse (a broken template, usually block-scalar indentation);
        (b) the ConfigMap carries the `krateo.io/topology: "true"` label but has no `topology.json`
        key, or an empty one, so it announces a topology and does not carry one; (c) `topology.json`
        is present but does not parse as JSON, for example valid YAML that is not JSON (comments,
        unquoted keys, single quotes, trailing commas); ids are not unique and non-empty; an edge's
        `from` or `to` is not a declared id; a `krateo.io/topology-node` annotation in the render
        names an undeclared id; there is more than one labelled ConfigMap; (d) **`topology.json` rendered as a YAML
        mapping rather than a string.** ConfigMap `data` values must be strings. `toJson` without `| quote` emits
        bare `{"nodes":…}`, which YAML parses as a map. That passes (a), (b) and (c) as described, yet it is
        invalid. The gate checks "the value is a string" before parsing JSON, and its message names the cause and
        the fix: "render it with `{{ toJson $topology | quote }}`".
      - **Warns, never fails:** a declared id that no resource in that world's render annotates (some
        configurations legitimately don't create every node); and a `relation` that is a case or separator variant of a
        recommended word without being an exact match. `dependson` and `depends-on` warn and name
        `dependsOn`, while `mounts` and an unrelated new word such as `feeds` pass. This catches
        spelling drift and keeps `relation` open.
      - **The frame differs from rule 20's.** `krateo.io/creates` is a union question: what can
        this chart create across its configurations? Topology is a per-configuration consistency
        question: is this render internally coherent? A world is never repaired by another world's
        content. The union would false-pass an annotation dangling in one world because another
        world declares it, and would false-fail "at most one" by counting the same templated
        ConfigMap once per world. The two share the render and don't share the frame.
      - A failing check names the offending item. If the release maintainer later adds a cheaper
        pre-check, that is an optimisation; this rule doesn't promise a separate early stage.
    - **Each check must be shown to fail,** in the spirit of rule 21: CI runs the checks against a
      valid ConfigMap and against planted bad ones, including one that is bad in only one of two worlds, one per failing check (not one overall), and
      including one planted file for each of the four parse failures (a), (b), (c) and (d) above, each
      required to fail with its own message, where (c) is a file whose value is valid YAML but not
      JSON and (d) is the good fixture with `| quote` removed, and
      requires each to fail on its own file and to name the item. The two warnings are shown to
      fire on a planted file and to stay silent on a clean one. A checker that cannot be made to
      fail has not been shown to work.

24. **`krateo.io/runs-on` says where the RESULT of an outcome runs, and the author sets it.** The
    Marketplace has a filter "Where" that shows where what a blueprint creates lives. It is not
    where the chart is delivered from: every chart comes from the same registry, and a blueprint
    that creates a machine on OpenStack is `openstack` whatever cluster installs it.
    The values are:

    | Value | The result runs |
    |---|---|
    | `google-cloud` | on Google Cloud |
    | `aws` | on Amazon Web Services |
    | `azure` | on Microsoft Azure |
    | `ovhcloud` | on OVHcloud |
    | `openstack` | on an OpenStack cloud |
    | `vmware` | in a VMware vCenter |
    | `github` | on GitHub (repositories, workflows, organisations) |
    | `any-cluster` | on any Kubernetes cluster, whoever provides it |

    A value is added to this table and to `vocabulary/marketplace.yaml` in the same change; the test
    in test/vocabulary/run.py enforces it.

    This table is also the list of ids of `krateo.io/manages` (rule 25): one table, not copied.

    - **Who and where:** the author, in the chart's `Chart.yaml` annotations, as
      `krateo.io/runs-on: "<id>[,<id>...]"`. Nobody stamps it and nothing derives it: the author
      knows where the result runs, and a render cannot tell.
    - **Format:** ids exactly as in the table, separated by commas, no spaces, each at most once.
      Several are allowed (a blueprint that builds the same thing on two providers lists both).
    - **`any-cluster` is a value of its own, not the default.** It means the result is ordinary
      Kubernetes objects that run on whichever cluster they are installed to. A chart without the
      annotation is not "any-cluster": it is unknown, and the Marketplace says nothing about where it
      runs. It may be combined with others only when both are true.
    - **Unknown value:** an outcome whose `runs-on` has a value outside the table is refused at
      publishing, and the message names the value. A new value is added here first, in a reviewed
      change, and then used, so two publishers never invent two spellings of one place.
    - **Missing:** an outcome without `krateo.io/runs-on` publishes with a warning that names the key;
      the Marketplace lists it without the filter value. The check in the release pipeline's preflight is
      owned by its maintainer, not here; this repository owns the vocabulary and the rule.
    - **Names and icons belong to the portal.** The ids are stable keys; their display names, their
      translations and their icons are the portal's, and are not repeated here.
    - **How it reaches the Marketplace:** like the other annotations (rule 17), through the
      catalog snapshot rebuilt on every release. A chart published before this rule has none and
      gets it with its next release; index entries are never edited.

25. **An operator says what it is, what it provides and what it manages: `krateo.io/kind: operator`.** The
    Marketplace has an Operators list next to the outcomes. An operator is a chart that installs a controller. The
    pack of definitions (CRDs) its blueprints write is another chart, of its own kind, `definitions`; it is not an
    operator and is not listed with them. The annotations below let the portal show what
    an operator provides, what it manages and whether a blueprint's requirement is met by it. Everything here
    informs; nothing blocks an installation. The check is `templates/check_marketplace.py` (rules 17 to 19, 24
    and this one), with the rendered chart as a third argument, and the requires keys are held by the
    requires-check (rule 21). The fixtures, right and wrong, are in `test/operators/` and are built for anyone
    reading the annotations.
    - **`krateo.io/kind: operator` and `krateo.io/kind: definitions`.** Two new values of rule 17, and in
      `vocabulary/marketplace.yaml`. They route nothing (rule 17). **Rule 25 applies to a chart that says so
      with its kind and to no other.** A chart with another kind, or with none, gets nothing from this rule, not
      even a warning, however many CRDs or Deployments it renders: the check runs in every repository that has copied it,
      and a chart of CRDs that predates this rule must pass it unchanged.
    - **`krateo.io/provides-component: <name>[,<name>]`**: the components the operator makes available. Each
      `<name>` is the value of the label `app.kubernetes.io/name` on one of the operator's Deployments, and it
      is the `<name>` of `krateo.io/requires-<name>` (rule 21) in a blueprint. Names are separated by commas, no
      spaces, each at most once. The check compares each name with the render's Deployment labels and refuses a
      name no Deployment carries; a chart with no name declared is warned, because no blueprint can then be
      told that this operator meets its requirement. 
    - **`krateo.io/manages: <id>[,<id>]`**: where the operator's work lands, in the ids of rule 24 (one table,
      not a copy). An unknown id is refused at publishing for `kind: operator`, and the message names it; an
      id twice is refused; a missing key is warned.
    - **`krateo.io/definitions-chart: <chart name>[,<chart name>]`**: the packs of CRDs (charts of kind `definitions`) the operator's blueprints
      need, as chart names in the index of this repository (rule 1). Names are separated by commas, no spaces; one
      name stays valid. The check refuses a value that cannot be a list of chart names: an element that is not a
      chart name, an empty element (a stray or trailing comma) and a name twice. When it is given the index
      (`--index`, the repository's `index.yaml`), it also refuses a name that is not a chart of the index and names
      it, and the message names only the unknown one of two. Without the index the portal reads it, from a version after 1.8.314 (1.8.314 does not read the key), and shows "unknown"
      for a name it cannot find; the list form is meant for that version too (the portal trims spaces and counts a name given twice once; publishing stays stricter: no spaces, no duplicates).
    - **`krateo.io/install-namespace: <name>`**: the one namespace this operator or pack belongs in, for kind `operator`
      and `definitions` only. Exactly one lowercase DNS label (letters, digits and `-`, at most 63 characters). The
      install form preselects it, offers no other and says so if the person may not create there, from a portal version after 1.8.314 (1.8.314 does not read the key);
      without the key the person chooses, and nothing is shown or warned about in the portal. It is not
      `requires-namespace` (rule 21), which says that a namespace must already EXIST before the install. It informs and
      does not protect: a chart that breaks in another namespace must refuse it by itself. The check refuses an
      invalid name, two names, and the key on a chart of any other kind. A MISSING key on an operator or a
      definitions chart is a warning that names the chart and the key, never a refusal (charts published before this
      rule do not carry it); the date at which it could become one is agreed separately, as for `display-name`.
    - **`krateo.io/requires-<name>-crd: '<range>'`**: the range of the version of the definitions that component needs. `<name>` is
      the COMPONENT, the same name as in `provides-component` and in `requires-<name>` (for a component `ec2-chart`,
      `requires-ec2-chart-crd`), not the name of a chart. Which chart holds the definitions is said only by
      `definitions-chart`. The operator carries the key (which definitions it needs); a blueprint may carry it too.
      The portal holds it to the value in the next point.
    - **`krateo.io/definitions-version` on every CRD of a `definitions` chart.** The render of a chart of kind
      `definitions` holds at least one CustomResourceDefinition and no Deployment, StatefulSet or DaemonSet; a chart
      that runs a controller is an `operator`, and the operator names its pack with `definitions-chart`. Every CRD
      in the render (the `crds/` directory included) carries the annotation `krateo.io/definitions-version`, whose
      value is the chart's `appVersion` as `major.minor.patch`, without a `v`. A `definitions` chart whose render
      has no CRD or has a workload, whose `appVersion` is not of that form, a CRD with no annotation and a CRD with
      another version are refused. A pack's version is the lowest among its CRDs: the portal reads the annotation from the CRDs on the
      cluster, and when versions differ the lowest counts, and when none carries it the answer is "version unknown".
    - **`krateo.io/definitions-chart` on every CRD of a `definitions` chart** names the chart the CRD is in: the same value as the
      `name` of `Chart.yaml`. The check refuses a CRD whose value is another name and warns about a CRD with none
      (for now a warning only: packs published before this rule do not have it). It is the same key as the operator's, with the same spelling; on a CRD it says where the CRD
      came from, on an operator which packs it needs.
    - **`krateo.io/setup: <one sentence>`**: what a person does before the first blueprint of the operator, as
      plain text: at most 200 characters, one line, no Markdown (no backtick, asterisk, link, heading, list
      start or angle bracket). The portal shows it as written. It is refused when longer, on several
      lines, or when it holds Markdown.
    - **What the check does not do.** It does not read the cluster, and it does not check that
      `definitions-chart` is in the index unless it is given the index, or that a pack satisfies the range of a
      `requires-<name>-crd`: that is what the portal answers when a person looks. A chart that carries none of these keys is still
      published and installable, and the portal shows its fields as unknown.
    - **The render the check holds it to** is `helm template --include-crds` with the chart's defaults, or with
      a fixture that names every input when the defaults render nothing (rule 20).
27. **A chart that is given up says so in one last version: `deprecated: true`.** This is Helm's own field in
    `Chart.yaml`, and `helm repo index` copies it into the index. It holds for every kind of chart. The portal reads it
    from the chart's NEWEST version: the highest released one (`X.Y.Z`), so a pre-release can't give a chart up. The
    chart is then no longer offered for a new installation, stays visible as deprecated, and what is installed keeps
    working. A later version without the field takes it back.
    - **`krateo.io/deprecated-reason: <text>`**, optional: why, as one line of plain text of at most 200 characters, no
      Markdown. Customers read it: English, no internal names or numbers. The check can't see that; the review does.
    - **`krateo.io/deprecated-successor: <chart name>`**, optional: the one chart to use instead, in the same channel's
      index. The portal links to it. The check refuses a value that isn't exactly one chart name, the chart's own name
      and, when it is given the index, a name that isn't in it. It warns when the successor is itself deprecated.
    - **Both annotations without `deprecated: true` are refused**, because the portal would not show them. A chart that carries
      none of the three fields gets nothing from this rule, not even a warning.
    - **Giving a chart up removes nothing.** Its published versions, their images and its CompositionDefinition on the
      platforms that use it stay; without them, what is installed would stop working. Removing any of them is a separate step
      with its own approval.
    - **Order.** Publish such a version only once a portal version that reads the field is out: an older portal
      offers it like any other version.
    - The check is `templates/check_marketplace.py`, with the fixtures in `test/operators/`.
28. **Names and texts are quoted in templates, and names have a format in the form.** YAML reads unquoted text such as
    `yes`, `1.0` or `a: b` as something else, and a format in the form gives a clear message at once. This rule
    only warns.
    - **Templates:** a text value written after `key:` or `- ` on a line ends in `quote`, `squote`, `toJson` or
      `toYaml`, or stands inside quotes: `name: {{ .Values.name | quote }}`, `name: "{{ .Values.name }}-svc"`.
      Numbers and booleans, values with an `enum`, block helpers (`toYaml`, `nindent`, `indent`, `include`),
      `.Chart.*`, `.Release.*`, constants and checksums stay as they are.
    - **Form:** in `values.schema.json` a string property called `name`, or ending in `Name`, has a `pattern`,
      `enum`, `format` or `const`.
    - Vendored sub-charts (`charts/`) are not looked at. The check is `.github/actions/quoting-check`, run by the
      release preflight (rule 12). It reads the templates as text and stays silent where it cannot follow a value;
      its header says what it does not see.

## Scope

This standard covers every repository in the krateo-blueprints organisation. builder-scaffold also
seeds repositories in other owners' accounts and on self-hosted SCMs. Those have no
`CHARTS_PUBLISH_TOKEN` and publish to their own registry, so the scaffold runs the index publish
only when `github.repository_owner` is `krateo-blueprints`.

## What is never done

- **Deleting a per-chart release or a stored tarball.** About 1,247 entries indexed before this
  standard resolve through per-chart releases in the callers' repositories, and the rest resolve
  here or on gh-pages. Deleting one breaks that version for everyone.
- **Removing or editing an index entry**, except under rule 16. Diego decided on 2026-11-07 that the 2026-08-19 backfill's
  stale or misfiled entries are superseded, not removed. Examples are nova 0.1.0,
  hyperdx-provider 0.1.2 in `blueprints` and hetzner-object-storage-kog 0.1.0 in `operators`. The
  next release under this standard adds a newer version, which the Marketplace offers first.
- **Rebuilding an index from scratch.** `helm repo index` without `--merge` drops every entry whose
  tarball isn't in the directory it indexes. The old `reconcile.yaml` did exactly that, from
  gh-pages only, so it has been removed.
- **Publishing by hand.** A one-off backfill is how the index came to describe a pipeline that no
  longer existed.

## Calling the publisher

```yaml
  publish-index:
    needs: release        # your job that pushed to GHCR and uploaded the .tgz as artifact "charts-dist"
    uses: krateo-blueprints/charts/.github/workflows/publish-chart.yaml@<sha> # 1.0.0
    with:
      source_repo: ${{ github.repository }}
      git_tag: ${{ github.ref_name }}
      channel: blueprints   # a repo with both kinds uploads two artifacts and calls once per channel
    secrets:
      PUBLISH_TOKEN: ${{ secrets.CHARTS_PUBLISH_TOKEN }}
```

krateo-blueprints/krateo-openstack-blueprint's `release-tag.yaml` is a complete caller covering
rules 1 to 4 and 10 (rule 12's preflight job is to be added there once `release-preflight.yaml` is tagged): placeholder stamping, the CompositionDefinition copied into each chart, archive
assertions, a lint check and the call.
