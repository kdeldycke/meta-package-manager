# {octicon}`git-merge` Add a packaging channel

A *channel* is a route by which users install `mpm`: a Linux distribution's package manager, a language package manager, or a cross-distribution installer. The [packaging page](packaging.md) catalogs the ones already wired up. This page is the playbook for adding another.

Channels come in two shapes:

- **Spec-based**: a build recipe lives in the repository under `packaging/{channel}/`, CI builds and installs from it, and it is usually submitted upstream to the distribution. This is the full procedure below. The spec leaves the repository once one release of `mpm` reaches the distribution (step 8).
- **Released-artifact only** (PyPI, Homebrew, Scoop, GitHub Releases, Stew, ZeroBrew): no in-repo recipe, just an install method plus a scheduled job that tests the published artifact. For these, only steps 4 and 5 apply, and the test job runs on a schedule rather than every push: it tests the published version, not the code being pushed (see the `schedule` trigger and the header comment of `tests-install.yaml`).

## 1. Learn the target's conventions

Read the target's packaging format, contribution guide, and commit and style rules before writing anything. Prefer the project's own in-repo documentation (its `README`, coding-style and commit-style files, and a handful of recently merged packages) over its wiki: wikis are frequently stale or behind anti-bot walls. For Alpine, `wiki.alpinelinux.org` was unreachable, and the canonical rules were in the `aports` repo's `README.md`, `CODINGSTYLE.md`, and `COMMITSTYLE.md`.

Note two things that vary by target: where new packages must land (Alpine requires `testing/`; other trees have their own staging area), and the commit granularity (aports wants one commit per package, titled to its own template).

## 2. Map the dependency closure

Find which of `mpm`'s runtime dependencies the target already ships and which are missing: you must package every missing one, not just `mpm`. Chase the closure transitively, since a missing dependency may pull in its own.

[repology.org](https://repology.org)'s API (`/api/v1/project/{name}`) reports availability per distribution without touching the distribution's own web UI. Pin versions from `uv.lock`, and compute source checksums from the artifacts you actually download, not from a lockfile hash (the algorithms differ).

## 3. Write the specs

Write one recipe for `mpm` and one per missing dependency, in the target's format, under `packaging/{channel}/`. Recurring decisions, each backed by a fact on the [packaging page](packaging.md#test-suite):

- **Source tarball.** The PyPI sdist carries `tests/`, `docs/` and the workflow files the docs tests parse, so the check phase can run `mpm`'s suite straight from it. Releases up to `7.3.0` shipped no tests: build one of those from the GitHub tag tarball (`.../archive/v{version}/...`) instead.
- **Check-phase scope.** Run only the hermetic unit layer; the integration layer drives real package managers and cannot run in a builder. The repo-maintenance guards, which compare a committed artifact against the installed tooling, skip themselves outside a git checkout.
- **Dependencies without tests.** Some dependency sdists ship no tests (import-smoke-test the built wheel instead); some ship tests that need a file ignored (`packageurl`'s spec suite loads a git submodule absent from its sdist).
- **Build backend.** `mpm` and several dependencies build with `uv-build`; confirm the target ships it (Alpine ships it on edge and from `3.24`).

Keep the load-bearing comments that explain a non-obvious choice (why the tag tarball, why a test is ignored or deselected) and drop overlay-only chatter that means nothing upstream.

Keep those comments tight. Their readers are the maintainers of the channel, who know their own build-sandbox conventions: the `/homeless-shelter` auto-skip, the standard `make_check` and test-phase behavior. Drop those explanations, drop pointers to documentation pages, and reduce a per-dependency breakdown to one line. Drop historical notes too, like a dated run or how a line came to be. When unsure, favor the tighter comment. The rule holds for the in-repo `packaging/*` specs and for their copies on a downstream branch.

Where a spec or an upstream submission must cite the packaging guidance, it cites `https://mpm.run/packaging/`, never a file of this repository.

## 4. Add an advisory CI job

Add a `{channel}-source` job to [`tests-install.yaml`](https://github.com/kdeldycke/meta-package-manager/blob/main/.github/workflows/tests-install.yaml) that builds and installs from the in-repo recipe, then runs `mpm --version`. Start it advisory: name it `⁉️ {channel}-source` with `continue-on-error: true`, and promote it to ✅ (dropping `continue-on-error`) only once it has gone green end-to-end, the way `apk-source` did. Update the workflow's `paths:` filters and its header comment. Add a comment above the job with the precise URLs that show the status of the package on that platform: the public package page first, then the source definition. Containerized distributions pin `runs-on: ubuntu-26.04`, as the existing container jobs do.

## 5. Wire the docs

Three files plus the workflow move together. `docs/install.md`, `docs/packaging.md` and `tests-install.yaml` each carry a `Keep in sync` comment that names the others:

- [`docs/packaging.md`](packaging.md): add a row to the table of channels built from this repository, and a build-from-spec section under *Built from this repository*.
- [`docs/install.md`](install.md): add a tab opening with commands that work today. A released channel gets its one-liner; a channel still pending upstream review gets the condensed build recipe from its `packaging.md` section, followed by an admonition naming the upstream pull request and inviting the reader to +1 it.
- `changelog.md`: one entry naming the channel and its `{channel}-source` job.

## 6. Prepare the upstream submission

Fork the target's repository and branch from its default branch. Then adapt the in-repo recipe to the target's canon: the committed copy is tuned for CI, and the upstream tree has its own rules. For `aports` that meant contributor and maintainer comment headers, dropping a `builddir` that equalled the default, citing the documentation-site URL instead of a repository-internal reference, placing the packages in `testing/`, and one signed commit per package in dependency order following the commit-style template. Push to your fork and open the merge request or pull request titled to the target's convention.

## 7. Monitor upstream CI and iterate

The target's pipeline is the real cross-architecture build-and-test validation you cannot run locally, so watch it through to completion. If the target's web UI is behind authentication or an anti-bot wall, query its forge API instead: for GitLab, `/api/v4/projects/{namespace%2Frepo}/merge_requests/{iid}/pipelines`, and note that the build jobs may run on your *fork's* project, reachable through the parent pipeline's bridges rather than the target project.

Rebase when the tree asks for it: `aports` and many others fast-forward-merge, so a `need_rebase` status is routine and not a conflict. Rebase onto the latest default branch and force-push with lease.

## 8. Retire the spec once it lands

Retire the spec as soon as one release of `mpm` reaches the distribution: its recipe then lives downstream, and a copy in this repository only drifts from it. The users of a distribution want a release that the distribution has tested, and they absorb the delay of each bump there, as on every channel. So a later release that lags or breaks downstream gets a bump sent there, never a reason to keep the copy. In one change:

- Delete `packaging/{channel}/`, its `{channel}-source` job, and any `release.yaml` job that bumps it.
- Keep or add a job that installs the published package. Like the other jobs of that kind, it waits on `newest-release` and reports its version lag.
- Move the channel to the *packaged downstream* table of the [packaging page](packaging.md#channels), with a section on how a fix or a bump reaches the distribution.
- Reduce its tab in [`docs/install.md`](install.md) to the published package.

## Maintenance

A spec that pins a released version (Alpine, Chocolatey, openSUSE) is bumped by hand at each release, and so is the upload of the Ubuntu PPA. The Nix and Guix definitions are bumped automatically by dedicated `release.yaml` jobs. A channel packaged downstream is bumped there, by the process its [packaging section](packaging.md#packaged-downstream) gives. See the [releasing page](releasing.md) for which is which.
