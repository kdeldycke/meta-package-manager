# {octicon}`package-dependents` Downstream packaging

```{sidebar}
[![Packaging status](https://repology.org/badge/vertical-allrepos/meta-package-manager.svg)](https://repology.org/project/meta-package-manager/versions)
```

This page is for distribution packagers, and for anyone building `mpm` from the packaging specs maintained in this repository: how to wire the test suite into a package build, which dependency constraints to pin against, and where each distribution channel stands.

To install `mpm` on your own system, head to the [installation methods](install.md) instead. For the release-time automation that keeps the in-repo specs fresh, see the [releasing page](releasing.md).

## Test suite

The `mpm` test suite splits into two layers, separated by the `integration` and `host_environment` pytest markers:

- A **hermetic layer** (everything marked neither `integration` nor `host_environment`) needs no network, no package managers and no writable `$HOME`. It runs cleanly inside a build sandbox. Beyond `pytest` it imports `pyyaml`, pulled in by `tests/test_docs.py`; the SBOM tests additionally want the `[sbom-offline]` and `[sbom-online]` extras but **skip themselves when those are absent, or too old for the renderer**, so a lean build never has to ignore them. `pyproject-fmt` stays optional too, its formatting-fixpoint test auto-skipping when missing.
- An **integration layer** (marked `integration`: `tests/test_manager_*.py`, `tests/test_cli*.py`, any test *named* `test_cli_*` wherever it lives) drives the ~150 real package managers ([`apt`](managers/apt.md), [`brew`](managers/brew.md), [`pip`](managers/pip.md), [`npm`](managers/npm.md), and more) and the `mpm` CLI end-to-end. It cannot run in a hermetic builder. Marked `host_environment` beside it is the smaller set needing something only a real host offers: a login shell, a passwd entry for the build user, or a sudo policy. Both are skipped together.

Pick the skip path that fits the builder. Either way no per-module ignore list is needed, and the selection stays correct as test modules are added:

- **Writable-`$HOME` builders** (Alpine's abuild, Debian buildd, RPM mock, and similar) select the hermetic layer explicitly:

  ```{code-block} shell-session
  $ pytest -m "not integration"
  ```

  A builder whose user has no login shell, no passwd entry or no sudo policy deselects the smaller host layer as well, with `-m "not integration and not host_environment"`. Alpine's abuild and RPM mock need neither: they run as a real user with a real shell.

  A builder that runs the suite as root, like `abuild -F` in a container, or before it installs mpm, needs mpm > `8.3.0`. With `8.3.0`, the Alpine recipe of the repository deselects the tests that fail as root.

- **Sandbox builders that set `HOME=/homeless-shelter`** (Guix, Nix) get the integration and host layers **auto-skipped** through `extra_platforms.pytest.skip_hermetic_build` (wired up in `tests/conftest.py`), so a plain `pytest` already runs only the hermetic layer. Do **not** override `$HOME` back to a writable path, or the auto-skip stops firing and the integration tests fail.

Repo-maintenance sync guards (which regenerate a committed artifact from the installed tooling and compare) skip automatically outside a git checkout, so a tarball or sdist build never trips on a tooling-version mismatch. A builder that packages the SBOM extras can install `[sbom-offline]` / `[sbom-online]` to exercise the SBOM tests instead of skipping them.

CI holds the suite to this on every push: the `sdist-tests` job of [`tests.yaml`](https://github.com/kdeldycke/meta-package-manager/blob/main/.github/workflows/tests.yaml) builds the sdist, unpacks it outside the checkout, installs the newest release of each dependency, and runs `pytest -m "not integration"` there.

Running only the `sanity-check` phase (or its equivalent) stays a valid minimal option: it confirms the package imports cleanly and its declared dependencies resolve. Full functional verification of the integration layer is covered by [the project's own GitHub Actions CI](https://github.com/kdeldycke/meta-package-manager/actions), where the package managers are pre-installed.

The `--skip-destructive` and `pytest -m "not destructive"` selectors exist for *developer* environments where some package managers are present but mutating them would be undesirable. They do not make the suite hermetic.

```{note}
As of mpm > `7.3.0`, the PyPI sdist ships `tests/`, `docs/` and the `.github/` workflow files the docs tests parse, so a build can run the suite straight from the sdist. Earlier releases shipped no tests: those builds must start from [the GitHub tag tarballs](https://github.com/kdeldycke/meta-package-manager/tags) instead.
```

```{todo}
When the Alpine recipe in `packaging/` moves past `8.3.0`, drop the `--deselect` options of its `check()`: the next release passes those tests as root.
```

```{todo}
When a recipe in `packaging/` moves past `8.3.0`, drop `pytest-xdist` from its test dependencies: the next release registers the `xdist_group` marker without it. The Nix recipe can keep it, since it spreads the suite over the build cores.
```

```{todo}
Once Tumbleweed ships `tomlrt`, `click-extra` `10.4` or later and `extra-platforms` `15` or later, move the openSUSE recipe in `packaging/` to `8.4.0`. Add `tomlrt` to its requirements, and raise its `click-extra` floor to `10.4` and its `extra-platforms` floor to `15`. openSUSE Factory has no `tomlrt` package, and ships `click-extra` `10.3.1` and `extra-platforms` `14.0.1`.
```

```{todo}
When the MacPorts port `py-click-extra` moves to a release whose process-tree tests skip themselves without a process table, drop the `--deselect` options of its test phase.
```

## Dependencies

This is a graph of the default, main dependencies of the Python package:

```mermaid assets/dependencies.mmd
:align: center
```

The [extra dependencies table](install.md#extra-dependencies) lists the optional extras and the features they unlock.

```{caution}
Building the sdist needs [`uv-build`](https://pypi.org/project/uv-build/), which ships no wheel for every platform and cannot compile where uv itself has no build. FreeBSD on `aarch64` is one such gap: `uv-build` fails there, so `pip install .` from a source tree cannot work, and the published wheel is the only route. Package from the wheel on those platforms, or carry the dependencies and run from the tree.
```

### click-extra compatibility

<!-- matrix click-extra package=mpm show-spec -->

| ↓ `mpm` \\ `click-extra` → | Spec     | `10.6.1` | `10.6.0` ← `10.4.x` | `10.3.x` ← `10.0.x` |
| :------------------------- | :------- | :------: | :-----------------: | :-----------------: |
| `8.4.0`                    | `>=10.4` |    ✅    |         ✅          |         ❌          |
| `8.3.x`                    | `>=10`   |    –     |         ✅          |         ✅          |

<!-- matrix-end -->

## Channels

<!-- Keep in sync with .github/workflows/tests-install.yaml -->

A channel keeps its spec in this repository only until `mpm` lands in the distribution. From then on, its recipe lives downstream, and a fix or a bump follows the [contribution process](#packaged-downstream) of that distribution. Channels with no recipe of their own (PyPI, GitHub Releases, Stew, ZeroBrew) are covered by the [installation methods](install.md) directly.

The channels packaged downstream:

| Channel          | Recipe                                                                                                                                                                       | Status                                                                           | CI check                                                                             | How a release reaches it        |
| :--------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------- | :------------------------------ |
| Arch Linux (AUR) | [`meta-package-manager`](https://aur.archlinux.org/packages/meta-package-manager), [`meta-package-manager-bin`](https://aur.archlinux.org/packages/meta-package-manager-bin) | released                                                                         | [`pacaur`](managers/pacaur.md), [`paru`](managers/paru.md), [`yay`](managers/yay.md) | [pull request](#arch-linux-aur) |
| Guix             | [`package-management.scm`](https://codeberg.org/guix/guix/src/branch/master/gnu/packages/package-management.scm)                                                             | [landed on 2026-06-28](https://codeberg.org/guix/guix/pulls/8047), ships `7.6.1` | [`guix`](managers/guix.md)                                                           | [pull request](#guix)           |
| Homebrew         | [`meta-package-manager.rb`](https://github.com/Homebrew/homebrew-core/blob/main/Formula/m/meta-package-manager.rb)                                                           | released                                                                         | [`brew`](managers/brew.md)                                                           | [automated](#homebrew)          |
| MacPorts         | [`Portfile`](https://github.com/macports/macports-ports/blob/master/sysutils/meta-package-manager/Portfile)                                                                  | [landed on 2026-07-22](https://github.com/macports/macports-ports/pull/33609)    | [`macports`](managers/macports.md)                                                   | [pull request](#macports)       |
| Scoop            | [`meta-package-manager.json`](https://github.com/ScoopInstaller/Main/blob/master/bucket/meta-package-manager.json)                                                           | released                                                                         | [`scoop`](managers/scoop.md)                                                         | [automated](#scoop)             |
| Ubuntu (deb-get) | [`meta-package-manager`](https://github.com/wimpysworld/deb-get/blob/main/01-main/packages/meta-package-manager)                                                             | [landed on 2026-12-04](https://github.com/wimpysworld/deb-get/pull/2036)         | —                                                                                    | [PPA upload](#ubuntu-ppa)       |

The channels built from this repository:

| Channel      | Spec                                                                                                                   | Upstream status                                                                                | CI check                               | Release bump |
| :----------- | :--------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------- | :------------------------------------- | :----------- |
| Alpine Linux | [`packaging/alpine/`](https://github.com/kdeldycke/meta-package-manager/tree/main/packaging/alpine)                    | [pending review](https://gitlab.alpinelinux.org/alpine/aports/-/merge_requests/105566)         | `apk-source`                           | manual       |
| Chocolatey   | [`packaging/choco/`](https://github.com/kdeldycke/meta-package-manager/tree/main/packaging/choco/meta-package-manager) | [community repository rejected the submission](binaries.md#impact-on-chocolatey)               | `choco-source`                         | manual       |
| Nix          | [`packaging/nix/`](https://github.com/kdeldycke/meta-package-manager/tree/main/packaging/nix)                          | [landed on 2026-12-21](https://github.com/NixOS/nixpkgs/pull/506145), on the unstable channels | `nix-source`, [`nix`](managers/nix.md) | automated    |
| openSUSE     | [`packaging/opensuse/`](https://github.com/kdeldycke/meta-package-manager/tree/main/packaging/opensuse)                | [pending review](https://build.opensuse.org/request/show/1399593)                              | `opensuse-source`                      | manual       |
| Ubuntu (PPA) | [`packaging/ppa/`](https://github.com/kdeldycke/meta-package-manager/tree/main/packaging/ppa)                          | [published](https://launchpad.net/~kdeldycke/+archive/ubuntu/mpm)                              | `ppa-source`, `ppa`                    | manual       |

The jobs of [`tests-install.yaml`](https://github.com/kdeldycke/meta-package-manager/blob/main/.github/workflows/tests-install.yaml) run on a weekly schedule. The `*-source` jobs build and install each in-repo spec, also on every change to it. The other jobs install each published package. Each one that installs from a distribution's own repository adds a line to its step summary when the version it installed trails the newest release. Automated bumps are performed by `release.yaml` jobs right after each release (see [releasing](releasing.md)). The channels marked manual are refreshed by hand at each release. An in-repo spec of that kind pins the released version, and the PPA is uploaded once per series.

## Packaged downstream

Each recipe below lives in the repository of its distribution. A fix or a version bump goes there, under the rules of that distribution.

### Arch Linux (AUR)

[`meta-package-manager`](https://aur.archlinux.org/packages/meta-package-manager) builds from the PyPI sdist and runs the hermetic test layer in its `check()`. Its maintainer publishes it from [stiermid/aur-pkgbuilds](https://github.com/stiermid/aur-pkgbuilds): send a fix or a version bump there as a pull request. [`meta-package-manager-bin`](https://aur.archlinux.org/packages/meta-package-manager-bin) packages the [Linux binaries](binaries.md) of each GitHub release, under another maintainer.

### Guix

`meta-package-manager` is in [`gnu/packages/package-management.scm`](https://codeberg.org/guix/guix/src/branch/master/gnu/packages/package-management.scm), and `python-click-extra` and `python-extra-platforms` are in `gnu/packages/python-xyz.scm`. A bump is a pull request to [guix/guix](https://codeberg.org/guix/guix) on Codeberg:

- Guix accepts no contribution written by an LLM, or based on code an LLM wrote: see [its policy](https://codeberg.org/guix/guix/src/commit/225af1ee9ffba7cbd8e6425127189e78f399e85e/doc/contributing.texi#L2177-L2182).
- One signed commit per package, dependencies first. The subject reads `gnu: <package>: Update to <version>.`, and the body `* gnu/packages/<module>.scm (<package>): Update to <version>.`
- `guix lint <package>` passes, including its 80-column limit.
- No fork is needed: the [AGit workflow](https://codeberg.org/guix/guix/src/commit/225af1ee9ffba7cbd8e6425127189e78f399e85e/doc/contributing.texi#L2208-L2237) pushes the branch to `refs/for/master` of guix/guix, which opens the pull request.

Guix ships `mpm` `7.6.1`, which fails at startup on a missing data file. `8.0.2` and later fix it.

```{todo}
Once Guix ships `mpm` `8.0.2` or later, add `mpm --guix install` back to the self-install commands of `install.md`, drop the warning of its Guix tab, and make the `⁉️ guix` job of `tests-install.yaml` gate.
```

### Homebrew

The [formula](https://github.com/Homebrew/homebrew-core/blob/main/Formula/m/meta-package-manager.rb) lives in `homebrew-core`, where BrewTestBot bumps it after each release, bottles included. A fix to the formula goes to [Homebrew/homebrew-core](https://github.com/Homebrew/homebrew-core) as a pull request.

### MacPorts

`mpm` and its Python dependencies are ports of [macports/macports-ports](https://github.com/macports/macports-ports): [`sysutils/meta-package-manager`](https://github.com/macports/macports-ports/tree/master/sysutils/meta-package-manager), plus `py-click-extra`, `py-cloup`, `py-extra-platforms` and `py-tomlrt` under `python/`. I maintain the `meta-package-manager` port. A bump is a pull request to that repository:

- One branch per bump, and one signed commit per port: dependencies first, `meta-package-manager` last. Each commit reads `<port>: update to <version>`.
- Each port pins the `rmd160`, `sha256` and `size` of its PyPI sdist.
- `port lint --nitpick <port>` and `port test <port>` pass before review. The CI of `macports-ports` installs the ports but never runs their test phase, and reviewers expect a passing `port test`.

To test a bump before you submit it, add your clone of `macports-ports` to `/opt/local/etc/macports/sources.conf`, above the default source, as [local Portfile repositories](https://guide.macports.org/chunked/development.local-repositories.html) explains.

### Scoop

The [manifest](https://github.com/ScoopInstaller/Main/blob/master/bucket/meta-package-manager.json) lives in the `main` bucket, whose `autoupdate` bot bumps it to each GitHub release. A fix to the manifest goes to [ScoopInstaller/Main](https://github.com/ScoopInstaller/Main) as a pull request.

## Built from this repository

### Alpine Linux

Build and install from [the APKBUILD overlay maintained in the repository](https://github.com/kdeldycke/meta-package-manager/tree/main/packaging/alpine). It targets Alpine edge, the branch the [aports merge request](https://gitlab.alpinelinux.org/alpine/aports/-/merge_requests/105566) targets.

As a member of the `abuild` group, with a signing key set up:

```{code-block} shell-session
$ doas apk add alpine-sdk
$ abuild-keygen --append --install -n
$ git clone https://github.com/kdeldycke/meta-package-manager.git
$ cd ./meta-package-manager/packaging/alpine
$ abuild -C ./py3-click -r
$ abuild -C ./py3-extra-platforms -r
$ abuild -C ./py3-tomlrt -r
$ abuild -C ./py3-wcwidth -r
$ abuild -C ./py3-cloup -r
$ abuild -C ./py3-click-extra -r
$ abuild -C ./meta-package-manager -r
$ doas apk add --repository ~/.local/share/abuild/alpine meta-package-manager
```

Each `abuild` run drops its packages in `~/.local/share/abuild/alpine` (abuild's default `REPODEST`), where the next builds and the final `apk add` pick them up.

The overlay carries the 4 dependency packages missing from the official aports tree (`py3-click-extra`, `py3-cloup`, `py3-extra-platforms`, `py3-tomlrt`), and 2 that edge ships too old (`py3-click`, `py3-wcwidth`).

### Chocolatey

Build and install from [the nuspec maintained in the repository](https://github.com/kdeldycke/meta-package-manager/tree/main/packaging/choco/meta-package-manager):

```{code-block} pwsh-session
> git clone https://github.com/kdeldycke/meta-package-manager.git
> cd meta-package-manager\packaging\choco\meta-package-manager
> choco pack
> choco install meta-package-manager --source .
```

This is the only supported install route: the [Chocolatey community repository rejected the package](binaries.md#impact-on-chocolatey) over antivirus false positives on the bundled Windows binary.

### Nix

Build and install from [the definition maintained in the repository](https://github.com/kdeldycke/meta-package-manager/tree/main/packaging/nix):

```{code-block} shell-session
$ git clone https://github.com/kdeldycke/meta-package-manager.git
$ nix-env -f ./meta-package-manager/packaging/nix -i
```

On flake-enabled systems:

```{code-block} shell-session
$ nix run github:kdeldycke/meta-package-manager?dir=packaging/nix -- --version
```

`meta-package-manager` [landed in nixpkgs on 2026-12-21](https://github.com/NixOS/nixpkgs/pull/506145), in [`package.nix`](https://github.com/NixOS/nixpkgs/blob/master/pkgs/by-name/me/meta-package-manager/package.nix), with `python3Packages.click-extra` and `python3Packages.extra-platforms`. A bump is a pull request to [NixOS/nixpkgs](https://github.com/NixOS/nixpkgs):

- One commit per package, dependencies first. The subject reads `python3Packages.<package>: <old> -> <new>`, and the body links the release notes.
- `nixfmt` passes on each file the bump touches.
- [The merge bot](https://github.com/NixOS/nixpkgs/blob/master/ci/README.md#merge-bot-constraints) merges a pull request that touches `meta-package-manager` alone, when a maintainer of the package comments `@NixOS/nixpkgs-merge-bot merge`. A committer must approve the pull request first, unless a committer or the `r-ryantm` bot opened it.
- The merge bot takes only packages under `pkgs/by-name/`. `click-extra` and `extra-platforms` are under `pkgs/development/python-modules/`, so a committer must merge a pull request that touches one of them.

The unstable channels ship `meta-package-manager`, and the stable `26.11` does not. It installs with:

```{code-block} shell-session
$ nix-env --install --attr nixpkgs.meta-package-manager
```

Or, without installing:

```{code-block} shell-session
$ nix-shell -p meta-package-manager --run "mpm --version"
```

On flake-enabled systems:

```{code-block} shell-session
$ nix run nixpkgs#meta-package-manager -- --version
```

### openSUSE

The [spec maintained in the repository](https://github.com/kdeldycke/meta-package-manager/tree/main/packaging/opensuse) builds in [a home project on the Open Build Service](https://build.opensuse.org/package/show/home:kdeldycke/meta-package-manager), which publishes a repository Tumbleweed can install from directly:

```{code-block} shell-session
$ sudo zypper addrepo https://download.opensuse.org/repositories/home:/kdeldycke/openSUSE_Tumbleweed/home:kdeldycke.repo
$ sudo zypper --gpg-auto-import-keys refresh
$ sudo zypper install meta-package-manager
```

To build the spec by hand instead:

```{code-block} shell-session
$ sudo zypper install --no-recommends rpm-build python-rpm-macros
$ git clone https://github.com/kdeldycke/meta-package-manager.git
$ cd ./meta-package-manager/packaging/opensuse
$ sudo zypper install --no-recommends $(rpmspec --query --buildrequires meta-package-manager.spec | cut --delimiter=' ' --fields=1)
$ mkdir --parents ~/rpmbuild/SOURCES
$ curl --location --output ~/rpmbuild/SOURCES/meta_package_manager-8.3.0.tar.gz https://files.pythonhosted.org/packages/source/m/meta-package-manager/meta_package_manager-8.3.0.tar.gz
$ rpmbuild -ba meta-package-manager.spec
$ sudo zypper install --allow-unsigned-rpm ~/rpmbuild/RPMS/noarch/meta-package-manager-*.rpm
```

Run the `rpmbuild` step as an unprivileged user, as the Open Build Service does. Under root, `mpm` escalates nothing, so the tests of `8.3.0` that assert a `sudo` prefix fail in the `%check` phase.

```{todo}
When the openSUSE recipe in `packaging/` moves past `8.3.0`, drop the sentence of the openSUSE section that says the `%check` phase fails under root: the next release passes the escalation tests as root.
```

Every runtime dependency is already packaged in Tumbleweed, so this is the one channel whose spec introduces no dependency of its own. The package is built for the primary Python flavor alone and keeps an unsuffixed `/usr/bin/mpm`, the shape openSUSE gives an application rather than a library, and its `%check` phase runs the hermetic layer with `pytest -m "not integration"`.

```{note}
The package is not in openSUSE proper yet: it awaits review in [request 1399593](https://build.opensuse.org/request/show/1399593), which submits it to the `system:packagemanager` development project, the route to Tumbleweed and then Leap. The home-project repository above is the supported install in the meantime. [`zypper`](managers/zypper.md) is itself one of the managers `mpm` drives.
```

### Ubuntu (PPA)

No package built against the Ubuntu archive could work. Ubuntu ships neither `click-extra` nor `extra-platforms`, and its `python3-click` and `python3-cloup` are older than `click-extra` accepts on every series up to and including `26.04`. Publishing newer copies of those two in the PPA would upgrade `click` for every Python application on any machine that adds it. So [the source package maintained in the repository](https://github.com/kdeldycke/meta-package-manager/tree/main/packaging/ppa) carries the whole dependency tree under `/usr/share/meta-package-manager` and depends on `python3` alone: adding the PPA installs no Python library system-wide, and upgrades none of the ones already there.

`build-source.py` assembles one `3.0 (native)` source tree per series, pinning the dependency closure from the release tag's own lockfile. It resolves there rather than on the builder, which has no network. The package is `Architecture: all` and everything it carries is pure Python, so one build serves every architecture a series has, and `dh_python3` byte-compiles the private tree at install time for the Python that series ships.

The build runs no test suite, the one channel that does not: what it installs is the published wheels, which `mpm`'s own test matrix already covered. Its check phase exercises the vendoring instead, the one thing assembled here and tested nowhere else, by importing the private tree and building the CLI's command graph. A dependency left out, a module mangled by the shebang strip or an unreachable private directory all surface there. The `ppa-source` job then drives the installed CLI against the host [`apt`](managers/apt.md), which a builder could not do.

Install from [the PPA](https://launchpad.net/~kdeldycke/+archive/ubuntu/mpm), on Ubuntu `24.04` and later:

```{code-block} shell-session
$ sudo add-apt-repository ppa:kdeldycke/mpm
$ sudo apt install meta-package-manager
```

`add-apt-repository` comes from `software-properties-common`, which the desktop and server images carry.

To build one series by hand instead, with [`uv`](https://docs.astral.sh/uv/) on `PATH`, which a shell that never sourced a login profile does not have:

```{code-block} shell-session
$ sudo apt-get install --no-install-recommends build-essential debhelper dh-python dpkg-dev fakeroot git
$ git clone https://github.com/kdeldycke/meta-package-manager.git
$ cd ./meta-package-manager
$ ./packaging/ppa/build-source.py --mpm-version 8.3.0 --series noble --output ./dist
$ cd ./dist/meta-package-manager-8.3.0ppa1~noble1
$ dpkg-buildpackage --build=binary --no-sign
$ sudo apt-get install ../meta-package-manager_*.deb
```

Uploading signs the source package instead, once per series:

```{code-block} shell-session
$ debuild -S -sa
$ dput ppa:kdeldycke/mpm ../meta-package-manager_8.3.0ppa1~noble1_source.changes
```

The `~{series}` suffixes sort in release order, the Ubuntu codenames happening to be alphabetical, so a machine upgrading from one series to the next picks the newer build up on its own. The targets are `noble`, `resolute` and `stonking`. `questing` reached its end of life in July 2026, and `jammy` is left out because its `python3` is `3.10`, below the floor of `mpm`.

```{todo}
Move the `stonking` cells of the `ppa` and `ppa-source` jobs of [`tests-install.yaml`](https://github.com/kdeldycke/meta-package-manager/blob/main/.github/workflows/tests-install.yaml) from `ubuntu:devel` to the release image of `stonking`: `ubuntu:devel` now runs `tenacious`, which the PPA does not serve. Then decide whether `tenacious` becomes a target. A `tenacious` cell of the `ppa` job can only pass after the PPA publishes a `tenacious` build.
```

```{note}
Each release is uploaded by hand, once per series, so the PPA can trail the newest version by a few days: `mpm`'s own supply-chain cooldown refuses a release younger than a week, which is what the assembly step resolves against. [`apt`](managers/apt.md) is itself one of the managers `mpm` drives.
```

## Abandoned channels

### Void Linux

Void ships no `mpm` package, and this repository carries no templates for one. Void does not accept a package submitted by the author of the software, so [void-linux/void-packages#60532](https://github.com/void-linux/void-packages/pull/60532) was closed.

The work stays available to revive:

- [The templates of that pull request](https://github.com/void-linux/void-packages/pull/60532/files), which GitHub still serves under its `pull/60532/head` ref. They package `mpm` `7.6.1`, the five Python packages Void lacked then, and a bump of `python3-boltons`.
- [The workflow that built them](https://github.com/kdeldycke/meta-package-manager/blob/344f012b6ce796c66f024892bb7a912b1f61f52f/.github/workflows/check-void-deps.yaml) with `xbps-src` in the official Void container, running the check phase of each package.
- [void-linux/void-packages#62477](https://github.com/void-linux/void-packages/pull/62477): the four templates for software I did not write, submitted on their own. This pull request is closed too.

The templates need a bump before any submission: `7.6.1` reads the `XBPS:` banner as the version of [`xbps`](managers/xbps.md), so the `mpm` they build leaves `xbps` out of its pool, which `8.0.0` fixed. The [dependencies](#dependencies) of the current release differ too. If you run Void and use `mpm`, you are welcome to submit the templates under your own name, with yourself in the `maintainer` field. Void [asks that submitters have a history of contributions](https://github.com/void-linux/void-packages/blob/master/CONTRIBUTING.md#package-requirements) to `void-packages`, so working on orphaned packages first is the recommended route.
