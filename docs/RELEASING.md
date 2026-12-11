# Releasing a new version (for the maintainer)

A finished version waits on its own `release/X.Y.Z` branch, and the release is built
automatically when the **`release/X.Y.Z` → `main` pull request is merged** on the release
day Mysttic picks (the branches and the release rules are in
[CONTRIBUTING.md](../CONTRIBUTING.md#branches-and-releases)). The pipeline
([.github/workflows/release.yml](../.github/workflows/release.yml)) runs these jobs, in this
order:

1. **`version`** — reads the number from the [`VERSION`](../VERSION) file (format `X.Y.Z`).
   If the tag `vX.Y.Z` already exists, it **skips the release** (the run ends green and all
   other jobs are skipped too).
2. **`images`** — builds the **registry image** for `linux/amd64`, `linux/arm64` and
   `linux/arm/v7` and pushes it to GHCR (`ghcr.io/mysttic/tunnelbox`), tagged `X.Y.Z`, plus
   `X.Y` and `latest` when this is the newest release.
3. **`release`** — only after `images`: builds the image `tunnelbox:X.Y.Z` (`linux/amd64`),
   packs a **self-contained ZIP** `tunnelbox-X.Y.Z.zip` — the image written by `docker save`
   (`tunnelbox-image-X.Y.Z.tar.gz`), the compose file, the start-up scripts, the
   documentation in both languages, `CHANGELOG.md`, `LICENSE`, `THIRD_PARTY.md` and
   `THIRD_PARTY_VERSIONS.txt` (the exact component versions, read from the image) — and
   creates the **GitHub Release** `vX.Y.Z` in this repository with the ZIP attached. That
   release is the update channel installed panels read, so it must not appear before the
   image the registry install is then told to pull.
4. **`dockerhub`** — when configured, copies the same tags from GHCR to Docker Hub
   (`programistticsolutions/tunnelbox`) without rebuilding and syncs the description from
   [`README.md`](../README.md). Nothing waits for it, so a Docker Hub problem never holds
   the release back.
5. **`post-bmc`**: makes sure the draft of the Buy Me a Coffee post is in the Notion
   calendar. It normally comes from the closing of the version, and this job finds it and
   adds nothing; see [The Buy Me a Coffee post](#the-buy-me-a-coffee-post-job-post-bmc). A
   Notion problem ends in a warning and never holds the release back.
6. **`report-failure`**: when any of the jobs above but `post-bmc` fails or runs out of
   time, opens an issue labelled `release-failed` (or comments on the open one).

The workflow grants no permissions at the top level (`permissions: {}`); each job asks only
for what it needs.

Users install Tunnelbox in one of two ways:

- **the ZIP package** from the [project page](https://programistticsolutions.com/tunnelbox/),
  which links to this repository's releases: unpack, run `start.bat`, which loads the image
  locally (`docker load`); nothing is pulled from a registry;
- **the registry image** with the root [`docker-compose.yml`](../docker-compose.yml) —
  `docker compose up -d`, updated with `docker compose pull`, then `docker compose up -d`.

## How to release

A version is closed by the steps of rule 3 of the
[release rules](../CONTRIBUTING.md#release-rules), waits on its `release/X.Y.Z` branch and
goes out on its release day:

1. **Get `## [Unreleased]` ready on `develop`.** Every pull request with a notable change
   adds its entry to [`CHANGELOG.md`](../CHANGELOG.md) there (Added/Changed/Fixed). Before
   the closing, the section has to read like the version's own: a short summary under the
   heading, then the entries. The release notes are
   [`packaging/release-notes-header.md`](../packaging/release-notes-header.md) followed by
   that section (under "Changes in this version"), and the changelog ships inside the
   package. The same section becomes the Buy Me a Coffee post, so write its first sentence
   and the bold titles of the entries in plain English, without code. Fixes go through a
   pull request into `develop`; [`VERSION`](../VERSION) stays as it is, since the closing
   raises it.
2. **Open the version branch:** `release/X.Y.Z` from the tip of the newest waiting
   `release/*`, or from `main` when none waits, with the empty opening commit
   `Release X.Y.Z`, and its pull request into `main` **as a draft** (`gh pr create --draft`,
   titled `Release X.Y.Z: …`, with a `Closes #N` line for every issue of the version), to
   which Mysttic pins the reminder of the release day. The number has to be higher than
   every earlier one, otherwise the release is skipped.
3. **The closing workflow closes the version** as soon as the pull request opens
   ([.github/workflows/zamkniecie-wersji.yml](../.github/workflows/zamkniecie-wersji.yml)):
   1. a commit on top of `develop`, `chore(release): wersja X.Y.Z`: `VERSION` becomes
      `X.Y.Z` and `## [Unreleased]` becomes `## [X.Y.Z]`, with no date, since the release
      day is not known yet;
   2. the merge of that `develop` into `release/X.Y.Z`;
   3. the version check (`VERSION` equal to the `X.Y.Z` of the branch, a `## [X.Y.Z]`
      section with content) and the backend and e2e tests of
      [`ci.yml`](../.github/workflows/ci.yml) on the merge;
   4. one `git push --atomic` of both branches: when either of them moved during the run,
      neither changes;
   5. the green status "gotowość wydania" on the new tip of the version branch;
   6. the "Post BMC" entry in the Notion calendar, with the link of the pull request
      ([The Buy Me a Coffee post](#the-buy-me-a-coffee-post-job-post-bmc)).

   Until step 5 the "gotowość wydania" check of `ci.yml` on the pull request is red: the
   merge result still has the number of `main`. A failure in steps 1 to 4 pushes nothing,
   and the summary of the run says why: an empty or missing `## [Unreleased]` (nothing to
   release), a merge conflict (a forward merge of rule 9 or 10 is missing), red tests or a
   rejected push. Fix the cause through a pull request into `develop`, then close and
   reopen the pull request into `main`, which starts the closing over. *Re-run* after a
   successful push sets no status, because the run finds the number on the branch and
   skips steps 1 to 5; closing and reopening runs the "gotowość wydania" check of `ci.yml`
   instead. A version branch that already carries its number (a production fix of rule 10,
   a second pull request after a failed release) stays as it is, and the run only adds the
   Notion entry if it is missing.

   The workflow uses only `GITHUB_TOKEN`, with no personal token and no GitHub App, and
   writes nothing to `main`. That token cannot get the `workflows` permission, so GitHub may
   refuse the push of a version that changes files under `.github/workflows`; the run then
   stops with nothing pushed, and the version closes by hand
   ([rule 3](../CONTRIBUTING.md#release-rules), "By hand"). So does the version that brings
   the workflow, 3.3.0: a pull request into `main` takes its workflows from the merge
   result, which on opening has none yet.
4. **On the release day**, Mysttic marks the pull request ready for review and merges it
   with the "gotowość wydania" check green. It runs no tests, since its content passed them
   on the way in. The **Release** workflow builds and publishes the release.
5. Done, no manual steps on GitHub. The registry image comes first, and it takes a while:
   `linux/arm/v7` and `linux/arm64` are built under emulation (up to about an hour on a
   cold cache). The release with the ZIP follows right after it. The draft of the Buy Me a
   Coffee post has waited in the Notion calendar since the closing, and you publish it by
   hand.

> To release with no code change (a rebuild on fresh base images, say), close a version
> whose `## [Unreleased]` says just that.

After releasing, it is worth checking that:

- the release `vX.Y.Z` with `tunnelbox-X.Y.Z.zip` is in this repository's Releases;
- the image tags exist for all three platforms:
  `docker buildx imagetools inspect ghcr.io/mysttic/tunnelbox:X.Y.Z` (and the same on
  Docker Hub, if configured);
- the Notion calendar "🎸 Zadania" has the entry of the version, named after its post
  (`Tunnelbox X.Y.Z: …`), made at the closing (or the summary of a `post-bmc` job says why
  not).

Then the release day joins the version's heading (`## [X.Y.Z] - YYYY-MM-DD`, the day
`vX.Y.Z` was published, in Poland) through a pull request into `develop`.

### When a job fails

A failure in any job — or a job that hits its time limit — runs **`report-failure`**: it
makes sure the `release-failed` label
exists, then comments the run's link on the open issue titled `Release vX.Y.Z failed`, or
opens that issue with the version, the jobs that failed and the run's link. GitHub's
notification is your alert.

Fix the cause (an expired token, a registry hiccup) and click **Re-run failed jobs** on the
failed run — the job gets the same inputs it had the first time, and the jobs that were
waiting for it (e.g. `release` after a failed `images`) run with it. Every publishing job
checks, at the moment it runs, whether its version is still the newest one: only then do
`latest` and `X.Y` move, does the GitHub release become *Latest* and does the Docker Hub
description change. Re-running an older release's failed run therefore never sends anyone
back to that version.

The tag `vX.Y.Z` is created only when `release` succeeds:

- **`dockerhub` failed**: the tag exists, so a plain *Run workflow* or a push to `main`
  skips everything. Use **Re-run failed jobs**; *Run workflow* with the **force** input
  ticked skips the tag check and publishes anyway, so use it only when re-running the
  failed job is no longer possible.
- **`images` or `release` failed**: there is no tag yet, so the next push to `main` (even
  without a `VERSION` change) or a plain *Run workflow* on `main` publishes `vX.Y.Z` from
  that newer commit. That is the way to ship a code fix for the failure: a `fix/*` branch
  from `release/X.Y.Z` with a pull request into it, then a second pull request from
  `release/X.Y.Z` into `main`, both without bumping `VERSION`. Opening the second one runs
  the closing workflow, which finds the number and adds no second Notion entry, and merging
  it publishes the version. Do not re-run the old failed run afterwards, and merge no other
  version into `main` until the release is out. The fix then moves forward into the later
  `release/*` branches and into `develop`, as in rule 9.

**Run workflow only on `main`.** The `version` job does not check the branch, and the
version branches and `develop` carry a raised number with no tag for days: *Run workflow*
on one of them would publish that version ahead of its day.

Close the issue once the release is complete.

## Registry images (job `images`)

The images are built with QEMU and buildx for `linux/amd64,linux/arm64,linux/arm/v7` and
pushed with the tag `X.Y.Z` and — when this is the newest release overall, or within its
`X.Y` line — `latest` and `X.Y`, with OCI labels for the title, the
description and the license (MIT). The layer cache lives in the Actions cache under its own
scope (`images`). The root `docker-compose.yml` points at `ghcr.io/mysttic/tunnelbox:latest`
and sets `TUNNELBOX_INSTALL: registry`, which makes the panel's update bar show
`docker compose pull` and `docker compose up -d` (two separate commands, so they also work in
Windows PowerShell 5.1) instead of the download buttons.

### GHCR (one-off setup)

GHCR needs no secret — the job signs in with the workflow's own `GITHUB_TOKEN`. But the
first push creates a new **package**, and a new package is **private**:

1. Open the `tunnelbox` package (Mysttic's profile → **Packages**) → **Package settings**.
2. **Change visibility** → **Public**. Without it `docker pull` asks everyone else to sign
   in, and the one-command install fails.
3. Make sure the package is linked to this repository (**Connect repository**, if the
   image's `org.opencontainers.image.source` label has not linked it already) and that
   this repository has write access under **Manage Actions access**.

### Docker Hub (optional)

The job `dockerhub` copies the tags from GHCR (`docker buildx imagetools create`), so Docker
Hub gets byte-for-byte the same image. Without these secrets it prints a warning and the
image stays in GHCR only — the run stays green. If the token expires, `dockerhub` fails and
opens a `release-failed` issue, but the release itself is already out.

The images go to the project's Docker Hub account, `programistticsolutions`. Up to 3.1.0
they went to `mysttic/tunnelbox` on the author's private account; that repository was
removed on 2026-11-26.

1. Signed in to Docker Hub as `programistticsolutions`, create the repository
   `programistticsolutions/tunnelbox` (public).
2. *Account settings → Personal access tokens* of that account: a token with **Read,
   Write, Delete** access (updating the repository description needs it).
3. In this repository: *Settings → Secrets and variables → Actions → New repository
   secret*: `DOCKERHUB_USERNAME` (`programistticsolutions`) and `DOCKERHUB_TOKEN` (the
   token).
4. Optionally, on the **Variables** tab, `DOCKERHUB_REPOSITORY` — to push somewhere other
   than the default `programistticsolutions/tunnelbox`.

The full description on Docker Hub is `README.md` (relative links are turned into absolute
ones); the short description is set in the workflow and must stay within 100 characters.
Docker Hub limits the full description to 25,000 bytes.

## The update channel

Tunnelbox has its own distribution: the registry images (Docker Hub is its store, GHCR
serves the same image to the root `docker-compose.yml`) and this repository's releases,
which carry the ZIP package. The hub repository
[`Mysttic/Mysttic`](https://github.com/Mysttic/Mysttic) (GitHub Pages,
[programistticsolutions.com](https://programistticsolutions.com/)) stays the project page, as
it does for the author's other programs. Its only Tunnelbox release is the copy of 3.1.0
kept there for 3.0.0 panels (see below), and no workflow here writes to it.

Once a day the panel ([`app/updates.py`](../app/updates.py)) asks
`https://api.github.com/repos/Mysttic/tunnelbox/releases` whether a newer version exists and
takes the highest version, not the first release in the list. On Windows the update helper
([`packaging/update-launcher.ps1`](../packaging/update-launcher.ps1)) receives only a
version number from the page and resolves the download address there itself. The contract:

| What | Value | Read by |
|---|---|---|
| repository | `Mysttic/tunnelbox` | panel, update helper |
| release tag | `vX.Y.Z` (drafts and pre-releases skipped) | panel, update helper |
| package file | `tunnelbox-X.Y.Z.zip` | panel, update helper |
| download origin | `https://github.com/Mysttic/tunnelbox/releases/download/` | update helper (refuses anything else) |
| folder inside the ZIP | `tunnelbox-X.Y.Z/`, with `start.ps1` at its top | update helper (runs it after unpacking) |
| confirmation | `http://127.0.0.1:25263/api/vault` answers `"version": "X.Y.Z"` | update helper (waits for it) |

Changing any of them breaks updates **for people who already have the program**, and they
find out only when it stops working. If something has to change, first ship a version that
reads the new scheme and change the scheme after that. The consistency of the three places
(workflow, `app/updates.py`, `packaging/update-launcher.ps1`) is guarded by
`test_kontrakt_wydania_jest_ten_sam_w_trzech_miejscach` in
[`tests/test_packaging.py`](../tests/test_packaging.py).

What the helper refuses (a bad version number, no release, no package, a file from anywhere
else, a wrong size) is tested against a stand-in for the releases API on localhost:
`powershell -File packaging\update-launcher-test.ps1`, also in CI. Only that test passes
another API address (`-ReleasesApi`): Windows gives the helper just the address from the
panel, and the download origin stays fixed in the script.

### The bridge for 3.0.0 panels

Tunnelbox 3.0.0 reads the hub: releases tagged `tunnelbox-vX.Y.Z` in `Mysttic/Mysttic`, and
its update helper downloads only from `https://github.com/Mysttic/Mysttic/releases/download/`.
3.1.0 is the version that reads the new channel, so it had to reach those panels the old
way: its release workflow also copied `tunnelbox-3.1.0.zip`, unchanged, to the hub release
`tunnelbox-v3.1.0` (job `site`, removed in 3.2.0; the workflow no longer needs the
`HUB_TOKEN` secret).

A 3.0.0 panel offers 3.1.0, installs it with its own helper, and the new `start.ps1`
replaces the helper in `%LOCALAPPDATA%\Tunnelbox` with the one that reads this repository
(registry installs pull the image and read this repository the same way). From then on it
updates to every newer version like any other panel.

- `tunnelbox-v3.1.0` stays on the hub for good, like `mysttrainings-v1.6.0`: 3.0.0 panels
  that update later go through it. Do not delete or replace it.
- The prefix `tunnelbox-v` on the hub stays reserved: a 3.0.0 panel would offer anything
  else published under it.
- No workflow here writes to the hub: `test_workflow_nie_publikuje_na_hubie` in
  [`tests/test_packaging.py`](../tests/test_packaging.py) fails when one refers to
  `Mysttic/Mysttic` or `HUB_TOKEN` again.

FortiVPN 2 (2.9.x) read the same hub under the prefix `fortivpn2-v`. Tunnelbox does not
publish anything there, so a FortiVPN 2 panel never offers Tunnelbox: people move by
installing it from scratch and importing an export (README, "Coming from FortiVPN 2").

### The project page (in `Mysttic/Mysttic`)

The project pages are maintained in the hub repository, not here:

- **`tunnelbox/index.html`**: the project page; its buttons lead to Docker Hub and to the
  latest release of this repository;
- **`fortivpn2/index.html`**: only a redirect to `../tunnelbox/`, for old bookmarks and the
  "What's new" link of FortiVPN 2 panels;
- a row in the hub's `RELEASES.md` (project, page, prefix) and a card on its `index.html`.

## The Buy Me a Coffee post (job `post-bmc`)

Buy Me a Coffee has no API for posts, so a draft waits in the Notion calendar "🎸 Zadania"
and the author publishes it on [buymeacoffee.com/mysttic](https://buymeacoffee.com/mysttic)
(issue #16). The entry is made when the version closes (issue #40): the `post-bmc` job of
the closing workflow ([zamkniecie-wersji.yml](../.github/workflows/zamkniecie-wersji.yml))
runs [`post-bmc.yml`](../.github/workflows/post-bmc.yml) with the version, the link of the
pull request into `main` (input `link`) and the version branch, whose `CHANGELOG.md` already
has the section (input `ref`), and
[`.github/scripts/post-bmc.ps1`](../.github/scripts/post-bmc.ps1) adds one entry. Once the
release is published, the `post-bmc` job of `release.yml` runs the same workflow as a
backup: it finds the entry of the closing by the version at the start of its name and adds
nothing, or makes the entry when the closing made none (a version closed by hand, a Notion
error at the closing). The script is copied from Chatt (which took it from MystticRock), so
a fix in one of them carries over with few changes.

| Property | Value |
|---|---|
| Zadanie | the post's title, `Tunnelbox <version>: ...` (below) |
| Typ | `Post BMC`, and `Post BMC - Patch` for a patch version (X.Y.Z with Z above 0) |
| Status | `Planowany` |
| Termin | tomorrow in Poland at the earliest, and at least 3 days after the latest Termin among the `Post BMC` and `Post BMC - Patch` entries of every project |
| Link | the pull request from `release/X.Y.Z` into `main` when the closing makes the entry, the GitHub Release when the release does |
| Description | the kind of version, the visibility in Buy Me a Coffee and the category, such as `Kind: Minor. Visibility: Release Supporter and All Updates Supporter. Category: Tunnelbox.` |

Everything the script writes in the entry is in English, as in Chatt (Mysttic/Chatt#162),
so the entry does not mix languages: the name, the description, the instructions and the
post. Only the property names and the `Planowany` status belong to the shared calendar and
stay as they are.

The visibility follows the number: X.0.0 is Public, X.Y.0 goes to the members with Release
Supporter and All Updates Supporter, X.Y.Z only to All Updates Supporter. To publish on
another day, move the entry in the calendar.

The entry starts with the publishing instructions, which are not for copying: the
visibility, the category, the picture and what was left out of the text. "Text to copy"
holds the post, and the "Full changelog" toggle holds the whole section of the version. The
post comes from that section of `CHANGELOG.md`:

- the title is `Tunnelbox <version>: ` and the first sentence of the section's summary up
  to its first colon, or the first bold title of an entry when that sentence was left out
  or the section has no summary; the same title names the entry;
- then the summary, "What changed" with the bold titles of the entries, where to get
  Tunnelbox (the image on Docker Hub, its store, and the project page with the package),
  the sentence "Tunnelbox is an independent project, not affiliated with or endorsed by
  Fortinet." and a thank you;
- issue numbers in parentheses are dropped. A sentence or a title with code, a file name or
  an issue number stays out of the post, and the instructions list it for rewording.

An entry made at the closing comes before the release, so the script does not ask GitHub
about the release: it makes the release link from the number (`/releases/tag/vX.Y.Z`), and
the publishing instructions say that the post goes out after the release. When the release
day falls on the entry's Termin or later, move the entry to the day after the release.

Every entry of the section goes into "What changed", the ones for the maintainer too: pick
what readers care about when you copy the post. LinkedIn gets the published post copied by
hand; nothing here prepares it.

- One entry per version: a reopened pull request into `main` and the `post-bmc` job of the
  release look among the entries of both types for the same Link (the pull request, or the
  release link made from the number) or a name that starts with `Tunnelbox <version>:` (or
  the older `Post BMC: Tunnelbox <version>`), and add nothing when they find one. The title
  after the colon can be reworded. Prereleases and drafts get no entry.
- A Notion error or missing secrets end the job with a warning and a sentence in its
  summary; the closing and the release stay green, and `report-failure` opens no issue. The
  entry then comes from the release, or from *Actions, Post BMC, Run workflow* on `main`:
  with the version number for a released version, and before the release also with the
  link of the pull request into `main` (`link`) and the version branch (`ref`). "Tylko
  podgląd" prints the entry and its date and writes nothing.
- Secrets: `NOTION_TOKEN` (a Notion integration with Read content and Insert content,
  connected only to "🎸 Zadania") and `NOTION_CALENDAR_DATA_SOURCE_ID` (the id of that
  database's data source).
- The script has a test with a stand-in for the Notion API on localhost, with no Notion and
  no GitHub, including the entry made at the closing and the release run that finds it:
  `powershell -File .github\scripts\post-bmc-test.ps1`.

## Documentation and languages

The panel and its user-facing documentation are bilingual: English by default, Polish on
request. Maintenance documents (this file, the changelog, [`SECURITY.md`](../SECURITY.md),
[`CONTRIBUTING.md`](../CONTRIBUTING.md), [`THIRD_PARTY.md`](../THIRD_PARTY.md)) are English
only.

| Document | English | Polish |
|---|---|---|
| repository readme | [`README.md`](../README.md) | [`README.pl.md`](../README.pl.md) |
| user manual | [`docs/MANUAL.md`](MANUAL.md) | [`docs/MANUAL.pl.md`](MANUAL.pl.md) |
| readme inside the package | `packaging/INSTALL.md` | `packaging/INSTALL.pl.md` |

Interface texts live in two catalogs: [`app/static/i18n.js`](../app/static/i18n.js) for the
browser and [`app/i18n.py`](../app/i18n.py) for backend messages (validation errors,
connection errors, log lines). Both languages have to carry the same keys — that is what
[`tests/test_i18n.py`](../tests/test_i18n.py) checks, along with catching keys nothing uses
any more.

When the image gains a component (an apt package or a Python dependency), add it to
`THIRD_PARTY.md` — and, for an apt package, to the `dpkg-query` list in the
[`Dockerfile`](../Dockerfile) that writes the versions file.

## Screenshots in the manual

The manual shows the panel in pictures kept in `docs/img/en` and `docs/img/pl`. After an
interface change, refresh them with one command:

```bash
node tools/screenshots.js
```

The script serves `app/static`, stubs the API responses (no vault and no working VPN
needed) and overwrites the whole set in both languages. It takes Playwright from
`tests/e2e`, so it works after `cd tests/e2e && npm ci && npx playwright install chromium`.

The tests in [`tests/test_docs.py`](../tests/test_docs.py) keep the manuals and the
screenshot directories from drifting apart: every picture shown exists, none sits unused,
the generator knows them all, and the table of contents matches the headings.

## Tests

CI runs on **every pull request into `develop` and into `release/**`**, from any source
branch, and on demand (*Run workflow*). A pull request into `main` starts the workflow too,
but runs only the "gotowość wydania" check: what reached `release/X.Y.Z` was tested on its
way in, and the closing workflow tests the merge of `develop` before pushing it. Locally:

```bash
# backend (pytest)
pip install -r app/requirements-dev.txt
python -m pytest tests -q

# frontend e2e (Playwright)
cd tests/e2e && npm ci && npx playwright install chromium && npx playwright test

# container smoke test (Docker): build the image, start a container, check it
docker build -t tunnelbox:ci . && bash tests/kontener/test-dymny.sh

# sh scripts (ShellCheck)
git ls-files -z '*.sh' | xargs -0 shellcheck
```

The PowerShell scripts, on Windows in Windows PowerShell 5.1 (the analysis needs
`Install-Module PSScriptAnalyzer -Scope CurrentUser`; on a console without Polish letters,
code page 437 on an English Windows, run `chcp 65001` before the tests):

```powershell
powershell -File .github\scripts\analiza-ps1.ps1
powershell -File packaging\update-launcher-test.ps1
powershell -File .github\scripts\post-bmc-test.ps1
```

For CI to actually **block** a merge, protect `develop` and `release/**` on GitHub (branch
protection or a ruleset) and mark these checks as required:

- "Testy backendu (pytest)": on a pull request into `release/**` it also runs the version
  check (`VERSION` equal to the `X.Y.Z` of the branch, a `## [X.Y.Z]` section in
  `CHANGELOG.md`) before the tests;
- "Testy e2e (Playwright)";
- "Test dymny obrazu (amd64)": builds the `linux/amd64` image from the `Dockerfile` (no
  QEMU, layers from the Actions cache the `release` job fills on every release) and runs
  [`tests/kontener/test-dymny.sh`](../tests/kontener/test-dymny.sh) on it. The container
  starts as in `docker-compose.yml` (privileged, init); the panel has to answer with the
  version from `VERSION`, the programs the panel runs have to be in the image, and
  `/diagnose.sh` has to exit cleanly. The closing workflow does not run it (only pytest and
  e2e): every change on `develop` passed it on its own pull request;
- "Tunel IPsec (strongSwan)": a real IPsec tunnel from Tunnelbox built from the pull request
  to a strongSwan gateway, with traffic through a forwarded port (`tests/ipsec`, run it
  locally as [CONTRIBUTING.md](../CONTRIBUTING.md#tests) shows); the closing workflow does
  not repeat it;
- "Skrypty PowerShell (Windows PowerShell 5.1)": on Windows, in the PowerShell the users
  have, it parses every tracked `.ps1` and checks it with PSScriptAnalyzer (the fixed rule
  set in [`PSScriptAnalyzerSettings.psd1`](../PSScriptAnalyzerSettings.psd1)), then runs
  `packaging/update-launcher-test.ps1` and `.github/scripts/post-bmc-test.ps1` against
  stand-in APIs on localhost;
- "Skrypty sh i pwsh (shellcheck, post-bmc)": ShellCheck on every tracked `.sh`, and
  `post-bmc-test.ps1` once more in `pwsh` on Linux, where `post-bmc.ps1` runs for real.
  Like the smoke test, the closing workflow does not run these two;
- "Konwencja commitów (commitlint)": Conventional Commits, configured in
  [`.commitlintrc.cjs`](../.commitlintrc.cjs); it runs on pull requests only (see
  [CONTRIBUTING.md](../CONTRIBUTING.md)).

The closing workflow, though, pushes its own commits to `develop` and `release/X.Y.Z` with
`GITHUB_TOKEN`, and those commits carry no checks yet. A protection of these branches that
requires pull requests or status checks rejects that push unless GitHub Actions may bypass
it; with no way to let it through, every version closes by hand
([rule 3](../CONTRIBUTING.md#release-rules), "By hand").

On `main`, require "gotowość wydania" with any source: `ci.yml` reports it as a check, and
the closing workflow sets it as a commit status. It fails when the source branch of the
pull request is not a `release/X.Y.Z` of this repository or when the merge result lacks the
number of that branch, so it stays red until the version is closed. `main` may keep
requiring the test checks as well: on the release pull request each of those jobs is
skipped, and a skipped job reports success, so the checks pass without running anything.
A workflow that did not start at all would leave them waiting as *Expected*, and the pull
request could be merged only by bypassing the protection.

## Notes

- **Multi-architecture is done.** The registry images cover `linux/amd64`, `linux/arm64`
  (Apple Silicon, 64-bit Raspberry Pi OS, ARM servers) and `linux/arm/v7` (32-bit
  Raspberry Pi OS). The ZIP carries only the `linux/amd64` image — on Apple Silicon it runs
  under emulation, while the registry install runs natively.
- **`linux/arm/v7` compiles `cffi`** — PyPI has no ready-made wheel for it, so the
  Dockerfile builds the Python wheels in a separate `wheels` stage; the compiler stays in
  that stage and never reaches the image. Under emulation this is the slowest part of the
  `images` job, which is why it has a 60-minute timeout.
- The ZIP's size is mostly the image (~100–150 MB compressed).
- **Supply chain.** [Dependabot](../.github/dependabot.yml) opens weekly pull requests
  against `develop` for the Python dependencies (`/app`), the e2e toolchain
  (`/tests/e2e`) and the GitHub Actions, with minor and patch bumps grouped. Its commit
  messages (`chore(deps): …`) pass commitlint — the long lines it writes in commit bodies
  are why the body and footer line-length rules are off. The commitlint version in CI is
  pinned exactly, the e2e dependencies are locked by `package-lock.json` (`npm ci`), and
  every release records the exact versions inside its image (`THIRD_PARTY_VERSIONS.txt`,
  see [`THIRD_PARTY.md`](../THIRD_PARTY.md)).
