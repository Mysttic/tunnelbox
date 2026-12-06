# Contributing to Tunnelbox

Thanks for helping! Bug reports and ideas go to
[issues](https://github.com/Mysttic/tunnelbox/issues); security problems do **not** — see
[SECURITY.md](SECURITY.md). By contributing you agree that your work is released under the
project's [MIT License](LICENSE).

## Branches and releases

Work goes into `develop` through a pull request from a branch of its own (`feature/*`,
`fix/*`). A finished version then waits on its own `release/X.Y.Z` branch, and Mysttic
releases it on a day of Mysttic's choosing by merging that branch into `main`, so several
finished versions can queue up and go out one after another.

```text
feature/*, fix/*  →  develop  →  release/X.Y.Z  →  main
                              ↑
                    closing: number, tests
```

| Branch | Role |
|---|---|
| `feature/*`, `fix/*` | work; a pull request into `develop` |
| `develop` | integration; changelog entries collect under `## [Unreleased]`, and the closing of a version adds its number here |
| `release/X.Y.Z` | a finished version waiting for its release day; takes only pull requests with green CI and the merge of `develop` made by the closing workflow |
| `main` | released code; takes pull requests only from `release/*`, with no tests, only the "gotowość wydania" check |

- **The tests run on every pull request into `develop` and into `release/**`**, from any
  source branch ([ci.yml](.github/workflows/ci.yml)). What sits on `release/X.Y.Z` has been
  tested and is not tested again.
- **The version check** in the same run fails a pull request into `release/X.Y.Z` when
  [`VERSION`](VERSION) of the merge result is not `X.Y.Z`, or when
  [`CHANGELOG.md`](CHANGELOG.md) has no `## [X.Y.Z]` section with content.
- **Opening the pull request from `release/X.Y.Z` into `main` closes the version.** The
  closing workflow ([zamkniecie-wersji.yml](.github/workflows/zamkniecie-wersji.yml)) gives
  `develop` the number and the changelog section, merges it into the version branch once the
  version check and the tests pass on the merge, and adds the "Post BMC" entry to the Notion
  calendar (rule 3).
- **A pull request from `release/X.Y.Z` into `main` runs no tests**, only the "gotowość
  wydania" check, which stays red until the version branch carries its own number. Mysttic
  merges it by hand on the release day, reminded by Mysttic's own Notion calendar: the
  repository has no release schedule, no automatic merge, no cron workflow and no token for
  merging.
- **Merging into `main` is still the release.** The Release workflow builds and publishes
  everything as before ([docs/RELEASING.md](docs/RELEASING.md)); only the source branch of
  the pull request has changed.

Every pull request with a notable change adds its entry to [`CHANGELOG.md`](CHANGELOG.md)
under `## [Unreleased]`; the first one after a closing creates that heading. The closing of
the version turns the section into the version's own.

### Release rules

These rules bind people and agents alike from the merge of issue #39 on.

1. **Never open a pull request from `develop` into `main`.** Only pull requests from
   `release/X.Y.Z` go into `main`.
2. **Nothing reaches `release/X.Y.Z` except through a pull request with green CI, or
   through the closing workflow.** A pull request's source can be any branch (`fix/*`,
   another version branch, `develop` when closing by hand). The closing workflow pushes its
   merge of `develop` only after the version check and the tests of `ci.yml` have passed on
   that merge (rule 3, step 6). The one other direct commit is the empty opening commit of
   rule 3, step 4, which changes no file. A pull request from `release/X.Y.Z` into `main`
   runs no tests, so the content of a version branch goes out without being checked again.
3. **Closing a version:**
   1. Run `git fetch origin` and check the open pull requests:
      `gh pr list --state open --json number,baseRefName,headRefName`. A version waits
      while its `release/X.Y.Z` has an open pull request into `main`; a `release/*` branch
      without one is the leftover of a released version. The new number has to be higher
      than every waiting version. If a waiting version is not closed yet (the `VERSION` of
      its branch is not its own number because its closing failed or still runs, or a pull
      request from `develop` into it is still open), stop and tell Mysttic: two versions
      would get the same content.
   2. Check `## [Unreleased]` in `CHANGELOG.md` on `develop`: it has to read like the
      section of the version, with a short summary under the heading (the title and the
      opening of the Buy Me a Coffee post come from it) and then the entries
      ([How to release](docs/RELEASING.md#how-to-release)). Fix it through a regular pull
      request into `develop`. Do not raise the number: the closing does.
   3. Create `release/X.Y.Z` from the tip of the newest waiting `origin/release/*`, or from
      `origin/main` when none waits.
   4. Add an empty opening commit on it and push the branch:
      `git commit --allow-empty -m "Release X.Y.Z"`. GitHub does not open a pull request
      from a branch with no commits of its own, and an empty commit collides with nothing
      on `develop`.
   5. Open the pull request from `release/X.Y.Z` into `main` as a draft
      (`gh pr create --draft`), titled `Release X.Y.Z: …`, with a `Closes #N` line for every
      issue of the version: closing keywords work only in pull requests into the default
      branch, so the issues stay open while the version waits. GitHub does not merge a
      draft. Merged before the closing, the pull request would bring only the empty opening
      commit into `main`, start no release and close the issues of the version. Mysttic pins
      the reminder of the release day to it.
   6. Opening that pull request starts the closing workflow
      ([zamkniecie-wersji.yml](.github/workflows/zamkniecie-wersji.yml)), so there is no pull
      request from `develop` into `release/X.Y.Z`. On top of `origin/develop` it commits the
      number (`chore(release): wersja X.Y.Z`: `VERSION` becomes `X.Y.Z`, and
      `## [Unreleased]` becomes `## [X.Y.Z]` with no date, rule 5), merges that `develop`
      into `release/X.Y.Z`, runs the version check and the tests of `ci.yml` on the merge,
      pushes both branches in one atomic push, sets the green "gotowość wydania" status and
      adds the "Post BMC" entry to the Notion calendar. Check the run. When it fails, nothing
      is pushed and its summary says why: fix the cause through a pull request into
      `develop`, then close and reopen the pull request into `main`.

   From here on Mysttic acts: on the release day, Mysttic marks the pull request of step 5
   ready for review and merges it with the "gotowość wydania" check green.

   **By hand.** Two kinds of versions close by the steps this rule had before issue #40.
   One is the version that brings the closing workflow: a pull request into `main` takes its
   workflows from the merge result, which on opening is `main` or a waiting version plus the
   empty opening commit, so there is no closing workflow to run yet. The other is a version
   whose closing run cannot push: GitHub may refuse the push of a version that changes files
   under `.github/workflows`, since `GITHUB_TOKEN` cannot get the `workflows` permission,
   and the run then stops with nothing pushed and says so. By hand, step 2 is a pull request
   into `develop` (`chore: wersja X.Y.Z`) that sets `VERSION` and turns `## [Unreleased]`
   into `## [X.Y.Z]` with no date, and step 6 is a pull request from `develop` into
   `release/X.Y.Z` with green CI, merged by Mysttic. The "gotowość wydania" check then comes
   from `ci.yml` once `develop` is merged into the version branch, and the "Post BMC" entry
   from the release, or earlier from *Run workflow* of Post BMC
   ([docs/RELEASING.md](docs/RELEASING.md#the-buy-me-a-coffee-post-job-post-bmc)).
4. **Pull requests into `release/*` and into `main` are merged by Mysttic, or by an agent
   on Mysttic's explicit word.** A version gets the state of `develop` at the start of its
   closing run. While the run works (the tests of `ci.yml` take up to half an hour), merge no
   work of the next version into `develop`: a move of `develop` makes the atomic push fail,
   and the closing has to start again (close and reopen the pull request into `main`).
   Closing by hand, the version gets the state of `develop` at the merge of the pull request
   from `develop`, which follows that branch until then, so the same holds while that pull
   request is open.
5. **The release day belongs to Mysttic and stays out of the repository.** Agents set no
   dates and add no automatic merge and no cron workflow.
6. **Versions go out in ascending order.** Every new `release/*` contains all the earlier
   waiting ones, so a later version cannot be released before an earlier one.
7. **Pull requests into `release/*` and into `main` are merged with a merge commit**, with
   no squash and no rebase. Consecutive version branches share their commits; after a
   squash the next pull request would show them again and run into conflicts.
8. **A `release/*` branch with an open pull request is never rewritten (rebase, force push)
   and never deleted.**
9. **A fix for a waiting version:** a `fix/*` branch from `release/X.Y.Z` and a pull
   request into `release/X.Y.Z`. Its changelog entry goes into the `## [X.Y.Z]` section on
   the `fix/*` branch, since the version branch already has its number and section, and the
   issue of the fix joins the `Closes` lines of the pull request into `main`. Then the
   forward merge, each step a pull request: `release/X.Y.Z` into every later `release/*` in
   turn, and last into `develop`. No cherry-pick backwards.
10. **A production fix outside the queue:** create `release/X.Y.(Z+1)` from `main` and push
    it with no opening commit. Cut a `fix/*` branch from it with the fix, the number in
    `VERSION` and its section `## [X.Y.(Z+1)]` in `CHANGELOG.md`, and open a pull request from
    `fix/*` into `release/X.Y.(Z+1)`. Open the draft pull request from `release/X.Y.(Z+1)`
    into `main` only once that one is merged: the closing workflow then finds the number and
    only adds the "Post BMC" entry. Opened earlier, it would merge `develop` into the fix.
    After the release, the forward merge through pull requests: `release/X.Y.(Z+1)` into
    every waiting `release/*` and into `develop`. On a conflict in `VERSION` and in
    `CHANGELOG.md`, each branch keeps its own, higher number and both changelog sections.

### Around the rules

- **Changes with no release**, such as a documentation fix wanted on `main`, wait for the
  next version: rule 1 leaves no other way in.
- **Conflicts in a forward merge.** GitHub starts no checks on a pull request with
  conflicts, and a version branch takes no direct commits. Cut an intermediate branch from
  the target, merge the source into it, resolve the conflicts there and open the pull
  request from it into the target.
- **The empty opening commits and commitlint.** `Release X.Y.Z` is not a Conventional
  Commit. In a pull request from `develop` or from `fix/*` into a version branch it already
  sits on the target, so commitlint does not see it, and a pull request into `main` runs no
  commitlint. Forward merges (rules 9 and 10), though, bring opening commits into pull
  requests that commitlint checks, which is why [`.commitlintrc.cjs`](.commitlintrc.cjs)
  skips exactly this message. The commits of the closing workflow pass:
  `chore(release): wersja X.Y.Z` is a Conventional Commit, and commitlint skips merge
  commits.
- **A released version's branch** has no open pull request any more and waits for nothing.
  Deleting it is Mysttic's call.
- **A failed release** and **the Release workflow started by hand** are covered in
  [docs/RELEASING.md](docs/RELEASING.md#when-a-job-fails).

## Commit messages

Commits follow [Conventional Commits](https://www.conventionalcommits.org/), and every
commit of a pull request is checked by commitlint (the "Konwencja commitów (commitlint)"
check, configured in [`.commitlintrc.cjs`](.commitlintrc.cjs)):

```text
feat(ipsec): support IKEv2 with a pre-shared key
fix: keep the update bar hidden after "Later"
docs: explain the macOS loopback aliases
chore(deps): bump fastapi
```

Mark a breaking change with `!` after the type (`feat!: …`) or a `BREAKING CHANGE:` footer.
The description may be in English or Polish. The only message the check skips is the empty
opening commit of a version branch, `Release X.Y.Z`
([Around the rules](#around-the-rules)). To check your commits before pushing:

```bash
npx --yes -p @commitlint/cli@21.2.3 -p @commitlint/config-conventional@21.2.3 \
  commitlint --from origin/develop --to HEAD
```

## Tests

CI runs them on every pull request into `develop` and into `release/**`, and they have to
be green before merging. On a pull request into `main` the closing workflow runs pytest and
e2e on the merge with `develop`, and CI runs only the "gotowość wydania" check
([Branches and releases](#branches-and-releases)). Locally:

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

The PowerShell scripts run on Windows, in Windows PowerShell 5.1 as for the users: the
parser and PSScriptAnalyzer (fixed rule set in
[`PSScriptAnalyzerSettings.psd1`](PSScriptAnalyzerSettings.psd1); install it once with
`Install-Module PSScriptAnalyzer -Scope CurrentUser`), then the tests of the update helper
and of the Buy Me a Coffee post against stand-in APIs on localhost. The tests compare Polish
messages from the scripts they start, so on a console without Polish letters (code page 437
on an English Windows) run `chcp 65001` first.

```powershell
powershell -File .github\scripts\analiza-ps1.ps1
powershell -File packaging\update-launcher-test.ps1
powershell -File .github\scripts\post-bmc-test.ps1
```

The IPsec tunnel test in `tests/ipsec` sets up a real tunnel: Docker Compose starts a
strongSwan gateway (IKEv2 with a pre-shared key), a TCP server behind it and Tunnelbox built
from the repository, and the test connects a profile through the panel API and talks to the
server through the forwarded port. Plain `python -m pytest tests -q` skips it; CI runs it in
the "Tunel IPsec (strongSwan)" job. To run it locally (Linux or Docker Desktop):

```bash
docker compose -f tests/ipsec/compose.yml up -d --build --wait
TUNNELBOX_IPSEC_PANEL=http://127.0.0.1:25270 python -m pytest tests/ipsec -q
docker compose -f tests/ipsec/compose.yml down
```

To try the whole thing for real, run `./start.sh` (or `start.bat` on Windows) in the
repository — it builds the image from source and starts the panel at
<http://tunnelbox.localhost:25263>.

## Screenshots

After changing the interface, refresh the manual's screenshots (both languages, one
command) and commit them with the change:

```bash
node tools/screenshots.js
```

It uses Playwright from `tests/e2e`, so install that first (see above).
`tests/test_docs.py` fails when a screenshot is missing, unused or unknown to the generator.

## Languages

- **Interface texts** live in two catalogs — [`app/static/i18n.js`](app/static/i18n.js)
  for the browser and [`app/i18n.py`](app/i18n.py) for backend messages. Add every new
  key in **both English and Polish**; `tests/test_i18n.py` checks that the keys and
  placeholders match and that nothing is unused.
- **User documentation** is bilingual and mirrored: `README.md` / `README.pl.md`,
  `docs/MANUAL.md` / `docs/MANUAL.pl.md`, `packaging/INSTALL.md` / `packaging/INSTALL.pl.md`.
  Change both sides. Maintenance documents (this file, `CHANGELOG.md`, `SECURITY.md`,
  `THIRD_PARTY.md`, `docs/RELEASING.md`) are English only.
- **Code comments, docstrings and test names are in Polish**, like the rest of the
  codebase — match the surrounding code. Messages printed by the start-up scripts are in
  English.
- `.ps1` files must stay UTF-8 **with a BOM** and CRLF line endings, and work in Windows
  PowerShell 5.1 (no `&&`, `??` or other PowerShell 7-only syntax) — `tests/test_packaging.py`
  checks the BOM.
