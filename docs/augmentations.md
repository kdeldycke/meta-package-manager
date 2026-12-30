# {octicon}`plus-circle` Manager augmentations

Package managers are not comparable: some ship advanced features others lack. Rather than expose that unevenness, `mpm` backfills the missing pieces on top of the native tools, so every manager gains a consistent baseline.

## Managers gaining features

Each ✅ below is a capability `mpm` synthesizes for a manager that does not provide it natively. The table renders straight from the capability declarations in the manager implementations, so it never drifts from the code. The rest of this page explains each column.

```{python:render}
:mirror:
from meta_package_manager._docs import augmentations_table

print(augmentations_table())
```

<!-- mirror -->

| Manager                                    | Full `upgrade --all` | Orphan sweep | Explicit install | Exact search | Extended search | Cooldown gate |
| :----------------------------------------- | :------------------: | :----------: | :--------------: | :----------: | :-------------: | :-----------: |
| [`apk`](managers/apk.md)                   |                      |              |                  |      ✅      |                 |               |
| [`apm`](managers/apm.md)                   |                      |              |                  |      ✅      |                 |               |
| [`apt`](managers/apt.md)                   |                      |              |        ✅        |              |                 |               |
| [`apt-cyg`](managers/apt-cyg.md)           |                      |              |                  |      ✅      |       ✅        |               |
| [`apt-mint`](managers/apt-mint.md)         |                      |              |        ✅        |              |       ✅        |               |
| [`aptitude`](managers/aptitude.md)         |                      |              |        ✅        |              |                 |               |
| [`asdf`](managers/asdf.md)                 |          ✅          |              |                  |      ✅      |       ✅        |               |
| [`aura`](managers/aura.md)                 |                      |      ✅      |        ✅        |              |       ✅        |               |
| [`bob`](managers/bob.md)                   |                      |              |                  |      ✅      |       ✅        |               |
| [`cards`](managers/cards.md)               |                      |              |                  |      ✅      |                 |               |
| [`cargo`](managers/cargo.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`choosenim`](managers/choosenim.md)       |                      |              |                  |      ✅      |       ✅        |               |
| [`chromebrew`](managers/chromebrew.md)     |                      |              |                  |      ✅      |       ✅        |               |
| [`clib`](managers/clib.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`composer`](managers/composer.md)         |                      |              |                  |      ✅      |                 |               |
| [`conda`](managers/conda.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`cran`](managers/cran.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`deb-get`](managers/deb-get.md)           |                      |              |                  |      ✅      |       ✅        |               |
| [`dkp-pacman`](managers/dkp-pacman.md)     |                      |      ✅      |        ✅        |              |       ✅        |               |
| [`dnf`](managers/dnf.md)                   |                      |              |        ✅        |      ✅      |       ✅        |               |
| [`dnf5`](managers/dnf5.md)                 |                      |              |        ✅        |      ✅      |       ✅        |               |
| [`dotnet`](managers/dotnet.md)             |                      |              |                  |      ✅      |       ✅        |               |
| [`eopkg`](managers/eopkg.md)               |                      |              |                  |      ✅      |                 |               |
| [`fink`](managers/fink.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`flatpak`](managers/flatpak.md)           |                      |              |        ✅        |      ✅      |       ✅        |      ✅       |
| [`gem`](managers/gem.md)                   |                      |              |                  |              |       ✅        |               |
| [`getnf`](managers/getnf.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`gext`](managers/gext.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`gh-ext`](managers/gh-ext.md)             |                      |              |                  |      ✅      |       ✅        |               |
| [`ghcup`](managers/ghcup.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`guix`](managers/guix.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`haxelib`](managers/haxelib.md)           |                      |              |                  |      ✅      |       ✅        |               |
| [`ips`](managers/ips.md)                   |                      |              |                  |      ✅      |       ✅        |               |
| [`juliaup`](managers/juliaup.md)           |                      |              |                  |      ✅      |       ✅        |               |
| [`krew`](managers/krew.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`luarocks`](managers/luarocks.md)         |          ✅          |              |                  |      ✅      |       ✅        |               |
| [`lure`](managers/lure.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`mamba`](managers/mamba.md)               |                      |              |                  |              |       ✅        |               |
| [`mas`](managers/mas.md)                   |                      |              |                  |      ✅      |       ✅        |      ✅       |
| [`micro`](managers/micro.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`microdnf`](managers/microdnf.md)         |                      |              |                  |      ✅      |       ✅        |               |
| [`micromamba`](managers/micromamba.md)     |                      |              |                  |              |       ✅        |               |
| [`mise`](managers/mise.md)                 |                      |              |                  |      ✅      |                 |               |
| [`nala`](managers/nala.md)                 |                      |              |        ✅        |      ✅      |       ✅        |               |
| [`nimble`](managers/nimble.md)             |                      |              |                  |      ✅      |       ✅        |               |
| [`nix`](managers/nix.md)                   |                      |              |                  |      ✅      |       ✅        |               |
| [`npm`](managers/npm.md)                   |                      |              |                  |      ✅      |                 |               |
| [`octave`](managers/octave.md)             |                      |              |                  |      ✅      |       ✅        |               |
| [`oma`](managers/oma.md)                   |                      |              |        ✅        |      ✅      |       ✅        |               |
| [`opam`](managers/opam.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`opkg`](managers/opkg.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`pacaur`](managers/pacaur.md)             |                      |      ✅      |        ✅        |              |       ✅        |               |
| [`pacman`](managers/pacman.md)             |                      |      ✅      |        ✅        |              |       ✅        |               |
| [`pacstall`](managers/pacstall.md)         |                      |              |                  |      ✅      |       ✅        |               |
| [`pamac`](managers/pamac.md)               |                      |              |        ✅        |      ✅      |       ✅        |               |
| [`paru`](managers/paru.md)                 |                      |      ✅      |        ✅        |      ✅      |       ✅        |      ✅       |
| [`pearl`](managers/pearl.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`pikaur`](managers/pikaur.md)             |                      |      ✅      |        ✅        |      ✅      |       ✅        |               |
| [`pip`](managers/pip.md)                   |          ✅          |              |                  |              |                 |               |
| [`pkcon`](managers/pkcon.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`pkg`](managers/pkg.md)                   |                      |              |        ✅        |              |                 |               |
| [`pkg-tools`](managers/pkg-tools.md)       |                      |              |                  |      ✅      |       ✅        |               |
| [`pkgin`](managers/pkgin.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`pkgit`](managers/pkgit.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`pkgman`](managers/pkgman.md)             |                      |              |                  |      ✅      |                 |               |
| [`pnpm`](managers/pnpm.md)                 |                      |              |                  |      ✅      |                 |               |
| [`prt-get`](managers/prt-get.md)           |                      |              |                  |      ✅      |       ✅        |               |
| [`pwsh-gallery`](managers/pwsh-gallery.md) |                      |              |                  |              |       ✅        |               |
| [`pyenv`](managers/pyenv.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`rpm-ostree`](managers/rpm-ostree.md)     |                      |              |                  |      ✅      |                 |               |
| [`scoop`](managers/scoop.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`sfsu`](managers/sfsu.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`shelly`](managers/shelly.md)             |                      |              |        ✅        |      ✅      |       ✅        |               |
| [`slackpkg`](managers/slackpkg.md)         |                      |              |                  |      ✅      |       ✅        |               |
| [`slapt-get`](managers/slapt-get.md)       |                      |              |                  |      ✅      |       ✅        |               |
| [`snap`](managers/snap.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`soar`](managers/soar.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`sorcery`](managers/sorcery.md)           |                      |              |                  |      ✅      |       ✅        |               |
| [`spack`](managers/spack.md)               |                      |              |                  |      ✅      |                 |               |
| [`swupd`](managers/swupd.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`tazpkg`](managers/tazpkg.md)             |                      |              |                  |      ✅      |       ✅        |               |
| [`tlmgr`](managers/tlmgr.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`trizen`](managers/trizen.md)             |                      |      ✅      |        ✅        |      ✅      |       ✅        |               |
| [`urpmi`](managers/urpmi.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`uv`](managers/uv.md)                     |          ✅          |              |                  |              |                 |               |
| [`vagrant`](managers/vagrant.md)           |          ✅          |              |                  |      ✅      |       ✅        |               |
| [`vcpkg`](managers/vcpkg.md)               |                      |              |                  |      ✅      |       ✅        |               |
| [`whalebrew`](managers/whalebrew.md)       |                      |              |                  |      ✅      |       ✅        |               |
| [`xbps`](managers/xbps.md)                 |                      |              |        ✅        |      ✅      |       ✅        |               |
| [`yarn`](managers/yarn.md)                 |                      |              |                  |      ✅      |       ✅        |               |
| [`yarn-berry`](managers/yarn-berry.md)     |                      |              |                  |      ✅      |       ✅        |               |
| [`yay`](managers/yay.md)                   |                      |      ✅      |        ✅        |      ✅      |       ✅        |               |
| [`yum`](managers/yum.md)                   |                      |              |        ✅        |      ✅      |       ✅        |               |
| [`zef`](managers/zef.md)                   |                      |              |                  |      ✅      |       ✅        |               |
| [`zeroinstall`](managers/zeroinstall.md)   |                      |              |                  |      ✅      |       ✅        |               |
| [`zvm`](managers/zvm.md)                   |                      |              |                  |      ✅      |       ✅        |               |
| [`zypper`](managers/zypper.md)             |                      |      ✅      |                  |              |                 |               |

<!-- mirror-end -->

## Free `upgrade --all`

Some managers cannot upgrade every outdated package in a single command. [`pip`, for instance, has no full-upgrade subcommand](https://github.com/pypa/pip/issues/4551). When a manager only knows how to upgrade one package at a time, `mpm` synthesizes the bulk operation: it lists the outdated packages and upgrades them one by one, so `mpm upgrade --all` works everywhere. The `--plan` option shows the synthesis, one upgrade command per outdated package where a native bulk upgrade is a single command:

```shell-session
$ mpm --uv --plan upgrade --all
/opt/homebrew/bin/uv --color never --no-progress pip install --upgrade anyio
/opt/homebrew/bin/uv --color never --no-progress pip install --upgrade docutils
/opt/homebrew/bin/uv --color never --no-progress pip install --upgrade platformdirs
/opt/homebrew/bin/uv --color never --no-progress pip install --upgrade pyproject-fmt
/opt/homebrew/bin/uv --color never --no-progress pip install --upgrade sphinx-autodoc-typehints
```

The *Full `upgrade --all`* column above lists the managers relying on this backfill.

## Free orphan sweep

Some managers can list their orphaned dependencies but have no verb to remove them all in one go. [`pacman`](managers/pacman.md) is the canonical case: Arch users chain the two native primitives by hand, with the classic `pacman -Rns $(pacman -Qtdq)` idiom. When a manager implements the `orphans` listing and per-package removal but no native sweep, `mpm cleanup --orphans` synthesizes the sweep in-process: list the orphans, remove each one (recursively where the manager supports it, so every listed root takes its own now-orphaned subtree along), then re-query and repeat until the listing settles, since removing an orphan can orphan its own dependencies.

```shell-session
$ mpm --pacman cleanup --orphans
```

The *Orphan sweep* column above lists the managers relying on this backfill.

## Explicit installs survive orphan sweeps

A manager records why each package is installed: on explicit request, or only as a dependency of another package. Its orphan sweep removes a dependency once nothing needs it. Some managers do not change that record when asked to install a package they already hold as a dependency. [`pacman`](managers/pacman.md), for instance, reinstalls the package and keeps its old install reason. A later `mpm cleanup --orphans` could then remove a package the user asked for.

When a manager has a command that changes only the install reason, `mpm install` and `mpm restore` run it after they install a package that was already present:

```shell-session
$ mpm --pacman install jq
```

The *Explicit install* column above lists the managers relying on this backfill.

## Better search

`mpm` normalizes search across managers. Its `--exact` and `--extended` flags work against every manager, even those whose native search cannot filter that way: `mpm` runs the closest native query, then refilters the raw results itself to honor the flag. The *Exact search* and *Extended search* columns above list which managers rely on this.

It goes one step further for a manager that ships no search command at all. [`opkg`](managers/opkg.md) is the modest example: a bare project used by a confidential audience, with only the basic primitives (`update`, `list`, ...). `mpm` gives it a `search` anyway, simulated by listing every available package and filtering the result:

```shell-session
$ mpm --opkg search nano
(...)
```

## Supply-chain cooldown gate

A release-age [cooldown](cooldown.md) needs a mechanism inside the manager to filter versions by publication date, and most managers ship none. Where the manager's install unit is a self-contained artifact, or its whole transaction is enumerable with a native exclusion flag, `mpm` synthesizes the gate itself: it probes each package's publication date through the manager's own CLI, reading a server-set timestamp the package's author cannot backdate, and holds back any release younger than the window.

```shell-session
$ mpm --flatpak --cooldown "7 days" upgrade --all
```

The *Cooldown gate* column above lists the managers relying on this backfill. The probe's admission rules, per-manager mechanisms and limits are covered by the [cooldown page](cooldown.md).

## Universal augmentations

The table above is *selective*: each ✅ backfills a capability only some managers lack. A second class of augmentation applies to **every** manager `mpm` drives, whether or not its native CLI cooperates.

### Safe `--dry-run` everywhere

`mpm` intercepts each state-changing call and logs it instead of running it, so any manager becomes previewable even when its own CLI has no dry-run mode:

```shell-session
$ mpm --dry-run --apt upgrade --all
warning: Dry-run: (...)
```

### Inspect the plan before running

`mpm --plan <operation>` prints the exact package-manager commands a state-changing operation would run, without running them. Unlike `--dry-run`, which simulates *every* call and so leaves `install`, `remove` and `upgrade --all` unable to resolve what they would do, plan mode still runs the read-only lookups those operations need, then captures only the mutations, one copy-pasteable line per command on stdout:

```shell-session
$ mpm --plan --brew upgrade --all
HOMEBREW_NO_ANALYTICS=1 HOMEBREW_NO_ENV_HINTS=1 HOMEBREW_NO_AUTO_UPDATE=1 /opt/homebrew/bin/brew upgrade --quiet --yes --formula
```

Each line carries the resolved binary path and the forced environment, so the plan doubles as an audit trail and pipes straight into a shell.

### A report of what each command changed

A native command reports what it changed in its own words, or not at all. `mpm` reads each manager's installed inventory before and after it runs `install`, `remove`, `upgrade`, `restore` or `cleanup --orphans`, and diffs the two readings, so every manager gets the same report. On the trail, `upgrade --all` counts the outcomes of each manager, and the orphan sweep counts its removals beside its category:

```console
$ mpm --brew upgrade --all
✓ brew.upgrade_all (1 upgraded) (15.6s)
✓ Upgraded 1/1 managers
```

The table follows on stdout, one row per package with its `From` and `To` versions and its `Status`:

| Status            | Meaning                                                                                                                      |
| :---------------- | :--------------------------------------------------------------------------------------------------------------------------- |
| 🆙 upgraded       | The installed version moved to a newer one.                                                                                  |
| ⏪ downgraded     | The installed version moved back to an older one.                                                                            |
| 🆕 installed      | A package the command installed, a version it added beside an older one, or a dependency it pulled in.                       |
| 🗑️ removed        | A package the command removed, or one it dropped along the way.                                                              |
| ⚓ kept           | A version that stays installed beside one the command added or removed, like the older build an upgrade leaves behind.       |
| ⏸️ cooldown       | Still outdated: the [cooldown](cooldown.md) holds it back.                                                                   |
| 🔑 no password    | Still outdated: the command stopped on a [password prompt](sudo.md#managers-escalating-internally) nobody answered.          |
| ⏳ still outdated | Still outdated for another reason: a failed build, a pinned package, a delisted one, or one the native command leaves alone. |

Only an upgrade names the packages it expects to move, so only an upgrade reports `cooldown`, `no password` and `still outdated` rows.

A package installed at several versions side by side, like a tool that [`asdf`](managers/asdf.md) keeps at two versions or a kernel that DNF keeps in several builds, gets a row for each of its versions when the command added or removed one: `installed` for a version it added, `removed` for a version it dropped, and `kept` for a version that stays installed. So when an upgrade leaves the older version installed, the table names it, and the new version reads `installed`, never `upgraded`, in the table and on the trail of `upgrade --all`.

A `cooldown` row dates the version in its `To` column. `Released` is the day that version was published, and `Eligible` is the day it clears the cooldown window, both in UTC. The table shows the two columns when a row carries a date, and `--columns` selects them in any report. A package held because its release has no readable date leaves both empty.

The table takes the format `--table-format` selects and the columns `--columns` keeps. A serialized format like JSON carries the bare status words, for a script to match, and the two dates as ISO 8601 timestamps. The report costs one listing of the installed packages on each side of the command, plus one `outdated` listing before an upgrade. A manager whose listing carries no versions gets no report, and neither does a `--dry-run` or `--plan` run, which moves nothing.

### Comparable versions across schemes

Package managers report versions in mutually incompatible schemes: semver, PEP 440, calendar versioning, Debian epochs, Gentoo suffixes, and more. Rather than a parser per format, `mpm` runs every version through a single tokenizer that yields a good-enough ordering, so `outdated` shows a meaningful installed-to-latest comparison even for managers whose native output never could.

### Standard package URLs (purl)

Every package `mpm` reports carries a [purl](https://github.com/package-url/purl-spec) identifier that the native tools do not emit. It is the same identifier that powers `mpm sbom`, giving every manager a portable, tool-agnostic package name.

`mpm` also reads a purl as a package specifier, by the rules of [purl-spec `v1.1.0`](https://github.com/package-url/purl-spec/releases/tag/v1.1.0). It normalizes each part that a registered type compares without case, like the name of a `pkg:brew/` formula. It passes each case of the purl-spec test suite, except 7 cases that contradict the standard or another case. A purl that breaks a rule of its type still resolves, with a warning naming the rule. A type that no manager serves, like `swift`, stops the command with a usage error. A type whose managers are all missing from the selection, like `deb` on macOS, fails its package alone: the command acts on the other packages, then exits `1`. A registered type reaches each manager serving it, under the package ID that manager uses: `pkg:brew/homebrew/cask/firefox` names the `firefox` cask of [`cask`](managers/cask.md), and `pkg:vscode-extension/ms-python/python` the `ms-python.python` extension of [`vscode`](managers/vscode.md) and [`vscodium`](managers/vscodium.md).

### One sudo prompt, uniform policy

Managers disagree on whether an operation needs root. `mpm` applies a consistent policy: system managers ([`apt`](managers/apt.md), [`dnf`](managers/dnf.md), [`pacman`](managers/pacman.md), …) escalate, user-level managers do not. Before a state-changing command it probes the `sudo` credential cache and silently keeps a warm one alive; only a cold cache on an interactive terminal draws a single up-front password prompt, naming the escalating managers and branded `[mpm]`, instead of letting each manager prompt mid-run. Off a terminal, managers that need root fail fast rather than hanging on a hidden prompt.

Managers that run `sudo` from inside their own commands, like [`fink`](managers/fink.md), reuse the warm cache too. On a terminal with a cold cache, `mpm` runs such a manager last and without a spinner, so its password prompt stays answerable. A mutating call that goes silent there, with no prompt on screen, draws a warning pointing at the possibly hidden password prompt. [`cask`](managers/cask.md) is the exception to the warm cache: Homebrew drops the cached credentials before its own `sudo`, so `mpm` handles it as on a cold one. See [privilege escalation](sudo.md) for the full story.
