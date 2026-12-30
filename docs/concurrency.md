# {octicon}`cpu` Concurrency

Every `mpm` command fans out over the managers it selected and drives them at the same time. That is where most of the speed comes from: an `mpm outdated` on a machine carrying a dozen managers costs about as long as its slowest one, rather than the sum of all twelve.

Two things bound that parallelism: how many managers you let run at once, and the handful that reach a backend some other manager reaches too.

## How many run at once

`--jobs` caps the number of managers running concurrently. It takes a count, or one of two keywords: `auto`, the default, is one fewer than the machine's logical CPU cores, leaving one free for `mpm` itself and for the system; `max` is all of them. `--jobs 1` runs the managers one after another.

Two situations ignore that setting and run sequentially anyway. A batch of one manager has nothing left to parallelize. And `--verbosity DEBUG` streams every manager's raw output line by line, where interleaving a dozen of them would scramble the narration the flag exists to produce.

Before any of that, every command detects which of the managers it selected are installed, by asking each of them for its version. That round is bounded by `--jobs` and takes the same two exceptions, and it is the only work `mpm managers` does: `--jobs` therefore still matters to a command driving no package operation at all.

## What each command spreads

- ⇶⇶⇶ every selected manager runs at once.
- ⇉⇶→ mixed concurrency, where every manager runs at once, except the ones that share a [backend](#shared-backends) or [package folders](#shared-package-folders), which run one after the other.
- →→→ one manager at a time, whatever `--jobs` says.

```{python:render}
:mirror:
from meta_package_manager._docs import concurrency_table

print(concurrency_table())
```

<!-- mirror -->

| Command                        | Concurrency |
| :----------------------------- | :---------: |
| `mpm cleanup`                  |     ⇉⇶→     |
| `mpm doctor`                   |     ⇉⇶→     |
| `mpm dump`                     |     ⇶⇶⇶     |
| `mpm install`                  |     ⇉⇶→     |
| `mpm install <untied package>` |     →→→     |
| `mpm installed`                |     ⇶⇶⇶     |
| `mpm orphans`                  |     ⇶⇶⇶     |
| `mpm outdated`                 |     ⇶⇶⇶     |
| `mpm remove`                   |     ⇉⇶→     |
| `mpm restore`                  |     ⇉⇶→     |
| `mpm sbom`                     |     ⇶⇶⇶     |
| `mpm search`                   |     ⇶⇶⇶     |
| `mpm sync`                     |     ⇉⇶→     |
| `mpm upgrade`                  |     ⇉⇶→     |

<!-- mirror-end -->

Managers run in parallel; a single manager's own packages do not. An `mpm remove pkg-a pkg-b` drives [`brew`](managers/brew.md) and [`cargo`](managers/cargo.md) at the same time, but hands `pkg-a` and `pkg-b` to `brew` one at a time. No package manager is safe to invoke twice at once against its own state.

The one command that parallelizes nothing is an `mpm install` naming a package you left untied to a manager. That install is a priority search: try the managers in order and stop at the first one carrying the package, which cannot be answered by running them all at once. `mpm` notes at `INFO` when an explicit `--jobs` is ignored for this reason. Tie the package to a manager, with `--brew` or with a purl like `pkg:brew/curl`, and the install joins the ⇉⇶→ row above.

The subcommands that drive no package operation of their own are left out of the table: there is nothing for them to spread.

## Shared backends

Two managers are normally independent processes over disjoint state, which is what makes running them together safe. The exception is the group below: each of these drives a backend that another manager in the pool drives too, so the two queue on one lock.

`mpm` never lets two members of the same family mutate at the same time. Each waits for the previous one, even at a higher `--jobs`, while managers outside the family keep running in parallel.

```{python:render}
:mirror:
from meta_package_manager._docs import lock_families_sankey

print(lock_families_sankey())
```

<!-- mirror -->

```mermaid
---
config: {"sankey": {"showValues": false, "width": 800, "height": 600}}
---
sankey-beta

Serialized managers,pacman database,8
Serialized managers,dpkg lock,7
Serialized managers,RPM database,6
Serialized managers,Homebrew prefix,3
Serialized managers,conda environment prefix,3
Serialized managers,Gentoo package database,2
Serialized managers,Scoop tree,2
Serialized managers,Slackware package database,2
Serialized managers,pkg install database,2
pacman database,aura,1
pacman database,pacaur,1
pacman database,pacman,1
pacman database,pamac,1
pacman database,paru,1
pacman database,pikaur,1
pacman database,trizen,1
pacman database,yay,1
dpkg lock,apt,1
dpkg lock,apt-mint,1
dpkg lock,aptitude,1
dpkg lock,deb-get,1
dpkg lock,nala,1
dpkg lock,oma,1
dpkg lock,pacstall,1
RPM database,dnf,1
RPM database,dnf5,1
RPM database,microdnf,1
RPM database,urpmi,1
RPM database,yum,1
RPM database,zypper,1
Homebrew prefix,brew,1
Homebrew prefix,cask,1
Homebrew prefix,vcpkg,1
conda environment prefix,conda,1
conda environment prefix,mamba,1
conda environment prefix,micromamba,1
Gentoo package database,emerge,1
Gentoo package database,pmerge,1
Scoop tree,scoop,1
Scoop tree,sfsu,1
Slackware package database,slackpkg,1
Slackware package database,slapt-get,1
pkg install database,pkg,1
pkg install database,ports,1
```

<!-- mirror-end -->

```{python:render}
:mirror:
from meta_package_manager._docs import lock_families_table

print(lock_families_table())
```

<!-- mirror -->

| Shared backend             | Managers                                                                                                                                                                                                                                       | Why?                                                                                                                                                                                                                   |
| :------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| pacman database            | [`aura`](managers/aura.md), [`pacaur`](managers/pacaur.md), [`pacman`](managers/pacman.md), [`pamac`](managers/pamac.md), [`paru`](managers/paru.md), [`pikaur`](managers/pikaur.md), [`trizen`](managers/trizen.md), [`yay`](managers/yay.md) | they all reach the pacman database (`/var/lib/pacman/db.lck`), and two of them mutating at once fail to init their transaction                                                                                         |
| dpkg lock                  | [`apt`](managers/apt.md), [`apt-mint`](managers/apt-mint.md), [`aptitude`](managers/aptitude.md), [`deb-get`](managers/deb-get.md), [`nala`](managers/nala.md), [`oma`](managers/oma.md), [`pacstall`](managers/pacstall.md)                   | they all install through `dpkg` and serialize on its `/var/lib/dpkg/lock`                                                                                                                                              |
| RPM database               | [`dnf`](managers/dnf.md), [`dnf5`](managers/dnf5.md), [`microdnf`](managers/microdnf.md), [`urpmi`](managers/urpmi.md), [`yum`](managers/yum.md), [`zypper`](managers/zypper.md)                                                               | they all reach the RPM database, where a second writer either waits for the first one to finish or fails on its lock                                                                                                   |
| Homebrew prefix            | [`brew`](managers/brew.md), [`cask`](managers/cask.md), [`vcpkg`](managers/vcpkg.md)                                                                                                                                                           | `brew` and `cask` are the same `brew` binary, and two concurrent `brew update` collide on Homebrew's own update lock, while `vcpkg` builds its ports with Homebrew's `cmake`, which a `brew upgrade` deletes mid-build |
| conda environment prefix   | [`conda`](managers/conda.md), [`mamba`](managers/mamba.md), [`micromamba`](managers/micromamba.md)                                                                                                                                             | they act on one environment prefix and one package cache, and `conda` honors none of the locks `mamba` takes on them                                                                                                   |
| Gentoo package database    | [`emerge`](managers/emerge.md), [`pmerge`](managers/pmerge.md)                                                                                                                                                                                 | they record into the same database of installed packages, and each one sees what the other installed                                                                                                                   |
| Scoop tree                 | [`scoop`](managers/scoop.md), [`sfsu`](managers/sfsu.md)                                                                                                                                                                                       | they work on the same `~/scoop` tree, `sfsu` delegating its mutating operations to the `scoop` binary itself                                                                                                           |
| Slackware package database | [`slackpkg`](managers/slackpkg.md), [`slapt-get`](managers/slapt-get.md)                                                                                                                                                                       | they both install through Slackware's `installpkg`, `upgradepkg` and `removepkg`, which record each package in `/var/lib/pkgtools/packages` and lock nothing of that database                                          |
| pkg install database       | [`pkg`](managers/pkg.md), [`ports`](managers/ports.md)                                                                                                                                                                                         | `ports` keeps no registry of its own and registers what it builds through `pkg`, whose advisory lock on that shared install database refuses a second writer                                                           |

<!-- mirror-end -->

Every manager the table does not name runs in parallel, unless it shares [package folders](#shared-package-folders) with another manager. Each family member repeats its own constraint in the *Concurrency* section of its page, so the fact is one click away from wherever you meet the manager.

## Shared package folders

A manager can also list the packages of another one. [`pip`](managers/pip.md), when it drives the system Python of Fedora, lists the Python packages that [`dnf5`](managers/dnf5.md) installs into `/usr/lib/python3.14/site-packages`. Run at the same time, a `dnf5` upgrade could land between the two readings that `pip` compares for its report, and that report would list the upgrade too.

So `mpm` also runs one after the other the managers whose package folders nest, where a folder of one holds, or sits in, a folder of the other. The families of the table above whose backend installs into fixed folders name them, like the folders of a Linux distribution under `/usr`, all but `/usr/local`. [`pip`](managers/pip.md) and [`uv`](managers/uv.md) read theirs from the Python they drive, [`gem`](managers/gem.md) from its `GEM_PATH`, [`cpan`](managers/cpan.md) from the `@INC` of its Perl, and [`npm`](managers/npm.md) from its global prefix. So a `pip` in a virtual environment keeps running in parallel. The `npm` of Arch Linux keeps its global packages in `/usr/lib/node_modules`, so it waits for [`pacman`](managers/pacman.md). [`pkcon`](managers/pkcon.md) names the folders of the distribution, so it waits for the native manager of its backend, whichever it is. The managers of the distributions that no family covers, like [`apk`](managers/apk.md) and [`xbps`](managers/xbps.md), name them too, so `pip` waits for them on the system Python.

Each box holds the backends and the managers whose packages sit in its folders. The ones in one box, or in a box inside it, run one after the other:

```{python:render}
:mirror:
from meta_package_manager._docs import package_folders_flowchart

print(package_folders_flowchart())
```

<!-- mirror -->

```mermaid
---
config: {"flowchart": {"wrappingWidth": 400}}
---
flowchart TB
    subgraph other_runtime["Other runtime or prefix"]
        other_managers["<code class='literal'>cpan</code>, <code class='literal'>gem</code>, <code class='literal'>npm</code>, <code class='literal'>pip</code>, <code class='literal'>uv</code>"]
    end
    subgraph folders1["<code class='literal'>/usr/local</code>"]
        backends1["pkg install database"]
        managers1["<code class='literal'>chromebrew</code>, <code class='literal'>pkg-tools</code>"]
    end
    subgraph folders0["<code class='literal'>/usr</code>, all but <code class='literal'>/usr/local</code>"]
        subgraph system_runtime["System runtime"]
            system_managers["<code class='literal'>cpan</code>, <code class='literal'>gem</code>, <code class='literal'>npm</code>, <code class='literal'>pip</code>, <code class='literal'>uv</code>"]
        end
        backends0["pacman database<br/>dpkg lock<br/>RPM database<br/>Gentoo package database<br/>Slackware package database"]
        managers0["<code class='literal'>apk</code>, <code class='literal'>cards</code>, <code class='literal'>cave</code>, <code class='literal'>eopkg</code>, <code class='literal'>ips</code>, <code class='literal'>lure</code><br/><code class='literal'>pkcon</code>, <code class='literal'>prt-get</code>, <code class='literal'>tazpkg</code>, <code class='literal'>upkg</code>, <code class='literal'>xbps</code>"]
    end
```

<!-- mirror-end -->

## Managers that escalate on their own

A few managers run `sudo` from inside their own commands: [`cask`](managers/cask.md) escalates for a privileged payload, [`fink`](managers/fink.md) re-execs its root commands through it, and the AUR helpers call `sudo pacman`. [`am`](managers/am.md), [`pacstall`](managers/pacstall.md), [`shelly`](managers/shelly.md) and [`topgrade`](managers/topgrade.md) do the same for their own privileged steps. On a state-changing run that can reach a password prompt, `mpm` holds such a manager back and runs it once every other manager is done.

The prompt is the reason. A tool writes it straight to the terminal, wherever the cursor sits, and gives it no line of its own. Raised in the middle of a concurrent batch, it lands mid-line between two other managers' outputs, or behind the progress bar. Nobody can read it there, so nobody answers it, and the run waits until the operation times out. Held to the end, the prompt gets a terminal no other manager is writing to.

Everything else keeps its concurrency and its progress bar: only the last stretch is sequential. Nothing is held back on a read-only query, which never escalates, nor when the credential cache is already warm, which serves the escalation silently. The exception is [`cask`](managers/cask.md): Homebrew drops the cache before its own `sudo`, so a warm cache does not spare its prompt. See {doc}`sudo` for the probe that decides.

## See also

- {doc}`sudo` — why a run that escalates privileges probes the credential cache before fanning out.
- {doc}`managers` — the full pool, one page each.
- {doc}`cli-parameters` — `--jobs` alongside every other global option.
