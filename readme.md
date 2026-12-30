<p align="center">
  <a href="https://mpm.run">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/kdeldycke/meta-package-manager/main/docs/assets/logo-banner-dark.png">
      <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/kdeldycke/meta-package-manager/main/docs/assets/logo-banner-light.png">
      <img src="https://raw.githubusercontent.com/kdeldycke/meta-package-manager/main/docs/assets/logo-banner-light.png" alt="Meta Package Manager">
    </picture>
  </a>
</p>

[![Last release](https://img.shields.io/pypi/v/meta-package-manager.svg)](https://pypi.org/project/meta-package-manager) [![Python versions](https://img.shields.io/pypi/pyversions/meta-package-manager.svg)](https://pypi.org/project/meta-package-manager) [![Downloads](https://static.pepy.tech/badge/meta_package_manager/month)](https://pepy.tech/projects/meta_package_manager) [![Unittests status](https://img.shields.io/github/actions/workflow/status/kdeldycke/meta-package-manager/tests.yaml?branch=main&label=%F0%9F%94%AC%20Tests)](https://github.com/kdeldycke/meta-package-manager/actions/workflows/tests.yaml?query=branch%3Amain) [![Documentation status](https://img.shields.io/github/actions/workflow/status/kdeldycke/meta-package-manager/docs.yaml?branch=main&label=%F0%9F%93%9A%20Docs)](https://github.com/kdeldycke/meta-package-manager/actions/workflows/docs.yaml?query=branch%3Amain) [![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.6809571.svg)](https://doi.org/10.5281/zenodo.6809571)

**What is Meta Package Manager?**

- snapshots every package on your machine to one file, and restores it on a new one
- provides the `mpm` CLI, a wrapper around all package managers
- `mpm` is like [`yt-dlp`](https://github.com/yt-dlp/yt-dlp), but for package managers instead of videos
- `mpm` solves [XKCD #1654 - *Universal Install Script*](https://xkcd.com/1654/)

## Features

- [Snapshot installed packages](https://mpm.run/cli/cli-parameters/#mpm-dump) to a TOML manifest or a Brewfile, across every manager at once, with `mpm dump packages.toml`: ![Every installed package written to a single TOML manifest](https://raw.githubusercontent.com/kdeldycke/meta-package-manager/main/docs/assets/mpm-dump-cli.svg)
- [Restore that manifest](https://mpm.run/cli/cli-parameters/#mpm-restore) on the next machine with `mpm restore packages.toml`, and get the same set of packages back.
- Inventory and list all [package managers](https://mpm.run/cli/cli-parameters/#mpm-managers) available on the system: ![Package managers detected on the system](https://raw.githubusercontent.com/kdeldycke/meta-package-manager/main/docs/assets/mpm-managers-cli.svg)
- Runs on macOS, Linux, Windows, FreeBSD, NetBSD, OpenBSD, illumos and Solaris, with [standalone executables](#executables) for the first three. On Linux, that includes [Omarchy](https://mpm.run/cli/distributions/#omarchy), and the distributions for Apple Silicon Macs: [Asahi Linux](https://mpm.run/cli/distributions/#asahi-linux), [Aurora Silicon](https://mpm.run/cli/distributions/#aurora-silicon) and [Gravity Linux](https://mpm.run/cli/distributions/#gravity-linux).
- [List installed packages](https://mpm.run/cli/cli-parameters/#mpm-installed): ![Every package installed on the system](https://raw.githubusercontent.com/kdeldycke/meta-package-manager/main/docs/assets/mpm-installed-cli.svg)
- [List duplicate installed packages](https://mpm.run/cli/duplicates/).
- [Search for packages](https://mpm.run/cli/cli-parameters/#mpm-search).
- [Install a package](https://mpm.run/cli/cli-parameters/#mpm-install).
- [Remove a package](https://mpm.run/cli/cli-parameters/#mpm-remove).
- [List outdated packages](https://mpm.run/cli/cli-parameters/#mpm-outdated), with the differing part of each version picked out in color, so a patch bump reads apart from a major one at a glance: ![Packages an upgrade is available for](https://raw.githubusercontent.com/kdeldycke/meta-package-manager/main/docs/assets/mpm-outdated-cli.svg)
- [List orphaned packages](https://mpm.run/cli/cli-parameters/#mpm-orphans).
- [Sync local package infos](https://mpm.run/cli/cli-parameters/#mpm-sync).
- [Diagnose the health of package managers](https://mpm.run/cli/cli-parameters/#mpm-doctor).
- [Upgrade all outdated packages](https://mpm.run/cli/cli-parameters/#mpm-upgrade) from every manager at once, the primary use case of `mpm` and the main reason I built it, since [70% of vulnerabilities lie in outdated libraries](https://developers.slashdot.org/story/20/05/23/2330244/open-source-security-report-finds-library-induced-flaws-in-70-of-applications). A manager that fails is marked `✘` and named in a closing summary, while the others carry on: ![Every manager upgraded, in one command](https://raw.githubusercontent.com/kdeldycke/meta-package-manager/main/docs/assets/mpm-upgrade-cli.svg)
- Get a [report of what each command changed](https://mpm.run/cli/augmentations/#a-report-of-what-each-command-changed) at the end of `install`, `remove`, `upgrade`, `restore` and `cleanup --orphans`: every package upgraded, downgraded, installed, removed, held back by the cooldown or an unanswered password prompt, or still outdated, with its versions, and each version that stays installed beside one the command added or removed.
- [Mitigate supply-chain attacks](https://mpm.run/cli/cooldown/) with a release-age cooldown that refuses any version published more recently than a threshold. A manager that cannot enforce the window is skipped, rather than run unguarded: ![Upgrading under a release-age cooldown](https://raw.githubusercontent.com/kdeldycke/meta-package-manager/main/docs/assets/mpm-upgrade-cooldown-cli.svg)
- [Software Bill of Materials](https://mpm.run/cli/cli-parameters/#mpm-sbom): export installed packages to [SPDX](https://spdx.dev) and [CycloneDX](https://cyclonedx.org) SBOM files.
- Pin-point commands to a [subset of package managers](https://mpm.run/cli/configuration/#selecting-managers) (include/exclude selectors).
- Support plain, versioned and [purl](https://github.com/package-url/purl-spec) package specifiers.
- Export output to [JSON or user-friendly tables](https://mpm.run/cli/cli-parameters/#mpm).
- [Shell auto-completion](https://mpm.run/cli/install/) for Bash, Zsh and Fish.
- A [SwiftBar/Xbar plugin](https://mpm.run/app/bar-plugin/) in the macOS menu bar, and a [GNOME Shell extension](https://mpm.run/app/gnome-shell/) on Linux: both list the outdated packages of every manager on the system, and upgrade them from the menu.
- Because `mpm` tries to wrap all other package managers, it became another pathological case of [XKCD #927: Standards](https://xkcd.com/927/)

## Supported package managers

One CLI to rule them all.

`mpm` [runs them concurrently](https://mpm.run/cli/concurrency/) unless they share the same backend.

<!-- mirror-src
from meta_package_manager._docs import manager_roster

print(manager_roster())
-->

[`am`](https://mpm.run/cli/managers/am/) · [`antidote`](https://mpm.run/cli/managers/antidote/) · [`antigen`](https://mpm.run/cli/managers/antigen/) · [`antigravity-cli-plugins`](https://mpm.run/cli/managers/antigravity-cli-plugins/) · [`apk`](https://mpm.run/cli/managers/apk/) · [`apm`](https://mpm.run/cli/managers/apm/) · [`app-manager`](https://mpm.run/cli/managers/app-manager/) · [`apt`](https://mpm.run/cli/managers/apt/) · [`apt-cyg`](https://mpm.run/cli/managers/apt-cyg/) · [`apt-mint`](https://mpm.run/cli/managers/apt-mint/) · [`aptitude`](https://mpm.run/cli/managers/aptitude/) · [`asdf`](https://mpm.run/cli/managers/asdf/) · [`aura`](https://mpm.run/cli/managers/aura/) · [`basalt`](https://mpm.run/cli/managers/basalt/) · [`bin`](https://mpm.run/cli/managers/bin/) · [`bob`](https://mpm.run/cli/managers/bob/) · [`bpkg`](https://mpm.run/cli/managers/bpkg/) · [`brew`](https://mpm.run/cli/managers/brew/) · [`bun`](https://mpm.run/cli/managers/bun/) · [`cards`](https://mpm.run/cli/managers/cards/) · [`cargo`](https://mpm.run/cli/managers/cargo/) · [`cask`](https://mpm.run/cli/managers/cask/) · [`cave`](https://mpm.run/cli/managers/cave/) · [`choco`](https://mpm.run/cli/managers/choco/) · [`choosenim`](https://mpm.run/cli/managers/choosenim/) · [`chromebrew`](https://mpm.run/cli/managers/chromebrew/) · [`claude-code-plugins`](https://mpm.run/cli/managers/claude-code-plugins/) · [`clib`](https://mpm.run/cli/managers/clib/) · [`composer`](https://mpm.run/cli/managers/composer/) · [`conda`](https://mpm.run/cli/managers/conda/) · [`cpan`](https://mpm.run/cli/managers/cpan/) · [`cran`](https://mpm.run/cli/managers/cran/) · [`deb-get`](https://mpm.run/cli/managers/deb-get/) · [`dkp-pacman`](https://mpm.run/cli/managers/dkp-pacman/) · [`dnf`](https://mpm.run/cli/managers/dnf/) · [`dnf5`](https://mpm.run/cli/managers/dnf5/) · [`dotnet`](https://mpm.run/cli/managers/dotnet/) · [`elan`](https://mpm.run/cli/managers/elan/) · [`emacs`](https://mpm.run/cli/managers/emacs/) · [`emerge`](https://mpm.run/cli/managers/emerge/) · [`eopkg`](https://mpm.run/cli/managers/eopkg/) · [`fink`](https://mpm.run/cli/managers/fink/) · [`fisher`](https://mpm.run/cli/managers/fisher/) · [`flatpak`](https://mpm.run/cli/managers/flatpak/) · [`fwupd`](https://mpm.run/cli/managers/fwupd/) · [`gcloud`](https://mpm.run/cli/managers/gcloud/) · [`gem`](https://mpm.run/cli/managers/gem/) · [`getnf`](https://mpm.run/cli/managers/getnf/) · [`gext`](https://mpm.run/cli/managers/gext/) · [`gh-ext`](https://mpm.run/cli/managers/gh-ext/) · [`ghcup`](https://mpm.run/cli/managers/ghcup/) · [`go`](https://mpm.run/cli/managers/go/) · [`guix`](https://mpm.run/cli/managers/guix/) · [`gup`](https://mpm.run/cli/managers/gup/) · [`haxelib`](https://mpm.run/cli/managers/haxelib/) · [`hyprpm`](https://mpm.run/cli/managers/hyprpm/) · [`ips`](https://mpm.run/cli/managers/ips/) · [`jpm`](https://mpm.run/cli/managers/jpm/) · [`julia`](https://mpm.run/cli/managers/julia/) · [`juliaup`](https://mpm.run/cli/managers/juliaup/) · [`krew`](https://mpm.run/cli/managers/krew/) · [`lazy`](https://mpm.run/cli/managers/lazy/) · [`luarocks`](https://mpm.run/cli/managers/luarocks/) · [`lure`](https://mpm.run/cli/managers/lure/) · [`macports`](https://mpm.run/cli/managers/macports/) · [`mamba`](https://mpm.run/cli/managers/mamba/) · [`mas`](https://mpm.run/cli/managers/mas/) · [`mason`](https://mpm.run/cli/managers/mason/) · [`micro`](https://mpm.run/cli/managers/micro/) · [`microdnf`](https://mpm.run/cli/managers/microdnf/) · [`micromamba`](https://mpm.run/cli/managers/micromamba/) · [`miktex`](https://mpm.run/cli/managers/miktex/) · [`mise`](https://mpm.run/cli/managers/mise/) · [`nala`](https://mpm.run/cli/managers/nala/) · [`nimble`](https://mpm.run/cli/managers/nimble/) · [`nix`](https://mpm.run/cli/managers/nix/) · [`npm`](https://mpm.run/cli/managers/npm/) · [`octave`](https://mpm.run/cli/managers/octave/) · [`oh-my-fish`](https://mpm.run/cli/managers/oh-my-fish/) · [`ollama`](https://mpm.run/cli/managers/ollama/) · [`oma`](https://mpm.run/cli/managers/oma/) · [`omarchy-plugins`](https://mpm.run/cli/managers/omarchy-plugins/) · [`opam`](https://mpm.run/cli/managers/opam/) · [`opkg`](https://mpm.run/cli/managers/opkg/) · [`pacaur`](https://mpm.run/cli/managers/pacaur/) · [`pacman`](https://mpm.run/cli/managers/pacman/) · [`pacstall`](https://mpm.run/cli/managers/pacstall/) · [`pamac`](https://mpm.run/cli/managers/pamac/) · [`paru`](https://mpm.run/cli/managers/paru/) · [`pear`](https://mpm.run/cli/managers/pear/) · [`pearl`](https://mpm.run/cli/managers/pearl/) · [`pi`](https://mpm.run/cli/managers/pi/) · [`pikaur`](https://mpm.run/cli/managers/pikaur/) · [`pip`](https://mpm.run/cli/managers/pip/) · [`pipx`](https://mpm.run/cli/managers/pipx/) · [`pipxu`](https://mpm.run/cli/managers/pipxu/) · [`pixi`](https://mpm.run/cli/managers/pixi/) · [`pkcon`](https://mpm.run/cli/managers/pkcon/) · [`pkg`](https://mpm.run/cli/managers/pkg/) · [`pkg-tools`](https://mpm.run/cli/managers/pkg-tools/) · [`pkgin`](https://mpm.run/cli/managers/pkgin/) · [`pkgit`](https://mpm.run/cli/managers/pkgit/) · [`pkgm`](https://mpm.run/cli/managers/pkgm/) · [`pkgman`](https://mpm.run/cli/managers/pkgman/) · [`platformio-core`](https://mpm.run/cli/managers/platformio-core/) · [`pmerge`](https://mpm.run/cli/managers/pmerge/) · [`pnpm`](https://mpm.run/cli/managers/pnpm/) · [`ports`](https://mpm.run/cli/managers/ports/) · [`protonplus`](https://mpm.run/cli/managers/protonplus/) · [`prt-get`](https://mpm.run/cli/managers/prt-get/) · [`pwsh-gallery`](https://mpm.run/cli/managers/pwsh-gallery/) · [`pyenv`](https://mpm.run/cli/managers/pyenv/) · [`raco`](https://mpm.run/cli/managers/raco/) · [`roswell`](https://mpm.run/cli/managers/roswell/) · [`rpm-ostree`](https://mpm.run/cli/managers/rpm-ostree/) · [`rustup`](https://mpm.run/cli/managers/rustup/) · [`scoop`](https://mpm.run/cli/managers/scoop/) · [`sdkman`](https://mpm.run/cli/managers/sdkman/) · [`sfsu`](https://mpm.run/cli/managers/sfsu/) · [`sheldon`](https://mpm.run/cli/managers/sheldon/) · [`shelly`](https://mpm.run/cli/managers/shelly/) · [`skills`](https://mpm.run/cli/managers/skills/) · [`slackpkg`](https://mpm.run/cli/managers/slackpkg/) · [`slapt-get`](https://mpm.run/cli/managers/slapt-get/) · [`snap`](https://mpm.run/cli/managers/snap/) · [`soar`](https://mpm.run/cli/managers/soar/) · [`sorcery`](https://mpm.run/cli/managers/sorcery/) · [`spack`](https://mpm.run/cli/managers/spack/) · [`steamcmd`](https://mpm.run/cli/managers/steamcmd/) · [`stew`](https://mpm.run/cli/managers/stew/) · [`sun-tools`](https://mpm.run/cli/managers/sun-tools/) · [`swupd`](https://mpm.run/cli/managers/swupd/) · [`tazpkg`](https://mpm.run/cli/managers/tazpkg/) · [`tlmgr`](https://mpm.run/cli/managers/tlmgr/) · [`topgrade`](https://mpm.run/cli/managers/topgrade/) · [`trizen`](https://mpm.run/cli/managers/trizen/) · [`upkg`](https://mpm.run/cli/managers/upkg/) · [`urpmi`](https://mpm.run/cli/managers/urpmi/) · [`uv`](https://mpm.run/cli/managers/uv/) · [`uvx`](https://mpm.run/cli/managers/uvx/) · [`vagrant`](https://mpm.run/cli/managers/vagrant/) · [`vcpkg`](https://mpm.run/cli/managers/vcpkg/) · [`vim-pack`](https://mpm.run/cli/managers/vim-pack/) · [`volta`](https://mpm.run/cli/managers/volta/) · [`vscode`](https://mpm.run/cli/managers/vscode/) · [`vscodium`](https://mpm.run/cli/managers/vscodium/) · [`whalebrew`](https://mpm.run/cli/managers/whalebrew/) · [`winget`](https://mpm.run/cli/managers/winget/) · [`xbps`](https://mpm.run/cli/managers/xbps/) · [`xcodes`](https://mpm.run/cli/managers/xcodes/) · [`yarn`](https://mpm.run/cli/managers/yarn/) · [`yarn-berry`](https://mpm.run/cli/managers/yarn-berry/) · [`yay`](https://mpm.run/cli/managers/yay/) · [`yazi`](https://mpm.run/cli/managers/yazi/) · [`yum`](https://mpm.run/cli/managers/yum/) · [`zef`](https://mpm.run/cli/managers/zef/) · [`zerobrew`](https://mpm.run/cli/managers/zerobrew/) · [`zeroinstall`](https://mpm.run/cli/managers/zeroinstall/) · [`zim`](https://mpm.run/cli/managers/zim/) · [`zinit`](https://mpm.run/cli/managers/zinit/) · [`zplug`](https://mpm.run/cli/managers/zplug/) · [`zvm`](https://mpm.run/cli/managers/zvm/) · [`zypper`](https://mpm.run/cli/managers/zypper/)

<!-- mirror-src-end -->

`mpm` also reuses [`topgrade`](https://mpm.run/cli/managers/topgrade/) when present on the system to extend its `mpm upgrade --all` operation to extra runtimes, shell plugins and OS updaters. Other [unsupported managers](https://mpm.run/cli/unsupported/) are catalogued in the docs.

## Installation

All [installation methods](https://mpm.run/cli/install/) are available in the documentation.

### uv

`mpm` is [distributed on PyPI](https://pypi.org/project/meta-package-manager/), so [`uv`](https://docs.astral.sh/uv/) installs it on Linux, macOS and Windows alike:

```shell-session
$ uv tool install meta-package-manager
```

To try `mpm` without installing anything, run `uvx meta-package-manager` instead.

### Homebrew

`mpm` is part of the official [Homebrew](https://brew.sh) default tap, bottled for macOS and [Linux](https://docs.brew.sh/Homebrew-on-Linux), so you can install it with:

```shell-session
$ brew install meta-package-manager
```

### MacPorts

`mpm` is also [available on MacPorts](https://ports.macports.org/port/meta-package-manager/):

```shell-session
$ sudo port install meta-package-manager
```

### Scoop

`mpm` is available in the `main` repository of [Scoop](https://scoop.sh), so on Windows you just need to:

```pwsh-session
> scoop install main/meta-package-manager
```

### Executables

Standalone binaries of `mpm` latest version are available as direct downloads for several platforms and architectures:

| Platform    | `arm64`                                                                                                                                                                | `x86_64`                                                                                                                                                           |
| ----------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Linux**   | [Download `meta-package-manager-linux-arm64.bin`](https://github.com/kdeldycke/meta-package-manager/releases/latest/download/meta-package-manager-linux-arm64.bin)     | [Download `meta-package-manager-linux-x64.bin`](https://github.com/kdeldycke/meta-package-manager/releases/latest/download/meta-package-manager-linux-x64.bin)     |
| **macOS**   | [Download `meta-package-manager-macos-arm64.bin`](https://github.com/kdeldycke/meta-package-manager/releases/latest/download/meta-package-manager-macos-arm64.bin)     | [Download `meta-package-manager-macos-x64.bin`](https://github.com/kdeldycke/meta-package-manager/releases/latest/download/meta-package-manager-macos-x64.bin)     |
| **Windows** | [Download `meta-package-manager-windows-arm64.exe`](https://github.com/kdeldycke/meta-package-manager/releases/latest/download/meta-package-manager-windows-arm64.exe) | [Download `meta-package-manager-windows-x64.exe`](https://github.com/kdeldycke/meta-package-manager/releases/latest/download/meta-package-manager-windows-x64.exe) |

Useful for CI/CD pipelines running on minimal images, or old platforms where dependency management is painful.

## Used in

Check these projects to get real-life examples of `mpm` usage:

- ![GitHub stars](https://img.shields.io/github/stars/kdeldycke/dotfiles?label=%E2%AD%90&style=flat-square) [Dotfiles](https://github.com/kdeldycke/dotfiles) - macOS dotfiles for Python developers, using `mpm` to manage system packages.

Feel free to send a PR to add your project in this list if you are relying on `mpm` in any way.

## Usage

Other subcommands and options are documented in:

- the [detailed help screens](https://mpm.run/cli/cli-parameters/)
- the [manager augmentations](https://mpm.run/cli/augmentations/) where you’ll find inspiration on how to leverage `mpm` power
