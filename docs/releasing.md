# {octicon}`rocket` Releasing

## Release pipeline

The release process is automated via reusable workflows from [`kdeldycke/repomatic`](https://github.com/kdeldycke/repomatic). A push to `main` triggers the `release.yaml` workflow, which produces:

- Python source distributions (`.whl`, `.tar.gz`) uploaded to [PyPI](https://pypi.org/project/meta-package-manager/)
- Nuitka-compiled standalone binaries for Linux, macOS, and Windows (x64 and ARM64) attached to [GitHub Releases](https://github.com/kdeldycke/meta-package-manager/releases)

All release artifacts are signed with [GitHub Artifact Attestations](https://docs.github.com/en/actions/security-guides/using-artifact-attestations-to-establish-provenance-for-builds) providing [SLSA v1 provenance](https://slsa.dev/spec/v1.0/).

The release PR must be merged via "Rebase and merge" (never squash). See the `repomatic-release` skill for the full mechanics.

## Chocolatey

The Chocolatey package definition is maintained in-tree at `packaging/choco/meta-package-manager/`, but is no longer pushed to the [Chocolatey community repository](https://community.chocolatey.org/packages/meta-package-manager) (see [Impact on Chocolatey](binaries.md#impact-on-chocolatey) for the rejection rationale). The automated `chocolatey` job has been removed from `release.yaml`; only the in-tree nuspec remains, so users can [build and install locally](packaging.md#chocolatey) and the `choco-source` job in `tests-install.yaml` keeps the build instructions exercised.

The package directory name must match the nuspec basename: this is enforced by [Chocolatey-AU's `AUPackage`](https://github.com/chocolatey-community/Chocolatey-AU/blob/develop/src/Private/AUPackage.ps1), which derives the nuspec path from `Split-Path -Leaf $pwd`.

## Guix

`meta-package-manager` and its dependencies are [part of GNU Guix](https://packages.guix.gnu.org/packages/meta-package-manager/) upstream, merged via [guix/guix#8047](https://codeberg.org/guix/guix/pulls/8047) on 2026-06-28. No job of this repository prepares a Guix bump: each one is a pull request to [guix/guix](https://codeberg.org/guix/guix), as the [packaging page](packaging.md#guix) describes.

## Nix

`meta-package-manager` and its dependencies are [part of nixpkgs](https://search.nixos.org/packages?channel=unstable&query=meta-package-manager) upstream, merged via [NixOS/nixpkgs#506145](https://github.com/NixOS/nixpkgs/pull/506145) on 2026-12-21. No job of this repository prepares a Nix bump: each one is a pull request to [NixOS/nixpkgs](https://github.com/NixOS/nixpkgs), as the [packaging page](packaging.md#nix) describes.

## Channels refreshed by hand

No job of `release.yaml` bumps a packaging spec: the channels below are refreshed by hand as part of each release. The [packaging page](packaging.md#channels) catalogs their build instructions and upstream submission statuses.

- The Alpine APKBUILD overlay (`packaging/alpine/`) pins the released version and the checksums of its source archives.
- The Chocolatey nuspec (`packaging/choco/`) pins the released version and the checksums of the Windows binaries.
- The openSUSE spec (`packaging/opensuse/`) pins the released version, and its `.changes` file logs it.
- The Ubuntu PPA has no pin: `packaging/ppa/build-source.py` packages the newest tag, and each series is uploaded by hand.
- The MacPorts ports, the AUR package, the Guix package and the nixpkgs packages are bumped in their distributions, by pull request: the [packaging page](packaging.md#packaged-downstream) gives each process. Homebrew and Scoop bump theirs on their own.

## Antivirus false positives on Windows binaries

Moved to the [binaries catalog](binaries.md#antivirus-false-positives-on-windows-binaries), which pairs the engineering background, false-positive playbook, and long-term mitigations with the live per-release detection data.
