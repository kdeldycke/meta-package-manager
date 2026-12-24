# {octicon}`device-desktop` Linux distributions

`mpm` runs the package managers it finds on a system, whatever the distribution. The distributions below have no package manager of their own: each one adds its packages to the repositories of a manager that `mpm` wraps, so `mpm` lists and upgrades these packages with all the others. [`extra-platforms`](https://github.com/kdeldycke/extra-platforms) detects each distribution.

## [Omarchy](https://omarchy.org)

Omarchy is a distribution based on Arch Linux. Its package commands call [`pacman`](managers/pacman.md) and [`yay`](managers/yay.md): `omarchy pkg add` runs `pacman -S`, `omarchy pkg aur add` runs `yay -S` and `omarchy pkg remove` runs `pacman -Rns` ([`bin/`](https://github.com/omacom/omarchy/tree/9ec99e7cf242257cd198cac4bc0f0a96118ecec4/bin)). `extra-platforms` detects it as `omarchy` from `15.0.0`.

Install `mpm` from the AUR, with the `yay` that Omarchy ships:

```{code-block} shell-session
$ yay -S meta-package-manager
```

`mpm outdated` lists the pending upgrades of every manager. For [`pacman`](managers/pacman.md), it runs `checkupdates`, as the update check of Omarchy does ([`omarchy-update-available`](https://github.com/omacom/omarchy/blob/8e36e816fd4209629379f03c0d7573a4ef1dc061/bin/omarchy-update-available#L42)), so the list is current without a refresh of the sync databases. `omarchy update` upgrades the system packages, runs the `post-update` hook, then upgrades the `mise` tools and the AUR packages ([`omarchy-update`](https://github.com/omacom/omarchy/blob/b138f8af841b95330e81515f4c502400e6f8df40/bin/omarchy-update#L226-L268)). To upgrade the packages of all the other managers in the same run, add `mpm` to that hook:

```{code-block} shell-session
$ mkdir -p ~/.config/omarchy/hooks/post-update.d
$ echo 'mpm --no-pacman --no-yay --no-mise --no-topgrade upgrade --all' > ~/.config/omarchy/hooks/post-update.d/mpm
```

Omarchy runs each file of that folder with `bash`, except the `*.sample` files. A failed hook does not stop the update ([`omarchy-hook`](https://github.com/omacom/omarchy/blob/b138f8af841b95330e81515f4c502400e6f8df40/bin/omarchy-hook#L34-L40)).

`omarchy update` leaves the plugins of the Omarchy shell alone, which are git checkouts in `~/.config/omarchy/plugins`. [`omarchy-plugins`](managers/omarchy-plugins.md) upgrades them, so the hook upgrades them too.

The hook line deselects four managers:

- `pacman`, `yay` and `mise`, because `omarchy update` upgrades their packages itself.
- [`topgrade`](managers/topgrade.md), because `topgrade` `17.16.0` and later runs `omarchy update` as its [system step](https://github.com/topgrade-rs/topgrade/blob/c26ade9af3e66db699af09a3c479c3b4387d6722/src/steps/os/linux.rs#L329-L336): from inside the hook, it would start `omarchy update` again.

From Omarchy `4.0.0`, an update guard aborts each full upgrade of `pacman` that `omarchy update` did not start. So `mpm upgrade --all` skips [`pacman`](managers/pacman.md) and its AUR helpers there. [`yay`](managers/yay.md) is the exception: it upgrades the AUR packages alone.

Wikipedia: [Omarchy](https://en.wikipedia.org/wiki/Omarchy).

## [Asahi Linux](https://asahilinux.org)

Asahi Linux brings Linux to Apple Silicon Macs. On Fedora Asahi Remix, its flagship distribution, the [`asahi-repos`](https://forge.fedoraproject.org/asahi/asahi-repos/src/commit/5f63813fc4c1b73368b126dce9ee579ef243eb25) package adds the Copr repositories of the `@asahi` group, like its kernel, Mesa and U-Boot builds, for [`dnf5`](managers/dnf5.md) to read. `extra-platforms` detects Fedora Asahi Remix as `fedora` from `15.0.1`.

Install `mpm` with the `uv` that Fedora packages:

```{code-block} shell-session
$ sudo dnf install uv
$ uv tool install meta-package-manager
```

Three of its tools install one fixed thing each, and take no package argument, so `mpm` does not run them:

- `update-m1n1` copies the bootloader that a package installed to the EFI partition ([`update-m1n1`](https://github.com/AsahiLinux/asahi-scripts/blob/11a9b757c164051f7fa2e0895b660b74541c3c43/update-m1n1#L16-L19)).
- `asahi-fwupdate` unpacks the firmware archive that the installer collected from macOS ([`asahi-fwupdate`](https://github.com/AsahiLinux/asahi-scripts/blob/11a9b757c164051f7fa2e0895b660b74541c3c43/asahi-fwupdate#L25-L44)).
- `widevine-installer` downloads and installs Google's Widevine CDM ([`widevine-installer`](https://github.com/AsahiLinux/widevine-installer/blob/eab8c668ad3f9db27a444ee1f94b82d8f3ab5336/widevine-installer#L41-L48)).

Wikipedia: [Asahi Linux](https://en.wikipedia.org/wiki/Asahi_Linux).

## [Aurora Silicon](https://aurorasilicon.org)

Aurora Silicon brings Linux to Apple Silicon Macs. Its macOS app installs Arch Linux ARM, Debian, Fedora or NixOS, and points the manager of that system to the packages of the project ([update overview](https://github.com/aurora-silicon/aurora-distributions/blob/28799213b32fd9b2d011b3cca32a464bb0ab2005/docs/updates.md#L54-L56)):

- On Arch Linux ARM, an `[aurora]` repository in `/etc/pacman.conf`, for [`pacman`](managers/pacman.md).
- On Debian, an `aurora.sources` file in `/etc/apt/sources.list.d/`, for [`apt`](managers/apt.md).
- On Fedora, an `aurora.repo` file in `/etc/yum.repos.d/`, for [`dnf5`](managers/dnf5.md).
- On NixOS, a binary cache. Its `aurora-update` command takes no package: it runs `nix flake update` on the `aurora` input, then `nixos-rebuild switch` on the whole system ([`aurora-update.py`](https://github.com/aurora-silicon/nixos-aurora/blob/1f66ec885b85812962bb874e2f04994d4ec2f088/scripts/aurora-update.py#L202-L293)). That is the verdict of the [Nix configuration front-ends](unsupported.md#nix-configuration-front-ends). [`nix`](managers/nix.md) manages the packages of the user profile.

Each system keeps the `os-release` identity of its base, like the `ID=fedora` of the Fedora one ([`os-release`](https://github.com/aurora-silicon/fedora-aurora/blob/08378dc00fc1a637c969fe4292896c303439a35b/packages/aurora-release/os-release#L3)). So `extra-platforms` detects it as `archarm`, `debian`, `fedora` or `nixos`.

Install `mpm` as on the base system: from the AUR on Arch Linux ARM, with Nix on NixOS, and with uv on Debian and Fedora. The [installation methods](install.md#installation-methods) give each command.

## [Gravity Linux](https://gravitylinux.org)

Gravity Linux is a Fedora remix for Apple Silicon Macs, installed beside macOS. Its release package requires the Fedora repository files ([`gravity-release.spec`](https://github.com/GravityLinux/packages/blob/244ea67627d8c33ea27a69189a87f34ec5b2b237/gravity-release/gravity-release.spec#L182)), and its `gravity-repos` package adds a COPR repository of its own to `/etc/yum.repos.d/` ([`gravity-repos.spec`](https://github.com/GravityLinux/packages/blob/244ea67627d8c33ea27a69189a87f34ec5b2b237/gravity-repos/gravity-repos.spec#L25)). [`dnf5`](managers/dnf5.md), the package manager of its Fedora 44 image ([`config.xml`](https://github.com/GravityLinux/kiwi-descriptions/blob/3279eb72f9ec4f33678fb9bdbc38e404c1a63411/config.xml#L11-L16)), reads both. `extra-platforms` detects it as `gravity` from `15.1.0`.

Install `mpm` with the `uv` that Fedora packages:

```{code-block} shell-session
$ sudo dnf install uv
$ uv tool install meta-package-manager
```
