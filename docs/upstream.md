# {octicon}`cross-reference` Upstream

`mpm` sits on a large ecosystem: the package managers it wraps, the libraries it imports, and the toolchain compiling its binaries. This page records what the project sends back to those upstreams: merged fixes, bug reports, and the workarounds it carries where an upstream declined or has not moved yet.

Three neighboring inventories live elsewhere:

- Contributions to Click, `python-tabulate`, Pygments, Sphinx and the rest of the CLI and documentation toolchain are tracked on [Click Extra's own upstream page](https://kdeldycke.github.io/click-extra/upstream.html).
- Submissions of `mpm` itself to distribution channels are catalogued in [the packaging page](packaging.md).
- Contributions of mpm.app, the SwiftBar and Xbar plugin and the GNOME Shell extension to their hosts are on [the upstream page of mpm.app](https://mpm.run/app/upstream/).

## Code contributed upstream

### [Nuitka](https://github.com/Nuitka/Nuitka)

Every release ships standalone binaries compiled by Nuitka, and that lane keeps returning fixes for the packages `mpm` bundles:

- [Nuitka/Nuitka#3578](https://github.com/Nuitka/Nuitka/pull/3578): Add missing data file for `rfc3987_syntax` package.
- [Nuitka/Nuitka#3446](https://github.com/Nuitka/Nuitka/pull/3446): Add missing data file for `cyclonedx` package.
- [Nuitka/Nuitka#3037](https://github.com/Nuitka/Nuitka/pull/3037): Typo in `license_expression` package ID.
- [Nuitka/Nuitka#3033](https://github.com/Nuitka/Nuitka/pull/3033): Add data file for `license-expression` package.
- [Nuitka/Nuitka#2021](https://github.com/Nuitka/Nuitka/pull/2021): Standalone: Add invisible `md__mypyc` dependency for `charset_normalizer`.
- [Nuitka/Nuitka#1918](https://github.com/Nuitka/Nuitka/pull/1918): Standalone: Added data file for `lark` package.

### [boltons](https://github.com/mahmoud/boltons)

`mpm` stripped ANSI sequences out of manager output through `boltons.strutils.strip_ansi`, before `click_extra.strip_ansi` took over:

- [mahmoud/boltons#257](https://github.com/mahmoud/boltons/issues/257) reported the function eating characters that were not ANSI codes, and [mahmoud/boltons#258](https://github.com/mahmoud/boltons/pull/258) rewrote the stripping with a regex and tests.

### [Poetry](https://github.com/python-poetry/poetry)

Poetry was the project's build backend before uv:

- [python-poetry/poetry#2579](https://github.com/python-poetry/poetry/issues/2579) asked for Trove classifiers to be sourced from the canonical PyPA definitions, and [python-poetry/poetry#2881](https://github.com/python-poetry/poetry/pull/2881) implemented the validation.
- The `main()` indirection of `meta_package_manager/__main__.py`, required to reconcile Poetry's script entry points ([python-poetry/poetry#5981](https://github.com/python-poetry/poetry/issues/5981)), is still in place.

### Project listings

- [awesomeSBOM/awesome-sbom#37](https://github.com/awesomeSBOM/awesome-sbom/pull/37) and [CycloneDX/cyclonedx.org-archived#319](https://github.com/CycloneDX/cyclonedx.org-archived/pull/319) list `mpm` among SBOM producers.
- [ripytide/metapac#239](https://github.com/ripytide/metapac/pull/239) adds `mpm` to the reference list of a fellow meta manager.

## Upstreamed from meta-package-manager

Problems this project hit first and reported upstream, since fixed there.

### `mas`

- [mas-cli/mas#1248](https://github.com/mas-cli/mas/issues/1248): `--json` output contained unescaped control characters. The permissive decoding in [`mas`](managers/mas.md)'s wrapper stays, for the releases still in the wild.

### `scoop`

- [ScoopInstaller/Scoop#6457](https://github.com/ScoopInstaller/Scoop/issues/6457): `scoop --version` printed the raw `git log` line of its checkout instead of a clean version.

### `sfsu`

- [winpax/sfsu#1180](https://github.com/winpax/sfsu/issues/1180): on Windows on ARM, [`sfsu`](managers/sfsu.md) read every app installed for `arm64` as `Install failed`, and its `status` skipped them.

### `uv`

- [astral-sh/uv#19089](https://github.com/astral-sh/uv/issues/19089): a span-shaped `exclude-newer-package` value resolved to a no-op timestamp.
- [astral-sh/uv#18010](https://github.com/astral-sh/uv/issues/18010): `uv` failed to install `Nuitka>=4` while `pip` could.
- [astral-sh/uv#16312](https://github.com/astral-sh/uv/issues/16312) and [astral-sh/uv#11234](https://github.com/astral-sh/uv/issues/11234): binaries built from a `uv`-installed Python broke on macOS `arm64` and Ubuntu runners. Both were also chased from the other side of the fence, as [Nuitka/Nuitka#3637](https://github.com/Nuitka/Nuitka/issues/3637) and [Nuitka/Nuitka#3325](https://github.com/Nuitka/Nuitka/issues/3325).

### [Nuitka](https://github.com/Nuitka/Nuitka)

- [Nuitka/Nuitka#3750](https://github.com/Nuitka/Nuitka/issues/3750): `--project` did not recognize the `uv_build` build backend.
- [Nuitka/Nuitka#3173](https://github.com/Nuitka/Nuitka/issues/3173): the `nuitka` CLI was not found on Windows when installed with `uv`.
- [Nuitka/Nuitka#2020](https://github.com/Nuitka/Nuitka/issues/2020): compiled binaries missed `charset_normalizer` data files, fixed by the matching pull request above.

## Addressed by meta-package-manager

The user-facing inventory of what `mpm` backfills on top of native tools is [the augmentations page](augmentations.md). The entries below link each backfill to the upstream decision or gap behind it.

### Search

[`yarn`](managers/yarn.md) closed the request for a search command without shipping one ([yarnpkg/yarn#778](https://github.com/yarnpkg/yarn/issues/778)). `mpm` simulates exact-match search through `yarn info`.

### Full upgrade

[`pip`](managers/pip.md) never grew an upgrade-all command ([pypa/pip#59](https://github.com/pypa/pip/issues/59)). `mpm` synthesizes it by upgrading each outdated package one by one.

### Outdated queries

[`dotnet`](managers/dotnet.md) never implemented `dotnet tool list --outdated`: an SDK maintainer wrote the spec in [dotnet/sdk#22853](https://github.com/dotnet/sdk/issues/22853), which was then closed as not planned. `mpm` checks the installed tools against NuGet itself, without mutating them.

[`brew`](managers/brew.md) rejects `--formula` next to `--greedy` ever since [Homebrew/brew#8229](https://github.com/Homebrew/brew/pull/8229) added the selector to `brew upgrade`, and tolerating the pair as a no-op was declined in [Homebrew/brew#16135](https://github.com/Homebrew/brew/issues/16135). `mpm` passes no `--greedy` of its own, and an `operations` override adds it to the commands of [`cask`](managers/cask.md) alone.

### Concurrency

Parallel conda transactions corrupt packages and caches rather than block on a lock, and upstream closed the report as not planned ([conda/conda#13037](https://github.com/conda/conda/issues/13037)). `mpm` folds [`conda`](managers/conda.md), [`mamba`](managers/mamba.md) and [`micromamba`](managers/micromamba.md) into one serial lane instead: see [the concurrency page](concurrency.md).

### Cooldown

[`yay`](managers/yay.md) exposes no hook for a release-age gate, so `mpm` injects one through an `init.lua` hook. The request for a less invasive injection point is open at [Jguer/yay#2883](https://github.com/Jguer/yay/issues/2883). The full per-manager inventory of cooldown support is on [the cooldown page](cooldown.md).

### Privilege escalation

Microsoft's Windows `sudo` caches no credentials, so each escalation raises its own UAC dialog: the cache request is open at [microsoft/sudo#1](https://github.com/microsoft/sudo/issues/1). `mpm` ranks `gsudo` first and warms whichever escalator can be primed: see [the privilege elevation page](sudo.md).

## Declined by upstream

### [Homebrew](https://github.com/Homebrew/brew)

The SPDX documents [`brew`](managers/brew.md) generates point their `documentNamespace` at `https://formulae.brew.sh/spdx/...` URLs that 404, and publishing the missing files was declined ([Homebrew/brew#22741](https://github.com/Homebrew/brew/issues/22741)). `mpm`'s SPDX aggregation copies the value through verbatim, keeping the merged document consistent with its sources.

## Open upstream

### `scoop`

- [ScoopInstaller/Scoop#3936](https://github.com/ScoopInstaller/Scoop/issues/3936): a failed Scoop command exits `0`, so `mpm` cannot tell from the exit code that a [`scoop`](managers/scoop.md) operation failed. [A comment](https://github.com/ScoopInstaller/Scoop/issues/3936#issuecomment-5906054776) from this project traces the cause in Scoop `0.6.0`: `bin/scoop.ps1` never exits with the code of its subcommand.

### `winget`

- [microsoft/winget-cli#6794](https://github.com/microsoft/winget-cli/issues/6794): of two [`winget`](managers/winget.md) processes that start in the same millisecond, one exits with `0x8A150001` and prints nothing. `mpm` starts that one again.

### [Nuitka](https://github.com/Nuitka/Nuitka)

- [Nuitka/Nuitka-website#125](https://github.com/Nuitka/Nuitka-website/issues/125): document how extras, wheel, onefile and standalone modes combine.

### [packageurl-python](https://github.com/package-url/packageurl-python)

- [package-url/packageurl-python#188](https://github.com/package-url/packageurl-python/pull/188): add `PURL_TYPES` and enforce validation of purl types. `mpm` parses purls without packageurl-python, which only its `[sbom-offline]` extra installs, so it keeps its own table of the registered types: `PURL_TYPES` in `meta_package_manager/package.py`.

### [license-expression](https://github.com/aboutcode-org/license-expression)

- [aboutcode-org/license-expression#99](https://github.com/aboutcode-org/license-expression/issues/99): the `data` subfolder is missing from the package manifest. Its bundling side was patched in the Nuitka pull request above.

### [py-serializable](https://github.com/madpah/serializable)

- [madpah/serializable#200](https://github.com/madpah/serializable/issues/200): on Python `3.16`, XML attributes get a second `ns1:` prefix, so the CycloneDX XML export of `mpm sbom` fails schema validation.

### Candidate managers

Reports filed while vetting tools for the [benchmark's queue](benchmark.md):

- [marwanhawari/stew#91](https://github.com/marwanhawari/stew/issues/91): `stew install` stops on three interactive prompts, so [`stew`](managers/stew.md) cannot install a package unattended.
- [zerobrewhq/zerobrew#404](https://github.com/zerobrewhq/zerobrew/issues/404): the `openssl@3` build breaks. An earlier report of Python package install failures ([zerobrewhq/zerobrew#336](https://github.com/zerobrewhq/zerobrew/issues/336)) was fixed within days.

### CI infrastructure

- [Cyberboss/install-winget#12](https://github.com/Cyberboss/install-winget/issues/12): runner compatibility for the action installing [`winget`](managers/winget.md) on `mpm`'s Windows test lane.
- [pypi/warehouse#20854](https://github.com/pypi/warehouse/issues/20854): the CDN cached a cut-off uncompressed copy of the `meta-package-manager` JSON API response, so the setup guide read the package as never released and reopened [#1728](https://github.com/kdeldycke/meta-package-manager/issues/1728). PyPI purged it, and the issue stays open while the CDN vendor investigates.

### Project listings

- [spdx/sbom-landscape#32](https://github.com/spdx/sbom-landscape/issues/32): add `mpm` to the SPDX landscape.
- [universalinstallscript/universalinstallscript#2](https://github.com/universalinstallscript/universalinstallscript/issues/2): `mpm install` as an implementation of [XKCD #1654](https://xkcd.com/1654/).
- [jakob-pennington/awesome-devsecops#83](https://github.com/jakob-pennington/awesome-devsecops/pull/83): add `mpm` to the DevSecOps list.
