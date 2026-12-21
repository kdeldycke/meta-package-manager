# {octicon}`circle-slash` Unsupported managers

<!-- This page is the user-facing record, not the reasoning. A section carries the verdict of a tool, the reason
     for it, the Wikipedia articles of the tools it covers and the release that published it, and nothing else.
     The guidelines behind a verdict, and the format of a section, live in the add-manager skill
     (docs/add-new-manager.md): rationale added here belongs there. `unsupported_sections()` of
     meta_package_manager/_docs.py parses this page, and tests/test_docs.py holds its contract. -->

`mpm` wraps [a long list of package managers](managers.md), but not everything that installs software.

Every tool that installs software belongs in one of exactly two places: the [supported list](managers.md), or this page. There is no third state, and absence from both is a gap to be closed rather than a verdict of its own. The goal is total coverage: if it installs software and anyone has heard of it, `mpm` either wraps it or records here why it does not. A blank cell in the [benchmark](benchmark.md) is therefore a to-do, not an answer.

That is a deliberate change of policy. Curating which tools were worth an opinion left readers unable to tell "we looked and declined" apart from "nobody looked", which are very different answers to the only question this page exists to settle.

Two reasons put a tool in the sections below, and the section title carries the verdict:

- ☠️ Its upstream is dead.
- ❌ Or it lacks critical features required by `mpm`.

A third marker rides alongside either of them:

- 🛟 [`topgrade`](managers/topgrade.md) reaches it anyway, so `mpm --topgrade upgrade --all` still upgrades it. `mpm` wraps `topgrade` as the catch-all for tools too thin to earn a manager of their own, which is why most of this page is still upgradable without being wrapped.

One section per tool, except where several share a verdict word for word: those are grouped under the family they belong to, which names its members up front. Each section is an anchor, so a decision can be cited from anywhere in the documentation, the code or an issue: `https://mpm.run/unsupported/#paq`.

```{hint}
None of these verdicts are permanent. Each section closes on the `mpm` release that first published its verdict, so an old one rests on an older reading of the tool. If a tool here looks misjudged, make the case in a [new manager request](https://github.com/kdeldycke/meta-package-manager/issues/new?template=new-package-manager.yml) and the entry will be reassessed.
```

<a name="app-man"></a>

## [`app-man`](https://github.com/ivan-hc/AppMan) ❌ 🛟

The same AppImage manager as [`am`](managers/am.md), which `mpm` wraps, under a second name. Its repository carries no implementation at all, only a stub that replaces its own contents with AM's and re-executes it: "*Since version 5, "AppMan" and "AM" have been meged to share the same code*". The script then reads the path it was invoked through to decide whether to install system-wide or under the user's home, which is the entire difference between the two. Wrapping it would also double-count, since `am -fi` already lists AppMan's applications in a table of their own.

Declined in {mpm-release}`8.0.0`.

<a name="apt-rpm"></a>

## [`apt-rpm`](https://web.archive.org/web/20071230212545/http://apt-rpm.org/) ☠️

APT ported onto RPM, and its last release is `0.5.15lorg3.2` from 2006-06-22. Its original maintainer had stepped away a year before that, announcing in March 2005 "that he would not continue developing it and that he would instead focus on Smart Package Manager, which was planned as a successor to APT-RPM". That successor is on this page too, as [`smart`](#smart), and it is retired as well.

Wikipedia: [APT-RPM](https://en.wikipedia.org/wiki/APT-RPM).

Declined in {mpm-release}`8.0.0`.

<a name="ares-install"></a>

## [`ares-install`](https://github.com/webos-tools/cli) ❌

The app installer of LG's webOS command line, `@webos-tools/cli`, also shipped by [webosbrew/ares-cli-rs](https://github.com/webosbrew/ares-cli-rs), a Rust rewrite of `@webosose/ares-cli`. It lists, installs and removes apps, but on a webOS device rather than on the machine: each call opens an SSH session to a device from its list, picked with `--device`. That is the [`fdroidcl`](#fdroidcl) verdict, with a TV in place of a phone. It reaches no registry either, as it installs an `.ipk` file the user already has. The store that runs on the TV itself is declined as [`webos-homebrew-channel`](#webos-homebrew-channel).

Declined in {mpm-release}`8.3.1`.

<a name="asahi-linux"></a>

## [`asahi-linux`](https://asahilinux.org) ❌

Brings Linux to Apple Silicon Macs. Its installer, run from macOS with `curl https://alx.sh | sh`, downloads "*an image of the distribution to install*" and writes it to disk ([`README.md`](https://github.com/AsahiLinux/asahi-installer/blob/0259acb983e77b1499629c62f96cc690fb8aa9cd/README.md#L5-L6)). On Fedora Asahi Remix, its flagship distribution, the [`asahi-repos`](https://forge.fedoraproject.org/asahi/asahi-repos/src/commit/5f63813fc4c1b73368b126dce9ee579ef243eb25) package adds the Copr repositories of the `@asahi` group, like its kernel, Mesa and U-Boot builds, for [`dnf5`](managers/dnf5.md) to read. Its [distribution guidelines](https://github.com/AsahiLinux/docs/blob/91f1406b16b0cd0d2ff9c08d9f3cabc041b33e47/docs/alt/policy.md#L52-L57) ask any other distribution that wants a listing in its documentation to carry the same packages in its own repositories. That is the [`omarchy`](#omarchy) verdict, which [`aurora-silicon`](#aurora-silicon), built on Asahi Linux, shares.

Three of its tools install one fixed thing each, and take no package argument:

- `update-m1n1` copies the bootloader that a package installed to the EFI partition ([`update-m1n1`](https://github.com/AsahiLinux/asahi-scripts/blob/11a9b757c164051f7fa2e0895b660b74541c3c43/update-m1n1#L16-L19)).
- `asahi-fwupdate` unpacks the firmware archive that the installer collected from macOS ([`asahi-fwupdate`](https://github.com/AsahiLinux/asahi-scripts/blob/11a9b757c164051f7fa2e0895b660b74541c3c43/asahi-fwupdate#L25-L44)).
- `widevine-installer` downloads and installs Google's Widevine CDM ([`widevine-installer`](https://github.com/AsahiLinux/widevine-installer/blob/eab8c668ad3f9db27a444ee1f94b82d8f3ab5336/widevine-installer#L41-L48)).

Wikipedia: [Asahi Linux](https://en.wikipedia.org/wiki/Asahi_Linux).

Declined in {mpm-release}`8.4.0`.

<a name="aurora-silicon"></a>

## [`aurora-silicon`](https://aurorasilicon.org) ❌

Brings Linux to Apple Silicon Macs. Its macOS app installs a whole Arch Linux ARM, Fedora or NixOS system. On the first two, the project's packages come from a repository that the distribution's own manager reads, as its [update overview](https://github.com/aurora-silicon/aurora-distributions/blob/eaa2ad556ef6506154fb1da3bbd7a54e798b5d48/docs/updates.md#L47-L53) shows: an `[aurora]` repository in `/etc/pacman.conf` for [`pacman`](managers/pacman.md), and an `aurora.repo` file in `/etc/yum.repos.d/` for [`dnf5`](managers/dnf5.md). That is the [`omarchy`](#omarchy) verdict: a manager that `mpm` already wraps reaches each of these packages.

On NixOS, the update command `aurora-update` takes no package. It runs `nix flake update` on the `aurora` input, then `nixos-rebuild switch` on the whole system ([`aurora-update.py`](https://github.com/aurora-silicon/nixos-aurora/blob/1f66ec885b85812962bb874e2f04994d4ec2f088/scripts/aurora-update.py#L202-L293)). That is the verdict of the [Nix configuration front-ends](#nix-configuration-front-ends).

Declined in {mpm-release}`8.4.0`.

<a name="auto-cpufreq"></a>

## [`auto-cpufreq`](https://github.com/AdnanHodzic/auto-cpufreq) ❌ 🛟

A CPU speed and power optimizer for Linux, running as a daemon that switches governors and turbo boost according to load and battery state. `topgrade` updates it in place, which is what puts it in the benchmark, but it installs nothing and owns nothing installable: what it manages is a kernel tuning policy, which has no name, no version and no catalog to draw from.

Declined in {mpm-release}`8.0.0`.

<a name="autopackage"></a>

## [`autopackage`](https://web.archive.org/web/20090215003815/http://autopackage.org/) ☠️

Cross-distribution installer for Linux binaries, and there is nothing left to drive. Its last stable release is `1.4.2` from 2009-05-24, and in August 2010 "Listaller and Autopackage announced that the projects will merge", a successor that no longer ships either. Its own site survives through the Wayback Machine alone.

Wikipedia: [Autopackage](https://en.wikipedia.org/wiki/Autopackage).

Declined in {mpm-release}`8.0.0`.

<a name="basher"></a>

## [`basher`](https://github.com/basherpm/basher) ❌

Package manager for shell scripts, and on the verbs alone the most complete candidate on this page: `list`, `outdated`, `upgrade`, `install` and `uninstall` are all native, so even the staleness read would have needed no synthesis.

It reports no version by any route, which is what settles it. None of the eleven commands it exposes is a `version`, no version constant appears anywhere in its source, and upstream publishes neither tags nor releases, so nothing on disk or in the repository names one. That is [`zgenom`](#zgenom)'s verdict exactly. Nothing on its tracker asks for a version either, so this rests on the observed behaviour rather than on an upstream position, and a release scheme would reopen it.

Declined in {mpm-release}`8.0.0`.

<a name="bootc"></a>

## [`bootc`](https://bootc.dev) ❌ 🛟

Updates an operating system that boots from a container image, which its repository sums up as "*Boot and upgrade via container images*". That is the [`macos`](#macos) verdict: an operating system updater is outside the domain of `mpm`. Its verbs act on the whole image, like `upgrade`, `switch`, `rollback` and `status`, and no verb manages a package inside it. [`topgrade`](managers/topgrade.md) runs `bootc upgrade` on any Linux host where the binary is present and `bootc = true` is set under `[linux]` ([`linux.rs`](https://github.com/topgrade-rs/topgrade/blob/v17.17.0/src/steps/os/linux.rs#L29-L39)).

Declined in {mpm-release}`8.4.0`.

<a name="bpm"></a>

## [`bpm`](https://github.com/bpm-rocks/bpm) ☠️

Bash package manager, abandoned: 28 commits in all and nothing since 2021-07-25. Little would have been left to wrap in any case, its whole verb surface being `install` and `run`, with no listing, no removal and no upgrade, and its readme conceding it carries no versioning at all, which it blames on Bash having no namespacing.

Declined in {mpm-release}`8.0.0`.

<a name="canopy"></a>

## [`canopy`](https://docs.enthought.com/canopy/) ☠️

Enthought's scientific Python distribution and the package manager inside it. Its newest release note is "Release notes for Canopy 2.1.9 (23 April 2018)", and the documentation index publishes nothing past that `2.1` line. Eight years without a release is well past the silence the stability policy reads as abandonment.

Declined in {mpm-release}`8.0.0`.

<a name="certbot"></a>

## [`certbot`](https://certbot.eff.org) ❌ 🛟

The EFF's ACME client, obtaining and renewing TLS certificates. `topgrade` runs `certbot renew` beside its package steps, which is what lands it in this table, but a certificate is not a package: it is issued against a domain the host proves it controls, expires on a schedule of its own, and comes from no catalog anyone can enumerate. Nothing here can be listed, searched, installed by name or removed.

Wikipedia: [Certbot](https://en.wikipedia.org/wiki/Certbot).

Declined in {mpm-release}`8.0.0`.

<a name="cinnamon-spices"></a>

## [`cinnamon-spices`](https://cinnamon-spices.linuxmint.com) ❌ 🛟

What [`topgrade`](managers/topgrade.md) drives here is `cinnamon-spice-updater --update-all`, and that script's own `argparse` block is the whole surface: `--update-all`, `--update <spice-type>`, `--list-simple <spice-type>` and `--list-json <spice-type>`, where a spice-type is one of `applet`, `desklet`, `extension` or `theme`.

Nothing there is a package operation. There is no install and no removal, both of which happen in Cinnamon's own settings UI. The two listings are not an inventory either: `--list-simple` is documented as a "*Simple list of UUIDs (or theme names) with available updates*" and both call `get_updates_of_type`, so they report what is *stale* rather than what is present, which leaves `mpm` no way to enumerate the machine. And the one mutating option takes a *type*, never a spice, so no individual applet can be updated by name. No `--version` is declared either, which disqualifies it a second time over. The [`zr`](#zr) reading.

Declined in {mpm-release}`8.0.0`.

<a name="container-runtimes"></a>

## Container runtimes ❌ 🛟

[`colima`](https://colima.run), [`containers`](https://github.com/containers/podman), [`distrobox`](https://distrobox.it), [`docker`](https://www.docker.com), [`podman`](https://podman.io), [`toolbx`](https://containertoolbx.org) and [`waydroid`](https://waydro.id).

Manage containers and the systems running inside them, not packages. An image is a filesystem bundle addressed by tag or digest rather than a versioned package, and pulling a newer tag is not an upgrade `mpm` can reason about. What runs inside a container is another system's own inventory, out of reach of the host's package managers, so neither the runtime nor its guest can be listed, searched, installed by name or removed from here. `waydroid` is the plainest case of that second half: it runs a whole Android system in a container and installs no packages of its own.

Wikipedia: [Docker](https://en.wikipedia.org/wiki/Docker_(software)), [Podman](https://en.wikipedia.org/wiki/Podman), [Distrobox](https://en.wikipedia.org/wiki/Distrobox) and [Waydroid](https://en.wikipedia.org/wiki/Waydroid).

Declined in {mpm-release}`8.0.0`.

<a name="cross-manager-aliases"></a>

## Cross-manager aliases ❌

[`oneget`](https://github.com/OneGet/oneget), [`pkg-termux`](https://github.com/termux/termux-tools), [`upm`](https://github.com/epitron/upm) and [`upt`](https://github.com/sigoden/upt).

None owns a registry: each is a layer over managers `mpm` already wraps directly, translating one CLI vocabulary onto them or brokering transactions out to them, so it reaches no package `mpm` cannot. Each reads as a peer of `mpm` rather than a candidate to wrap.

- `oneget` is Windows' package-manager *manager*: PackageManagement brokers transactions out to providers (NuGet, PowerShellGet, Chocolatey) instead of owning packages itself, so everything it reaches through PowerShellGet `mpm` reaches directly through [`pwsh-gallery`](managers/pwsh-gallery.md). Wrapping it would buy a delegation layer and not one extra package, the shape [`metapac`](#declarative-package-set-managers) is declined for too. Its upstream has stopped moving besides: the readme declares the module "*currently not in development*" and "*no longer accepting any pull requests*", naming AnyPackage and PowerShellGet as the successors.
- `pkg-termux` is Termux's `pkg`, a dispatcher over two managers `mpm` already wraps. Its script branches on `TERMUX_APP_PACKAGE_MANAGER` and forwards every command: under apt, `install` becomes `apt install`, `list-installed` becomes `apt list --installed`, `uninstall` becomes `apt remove`, `files` becomes `dpkg -L` and `search` becomes `apt search`; under pacman the same commands become `pacman -Sy --needed`, `pacman -Q`, `pacman -Rcns`, `pacman -Ql` and `pacman -Sys`. Nothing it accepts reaches a package [`apt`](managers/apt.md) or [`pacman`](managers/pacman.md) cannot. What it adds is a mirror selection and a cache refresh in front of some of those calls, `select_mirror` and `update_apt_cache`, which is convenience rather than a registry. That is the line [`nala`](managers/nala.md) sits on the other side of: nala was wrapped for owning its own vocabulary, downloader and rollback history, where `pkg` forwards its argv unchanged.
- `upm` puts one syntax over apk, apt, guix, opkg, pacman, pkg, pkg_add, pkgin, xbps and yum.
- `upt` translates onto the single OS-level manager it detects, never more than one per invocation. Upstream states the shape in as many words, its maintainer's own account being "*upt is just aliases, nothing more*" ([sigoden/upt#60](https://github.com/sigoden/upt/issues/60#issuecomment-2560419544)). Its upstream has stopped moving besides: the last commit dates from 2024-10-30, and its owner has answered no issue or pull request since 2024-12, which is also why it left the [benchmark](benchmark.md#excluded-projects).

Wikipedia: [OneGet](https://en.wikipedia.org/wiki/OneGet).

Declined in {mpm-release}`8.0.0`.

<a name="cydia"></a>

## [`cydia`](https://cydia.saurik.com) ☠️

Package front-end for jailbroken iOS, described by Wikipedia as "a graphical user interface of APT for iOS". Its last release is `1.1.36` from 2020-06-24 and its store closed on 2018-12-16. Dormancy is not the only objection: the APT it drives runs on a phone rather than on the host, which is the scope that declined [`fdroidcl`](#fdroidcl).

Wikipedia: [Cydia](https://en.wikipedia.org/wiki/Cydia).

Declined in {mpm-release}`8.0.0`.

<a name="data-feed-refreshers"></a>

## Data feed refreshers ❌ 🛟

[`adless`](https://github.com/WIttyJudge/adless), [`maza`](https://github.com/tanrax/maza-ad-blocking), [`pihole`](https://pi-hole.net) and [`tldr`](https://tldr.sh).

Each refreshes a local copy of data fetched from upstream, and that data is not a package: there is nothing to enumerate, version, install or uninstall. `adless` and `maza` rewrite the local hosts file from upstream blocklists. `pihole` is a DNS ad blocker updating its own installation and its blocklists, so it manages a network service and its data rather than packages on the host. `tldr` refreshes a local cache of community-written command summaries, and those pages are documentation.

Contrast the [system database refreshers](#system-database-refreshers), which rebuild from files already on disk.

Wikipedia: [Pi-hole](https://en.wikipedia.org/wiki/Pi-hole) and [TLDR Pages](https://en.wikipedia.org/wiki/TLDR_Pages).

Declined in {mpm-release}`8.0.0`.

<a name="declarative-package-set-managers"></a>

## Declarative package-set managers ❌

[`decman`](https://github.com/kiviktnm/decman) and [`metapac`](https://github.com/ripytide/metapac).

The package set is a file, so there is no per-package verb: every run reconciles the whole declared state, and every backend either one delegates to is wrapped by `mpm` directly.

- `decman` is an Arch system manager with no operation verbs at all, flags only. Its packages come from pacman and its own in-house AUR builder, both already `mpm` territory. It also manages dotfiles, systemd units, users and PGP keys, outside the system scope every `mpm` manager holds to.
- `metapac` delegates to 21 backends, and its per-package `install`/`remove` was removed by design ([ripytide/metapac#197](https://github.com/ripytide/metapac/issues/197)). It is the successor to the archived [`pacdef`](#pacdef), and it is actively maintained.

Declined in {mpm-release}`8.0.0`.

<a name="declaro"></a>

## [`declaro`](https://github.com/mantinhas/declaro) ❌

Snapshots one already-installed manager at a time into an editable package list. No unique registry, no license, and its own multi-manager request has sat unaddressed since December 2025 ([mantinhas/declaro#31](https://github.com/mantinhas/declaro/issues/31)).

Declined in {mpm-release}`8.0.0`.

<a name="dotfiles-and-repository-syncers"></a>

## Dotfiles and repository syncers ❌ 🛟

[`chezmoi`](https://www.chezmoi.io), [`falconf`](https://github.com/GideonBear/falconf), [`git`](https://git-scm.com), [`myrepos`](https://myrepos.branchable.com), [`rcm`](https://github.com/thoughtbot/rcm) and [`yadm`](https://yadm.io).

Synchronize files and Git checkouts, not packages. There is no registry, no package identity and no version: what they track is the user's own content, which is outside the system scope every `mpm` manager holds to.

Wikipedia: [Git](https://en.wikipedia.org/wiki/Git).

Declined in {mpm-release}`8.0.0`.

<a name="dpp"></a>

## [`dpp`](https://github.com/Shougo/dpp.vim) ❌

Vim and Neovim plugin manager, the live successor to [`dein`](#retired-plugin-managers), but drivable only from inside the editor: its work happens in a Deno process ([denops.vim](https://github.com/vim-denops/denops.vim)) that Vim starts, and it documents no headless entry point. It reports no version and ships no binary of its own either, so it fails the same two requirements `dein` does, with nothing left to key the manager on.

Declined in {mpm-release}`8.0.0`.

<a name="easy-install"></a>

## [`easy-install`](https://setuptools.pypa.io/en/latest/deprecated/easy_install.html) ☠️

The package installer of setuptools, run as `easy_install`. setuptools removed the command in `80.0.0`, whose [changelog](https://github.com/pypa/setuptools/blob/3895f9829fc0e51882981773a823a658eb1d1636/NEWS.rst#L376) reads "*Removed support for the easy_install command including the sandbox module.*" Python packages stay reachable through [`pip`](managers/pip.md), [`pipx`](managers/pipx.md) and [`uv`](managers/uv.md).

Declined in {mpm-release}`8.3.0`.

<a name="entropy"></a>

## [`entropy`](https://github.com/Sabayon/entropy) ☠️

Sabayon Linux's own binary package manager, last pushed 2020-09-07. Six years of silence is twice the span the stability policy reads as abandonment, and no fork has picked it up.

Wikipedia: [Entropy (package manager)](https://en.wikipedia.org/wiki/Entropy_(package_manager)).

Declined in {mpm-release}`8.0.0`.

<a name="fdroidcl"></a>

## [`fdroidcl`](https://github.com/mvdan/fdroidcl) ❌

Everything but the target reads like a candidate. The F-Droid repository is a real registry nothing else in the pool reaches, `fdroidcl version` answers `v0.8.1`, and `update`, `search`, `scan`, `install` and `uninstall` are all native. Scope is the whole of the objection, and it is [`helm`](#helm)'s objection pointed at a different remote.

fdroidcl installs nothing onto the machine: it drives another computer's package manager over adb. `scan` shells out to `pm list packages` on each connected device, and `install` pushes an APK to one. The two do not even agree on their target. `scan` iterates over every device plugged in, while `install` calls `oneDevice()` and fails unless `ANDROID_SERIAL` or a single connection settles which one. So the inventory describes a set of guest machines, changes with what is attached, and is empty where nothing is, none of which the system scope every `mpm` manager holds to can express. The line is not that attached hardware is out of bounds, since [`fwupd`](managers/fwupd.md) is wrapped and treats each updatable device as a package: its firmware belongs to this machine's own stack, where an Android phone is a separate computer running its own operating system and its own package manager.

Declined in {mpm-release}`8.0.0`.

<a name="fish-plug"></a>

## [`fish-plug`](https://github.com/kidonng/plug.fish) ❌ 🛟

Fish plugin manager owning no verb that names a plugin, which its own source settles rather than any behaviour that has to be run: the whole tool is three files and, as its readme puts it, "*< 100 lines of code you can actually read and understand*". Plugins are whatever the `$plugins` variable lists in the user's `config.fish`, and installation is a side effect of starting a shell, `conf.d/plugin_load.fish` cloning any entry whose directory is missing. `functions/plugin_update.fish` takes no argument and pulls every entry of that same list; `functions/plugin_uninstall.fish` takes none either, sweeping the directories the list no longer names and asking `"$plugin_name is disabled, uninstall? (y/N)"` for each, so removal cannot be driven with nobody at the keyboard. There is no listing.

It reports no version either, by any route: upstream publishes zero tags and zero releases, carries no version constant, and its documented install clones a branch, so nothing on disk names one. That is [`zgenom`](#zgenom)'s verdict, reached independently. The project renamed itself to `plug.fish` and rewrote at `v3`, which is the version driven here.

Declined in {mpm-release}`8.0.0`.

<a name="fpm"></a>

## [`fpm`](https://github.com/jordansissel/fpm) ❌

Builds packages instead of managing them, which leaves nothing for `mpm` to address. It converts a directory, a gem or a Python distribution into a `.deb`, an `.rpm` or a `.pkg` for some other manager to install, so it owns no inventory, installs nothing on its own and removes nothing. The managers that consume what it produces are wrapped already. Alive and busy, pushed 2026-08-26.

Declined in {mpm-release}`8.0.0`.

<a name="freebsd-update"></a>

## [`freebsd-update`](https://man.freebsd.org/cgi/man.cgi?query=freebsd-update&sektion=8) ❌ 🛟

FreeBSD's binary updater for the base system of a host installed from distribution sets: it fetches, installs and rolls back updates, and upgrades the host to a new release. That is the [`macos`](#macos) verdict: an operating system updater is outside the domain of `mpm`. [`topgrade`](managers/topgrade.md) runs `freebsd-update fetch install` in its system step ([`freebsd.rs`](https://github.com/topgrade-rs/topgrade/blob/v17.17.0/src/steps/os/freebsd.rs#L8-L15)), and `pkg upgrade` for the packages, which [`pkg`](managers/pkg.md) wraps. A host on pkgbase updates its base system as packages instead, which `pkg` already lists: [`pkgbase`](#pkgbase) is the release upgrader for those hosts.

Declined in {mpm-release}`8.4.0`.

<a name="fresh"></a>

## [`fresh`](https://freshshell.com) ❌

Describes itself as "*Bundler for your dot files*": it sources shell configuration (aliases, functions, snippets) out of other people's Git repositories and splices it into the user's own config, then symlinks the result. That is the verdict [`chezmoi`](#dotfiles-and-repository-syncers) and its peers already carry, and it earns a section of its own only because `topgrade` does not reach it, so it cannot sit under a title promising that fallback. Its `search` queries a community wiki rather than a registry, nothing it tracks carries a version of its own, and what it manages is the user's content, outside the system scope every `mpm` manager holds to.

Declined in {mpm-release}`8.0.0`.

<a name="gearlever"></a>

## [`gearlever`](https://gearlever.mijorus.it) ❌ 🛟

Painfully close, and it fails on the version alone. Gear Lever manages the AppImages on a machine and its command line is better shaped than most of this page: `list-installed` enumerates the integrated apps, `list-updates` reports the stale ones, both take a `--json` flag emitting a document with a `schema_version` and per-app `current_version` and `available_version` fields, and `remove`, `update` and `integrate` all act on one app.

None of that is reachable, because nothing reports Gear Lever's own version. Its `Cli.options` table declares `integrate`, `update`, `remove`, `remove-all`, `list-installed`, `list-updates`, `list-update-managers`, `set-update-url`, `set-update-source` and a background fetch, and no version among them. The failure mode is the aggravating part: `Cli.from_options` returns `-1` for an option it does not know, after which `main()` falls through to `GearleverApplication(...).run(sys.argv)`, so a version probe does not fail, it launches the GTK window. That is [`cursor`](#vs-code-forks)'s verdict, where opening a GUI in place of an answer is worse than an error because nothing signals it, layered on [`zgenom`](#zgenom)'s. A `--version` upstream would reopen this immediately.

Declined in {mpm-release}`8.0.0`.

<a name="go-global-update"></a>

## [`go-global-update`](https://github.com/Gelio/go-global-update) ❌ 🛟

Updates the binaries `go install` put on the machine, and that is the whole of it. A bare run upgrades every one, naming binaries upgrades those, and `--dry-run` simulates the same thing; there is no listing, no install and no removal anywhere in its surface. That leaves an upgrade as its only honest operation, which is the [`zr`](#zr) reading, and [`topgrade`](managers/topgrade.md) already reaches it inside the same `Go` step that runs [`gup`](managers/gup.md). Every binary it touches is one `gup` lists, reports stale, removes and upgrades one at a time, so wrapping it would add a second route to a subset of what `gup` already does. Alive but slowing, last pushed 2024-09-13.

Declined in {mpm-release}`8.0.0`.

<a name="gofish"></a>

## [`gofish`](https://github.com/fishworks/gofish) ☠️

Cross-platform package manager modelled on Homebrew, down to a registry of its own: "fish food" recipes hosted at [fishworks/fish-food](https://github.com/fishworks/fish-food). Its readme announces the end in as many words, "*THIS PROJECT IS BEING ARCHIVED*", blaming "*the amount of time and money required to maintain this side project*", and no commit has landed since 2022-03-08. The repository is archived and names no successor.

Declined in {mpm-release}`8.0.0`.

<a name="gopm"></a>

## [`gopm`](https://github.com/gpmgo/gopm) ☠️

Go package manager and build tool, archived on GitHub with a last push of 2019-07-29. Go modules absorbed the job, and the toolchain that resolves them is wrapped as [`go`](managers/go.md).

Declined in {mpm-release}`8.0.0`.

<a name="gravity-linux"></a>

## [`gravity-linux`](https://gravitylinux.org) ❌

A Fedora remix for Apple Silicon Macs, installed beside macOS. Its release package requires the Fedora repository files ([`gravity-release.spec`](https://github.com/GravityLinux/packages/blob/244ea67627d8c33ea27a69189a87f34ec5b2b237/gravity-release/gravity-release.spec#L182)). Its `gravity-repos` package adds a COPR repository of its own to `/etc/yum.repos.d/` ([`gravity-repos.spec`](https://github.com/GravityLinux/packages/blob/244ea67627d8c33ea27a69189a87f34ec5b2b237/gravity-repos/gravity-repos.spec#L25)). [`dnf5`](managers/dnf5.md), the package manager of its Fedora 44 image ([`config.xml`](https://github.com/GravityLinux/kiwi-descriptions/blob/3279eb72f9ec4f33678fb9bdbc38e404c1a63411/config.xml#L11-L16)), reads both. That is the [`omarchy`](#omarchy) verdict: a manager that `mpm` already wraps reaches each of these packages.

Declined in {mpm-release}`8.4.0`.

<a name="helix"></a>

## [`helix`](https://helix-editor.com) ❌ 🛟

Editor whose whole package-adjacent surface is one flag, `-g, --grammar {fetch|build}`, and it takes no package argument: both modes act on every tree-sitter grammar listed in `languages.toml` at once, so there is no install, remove or upgrade of a single grammar to declare. Nothing reports an inventory either. `hx --health languages` prints a capability matrix over the languages helix ships configuration for, three hundred rows of ✓ and ✘ across the language server, debug adapter, formatter, highlight, textobject and indent columns, truncated to the terminal width and carrying no version anywhere; it answers what helix knows about rather than what the host holds. The grammars are not a registry of helix's own, each being a git repository pinned by revision in that same configuration file. That leaves an all-or-nothing refresh as the only real operation, which is exactly what [`topgrade`](managers/topgrade.md) already runs, so `mpm --topgrade upgrade --all` reaches it without `mpm` learning the editor. The [`zr`](#zr) reading. Checked against helix `25.07.1`.

Declined in {mpm-release}`8.0.0`.

<a name="helm"></a>

## [`helm`](https://helm.sh) ❌ 🛟

Everything about Helm reads like a candidate: chart repositories that are real registries, and `list`, `search`, `install`, `upgrade` and `uninstall` all native. Scope is the whole of the objection, and it is decisive.

Helm does not install onto the machine. Installing a chart "*creates a new release object*" inside a Kubernetes cluster, and `helm list` enumerates the releases of whichever cluster the current context points at. That inventory therefore describes a cluster rather than a host, changes with `kubectl config use-context`, and is empty or unreachable where no cluster is configured at all, none of which the system scope every `mpm` manager holds to can express.

The line is not that Kubernetes is out of bounds: [`krew`](managers/krew.md) is wrapped, and installs `kubectl` plugins as binaries under the user's own home. The object is what differs, a local binary against a remote deployment.

Wikipedia: [Helm (package manager)](https://en.wikipedia.org/wiki/Helm_(package_manager)).

Declined in {mpm-release}`8.0.0`.

<a name="hok"></a>

## [`hok`](https://github.com/chawyehsu/hok) ❌

Rust reimplementation of Scoop, working on the same buckets and `~/scoop` tree as [`scoop`](managers/scoop.md) and [`sfsu`](managers/sfsu.md). Its listing disqualifies it. `hok list` predates the `scoop-install.json` and `scoop-manifest.json` names that Scoop `0.6.0` writes, and `0.6.0` is the floor `mpm` requires, so every app Scoop installed or updated since then silently drops out. On a Windows 11 arm64 host it listed 2 of 5 apps and exited `0`, and a copy of the missing app's metadata under the old names brought it back. No upstream issue tracks the rename yet.

Its mutating verbs are no fallback: the author's own checklist in [chawyehsu/hok#15](https://github.com/chawyehsu/hok/issues/15) still leaves archive decompression, shims and PowerShell hosting unfinished before `hok install` and `hok uninstall` can be relied on. The newest release, `0.1.0-beta.7`, dates from 2024-12-10, and the community pull requests opened since then stay open. Reassess once a release reads the `scoop-` names. Checked against hok `0.1.0-beta.7` and Scoop `0.6.0`.

Declined in {mpm-release}`8.1.0`.

<a name="install-release"></a>

## [`install-release`](https://github.com/Rishang/install-release) ❌ 🛟

Installer of single-binary tools from GitHub and GitLab releases, reporting no version of its own, which is the requirement {attr}`~meta_package_manager.manager.PackageManager.fresh` enforces: without one the manager is never considered available. Both executables it ships, `ir` and `install-release`, reject `--version`, `-V`, `-v` and a `version` subcommand alike, all four checked against `0.8.4`, and no request for one has ever been filed upstream. The companion-binary route that rescued [`raco`](managers/raco.md) does not apply either, the two executables being one entry point under two names rather than a versioned sibling. Otherwise well shaped, which is worth recording: `ls`, `get`, `rm`, `upgrade` and `hold` would have mapped cleanly. The [`zgenom`](#zgenom) verdict. Its own scope is narrower than its help suggests, too: every invocation on macOS answers "*Package installation is only supported on Linux*" and lists nothing, where the help advertises "*Linux/MacOS*".

Declined in {mpm-release}`8.0.0`.

<a name="jetbrains-ide-plugins"></a>

## JetBrains IDE plugins ❌ 🛟

[`android-studio`](https://developer.android.com/studio), [`jetbrains-aqua`](https://www.jetbrains.com/aqua/), [`jetbrains-clion`](https://www.jetbrains.com/clion/), [`jetbrains-datagrip`](https://www.jetbrains.com/datagrip/), [`jetbrains-dataspell`](https://www.jetbrains.com/dataspell/), [`jetbrains-gateway`](https://www.jetbrains.com/remote-development/gateway/), [`jetbrains-goland`](https://www.jetbrains.com/go/), [`jetbrains-idea`](https://www.jetbrains.com/idea/), [`jetbrains-mps`](https://www.jetbrains.com/mps/), [`jetbrains-phpstorm`](https://www.jetbrains.com/phpstorm/), [`jetbrains-pycharm`](https://www.jetbrains.com/pycharm/), [`jetbrains-rider`](https://www.jetbrains.com/rider/), [`jetbrains-rubymine`](https://www.jetbrains.com/ruby/), [`jetbrains-rustrover`](https://www.jetbrains.com/rust/) and [`jetbrains-webstorm`](https://www.jetbrains.com/webstorm/).

Plugins are driven through an **undocumented** `update` subcommand of the IDE binary (topgrade's own comment: "*The `update` command is undocumented, but tested on all of the below*"), which lists nothing, reports free-form text, and refuses outright while the IDE is open ("*Only one instance of … can be run at a time.*", exit 1). No inventory, no contract, and unusable on the very machines where the IDE is in use. Contrast [`vscode`](managers/vscode.md), whose `--list-extensions` is documented and stable, which is why it is wrapped.

Wikipedia: [Android Studio](https://en.wikipedia.org/wiki/Android_Studio), [CLion](https://en.wikipedia.org/wiki/CLion), [DataGrip](https://en.wikipedia.org/wiki/DataGrip), [GoLand](https://en.wikipedia.org/wiki/GoLand), [IntelliJ IDEA](https://en.wikipedia.org/wiki/IntelliJ_IDEA), [JetBrains MPS](https://en.wikipedia.org/wiki/JetBrains_MPS), [PhpStorm](https://en.wikipedia.org/wiki/PhpStorm), [PyCharm](https://en.wikipedia.org/wiki/PyCharm), [JetBrains Rider](https://en.wikipedia.org/wiki/JetBrains_Rider), [RubyMine](https://en.wikipedia.org/wiki/RubyMine) and [WebStorm](https://en.wikipedia.org/wiki/WebStorm).

Declined in {mpm-release}`8.0.0`.

<a name="jetbrains-toolbox"></a>

## [`jetbrains-toolbox`](https://www.jetbrains.com/toolbox-app/) ❌ 🛟

JetBrains' IDE installer ships no command-line interface at all: it is a tray application, and the only way to drive it non-interactively is the third-party [`jetbrains-toolbox-updater`](https://github.com/GideonBear/jetbrains-toolbox-updater) crate that pokes at its installation directory. That crate is what [`topgrade`](managers/topgrade.md) depends on, `jetbrains-toolbox-updater = "6.0.0"` in its `Cargo.toml`, which is where this row's lifebuoy comes from. Nothing to execute, nothing to list, no version to report.

Declined in {mpm-release}`8.0.0`.

<a name="jetpack"></a>

## [`jetpack`](https://github.com/3ofcoins/jetpack) ☠️ 🛟

FreeBSD jail runtime, a self-described prototype with no commit since 2018-10-25. Not a package manager to begin with.

Declined in {mpm-release}`7.6.0`.

<a name="kakoune"></a>

## [`kakoune`](https://kakoune.org) ❌ 🛟

Editor shipping no plugin manager of any kind, so there is nothing to wrap. Its whole command-line surface is sessions, filters and user-interface selection: `-e` and `-E` execute a command on client or server startup, `-l` lists sessions, and `-d` runs headless, with no install, list or update flag anywhere among them. Plugins are not packages either, being `*.kak` files the user drops into a directory that the readme describes loading wholesale: "*If the `$XDG_CONFIG_HOME/kak/autoload` directory exists, load every `*.kak` files in it, and load recursively any subdirectory*". Nothing names a source, a version or a registry, so what [`topgrade`](managers/topgrade.md) reaches through this editor is a *third-party* plugin manager running inside a headless session, not Kakoune. The [`helix`](#helix) reading, and the same one that leaves the [shell configuration frameworks](#shell-configuration-frameworks) unwrapped. Checked against Kakoune `2026.05.21`.

Wikipedia: [Kakoune](https://en.wikipedia.org/wiki/Kakoune).

Declined in {mpm-release}`8.0.0`.

<a name="macos"></a>

## [`macos`](https://www.apple.com/macos/) ❌ 🛟

Apple's `softwareupdate(8)` updates the operating system rather than managing packages, putting it outside `mpm`'s domain along with every other system updater a competitor happens to drive. Nothing about it is inventoriable either: `--list` reports the updates *pending* for the machine, `--history` is a log of those applied through the tool and prints its header alone on a current host, and no verb lists installed components, searches a catalog or removes anything. A macOS update cannot be uninstalled.

Wikipedia: [macOS](https://en.wikipedia.org/wiki/MacOS).

Declined in {mpm-release}`8.0.0`.

<a name="mash"></a>

## [`mash`](https://mash.pkgx.sh) ❌

Runs scripts instead of installing them, which is [`pkgx`](#pkgx)'s verdict one layer up. mash is a 107-line Bash script over pkgx, and `mash <scriptname> [args...]` is the whole usage its own `--help` prints. The source carries no `install`, `remove`, `list`, `search` or `update` branch: naming a script fetches it from `pkgxdev.github.io/mash/<scriptname>`, marks it executable and runs it. What lands on disk is an ETag-validated HTTP cache under the OS cache directory, revalidated on every run, so nothing accumulates and nothing enumerates it. The catalog behind those names is real, trawled from GitHub into a website, and no verb reaches it.

The version probe is not what fails, and the way it reads is worth naming: the script on `main` answers `mash 0.0.0-dev`, while the release workflow substitutes the tag before publishing. Checked against the released `0.4.0`, which answers with its own version.

Declined in {mpm-release}`8.0.0`.

<a name="microsoft-bulk-updaters"></a>

## Microsoft bulk updaters ❌ 🛟

[`microsoft-office`](https://www.microsoft.com/microsoft-365) and [`microsoft-store`](https://apps.microsoft.com).

A Microsoft channel driven as one bulk update, with a fixed single-vendor scope: there is no catalog to search, no packages to enumerate and no per-package command line, so nothing can be listed, installed or removed individually. Contrast [`winget`](managers/winget.md), Microsoft's actual package CLI, which `mpm` wraps. `microsoft-office` runs the vendor's own updater for one suite of applications, and `microsoft-store` is reached through a PowerShell call that triggers the Store's own bulk update.

Wikipedia: [Microsoft 365](https://en.wikipedia.org/wiki/Microsoft_365) and [Microsoft Store](https://en.wikipedia.org/wiki/Microsoft_Store).

Declined in {mpm-release}`8.0.0`.

<a name="myrlyn"></a>

## [`myrlyn`](https://github.com/shundhammer/myrlyn) ❌

openSUSE's graphical package manager, for selecting packages and patterns to install, update and remove. It is a Qt application and nothing else: `myrlyn --help` answers `FATAL: Could not connect to the display` and exits, so it accepts no argument without an X or Wayland session, and offers no operation to drive headlessly. What it installs are libzypp packages, which [`zypper`](managers/zypper.md) already reaches.

Declined in {mpm-release}`8.0.0`.

<a name="ninite"></a>

## [`ninite`](https://ninite.com) ❌

Installs from a real catalog of Windows applications, so the packages are there, but the free product exposes no command line to reach them with: the whole interface is a web form that generates a bespoke `.exe` bundling the selected apps. That installer takes no package argument, lists nothing and removes nothing, which is the same shape that rules out [`microsoft-store`](#microsoft-bulk-updaters). A command line exists only in Ninite Pro, behind a per-machine monthly subscription with no free tier, so no `mpm` install could exercise it and the destructive install/remove round-trip the test suite runs on every wrapped manager could never be provisioned.

Wikipedia: [Ninite](https://en.wikipedia.org/wiki/Ninite).

Declined in {mpm-release}`8.0.0`.

<a name="nix-configuration-front-ends"></a>

## Nix configuration front-ends ❌ 🛟

[`home-manager`](https://github.com/nix-community/home-manager) and [`nh`](https://github.com/nix-community/nh).

Every package either one reaches comes from nixpkgs, the registry [`nix`](managers/nix.md) already reads, and neither carries a per-package verb: a package is added by editing a configuration file, and the command then reconciles the whole declared state. The inventory each reports is a view onto a profile `mpm` already reads.

- `home-manager` documents the first half in its own manual: "*Nixpkgs packages can be installed to the user profile using `home.packages`*", an option typed `list of package`. Its command dispatch accepts only whole-state operations like `build`, `switch` and `generations`, so a package is added by editing `home.nix` and running `home-manager switch`. It does report what it installed, through `home-manager packages`, but that listing is the same profile again.
- `nh` reimplements the NixOS, Home Manager and nix-darwin workflows, which is the same verdict one layer up, since `nh home` drives home-manager itself. Its whole command tree is five subcommands, `os`, `home`, `darwin`, `search` and `clean`, and not one of them acts on a single package: `nh os switch` rebuilds the system from its configuration, `nh search` queries the same nixpkgs index, and `nh clean` extends `nix-collect-garbage`. It lists nothing either, `nh os info` reporting generations rather than packages.

Declined in {mpm-release}`8.0.0`.

<a name="omarchy"></a>

## [`omarchy`](https://omarchy.org) ❌ 🛟

An Arch Linux-based distribution whose package commands reach nothing that [`pacman`](managers/pacman.md) and [`yay`](managers/yay.md) do not reach already: `omarchy pkg add` runs `pacman -S`, `omarchy pkg aur add` runs `yay -S` and `omarchy pkg remove` runs `pacman -Rns` ([`bin/`](https://github.com/omacom/omarchy/tree/9ec99e7cf242257cd198cac4bc0f0a96118ecec4/bin)).

Its `omarchy update` is the entry point for a system upgrade, and [`topgrade`](managers/topgrade.md) runs it as its [system step](https://github.com/topgrade-rs/topgrade/blob/c26ade9af3e66db699af09a3c479c3b4387d6722/src/steps/os/linux.rs#L329-L336) from `17.16.0`. From Omarchy `4.0.0`, a pacman hook aborts any other system upgrade, so `mpm` skips `upgrade --all` there for [`pacman`](managers/pacman.md) and its AUR helpers. [`yay`](managers/yay.md) is the exception: it upgrades the AUR packages alone.

Wikipedia: [Omarchy](https://en.wikipedia.org/wiki/Omarchy).

Declined in {mpm-release}`8.4.0`.

<a name="opencsw"></a>

## [`opencsw`](https://www.opencsw.org) ☠️

Community collection of Solaris packages in SysV format. Its own front page has announced nothing since 2022-02-15, "Unbound version 1.15.0 has been pushed to unstable", which is four years of silence on a catalogue whose whole value is how current it is.

Wikipedia: [OpenCSW](https://en.wikipedia.org/wiki/OpenCSW).

Declined in {mpm-release}`8.0.0`.

<a name="openpkg"></a>

## [`openpkg`](https://web.archive.org/web/20100121142959/http://www.openpkg.org/) ☠️

Cross-platform RPM-based packaging for Linux, BSD and Solaris. Its own site no longer serves: `openpkg.org` answers with an expired TLS certificate over HTTPS and HTTP alike. Its Wikipedia stub carries nothing newer than "in June 2005 it offered more than 880 freely available packages".

Wikipedia: [OpenPKG](https://en.wikipedia.org/wiki/OpenPKG).

Declined in {mpm-release}`8.0.0`.

<a name="opi"></a>

## [`opi`](https://github.com/openSUSE/opi) ❌

openSUSE Package Installer, searching the Open Build Service and Packman for packages the configured repositories do not carry, then adding the repository it found one in and handing the install to zypper. The reach is real; the surface driving it is not. Its whole command line is `opi [-h] [-V] [-n] [-P] [-m] [-v] [query ...]`, with no listing, no removal and no upgrade, so install is the only operation on offer.

It cannot report whether that install happened. `opi -n` exits `0` when it installs, `0` when the package was already current, and `0` while printing `No package found.` for a name that does not exist, so a wrapper keying success on the exit code, which is what `mpm` does for `install`, reports every call as a success. Its non-interactive mode also answers its own prompts by taking the first option offered, the repository included, so an unattended run can add a stranger's Build Service home project to the system. Whatever it does install becomes an ordinary RPM that [`zypper`](managers/zypper.md) then inventories.

Declined in {mpm-release}`8.0.0`.

<a name="osc"></a>

## [`osc`](https://github.com/openSUSE/osc) ❌

The openSUSE Commander, a command-line client for the Open Build Service. It installs nothing on the machine it runs on: its verbs are `checkout`, `build`, `buildconfig`, `buildinfo`, `buildlog` and `submitrequest`, which fetch a package's sources, compile them in a chroot and submit the result upstream, and it carries no `install` command at all. The build service behind it is a registry, but reaching a package there means building it, which is a contributor's workflow rather than a package operation.

Declined in {mpm-release}`8.0.0`.

<a name="pacdef"></a>

## [`pacdef`](https://github.com/steven-omaha/pacdef) ☠️ 🛟

Arch meta package manager, archived on 2025-08-05, its README pointing to [`metapac`](#declarative-package-set-managers) as its successor.

Declined in {mpm-release}`7.6.0`.

<a name="package-control"></a>

## [`package-control`](https://packagecontrol.io) ❌

Sublime Text's package manager, thoroughly alive and backed by a registry of its own at packagecontrol.io. It is drivable only from inside the editor, though: its readme documents installation as three steps through the `Command Palette`, and no command-line entry point exists to list, install or remove anything with nobody at the keyboard. That is the test [`pckr-nvim`](#pckr-nvim) and [`dpp`](#dpp) fail too. Contrast [`micro`](managers/micro.md), an editor `mpm` does wrap, whose plugin flag is handled before its screen is ever initialised and so prints and exits.

Declined in {mpm-release}`8.0.0`.

<a name="paq"></a>

## [`paq`](https://github.com/savq/paq-nvim) ❌ 🛟

Neovim plugin manager clearing both tests its peers failed: installation has a documented headless recipe closing on paq's own `PaqDoneInstall` autocommand, and `paq-lock.json` sits at a fixed path recording each plugin's name, URL and commit, so an inventory needs no configuration loaded. It reports no version of its own, though. `require("paq")` exposes `clean`, `install`, `list`, `log_clean`, `log_open`, `query`, `setup`, `sync` and `update`, and no version constant appears anywhere in its source; upstream tags releases, but a tag never reaches the checkout a user clones. Nothing on its tracker asks for one.

Declined in {mpm-release}`8.0.0`.

<a name="pathogen"></a>

## [`pathogen`](https://github.com/tpope/vim-pathogen) ☠️

Vim plugin manager with no commit since 2022-08-24. Its whole job, splicing plugin directories into `runtimepath`, became a Vim 8 and Neovim built-in, which is what [`vim-pack`](managers/vim-pack.md) wraps.

Declined in {mpm-release}`8.0.0`.

<a name="pbi"></a>

## [`pbi`](https://github.com/trueos/trueos) ☠️

PC-BSD's Push Button Installer format and the `pbi_*` tools around it. PC-BSD became TrueOS, whose repository is archived with a last push of 2020-04-22, and FreeBSD's own [`pkg`](managers/pkg.md) is what the platform installs with today.

Wikipedia: [TrueOS](https://en.wikipedia.org/wiki/TrueOS).

Declined in {mpm-release}`8.0.0`.

<a name="pckr-nvim"></a>

## [`pckr-nvim`](https://github.com/lewis6991/pckr.nvim) ❌

Successor to [`packer-nvim`](#retired-plugin-managers) and actively developed, but drivable only from inside Neovim, and less so than its predecessor was. packer.nvim documented a headless recipe, `nvim --headless -c 'autocmd User PackerComplete quitall' -c 'PackerSync'`, which closed on the completion event named in it; the rewrite emits no autocommand at all, so an unattended run has nothing to wait on, and its `pckr/cli.lua` is the `:Pckr` Ex-command dispatcher rather than the shell entry point the name suggests. Removal blocks on an `OK to remove? [y/N]` prompt in `pckr/display.lua`. Its lockfile is opt-in, written only by the `:Pckr lock` action, and is a Lua table keyed by remote URL, so it is neither guaranteed to exist nor readable without an evaluator the way [`lazy`](managers/lazy.md)'s JSON one is. A request for a synchronous entry point was closed with a redirect to `config` and dependencies ([lewis6991/pckr.nvim#12](https://github.com/lewis6991/pckr.nvim/issues/12)).

Declined in {mpm-release}`8.0.0`.

<a name="pip-upgrade-wrappers"></a>

## `pip` upgrade wrappers ❌ 🛟

[`pip-review`](https://github.com/jgonggrijp/pip-review) and [`pipupgrade`](https://github.com/achillesrasquinha/pipupgrade).

A convenience layer over [`pip`](managers/pip.md), which `mpm` wraps directly. Each defers to `pip` for every call it makes, so it owns no registry, no installed-package inventory and no per-package verb, and its whole reach is the packages `mpm` already has.

- `pip-review` takes no package argument at all, its flags only choosing how to present the same all-outdated set. Its [readme](https://github.com/jgonggrijp/pip-review/blob/develop/README.rst) opens by calling it "*a convenience wrapper around `pip`*" that lists updates "*by deferring to `pip list --outdated`*" and installs them "*by deferring to `pip install`*".
- `pipupgrade` discovers the `pip`, `pip3` and `pip2` executables on `PATH`, shells out to them and resolves every candidate version against PyPI itself. It calls itself "*The missing command for `pip`*", and what it adds on top is project-file rewriting of `requirements.txt` and `Pipfile`, plus a semver-aware upgrade gate, both outside the system scope every `mpm` manager holds to.

Declined in {mpm-release}`8.0.0`.

<a name="pisi"></a>

## [`pisi`](https://github.com/pisilinux/pisi) ☠️

Pardus' package manager, left behind by the distribution that created it: "Pardus used to use Pisi, but migrated to APT in 2013". The PisiLinux fork carrying it on was last pushed 2022-03-28, past the silence the stability policy reads as abandonment. Its living descendant is Solus' [`eopkg`](managers/eopkg.md), which `mpm` wraps.

Declined in {mpm-release}`8.0.0`.

<a name="pkgbase"></a>

## [`pkgbase`](https://github.com/vermaden/pkgbase) ❌

FreeBSD release upgrader, which its [readme](https://github.com/vermaden/pkgbase/blob/bed38cafae12fb2241e350d3baec4f207890eee5/README.md) calls an "*upgrade tool in PKGBASE world similar to `freebsd-update(8)` command*". It moves a host running pkgbase, the packaged base system, to another release. That is the [`macos`](#macos) verdict: an operating system updater is outside the domain of `mpm`. No verb of its [command dispatch](https://github.com/vermaden/pkgbase/blob/bed38cafae12fb2241e350d3baec4f207890eee5/pkgbase#L276-L444) lists installed packages either. `upgrade -r VERSION` creates a boot environment on a ZFS root, then runs one `pkg upgrade` of the `FreeBSD-base` repository against that release. It then upgrades the `FreeBSD-ports-kmods` kernel modules and updates the boot code. `pkgnew` lists the configuration files an upgrade left as `.pkgnew`, and `modules` asks `pkg which` for the owners of the loaded kernel modules. The base packages it moves are ordinary [`pkg`](managers/pkg.md) packages, registered in its database like any other, so `mpm` already lists them.

Declined in {mpm-release}`8.4.0`.

<a name="pkgfile"></a>

## [`pkgfile`](https://github.com/falconindy/pkgfile) ❌ 🛟

Answers which package owns a given file by searching the `.files` metadata `repo-add` publishes on [`pacman`](managers/pacman.md) mirrors, scoped to the repositories enabled in `/etc/pacman.conf`. Its [man page](https://man.archlinux.org/man/extra/pkgfile/pkgfile.1.en) documents exactly three operations, `--search`, `--list` and `--update`, none of which installs, removes or reports locally-installed packages. `--update` only refreshes the cached index, and that index is pacman's own repository metadata rather than a registry of its own. The bundled `command-not-found` hook can offer to install a match, but delegates to `sudo pacman -S`.

Declined in {mpm-release}`8.0.0`.

<a name="pkgx"></a>

## [`pkgx`](https://pkgx.sh) ❌

Runs programs instead of installing them, which leaves nothing to declare. Every argument is read as a command to execute, so `pkgx list` answers `Error: CmdNotFound("list")` while `pkgx ls` runs `/bin/ls`: there is no `install`, `remove`, `outdated` or `search` verb anywhere, and the one inventory-shaped flag, `--query`, answers whether a single named program could be run rather than reporting what is present. Upstream frames it the same way, describing pkgx as "a 4 MiB, standalone binary that can *run anything*" and noting that after a run "nothing was installed; your wider system is untouched", then directing installation to its sibling [pkgxdev/pkgm](https://github.com/pkgxdev/pkgm), which "fully installs `pkgx` packages to `/usr/local/`". So the package manager of this lineage is `pkgm`, which carries `install`, `uninstall`, `list`, `outdated` and `update`. Checked against pkgx `2.11.0`.

`tea` is this tool's former name, and the verdict above covers it. GitHub still answers `teaxyz/cli` with [pkgxdev/pkgx](https://github.com/pkgxdev/pkgx), one repository created on 2021-11-20. Its releases carry the rename in their artifact names: `tea-1.0.0-alpha.4` on 2023-09-17, then `pkgx-1.0.0` on 2023-10-02. The `teaxyz` organization now publishes a token protocol and no package manager. `tea.xyz` heads its own page with a [*Looking for the package manager?*](https://pkgx.dev) link.

Declined in {mpm-release}`8.0.0`.

<a name="plug"></a>

## [`plug`](https://github.com/junegunn/vim-plug) ❌ 🛟

Vim and Neovim plugin manager, drivable unattended unlike [`dein`](#retired-plugin-managers) and [`dpp`](#dpp): `PlugInstall` runs under `--headless` and exits cleanly. It reports no version, though, and by design. It ships as a single file the documented install fetches from `master`, so no release tag ever reaches the copy on disk, and it records no manifest either: the plugin list lives in the user's own config. The request for a version command was closed on the maintainer's ["it doesn't have a version number in it, so it's not currently possible"](https://github.com/junegunn/vim-plug/issues/1266#issuecomment-1983679360).

Declined in {mpm-release}`8.0.0`.

<a name="post-upgrade-housekeeping"></a>

## Post-upgrade housekeeping ❌ 🛟

[`etc-update`](https://wiki.gentoo.org/wiki/Etc-update) and [`restarts`](https://github.com/liske/needrestart).

Neither installs anything and neither owns a package: each reacts to what a real package manager just did. `etc-update` merges the pending `/etc` configuration files a Portage upgrade left behind, resolving their conflicts, and is already covered by [`emerge`](managers/emerge.md), which `mpm` wraps. `restarts` is [`needrestart`](https://github.com/liske/needrestart), restarting the services whose libraries an upgrade replaced.

Declined in {mpm-release}`8.0.0`.

<a name="ppm"></a>

## [`ppm`](https://code.activestate.com/ppm/) ☠️

ActiveState's Perl Package Manager, which ships inside ActivePerl rather than on its own. That distribution's last release is `5.28.1` from 2019-05-30, seven years back, so the manager has had no vehicle since. CPAN itself stays reachable through [`cpan`](managers/cpan.md).

Wikipedia: [Perl package manager](https://en.wikipedia.org/wiki/Perl_package_manager).

Declined in {mpm-release}`8.0.0`.

<a name="retired-aur-helpers"></a>

## Retired AUR helpers ☠️

[`packer-aur`](https://github.com/keenerd/packer), [`pakku`](https://github.com/kitsunyan/pakku) and [`yaourt`](https://github.com/archlinuxfr/yaourt).

Arch AUR helpers whose development stopped, and nothing is out of reach for want of them: `mpm` wraps six live tools over the same ground in [`pacaur`](managers/pacaur.md), [`pamac`](managers/pamac.md), [`paru`](managers/paru.md), [`pikaur`](managers/pikaur.md), [`trizen`](managers/trizen.md) and [`yay`](managers/yay.md).

- `packer-aur` has no commit since 2016-03-25. The bare `packer` name belongs to HashiCorp's tool and to [`packer-nvim`](#retired-plugin-managers), hence the suffix.
- `pakku` shipped its last release, `v0.14`, on 2019-12-20, and its last commit on 2020-11-12.
- `yaourt` is archived and self-described `[unmaintained]` in its own repository description, with no commit since 2018-12. It was the dominant AUR helper before `yay`.

Declined in {mpm-release}`8.0.0`.

<a name="retired-cross-manager-tools"></a>

## Retired cross-manager tools ☠️

[`pacapt`](https://github.com/icy/pacapt), [`sysget`](https://github.com/cvengler/sysget) and [`whohas`](https://github.com/whohas/whohas).

Each spanned the distribution managers of its day from one command line, two by driving them and one by searching their archives. All three upstreams have retired, and everything they reached is shipped by `mpm`: all 19 of the package managers `pacapt` drove (retired in 2022), all 21 of `sysget`'s (retired in 2019), and all 16 of the distribution archives `whohas` searched (retired in 2015).

Declined in {mpm-release}`7.6.0`.

<a name="retired-front-end-package-managers"></a>

## Retired front-end package managers ☠️

[`component`](https://github.com/componentjs/component), [`jam`](https://github.com/caolan/jam), [`spm`](https://github.com/spmjs/spm) and [`volo`](https://github.com/volojs/volo).

Four package managers for browser-side JavaScript, each archived or silent past the span the stability policy reads as abandonment. All four installed into a working tree rather than onto the machine, so each would have landed among the project-scoped ecosystems below even while alive.

- `component`, a build tool for modular web applications, archived on GitHub with a last push of 2017-12-16.
- `jam`, built on RequireJS, archived on GitHub with a last push of 2016-10-06.
- `spm`, a static package manager for front-end assets, archived on GitHub with a last push of 2018-08-15. It shares its abbreviation with Swift's package manager, which is a different tool and project-scoped.
- `volo`, which added dependencies by fetching them from GitHub and created a project template rather than machine-wide state, last pushed 2022-11-25.

Declined in {mpm-release}`8.0.0`.

<a name="retired-plugin-managers"></a>

## Retired plugin managers ☠️ 🛟

[`antibody`](https://getantibody.github.io), [`dein`](https://github.com/Shougo/dein.vim), [`fundle`](https://github.com/danhper/fundle), [`neobundle`](https://github.com/Shougo/neobundle.vim) and [`packer-nvim`](https://github.com/wbthomason/packer.nvim).

Shell and editor plugin managers whose development stopped. Where a successor exists, it is a tool `mpm` wraps or another entry on this page.

- `antibody`, a Zsh plugin manager archived on 2022-05-27 and superseded by [`antidote`](managers/antidote.md).
- `dein`, a Vim and Neovim plugin manager superseded by [`dpp`](#dpp), with its last commit on 2025-09-13. Pure Vimscript, so it also exposes neither a binary to run nor a version to report.
- `fundle`, a Fish plugin manager with no commit since 2023-01-05.
- `neobundle`, a Vim plugin manager with no commit since 2018-07-26, superseded by `dein`, itself superseded by [`dpp`](#dpp).
- `packer-nvim`, a Neovim plugin manager whose README has declared it unmaintained since August 2023, pointing at [`lazy`](managers/lazy.md) and at [`pckr-nvim`](#pckr-nvim).

Declined in {mpm-release}`7.6.0`.

<a name="ruckzuck"></a>

## [`ruckzuck`](https://github.com/rzander/ruckzuck) ❌

Windows software catalogue and updater, declined for the one thing it cannot report: its own version. `RZGet.exe` answers `--version`, `-v` and a bare `version` alike by printing nothing and exiting `0`, and its argument parser confirms why, handling `install`, `update`, `show`, `search` and `uninstall` and carrying no version branch at all. The number exists only as a resource on the binary, which reads `1.7.4.3` against a `1.7.3.11` release tag, and no invocation surfaces it. The `version_cli` companion-binary route does not rescue it either: the other artifacts RuckZuck ships are a GUI, a ConfigMgr helper and an Intune wrapper rather than a sibling CLI reporting the suite's version. That is [`zgenom`](#zgenom)'s verdict. Nothing on its tracker asks for a version flag, so this rests on the observed behaviour rather than an upstream position, and one would reopen the question immediately.

Everything else was driven on Windows 11 and works, which is what makes the single missing flag worth recording precisely: `search --isinstalled true` and `search <keyword>` each return a flat JSON array carrying `ShortName` and `ProductVersion`, `update --list --all` prints one bare shortname per line and reported a real pending upgrade, and `install`, `uninstall`, `update --all` and `update <shortname>` complete the verb set. Little else in this table is so nearly wrappable.

Declined in {mpm-release}`8.0.0`.

<a name="rye"></a>

## [`rye`](https://rye.astral.sh) ☠️ 🛟

Python project manager, archived by Astral with its last release `0.44.0` dating from 2025-02-26. Its readme states Rye "is no longer developed" and that "no further updates are planned, including security updates", naming [uv](https://docs.astral.sh/uv/) as "the successor project from the same maintainers". `mpm` wraps that successor as [`uv`](managers/uv.md) and [`uvx`](managers/uvx.md), so the global tools and interpreters Rye installed are reached without it.

Declined in {mpm-release}`8.0.0`.

<a name="sage"></a>

## [`sage`](https://web.archive.org/web/20191121154506/https://github.com/svnpenn/sage) ☠️

Cygwin package manager, offered as an alternative to [`apt-cyg`](managers/apt-cyg.md), which `mpm` wraps. It is gone in the strongest sense available: `github.com/svnpenn/sage` 404s and so does the `svnpenn` account that owned it, so the project was not renamed or transferred, it was deleted along with its owner. The title above therefore links the Wayback Machine's last capture, from 2019-11-21, there being nothing live left to point at. No fork carries the name.

Declined in {mpm-release}`8.0.0`.

<a name="self-updating-applications"></a>

## Self-updating applications ❌ 🛟

[`antigravity-cli`](https://antigravity.google/product/antigravity-cli), [`atuin`](https://atuin.sh), [`claude-code`](https://claude.com/product/claude-code), [`codex`](https://github.com/openai/codex), [`cursor-agent`](https://cursor.com/cli), [`deno`](https://deno.com), [`flutter`](https://flutter.dev), [`fossil`](https://fossil-scm.org), [`helix-db`](https://helix-db.com), [`hermes-agent`](https://hermes-agent.nousresearch.com), [`lucidlink`](https://www.lucidlink.com), [`opencode`](https://github.com/sst/opencode), [`spicetify`](https://spicetify.app), [`tailscale`](https://tailscale.com), [`typst`](https://typst.app) and [`zed`](https://zed.dev).

Update only themselves. There is no catalog, no inventory and no per-package operation to map: the whole surface is one command that replaces the binary in place.

Two carry evidence of their own:

- `antigravity-cli` is `agy`, whose `agy update` replaces the binary and nothing else ([`generic.rs`](https://github.com/topgrade-rs/topgrade/blob/v17.17.0/src/steps/generic.rs#L3290-L3296)). The same binary also manages plugins, wrapped on their own as [`antigravity-cli-plugins`](managers/antigravity-cli-plugins.md).
- `zed` does have a catalog of extensions, but nothing outside the editor reaches it: its command line declares no flag to list, install, remove or update one ([`crates/cli/src/main.rs`](https://github.com/zed-industries/zed/blob/v1.21.0/crates/cli/src/main.rs#L67-L156)), and [`topgrade`](managers/topgrade.md) reinstalls the editor alone ([`linux.rs`](https://github.com/topgrade-rs/topgrade/blob/v17.17.0/src/steps/os/linux.rs#L1282-L1357)). The request for such a command line is an open discussion, [zed-industries/zed#49790](https://github.com/zed-industries/zed/discussions/49790), where a `topgrade` maintainer says of that step: "*Only Zed itself though, not the extensions*" ([comment](https://github.com/zed-industries/zed/discussions/49790#discussioncomment-18518653)). Two earlier requests, [zed-industries/zed#12324](https://github.com/zed-industries/zed/issues/12324) and [zed-industries/zed#19906](https://github.com/zed-industries/zed/issues/19906), were closed as not planned in a cleanup of old feature requests, not on their merits. Reassess once the command line can list extensions. Checked against Zed `1.21.0`.

Wikipedia: [Claude Code](https://en.wikipedia.org/wiki/Claude_Code), [Codex CLI](https://en.wikipedia.org/wiki/Codex_CLI), [Deno (software)](https://en.wikipedia.org/wiki/Deno_(software)), [Flutter (software)](https://en.wikipedia.org/wiki/Flutter_(software)), [Fossil (software)](https://en.wikipedia.org/wiki/Fossil_(software)), [Hermes Agent](https://en.wikipedia.org/wiki/Hermes_Agent), [OpenCode](https://en.wikipedia.org/wiki/OpenCode), [Tailscale](https://en.wikipedia.org/wiki/Tailscale), [Typst](https://en.wikipedia.org/wiki/Typst) and [Zed (text editor)](https://en.wikipedia.org/wiki/Zed_(text_editor)).

Declined in {mpm-release}`8.0.0`.

<a name="sera"></a>

## [`sera`](https://gitlab.com/cscs/sera) ❌ 🛟

Command-line updater for KDE Plasma addons, and the closest this page comes to a candidate that fails on one requirement alone: it does list what is installed, which is the thing most tools here cannot do, and `list_current_packages` even emits each addon as `{"NM": name, "VO": version}`.

What it has no route to is its own version. The script holds one internally, `version="v2.9.9-1"`, but nothing prints it: its whole dispatch is `help`, `list`, `check`, `sync` and `upgrade`, with `*) exit;;` swallowing anything else, so `sera --version` exits silently and a probe reads nothing. Upstream publishes no tags either. That is [`zgenom`](#zgenom)'s verdict, and {attr}`~meta_package_manager.manager.PackageManager.fresh` enforces it. A second obstacle sits behind it: `sync` is dispatched as `upgrade_package "$1" "$2"` and wants a content id *and* an addon name, so one identifier could not drive an upgrade even with a version in hand, which is the [`0install`](managers/zeroinstall.md) shape.

Declined in {mpm-release}`8.0.0`.

<a name="shell-configuration-frameworks"></a>

## Shell configuration frameworks ❌ 🛟

[`bash-it`](https://bash-it.readthedocs.io), [`oh-my-bash`](https://ohmybash.github.io) and [`oh-my-zsh`](https://ohmyz.sh).

A shell configuration framework ships no registry of its own. Its plugins, themes, aliases and completions are files inside the single git checkout the install clones, so enabling one points at a path already on disk, and nothing is fetched or versioned independently. A third-party plugin arrives as a pull request against the framework itself ([ohmybash/oh-my-bash#771](https://github.com/ohmybash/oh-my-bash/pull/771)), or as a directory the user creates by hand ([oh-my-zsh Customization](https://github.com/ohmyzsh/ohmyzsh/wiki/Customization#adding-a-new-plugin)). The upgrade `topgrade` drives is a `git pull` of that one checkout, which is the whole of it. Nor is there an inventory to report: the plugin set is whatever the user's own configuration array lists.

Each carries evidence of its own, and any one of them is a route back in:

- `bash-it enable plugin git` symlinks a file the clone already put under `plugins/available`, and `bash-it update` runs `git fetch` and checks out a tag or `master` across the whole tree, a mechanism its maintainer describes as "*we assume we cloned the project, and we run `git fetch` and things like that*" ([Bash-it/bash-it#1819](https://github.com/Bash-it/bash-it/issues/1819)).
- `oh-my-bash` advertises `plugin`, `theme` and `version` subcommands in the completion table of [`lib/cli.bash`](https://github.com/ohmybash/oh-my-bash/blob/master/lib/cli.bash), and implements all three as `echo 'Not yet implemented'` stubs, so it has neither an inventory command nor a version.
- `oh-my-zsh` does carry a verb set, `disable`, `enable`, `info`, `list` and `load`, but `omz plugin list` is a directory glob over `$ZSH/plugins` and `$ZSH_CUSTOM/plugins` rather than a query against an index, and its [External plugins](https://github.com/ohmyzsh/ohmyzsh/wiki/External-plugins) page is a hand-curated list of links. Upstream carries no tags, so `omz version` falls through `git describe --tags HEAD` to the branch name.

Wikipedia: [Oh My Zsh](https://en.wikipedia.org/wiki/Oh_My_Zsh).

Declined in {mpm-release}`8.0.0`.

<a name="smart"></a>

## [`smart`](https://github.com/smartpm/smart) ☠️

No commit since 2016-10-27. An early cross-distribution package manager over the RPM and dpkg archives among others, chasing the same goal as `mpm`; every archive it drove has a manager today.

Declined in {mpm-release}`8.0.0`.

<a name="sparkle"></a>

## [`sparkle`](https://sparkle-project.org) ❌ 🛟

An update framework developers embed in their own macOS applications, described by its site as "*an easy-to-use software update framework for macOS applications*". Each application carries its own appcast feed and Sparkle's helper acts on one bundle path at a time, so there is no catalog and no inventory anywhere in it.

`topgrade` reaches it by supplying the enumeration itself, walking `/Applications`, probing every bundle with `--probe` and updating whichever answer. That is a directory listing performed by the caller, not something Sparkle exposes, and it leaves nothing here to list, search, install by name or remove.

Wikipedia: [Sparkle (software)](https://en.wikipedia.org/wiki/Sparkle_(software)).

Declined in {mpm-release}`8.0.0`.

<a name="syspatch"></a>

## [`syspatch`](https://man.openbsd.org/syspatch) ❌ 🛟

OpenBSD's "*utility to fetch, verify, install and revert OpenBSD binary patches*" to the base system. That is the [`macos`](#macos) verdict: an operating system updater is outside the domain of `mpm`. Its `-l` and `-c` options list the installed and the available patches, but none can be installed alone: "*Patches are cumulative and as such it is not possible to install only a subset of them*". [`topgrade`](managers/topgrade.md) runs it on a release host, and `pkg_add -u` for the packages, which [`pkg-tools`](managers/pkg-tools.md) wraps ([`openbsd.rs`](https://github.com/topgrade-rs/topgrade/blob/v17.17.0/src/steps/os/openbsd.rs#L19-L52)).

Declined in {mpm-release}`8.4.0`.

<a name="system-database-refreshers"></a>

## System database refreshers ❌ 🛟

[`clam-av-db`](https://www.clamav.net), [`lensfun`](https://lensfun.github.io) and [`mandb`](https://man-db.gitlab.io/man-db).

Rebuild a local database from files already on disk. Nothing is fetched, installed or removed, and the database has no package identity to report.

Wikipedia: [ClamAV](https://en.wikipedia.org/wiki/ClamAV) and [man-db](https://en.wikipedia.org/wiki/Man-db).

Declined in {mpm-release}`8.0.0`.

<a name="sysupgrade"></a>

## [`sysupgrade`](https://man.openbsd.org/sysupgrade) ❌ 🛟

OpenBSD's "*utility to upgrade OpenBSD to a new release or snapshot if available*": it stages the new files, then reboots into a one-shot upgrade. That is the [`macos`](#macos) verdict: an operating system updater is outside the domain of `mpm`. [`topgrade`](managers/topgrade.md) runs `sysupgrade -sn` on a `-current` or `-beta` host, which fetches the next snapshot without a reboot, and [`syspatch`](#syspatch) on a release ([`openbsd.rs`](https://github.com/topgrade-rs/topgrade/blob/v17.17.0/src/steps/os/openbsd.rs#L19-L31)).

Declined in {mpm-release}`8.4.0`.

<a name="tmux"></a>

## [`tmux`](https://github.com/tmux-plugins/tpm) ❌ 🛟

The Tmux Plugin Manager clears the bar most editor and shell plugin managers fail: it is genuinely scriptable, shipping `bin/install_plugins`, `bin/update_plugins` and `bin/clean_plugins`, and its own comment notes tmux "*does not need to be started in order to run this script*". Nobody has to be at the keyboard.

What it has no shape for is a package. Those three scripts are the whole surface and none takes an argument: the plugin set is whatever `.tmux.conf` declares, so installing is all-or-nothing from that file and there is no verb naming one plugin. Neither is there a listing, nor a version of its own, upstream tagging its repository but publishing no releases and putting nothing on disk that names one.

No inventory, no per-package operation, and `topgrade` already reaching it leaves nothing a wrapper would add, which is [`zr`](#zr)'s verdict.

Declined in {mpm-release}`8.0.0`.

<a name="topgrade-internal-steps"></a>

## `topgrade` internal steps ❌ 🛟

[`remotes`](https://github.com/topgrade-rs/topgrade), [`rtcl`](https://github.com/topgrade-rs/topgrade) and [`system`](https://github.com/topgrade-rs/topgrade).

Not tools: internal steps of [`topgrade`](managers/topgrade.md), which `mpm` already wraps. They name no upstream project of their own and install nothing.

Declined in {mpm-release}`8.0.0`.

<a name="tpack"></a>

## [`tpack`](https://github.com/tmuxpack/tpack) ❌ 🛟

A Go rewrite of the Tmux Plugin Manager with a terminal interface, and it lands the same way as [`tmux`](#tmux) for the same reason, though not for identical reasons throughout. What it shares is decisive: there is no listing command at all, and neither of its state-changing verbs names a plugin. `tpack install` is documented as *"Install all plugins declared in tmux.conf"* and takes no positional, while `tpack clean` removes *"plugin directories not declared in tmux.conf"*, so the plugin set is the user's configuration file in both directions and nothing installs or removes one plugin. Where it does go further than tpm is `tpack update [plugin...]`, which names plugins, alongside a `check-updates` read; that leaves an upgrade as the entire honest surface a wrapper could offer, which is what [`topgrade`](managers/topgrade.md) already reaches. The [`zr`](#zr) reading. Checked against tpack `1.2.1`.

Declined in {mpm-release}`8.0.0`.

<a name="transactional-update"></a>

## [`transactional-update`](https://github.com/openSUSE/transactional-update) ❌ 🛟

The atomic update tool of openSUSE MicroOS and Aeon, applying changes to a new btrfs snapshot instead of to the running system. It owns no registry: its own help documents the package commands as "*Call 'zypper dup'*", "*Call 'zypper up'*" and "*Call 'zypper patch'*", so every package it reaches is one [`zypper`](managers/zypper.md) reaches already. It offers no listing, and that same help marks `pkg install`, `pkg remove` and `pkg update` interactive.

The snapshot model would defeat a wrapper even with the verbs in place. The tool applies updates "*without touching the running system*", so an inventory taken after an install reports the previous contents until the machine reboots into the new snapshot.

Declined in {mpm-release}`8.0.0`.

<a name="up2date"></a>

## `up2date` ☠️

Red Hat's RPM updater, retired by its own vendor: "As of Fedora Core 5 and Red Hat Enterprise Linux 5, up2date is no longer shipped with the distribution; yum is used instead." That successor is wrapped as [`yum`](managers/yum.md).

Wikipedia: [up2date](https://en.wikipedia.org/wiki/Up2date).

Declined in {mpm-release}`8.0.0`.

<a name="vim"></a>

## [`vim`](https://www.vim.org) ❌ 🛟

Vim's own package feature loads plugins but never fetches them, which leaves nothing to wrap. Asked directly, Vim `9.2` reports `has('packages')` as `1` and `exists(':packadd')` as `2`, while `:PackUpdate` and `:PackAdd` both come back `0`: the one command it has puts a package already on disk onto the runtime path. Getting it there is the user's job, a plugin being a directory under `pack/*/start/` that they clone or copy themselves, so there is no registry, no listing, and no install, update or removal of anything.

That is precisely what separates it from [`vim-pack`](managers/vim-pack.md), which `mpm` does wrap: Neovim's manager takes sources and records them, where Vim's feature only reads a directory. What [`topgrade`](managers/topgrade.md) drives through this row is third-party managers anyway, its Vim step forcing a vim-plug update or running a `update_plugins.py` the user supplies.

Wikipedia: [Vim (text editor)](https://en.wikipedia.org/wiki/Vim_(text_editor)).

Declined in {mpm-release}`8.0.0`.

<a name="voom"></a>

## [`voom`](https://github.com/airblade/voom) ❌ 🛟

Vim plugin manager in a hundred lines of POSIX shell, and the benchmark pointed at the wrong tool until now: its homepage named [VOoM](https://www.vim.org/scripts/script.php?script_id=2657), a two-pane outliner plugin that installs nothing, while what `topgrade` actually drives is a *binary*, its `run_voom` requiring `voom` on the path and running `voom update`.

The tool it does name is declined on the same two grounds as the rest of this family. It reports no version by any route: the script's whole option surface is `help | --help | -h`, it carries no version constant, and upstream publishes zero tags and zero releases, which is [`zgenom`](#zgenom)'s verdict. And no verb names a plugin to install or remove: its own synopsis is "*Run `voom` to install/uninstall; `voom update` to update already-installed plugins*", so the set is the `~/.vim/plugins` manifest and a bare run reconciles the directory to that file in both directions. `update [-q] <name>` does name one plugin, which is exactly as far as [`tpack`](#tpack) gets, and it leaves an upgrade as the whole surface a wrapper could offer.

Declined in {mpm-release}`8.0.0`.

<a name="vs-code-forks"></a>

## VS Code forks ❌ 🛟

[`antigravity`](https://antigravity.google), [`cursor`](https://cursor.com) and [`windsurf`](https://windsurf.com).

None of them documents the extension flags VS Code does, so there is no contract to build on, and the one fork the community tested opens a window where a listing was asked for. Contrast [`vscode`](managers/vscode.md), whose `--list-extensions --show-versions` is documented and stable, which is why it is wrapped.

- `antigravity` is two separate products under one name: the Antigravity **IDE**, a VS Code fork that `topgrade` drives with `--update-extensions`, and the Antigravity **CLI** ([`antigravity-cli`](#self-updating-applications)), whose [plugin subcommands](https://antigravity.google/docs/plugins?tab=cli) manage an unrelated set. The IDE's extension flags are documented nowhere, so the row `topgrade` covers has no contract to build on. The `agy plugin list`/`install`/`uninstall` surface is a different tool, wrapped as [`antigravity-cli-plugins`](managers/antigravity-cli-plugins.md).
- `cursor` opens the editor window instead of listing anything: `--list-extensions` launches the Cursor GUI ([forum.cursor.com](https://forum.cursor.com/t/command-line-list-extensions/103565), where a moderator grants "*this is not expected behavior*" and the thread closes with no fix). Silently opening a window where a listing was asked for is worse than an error, since nothing signals the failure. Its own [CLI documentation](https://cursor.com/docs/cli/installation) covers the separate [`cursor-agent`](#self-updating-applications) binary and never documents the extension flags at all.
- `windsurf` documents a launcher (`windsurf .`) and never the extension-management flags, so nothing upstream commits to `--list-extensions` behaving as it does in VS Code. The one fork where the community did test it is `cursor`, above. Reassess with a citation the day Windsurf documents the flags or a listing is confirmed working.

Wikipedia: [Google Antigravity](https://en.wikipedia.org/wiki/Google_Antigravity) and [Cursor (code editor)](https://en.wikipedia.org/wiki/Cursor_(code_editor)).

Declined in {mpm-release}`8.0.0`.

<a name="vundle"></a>

## [`vundle`](https://github.com/VundleVim/Vundle.vim) ❌ 🛟

Vim plugin manager reporting no version through anything a probe can read, which is what [`PackageManager.fresh`](managers.md) requires: `g:vundle_version` does not exist, checked by asking Vim for it, and the `0.10.2` in `autoload/vundle.vim` is a comment rather than a variable. Upstream tags releases but publishes none, and the documented install clones `master`, so the copy on disk names no version either. The companion-binary route does not help: the binary here is `vim`, whose version is Vim's own, which is the argument that settled [`zigup`](#zigup).

It clears more of the bar than most of this page, which is worth recording. Driven under `vim -es -u <vimrc>`, `PluginInstall tpope/vim-surround` really did install a plugin the configuration never declared, so it reaches packages one at a time, unlike [`tmux`](#tmux) or [`fish-plug`](#fish-plug). What it has no shape for is an inventory: the only listing is the `g:vundle#bundles` list built from the `Plugin` lines of the user's `vimrc`, so it echoes the configuration rather than the machine. After that ad-hoc install it still reported two plugins while three sat on disk. Checked against Vundle `0.10.2` and Vim `9.2`.

Declined in {mpm-release}`8.0.0`.

<a name="webos-homebrew-channel"></a>

## [`webos-homebrew-channel`](https://github.com/webosbrew/webos-homebrew-channel) ❌

The unofficial app store of LG's webOS TVs, with a registry of its own at `repo.webosbrew.org`. It has no command line. It is an app on the TV, backed by a luna service, `org.webosbrew.hbchannel.service`. That service installs from the URL of an `.ipk` file, which it checks against a SHA-256 hash, and an app ID alone installs nothing ([`services/service.ts`](https://github.com/webosbrew/webos-homebrew-channel/blob/v0.7.3/services/service.ts#L425-L460)). The app's front-end does the rest: it fetches the manifest of an app ID, compares its version to the installed one, and builds that request ([`frontend/views/DetailsPanel.js`](https://github.com/webosbrew/webos-homebrew-channel/blob/v0.7.3/frontend/views/DetailsPanel.js#L281-L344)). To wrap it, `mpm` would have to port that client and call the service through `luna-send`. It would also have to run on the TV's 32-bit userland, for which `mpm` ships no build. The request for a command line, [webosbrew/apps-repo#31](https://github.com/webosbrew/apps-repo/issues/31), has been open since 2022-01-02, and only its author has commented.

Reassess once a command line installs an app by its ID. Checked against Homebrew Channel `0.7.3`.

Declined in {mpm-release}`8.3.1`.

<a name="windows-subsystem-for-linux"></a>

## Windows Subsystem for Linux ❌ 🛟

[`wsl`](https://learn.microsoft.com/windows/wsl/) and [`wsl-update`](https://learn.microsoft.com/windows/wsl/).

Update the WSL kernel and its distributions. WSL is a platform, not a package manager: the managers that run inside a WSL distribution are the ones `mpm` wraps, and it wraps them directly.

Wikipedia: [Windows Subsystem for Linux](https://en.wikipedia.org/wiki/Windows_Subsystem_for_Linux).

Declined in {mpm-release}`8.0.0`.

<a name="wpkg"></a>

## [`wpkg`](https://windowspackager.org) ☠️

Windows Packager, a dpkg clone bringing Debian-style packaging and apt-like verbs to Windows. Its upstream is gone: windowspackager.org now serves a parking page offering the domain for sale, no canonical repository survives it, and the only trace left on GitHub is a single-star fork carrying no releases. Not to be confused with the unrelated [WPKG](https://wpkg.org) deployment tool, which shares the name and nothing else.

Declined in {mpm-release}`8.0.0`.

<a name="yt-dlp"></a>

## [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) ❌

A command-line audio and video downloader, not a package manager: what it fetches is media, addressed by URL, carrying no name, no version and no catalog to enumerate. Its `--update` flag replaces its own binary in place, which is the whole of its resemblance to one and the reason it keeps being suggested.

That is the verdict the [self-updating applications](#self-updating-applications) family carries, and yt-dlp would sit there but for the lifebuoy: no competitor drives it, so it cannot share a title promising `topgrade` reaches it.

Wikipedia: [yt-dlp](https://en.wikipedia.org/wiki/Yt-dlp).

Declined in {mpm-release}`8.0.0`.

<a name="zgenom"></a>

## [`zgenom`](https://github.com/jandamm/zgenom) ❌ 🛟

Zsh plugin manager reporting no version through any binary: its whole function set runs from `zgenom-api` to `zgenom-update` with no version command anywhere, so the probe that establishes a shell-function manager's presence has nothing to read. The upstream request to tag releases was closed on the maintainer's position that "*I consider everything merged into main as a stable release*" ([jandamm/zgenom#120](https://github.com/jandamm/zgenom/issues/120#issuecomment-1112530002)), so no version is coming. Its `list` compounds that by `cat`-ing the generated `init.zsh` verbatim rather than reporting an inventory.

Declined in {mpm-release}`8.0.0`.

<a name="zigup"></a>

## [`zigup`](https://github.com/marler8997/zigup) ❌ 🛟

Zig compiler manager reporting no version of its own, which is what disqualifies it: a bare argument means *install this Zig version*, so `--version`, `-V`, `-v` and `version` are each read as a version string and rejected. Upstream confirms the shape rather than the wording of it, having closed a report of the resulting panic by replacing it with `error: invalid zig version 'foo', unable to create a download URL for it` ([marler8997/zigup#187](https://github.com/marler8997/zigup/issues/187)); no request for a version flag was ever filed. Nothing else carries the number either, `build.zig.zon` declaring a `0.0.1` that has never moved while releases are date-stamped, and the companion-binary route that rescued [`raco`](managers/raco.md) does not apply: `zig` is what zigup installs rather than a sibling it ships with, so its version answers for whichever compiler is currently default. The [`zgenom`](#zgenom) verdict, and the rest of the tool is otherwise well shaped: `list`, `fetch`, `clean` and `keep` would have mapped cleanly.

Declined in {mpm-release}`8.0.0`.

<a name="zr"></a>

## [`zr`](https://github.com/jedahan/zr) ❌ 🛟

Zsh plugin manager owning no inventory to report: plugins are the arguments you hand it, so its whole `main.rs` recognizes `--update`, `--help`, `--version` and identifiers containing a slash, and there is no state to list. Wrapping it would buy a single `upgrade_all` over `zr --update`, which is what [`topgrade`](managers/topgrade.md) already reaches. No upstream request for a listing exists: the design is deliberate, documented in its README.

Declined in {mpm-release}`8.0.0`.

## Project-scoped dependency managers

Tools that resolve dependencies inside a working tree are out of scope today.

```{todo}
This is a big feature for the future, but is already delimited by the {attr}`~meta_package_manager.manager.ManagerScope.PROJECT` concept, the {meth}`~meta_package_manager.manager.PackageManager.discover_projects` extension point, and [issue #1725](https://github.com/kdeldycke/meta-package-manager/issues/1725).
```

`mpm` already covers the system-scoped part of these managers:

| Ecosystem             | Project files                                                                        | `mpm` manager                                                                    |
| :-------------------- | :----------------------------------------------------------------------------------- | :------------------------------------------------------------------------------- |
| C/C++                 | `conanfile.txt` (Conan), `vcpkg.json` (vcpkg)                                        | [`vcpkg`](managers/vcpkg.md)                                                     |
| Clojure               | `project.clj` (Leiningen), `deps.edn` (Clojure CLI)                                  | —                                                                                |
| Conda                 | `conda-lock.yml`                                                                     | [`conda`](managers/conda.md)                                                     |
| Elm                   | `elm.json` (`elm install`, formerly `elm-package`)                                   | —                                                                                |
| Go                    | `go.mod`, `go.sum`                                                                   | [`go`](managers/go.md)                                                           |
| Haskell               | `stack.yaml` (Stack), `package.yaml` (hpack), `*.cabal`, `cabal.project` (Cabal)     | —                                                                                |
| Java                  | `pom.xml` (Maven), `build.gradle` (Gradle), `ivy.xml`                                | —                                                                                |
| JavaScript            | `package.json`, `package-lock.json`, `yarn.lock`, `pnpm-lock.yaml`                   | [`npm`](managers/npm.md), [`yarn`](managers/yarn.md), [`pnpm`](managers/pnpm.md) |
| .NET                  | `*.csproj`, `packages.config` (NuGet)                                                | [`dotnet`](managers/dotnet.md)                                                   |
| Perl                  | `cpanfile`                                                                           | [`cpan`](managers/cpan.md)                                                       |
| PHP                   | `composer.json`, `composer.lock`                                                     | [`composer`](managers/composer.md)                                               |
| Python                | `requirements.txt`, `pyproject.toml`, `poetry.lock`, `uv.lock`                       | [`pip`](managers/pip.md), [`uv`](managers/uv.md)                                 |
| Ruby                  | `Gemfile`, `Gemfile.lock`                                                            | [`gem`](managers/gem.md)                                                         |
| Rust                  | `Cargo.toml`, `Cargo.lock`                                                           | [`cargo`](managers/cargo.md)                                                     |
| Swift and Objective-C | `Package.swift`, `Package.resolved` (SwiftPM), `Podfile`, `Podfile.lock` (CocoaPods) | —                                                                                |
