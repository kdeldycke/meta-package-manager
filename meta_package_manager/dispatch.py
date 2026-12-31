# Copyright Kevin Deldycke <kevin@deldycke.com> and contributors.
#
# This program is Free Software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License
# as published by the Free Software Foundation; either version 2
# of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA  02111-1307, USA.
"""Cross-manager dispatch: scheduling many package managers at once.

Where {mod}`meta_package_manager.execution` runs *one* manager's CLI in one
subprocess, this module schedules *many* managers concurrently: the job-count
policy that decides sequential-vs-concurrent ({func}`effective_jobs`), the
up-front availability probe used during selection ({func}`warm_availability`),
the two progress-wrapped fan-out primitives the CLI subcommands drive
({func}`collect_from_managers`, {func}`collect_per_package`) with their shared
{func}`dispatch` engine, the backend-lock catalog that serializes conflicting
managers ({data}`~meta_package_manager.dispatch.SHARED_LOCK_FAMILIES` and
{func}`merge_into_lock_lanes`), and the manager-bound `✓`/`✘` ledger
({class}`OperationTrail`) that the concurrent and sequential paths both report
through.

The generic layers live upstream in click-extra: the concurrency primitives in
{mod}`click_extra.execution` (`run_lanes` driven by
`mpm --jobs`) and the batch-reporting trail in {mod}`click_extra.spinner`
({class}`~click_extra.trail.OperationTrail` with its
`trail_glyph`/`trail_line` atoms). This module keeps what is package-manager
policy: which managers must never overlap, how the trail binds to the pool's
`--progress` state, and when a batch collapses to a sequential pass.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final

from click.core import ParameterSource
from click_extra import (
    OperationTrail as _OperationTrail,
)
from click_extra import (
    get_current_context,
    resolve_jobs,
    run_lanes,
)
from click_extra import (
    get_current_theme as theme,
)
from click_extra.context import JOBS

from .execution import (
    PROGRESS_EVENTS,
    SPINNER_DELAY,
    _styling_enabled,
    elapsed_clock,
    operation_subject,
)
from .platforms import DISTRIBUTION_FOLDERS
from .sudo import _hidden_prompt_risk

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from typing import Self

    from click import Context

    from .manager import PackageManager


@dataclass(frozen=True)
class LockFamily:
    """A set of managers contending for one backend lock."""

    backend: str
    """Short name of the contended resource, labelling the family in the docs.

    Rendered as the middle level of
    `meta_package_manager._docs.lock_families_sankey()` and as the first
    column of `meta_package_manager._docs.lock_families_table()`, so it
    reads as a thing managers queue on rather than as a tool: *pacman
    database*, not *pacman*.

    That phrasing is also load-bearing for the diagram. Mermaid identifies a
    sankey node by its label alone, so a family named after a member (`pkg`,
    `conda`, `pacman` and `scoop` all name both) would fold the two levels into
    one self-linked node. `test_lock_family_backends_are_distinct` holds every
    name clear of the pool.
    """

    members: frozenset[str]
    """Manager ids that must never mutate at the same time."""

    contention: str
    """Why they collide, written to complete the sentence *"`mpm` never runs X at the
    same time as Y: …"*.

    Rendered on every member's own documentation page by
    `meta_package_manager._docs.manager_concurrency()`, so it addresses a user
    of those managers rather than a reader of this module: keep it to the fact and
    its consequence, and leave the maintenance rationale to the notes below.
    """

    package_folders: tuple[str, ...] = ()
    """Folders that the backend installs packages into, where they are the same on
    every host.

    A manager outside the family joins the lane of the family when its own
    {attr}`~meta_package_manager.manager.PackageManager.package_folders` nest with
    these: see {func}`merge_into_lock_lanes`. Empty for a backend whose folders
    depend on the host, like the prefix of Homebrew or of a conda environment.
    """


SHARED_LOCK_FAMILIES: Final[tuple[LockFamily, ...]] = (
    LockFamily(
        "dpkg lock",
        frozenset({
            "apt",
            "apt-mint",
            "aptitude",
            "deb-get",
            "nala",
            "oma",
            "pacstall",
        }),
        "they all install through `dpkg` and serialize on its `/var/lib/dpkg/lock`",
        DISTRIBUTION_FOLDERS,
    ),
    LockFamily(
        "Homebrew prefix",
        frozenset({"brew", "cask", "vcpkg"}),
        "`brew` and `cask` are the same `brew` binary, and two concurrent "
        "`brew update` collide on Homebrew's own update lock, while `vcpkg` builds "
        "its ports with Homebrew's `cmake`, which a `brew upgrade` deletes mid-build",
    ),
    LockFamily(
        "conda environment prefix",
        frozenset({"conda", "mamba", "micromamba"}),
        "they act on one environment prefix and one package cache, and `conda` "
        "honors none of the locks `mamba` takes on them",
    ),
    LockFamily(
        "RPM database",
        frozenset({"dnf", "dnf5", "microdnf", "urpmi", "yum", "zypper"}),
        "they all reach the RPM database, where a second writer either waits for "
        "the first one to finish or fails on its lock",
        DISTRIBUTION_FOLDERS,
    ),
    LockFamily(
        "Gentoo package database",
        frozenset({"emerge", "pmerge"}),
        "they record into the same database of installed packages, and each one "
        "sees what the other installed",
        DISTRIBUTION_FOLDERS,
    ),
    LockFamily(
        "pacman database",
        frozenset({
            "aura",
            "pacaur",
            "pacman",
            "pamac",
            "paru",
            "pikaur",
            "trizen",
            "yay",
        }),
        "they all reach the pacman database (`/var/lib/pacman/db.lck`), and two of "
        "them mutating at once fail to init their transaction",
        DISTRIBUTION_FOLDERS,
    ),
    LockFamily(
        "pkg install database",
        frozenset({"pkg", "ports"}),
        "`ports` keeps no registry of its own and registers what it builds through "
        "`pkg`, whose advisory lock on that shared install database refuses a "
        "second writer",
        ("/usr/local",),
    ),
    LockFamily(
        "Slackware package database",
        frozenset({"slackpkg", "slapt-get"}),
        "they both install through Slackware's `installpkg`, `upgradepkg` and "
        "`removepkg`, which record each package in `/var/lib/pkgtools/packages` "
        "and lock nothing of that database",
        DISTRIBUTION_FOLDERS,
    ),
    LockFamily(
        "Scoop tree",
        frozenset({"scoop", "sfsu"}),
        "they work on the same `~/scoop` tree, `sfsu` delegating its mutating "
        "operations to the `scoop` binary itself",
    ),
)
"""Managers that contend for one shared backend lock, grouped by backend.

Different managers are otherwise independent processes over disjoint state, so running
them in parallel is safe. The exception is a handful that drive a *shared* backend and
serialize on its lock:

- `apt`, `apt-mint`, `aptitude`, `deb-get`, `nala`, `oma` and `pacstall` all reach
  {command}`dpkg` (`/var/lib/dpkg/lock`). `pacstall` belongs here despite its `pac`
  prefix and its AUR-inspired design: it builds its pacscripts into `.deb` archives
  and installs those, so it contends with the Debian family and never touches
  pacman's database.
- `brew` and `cask` are the *same* {command}`brew` binary and serialize on
  Homebrew's own update lock: two concurrent `brew update` (which {command}`mpm sync`
  issues identically for both, as the formula/cask split does not apply to it) collide,
  one failing with *"Another active Homebrew update process is already running"*.
  `vcpkg` joins them over the prefix rather than the lock: it builds its ports with
  its own downloaded `cmake` if present, else with the first one on `PATH`
  ([microsoft/vcpkg-tool `tools.cpp`](https://github.com/microsoft/vcpkg-tool/blob/3774ef9c290f0933824603e12fccf0cf079ba41e/src/vcpkg/tools.cpp#L1113-L1127)),
  which is Homebrew's on a host carrying both. A `brew upgrade` that moves `cmake`
  deletes the old keg, and a `cmake` still configuring a port then fails to load its
  next module: *"Could not find cmake module file: CMakeCLinkerInformation.cmake"*.
  It is the one family spanning two ecosystems, since the contention is a toolchain
  rather than a package database.
- `conda`, `mamba` and `micromamba` act on one environment prefix and one package
  cache. This is the family that does *not* get the guarantee below: mamba takes a
  real lock on the prefix and on every cache directory for the length of a
  transaction, and conda honors none of them, its own locking covering the repodata
  cache alone. Concurrent runs corrupt rather than block, which upstream closed as
  not planned ([conda/conda#13037](https://github.com/conda/conda/issues/13037)).
  Serializing them here is what keeps that out of reach.
- `dnf`, `dnf5`, `microdnf`, `yum`, `zypper` and `urpmi` all reach the RPM
  database. `urpmi` fronts `librpm` directly, having no listing of its own, and the
  Mandriva lineage it serves ships `dnf` alongside it, so the two genuinely coexist
  on one host. This family mostly waits where the pacman one below fails, which is
  what makes serializing it worth more: a second `dnf5` sits in `fcntl_setlk` for
  as long as the first holds the lock, so an unserialized pair would spend the
  whole mutating timeout achieving nothing instead of reporting a collision.
  Measured on Fedora 44 with dnf5 `5.4.3.0`, and it is easy to hit by accident,
  since a `dnf` whose caller was killed keeps the lock. `microdnf` is the
  exception within the family: libdnf takes its own lock files under
  `/var/cache/yum/lock` and refuses a second `microdnf` at once, with
  `rpmdb[process] already locked by microdnf(PID)`, while a `microdnf` arriving
  during a `dnf` transaction waits for it. Measured on AlmaLinux 10.2 with
  microdnf `3.10.1` and dnf `4.20.0`.
- `emerge` and `pmerge` record into the same database of installed packages:
  pkgcore reads the ebuild repositories of Portage, and each one sees what the other
  installed. No one measured how Portage and pkgcore lock that database against each
  other. Serializing them covers both cases: a second writer that waits, and one that
  corrupts the database.
- `pacman` and the AUR helpers `pacaur`, `pamac`, `paru`, `pikaur`, `trizen` and
  `yay` all reach the pacman database (`/var/lib/pacman/db.lck`). The helpers are
  front-ends rather than reimplementations: each shells out to `sudo pacman` for the
  privileged steps, `pamac` reaching the same `libalpm` through Manjaro's `libpamac`.
  Two of them mutating at once fail to init their transaction: pacman `7.1.0`
  answers `unable to lock database` and exits straight away, holding nothing.
- `pkg` and `ports` share the install database `pkg` maintains, which every mutating
  operation but `sync` reaches: `ports` has no registry of its own, builds from
  `/usr/ports` and registers the result through `pkg`, whose advisory lock on that
  database refuses a second writer. Their `sync` is the one pair that would not
  collide, refreshing a git tree and a package catalog respectively, and is
  serialized along with the rest rather than splitting the family per operation.
- `slackpkg` and `slapt-get` both install through Slackware's `installpkg`,
  `upgradepkg` and `removepkg`, which record each package as a file of
  `/var/lib/pkgtools/packages`. Those scripts lock their screen output, their
  install scripts and `ldconfig` under `/run/lock/pkgtools`, never the database
  itself, and `slackpkg` refuses a second `slackpkg` alone, through a lock file in
  `/var/lock`. Serializing them is what keeps two writers out of one database.
- `scoop` and `sfsu` work on the same `~/scoop` tree. sfsu reimplements Scoop's read
  paths only, delegating `install`, `remove` and both upgrades to the `scoop` binary
  itself, so those are literally the same command twice; its own `update` and
  `cleanup` then reach the same buckets and cache Scoop's do. Concurrent bucket
  refreshes are two `git pull` in one repository, which fails on the index lock.

`dkp-pacman` is deliberately *not* in the pacman family, and it is the one exclusion
worth stating: it is `Pacman` by inheritance and would look like an oversight. But
devkitPro ships it precisely so it can sit beside a distribution's own `pacman`
without colliding, pointed at its own repositories and its own database, so it
contends with nothing.

`pkcon` belongs to no family. PackageKit is a client for whatever backend the host
provides (apt, dnf, zypp, alpm), so the family it would join is a property of the
machine rather than of the manager, and a `frozenset` here is fixed at import. It
needs no protection from *itself*, `packagekitd` queuing its own transactions, but a
`pkcon` mutation still contends with a native manager mpm drives in the same run. An
openSUSE host is the ordinary case rather than a contrived one: mpm detects `pkcon`
and `zypper` together there, and `pkcon backend-details` names `zypp`. The package
folders settle it with no probe of the backend: those of `pkcon` are the
{data}`~meta_package_manager.platforms.DISTRIBUTION_FOLDERS`, so it shares the lane of the family that serves the
host, by the folder rule below.

Concurrency is safe *across* families and unsafe *within* one, just as it is unsafe
within a single manager (which is why a manager's own packages stay serial). For every
family above *except* the conda, Gentoo and Slackware ones, two members running at once
*block or fail* rather than corrupt: each backend holds a real lock and the loser is told so, save
`vcpkg`, whose port build fails on a `cmake` error that names no other manager. That is
a property of those backends rather than of this mechanism, so a family added later
earns the guarantee only by inspection, and conda is the standing proof that some do
not.

A manager outside every family can still see the packages of a member. `pip`, when
it drives the system Python of Fedora, lists the Python packages that the RPM
backend installs into `/usr/lib`. A `dnf5` upgrade running at the same time then
lands between the two inventory readings of `pip`, and the change report files it
under both managers. So each family whose backend installs into fixed folders names
them in {attr}`LockFamily.package_folders`, and each manager names its own in
{attr}`~meta_package_manager.manager.PackageManager.package_folders`. Managers whose
folders nest share one lane.

Enforced for the mutating fan-outs only: {func}`merge_into_lock_lanes` collapses each
family's members, and the managers whose folders nest with theirs, into a single
{func}`dispatch` lane, so they run serially while distinct families still run in
parallel. The read-only queries
(`installed`/`outdated`/`search`) take no backend lock, so they keep one lane per
manager and stay fully concurrent. Members of a lane also share a command cache (see
{attr}`~meta_package_manager.execution.CLIExecutor.run_cache`), so two that resolve
to a byte-identical invocation (`brew` and `cask` for `sync` and `cleanup`) run the
subprocess once.

Adding a newly-conflicting set of managers is one entry here: a {class}`LockFamily`
naming the backend and its members, after which the serialization, the command cache,
the *Concurrency* section of every member's documentation page and both renderings of
`docs/concurrency.md` all pick it up.
"""


FAN_OUT_CONCURRENT: Final[str] = "concurrent"
"""Every selected manager runs at once, one {func}`dispatch` lane each."""

FAN_OUT_GROUPED: Final[str] = "grouped"
"""Same, but {data}`~meta_package_manager.dispatch.SHARED_LOCK_FAMILIES` members
are merged into one lane."""

FAN_OUT_SEQUENTIAL: Final[str] = "sequential"
"""One manager at a time, whatever `mpm --jobs` says."""

FAN_OUT_NONE: Final[str] = "none"
"""Runs no package operation, so there is nothing to spread."""


@dataclass(frozen=True)
class FanOut:
    """How one way of invoking a subcommand spreads over the selected managers."""

    invocation: str
    """The subcommand, plus whichever argument changes the answer.

    `install` appears twice: a package tied to a manager rides the per-package
    fan-out, while one left untied needs the priority search that cannot be
    parallelized.
    """

    mode: str
    """One of the four `FAN_OUT_*` constants above."""

    @property
    def command(self) -> str:
        """Bare subcommand name, as the CLI registers it."""
        return self.invocation.split(" ", 1)[0]


COMMAND_FAN_OUT: Final[tuple[FanOut, ...]] = (
    FanOut("cleanup", FAN_OUT_GROUPED),
    FanOut("config-template", FAN_OUT_NONE),
    FanOut("doctor", FAN_OUT_GROUPED),
    FanOut("dump", FAN_OUT_CONCURRENT),
    FanOut("help", FAN_OUT_NONE),
    FanOut("install", FAN_OUT_GROUPED),
    FanOut("install <untied package>", FAN_OUT_SEQUENTIAL),
    FanOut("installed", FAN_OUT_CONCURRENT),
    FanOut("managers", FAN_OUT_NONE),
    FanOut("orphans", FAN_OUT_CONCURRENT),
    FanOut("outdated", FAN_OUT_CONCURRENT),
    FanOut("remove", FAN_OUT_GROUPED),
    FanOut("restore", FAN_OUT_GROUPED),
    FanOut("sbom", FAN_OUT_CONCURRENT),
    FanOut("search", FAN_OUT_CONCURRENT),
    FanOut("sync", FAN_OUT_GROUPED),
    FanOut("upgrade", FAN_OUT_GROUPED),
    FanOut("which", FAN_OUT_NONE),
)
"""Fan-out mode of every `mpm` subcommand, rendered on `docs/concurrency.md`.

The three fan-out shapes above are visible from inside this module; which
subcommand takes which is not, being an argument at each call site. This is
where the two meet, so a reader can answer *"does this command parallelize?"*
without following `report_state=True` through four CLI modules.

Kept complete rather than restricted to the commands that fan out:
`test_fan_out_covers_every_subcommand` holds it equal to the CLI's own command
list, so a new subcommand fails the suite until someone decides its mode. The
{data}`FAN_OUT_NONE` entries are that decision recorded, and
`meta_package_manager._docs.concurrency_table()` leaves them out of the
rendered table.

```{caution}
Hand-maintained, and the one thing here that can drift from the code silently.
A subcommand switching between {func}`collect_from_managers` and
{func}`collect_per_package`, or gaining `report_state=True`, has to be
reflected in the same commit: no test can read the mode back off a call site.
```
"""


_LOCK_FAMILY_BY_MANAGER: Final[dict[str, LockFamily]] = {
    manager_id: family
    for family in SHARED_LOCK_FAMILIES
    for manager_id in family.members
}
"""Reverse index of {data}`~meta_package_manager.dispatch.SHARED_LOCK_FAMILIES`:
each member maps to its family.

Lets {func}`merge_into_lock_lanes` resolve a manager's mutual-exclusion group in O(1).
"""


def effective_jobs(ctx: Context | None, count: int) -> int:
    """Resolve how many worker threads to use for a batch of `count` items.

    Thin wrapper over {func}`click_extra.jobs.resolve_jobs` pinning mpm's
    policy: always collapse to a single (sequential) worker at `DEBUG` verbosity,
    where coherent per-manager log narration matters more than the speed-up
    (interleaved threads would scramble it). The base helper also collapses to
    sequential with no active CLI context, for a single item, or at
    `mpm --jobs` `1`; otherwise the `mpm --jobs` value wins,
    capped at `count` (no point spinning up more workers than there are items).
    """
    return resolve_jobs(ctx, count, serial_at_debug=True)


def probe_signature(manager: PackageManager) -> tuple:
    """Static signature of the command `manager`'s version probe would spawn.

    Built from class attributes alone: no filesystem lookup, no subprocess. Two
    managers sharing a signature search the same directories for the same binary
    names and pass it the same arguments, so their probes *may* resolve to a
    byte-identical command line. `brew` and `cask` do, and so do `uv`/`uvx` and
    `yarn`/`yarn-berry`.

    Deliberately conservative in the safe direction. It never splits two managers
    that would spawn the same command, which is what
    {func}`merge_into_probe_lanes` needs to put them on one lane; it may however
    merge two that turn out to differ (the Zsh plugin managers all probe `zsh`,
    some with `--version` and some with `version`). A wrong merge costs the two a
    shared lane, where the second simply misses the cache and spawns as it would
    have anyway.

    Not the resolved command line, on purpose: resolving it means walking `PATH`
    for every candidate up front, which measured slower than the redundant
    subprocesses it would save.
    """
    return (
        tuple(manager.cli_search_path),
        tuple(manager.cli_names or ()),
        manager.version_cli,
        tuple(manager.version_cli_options),
    )


def merge_into_probe_lanes(
    managers: Iterable[PackageManager],
) -> list[tuple[PackageManager, ...]]:
    """Group `managers` into {func}`warm_availability` lanes by {func}`probe_signature`.

    The probe counterpart of {func}`merge_into_lock_lanes`: managers whose version
    probe may resolve to the same command line land on one lane and run serially,
    while unrelated managers keep a lane each and run concurrently. Lanes come out
    in first-seen order, so a run is reproducible.
    """
    lanes: dict[tuple, list[PackageManager]] = {}
    for manager in managers:
        lanes.setdefault(probe_signature(manager), []).append(manager)
    return [tuple(lane) for lane in lanes.values()]


def warm_availability(managers: Iterable[PackageManager]) -> None:
    """Probe several managers' `available` concurrently.

    Reading `available` forces a manager's `--version` detection, whose
    result (and the `cli_path` / `executable` / `version` it depends on) is
    cached on the instance. Warming the candidate set up front turns the
    sequential string of probes into a single round bounded by the slowest one,
    shaving startup latency off any command that touches many managers.

    Managers on distinct lanes are distinct instances with their own cached
    attributes and subprocess, so their probes are independent and thread-safe; the
    GIL is released while each waits. The executor barrier publishes every cached
    value before the caller reads it back.

    Probes run in {func}`merge_into_probe_lanes` lanes rather than one flat batch,
    so the managers that would spawn a byte-identical `--version` call take turns
    on one worker and share a
    {attr}`~meta_package_manager.execution.CLIExecutor.run_cache`: the first spawns,
    the rest replay its result. That is the same mechanism {func}`dispatch` gives a
    lock family, and it needs the lane for the same reason: a cache handed to
    managers running concurrently would just race them both into spawning.

    Sized by {func}`effective_jobs` over the *lane* count: a no-op (leaving the
    probes to lazy, sequential evaluation) without an active context, at `DEBUG`
    verbosity, for a single lane, or at `mpm --jobs` `1`.
    """
    lanes = merge_into_probe_lanes(managers)
    jobs = effective_jobs(get_current_context(silent=True), len(lanes))
    if jobs <= 1:
        return

    # Restore whatever each manager carried instead of forcing `None` back: the cache
    # is scoped to this round, and a caller that installed one of its own keeps it.
    restore: list[tuple[PackageManager, dict | None]] = []
    for lane in lanes:
        if len(lane) < 2:
            continue
        shared_cache: dict = {}
        for manager in lane:
            restore.append((manager, manager.run_cache))
            manager.run_cache = shared_cache

    try:
        # Reading `available` forces and caches the probe inside each worker.
        list(run_lanes(lambda manager: manager.available, lanes, jobs=jobs))
    finally:
        # Unwound in reverse so the *first* value recorded for a manager is the one
        # that survives, should the same instance ever be handed in twice.
        for manager, previous_cache in reversed(restore):
            manager.run_cache = previous_cache


def _state_outcome(data: dict) -> bool | None:
    """The outcome a manager's result draws on its trail line.

    An explicit `data["skipped"]` flag marks the line `⊘`, for a manager that
    runs no command. `upgrade --all` sets it on a manager that its host blocks
    or that the cooldown holds back. `cleanup` sets it on a manager whose only
    selected step is an orphan sweep that the cooldown holds back. A non-empty
    `data["errors"]` (CLI errors, or a read query's error list) or an explicit
    `data["failed"]` flag (an unhealthy `doctor` diagnosis) marks the line `✘`.
    Any other result marks it `✓`.
    """
    if data.get("skipped"):
        return None
    return not (data.get("errors") or data.get("failed"))


class OperationTrail(_OperationTrail):
    """{class}`click_extra.trail.OperationTrail` bound to the manager pool.

    The upstream class owns the two renderings (sequential echoed lines, or one
    aggregate indicator with buffered-then-streamed lines) and the interactive
    gating; this subclass supplies mpm's policy around it:

    - **Enablement follows `--progress`**, folded into each manager's
      `progress` flag by the CLI (no serialized output, not at `DEBUG`
      verbosity): any enabled manager turns the trail on. The aggregate
      indicator draws on an interactive stderr only. The `✓`/`✘` lines and the
      finisher only append, so they print on any stream, and a pipe or a CI log
      keeps the record of a run.
    - **A concurrent batch mutes the managers' own per-call spinners** (which
      would collide on stderr) for the duration of the aggregate one.
    - **A concurrent batch's aggregate indicator is a determinate progress
      bar**, not an indeterminate spinner: every {func}`dispatch` batch counts
      its work up front (one task per manager, or per package-manager pair), so
      the bar always has a length to render against.
    - **`coverage` keeps the read-command semantics**: their result *table* is
      the real output and each manager keeps its per-call spinner, so the
      sequential rendering stays silent (upstream's `echo_sequential=False`).

    The ordering-bound sequential state changers (`install`'s priority search)
    construct it bare; every {func}`dispatch` batch drives it as a context
    manager.

    ```{note}
    The lines print with `echo` on `<stderr>`, never through `logging`, so they
    outlive the `WARNING` default of `--verbosity`. They come in two shapes,
    both composed by {class}`TrailOutcome`: package-keyed for `install`, `remove`,
    `upgrade <packages>` and `restore`, manager-keyed for `sync`, `cleanup` and
    `upgrade --all`. The finisher counts each (package, manager) attempt, as the
    lines do: a package that two managers acted on counts `2/2`. A skipped
    attempt draws a `⊘` line, and the finisher leaves it out of the count and
    gives the number of skips after it (see {func}`finisher`).

    `--no-progress`, a serialized `--table-format`, `--progress-format json` and
    `DEBUG` verbosity remove the `✘` lines. So a failure also logs a
    `critical: Could not ...` line, which prints in every mode and explains the
    non-zero exit. Keep both.
    ```

    :param managers: the batch's managers, read for the `--progress` gate and
        (when concurrent) to mute their per-call spinners.
    :param label: present-tense verb for the running indicator ("Searching").
    :param unit: the noun counted in the indicator tally ("managers",
        "packages").
    :param total: how many outcomes are expected, for the `done/total` count and
        the progress bar's length.
    :param jobs: the worker count from {func}`effective_jobs`; `> 1` selects the
        concurrent rendering.
    :param coverage: when set, a sequential run stays silent (the caller has
        another output, its result table). Unused when concurrent.
    :param settled: how many of the `total` outcomes an earlier trail of the same
        batch recorded, for the `done` count of the progress events.
    """

    def __init__(
        self,
        managers: Iterable[PackageManager],
        *,
        label: str = "",
        unit: str = "",
        total: int = 0,
        jobs: int = 1,
        coverage: bool = False,
        settled: int = 0,
    ) -> None:
        """Derive the upstream trail options from the `managers` of the batch.

        The trail shows when any manager has `progress` on, and a concurrent
        batch with a known `total` draws a determinate bar.
        """
        self._managers = tuple(managers)
        self.settled = settled
        self._settled_lock = threading.Lock()
        progress = any(manager.progress for manager in self._managers)
        super().__init__(
            label=label,
            unit=unit,
            total=total,
            jobs=jobs,
            # A determinate bar needs a length, so fall back to the indeterminate
            # spinner for the (unused) concurrent-without-a-total case.
            progress_bar=jobs > 1 and total > 0,
            # Progress off forces full silence; on, the upstream TTY gate decides.
            # `visible`, not `live`: on an OperationTrail the latter only moves
            # the aggregate indicator, and where that cannot draw each outcome
            # line prints instead, so `live="never"` would still echo the trail.
            visible=progress,
            echo_sequential=not coverage,
            delay=SPINNER_DELAY,
        )

    def __enter__(self) -> Self:
        # A single aggregate indicator stands in for the muted per-call spinners.
        if self.concurrent:
            for manager in self._managers:
                manager.progress = False
        return super().__enter__()

    def record(self, outcome: TrailOutcome, *, settled: bool = True) -> None:
        """Draw the line of an `outcome`, and print its progress event.

        The event follows `--progress-format` alone: it prints where the line does
        not, like for a read command or a serialized `--table-format`.

        :param settled: whether the `done` count of the event includes this outcome.
            `install` leaves out a miss that sends the package to the next manager.
        """
        self.mark(outcome.ok, str(outcome))
        # Held while the event prints, so the `done` counts come in order.
        with self._settled_lock:
            self.settled += settled
            PROGRESS_EVENTS.emit(
                "outcome",
                manager=outcome.manager_id,
                operation=outcome.operation,
                package=outcome.package,
                status=outcome.status,
                detail=outcome.detail,
                seconds=(
                    None if outcome.seconds is None else round(outcome.seconds, 3)
                ),
                done=self.settled,
                total=self.total,
            )


@dataclass(frozen=True)
class TrailOutcome:
    """How one attempt of a batch ended.

    Its text is the one of its `✓`/`✘`/`⊘` line on the {class}`OperationTrail`.
    """

    manager_id: str
    """The manager that made the attempt."""

    operation: str | None
    """Name of its operation, a {class}`~meta_package_manager.capabilities.Operations`
    member."""

    ok: bool | None
    """Whether the attempt succeeded, or `None` when `mpm` skipped it."""

    package: str | None = None
    """The package of a package-keyed attempt."""

    detail: str | None = None
    """What the outcome needs on top of its glyph, like `cooldown` or `not found`.

    The glyph already says whether the operation succeeded, so a plain failure
    carries no detail. A failure whose cause `mpm` knows names it here
    (`no password`, see {func}`~meta_package_manager.cli.failure_detail`).
    """

    seconds: float | None = None
    """How long the attempt took."""

    @property
    def status(self) -> str:
        """The outcome in a word, as the progress events give it."""
        if self.ok is None:
            return "skipped"
        return "ok" if self.ok else "failed"

    def __str__(self) -> str:
        """Compose the text of the trail line.

        Reads ``{subject}: {package} ({detail}) ({clock})``: the `manager.operation`
        subject its per-call spinner showed, painted the same way, then each part
        that the outcome has.
        """
        text = operation_subject(self.manager_id, self.operation)
        if _styling_enabled():
            text = theme().invoked_command(text)
        if self.package:
            text = f"{text}: {self.package}"
        if self.detail:
            text = f"{text} ({self.detail})"
        return text if self.seconds is None else text + elapsed_clock(self.seconds)


def timed_task(task: Callable[[], TrailOutcome]) -> TrailOutcome:
    """Run one trail task and close its line on how long it took.

    Every task a {func}`dispatch` batch runs goes through here, and so does a
    task the sequential `install` path runs on its own, so a `✓`/`✘` line closes
    on the same clock whichever path produced it.
    """
    start = time.monotonic()
    outcome = task()
    return replace(outcome, seconds=time.monotonic() - start)


def finisher(
    done_label: str, unit: str, ok: int, total: int, skipped: int
) -> tuple[bool | None, str]:
    """The outcome and the summary of the finisher that closes a state changer.

    The count leaves out the skipped attempts, and the summary gives their
    number after it: `Upgraded 1/1 managers, 6 skipped`. The finisher is `✓`
    when every attempt left succeeded, `✘` when one failed, and `⊘` when the
    batch skipped every attempt.

    :param ok: how many attempts succeeded.
    :param total: how many attempts the batch counted, the skipped ones included.
    :param skipped: how many of them were skipped.
    """
    tried = total - skipped
    summary = f"{done_label} {ok}/{tried} {unit}"
    if skipped:
        summary += f", {skipped} skipped"
    return (ok == tried if tried else None), summary


def dispatch(
    label: str,
    done_label: str,
    unit: str,
    lanes: list[tuple[tuple[PackageManager, ...], list[Callable[[], TrailOutcome]]]],
    *,
    coverage: bool = False,
    operation: str | None = None,
    ctx: Context | None = None,
) -> None:
    """Fan a set of work *lanes* out across managers, narrating a `✓`/`✘`/`⊘` trail.

    The single scheduling primitive behind both {func}`collect_from_managers` and
    {func}`collect_per_package`. A *lane* is one or more managers paired with a list of
    callables; lanes run concurrently (one worker each) while a lane's own callables run
    serially, because a package manager cannot safely run two of its own invocations at
    once, nor can two managers sharing a backend lock (see
    {data}`~meta_package_manager.dispatch.SHARED_LOCK_FAMILIES`). A lane usually wraps
    a single manager; {func}`merge_into_lock_lanes` is what bundles a whole lock family
    into one, and such a lane also gets a shared command cache (see
    {attr}`~meta_package_manager.execution.CLIExecutor.run_cache`) so its members
    collapse identical invocations.

    Each callable does its work, records its own outcome (output to `INFO`, failures
    into a caller-owned list) and returns the {class}`TrailOutcome` for the trail: a
    per-outcome `✓`/`✘`/`⊘` line plus one finisher, behind a single aggregate progress
    bar when concurrent (a slow batch on a terminal) and silent otherwise.

    The batch runs in up to two phases, each through its own
    {class}`OperationTrail`. Every lane runs in the concurrent phase, except a lane
    whose manager escalates from inside its own commands
    ({attr}`~meta_package_manager.execution.CLIExecutor.internal_sudo`) on an
    operation that can prompt: those are held back and run one after the other, in a
    sequential tail whose trail draws no indicator, so the tool's own password prompt
    owns the terminal. Only the closing phase renders the finisher, and it counts the
    whole batch, so the two phases read as one run. A batch with nothing to hold back
    (every read command, and every host with no such manager selected) keeps exactly
    the single concurrent phase it had before.

    Concurrency is sized by {func}`effective_jobs` (driven by `mpm --jobs`): it
    collapses to a sequential pass — preserving each manager's own per-call spinner —
    for a single lane, at `--jobs 1`, or at `DEBUG` verbosity.

    A Ctrl+C stops the command of each lane. A sequential pass then ends at once. In a
    concurrent one, each lane first runs the other commands of its current callable, as
    Python raises {exc}`KeyboardInterrupt` in the main thread alone.

    ```{todo}
    Raise the `click-extra` floor to the first release after `10.6.1`, whose `run_cli`
    also raises {exc}`KeyboardInterrupt` in each lane, and drop the last sentence above.
    ```

    :param coverage: forwarded to {class}`OperationTrail`. Read commands set it (their
        result table is the output, so the sequential pass stays silent and the finisher
        reports coverage, ``{done_label} N {unit}``, always `✓`). Maintenance and
        state-changing commands leave it `False` (the trail *is* their output, so the
        finisher reports the success count, ``{done_label} N/M {unit}``, `✘` on any
        failure, see {func}`finisher`).
    :param operation: the operation these lanes perform, matched by
        `_hidden_prompt_risk` to decide which lanes
        are held back to the sequential tail. Left `None` by the read commands, whose
        operations never escalate, so their whole batch runs concurrently.
    :param ctx: the active click context, read only to size concurrency
        ({func}`effective_jobs`). Defaults to the current context, so a command need not
        thread it; tests pass an explicit stand-in.
    """
    total = sum(len(tasks) for _managers, tasks in lanes)
    if not total:
        return
    if ctx is None:
        ctx = get_current_context(silent=True)

    # A lane whose manager escalates from inside its own commands is held back and
    # run on its own, after the concurrent batch. Such a tool writes its `sudo`
    # password prompt straight to the terminal with no trailing newline, so raised
    # mid-batch it lands wherever the cursor sits and the next manager's output
    # continues on that same line, leaving the prompt unreadable and the run stalled
    # until the mutating timeout. Running last hands the prompt a terminal nothing
    # else is writing to. The risk is read once, here: a cache dropped mid-run
    # (Homebrew resets it on purpose) re-arms the per-call notice of
    # _StallWatchdog, never this scheduling.
    #
    # A whole lane is held back on one such manager, since a lock family cannot be
    # split across the two phases without losing the serialization it exists for:
    # `cask` therefore takes `brew` with it, both being the same lane.
    held_back = [
        any(_hidden_prompt_risk(manager, operation) for manager in lane_managers)
        for lane_managers, _tasks in lanes
    ]
    main_lanes = [lane for lane, tail in zip(lanes, held_back, strict=True) if not tail]
    tail_lanes = [lane for lane, tail in zip(lanes, held_back, strict=True) if tail]

    jobs = effective_jobs(ctx, len(main_lanes)) if main_lanes else 1

    # The managers of a multi-manager lane share one command cache for the run, so
    # byte-identical invocations (brew and cask both running `brew update`) hit the
    # subprocess once. Each cache belongs to a single lane
    # whose tasks run serially on one worker (via run_lanes), so only that thread
    # touches it: no lock needed. Cleared in the finally below.
    shared_caches: list[tuple[tuple[PackageManager, ...], dict]] = [
        (lane_managers, {}) for lane_managers, _ in lanes if len(lane_managers) > 1
    ]
    for lane_managers, cache in shared_caches:
        for manager in lane_managers:
            manager.run_cache = cache

    # Both phases tally into one count, so the single finisher covers the whole batch
    # whichever phase closes it.
    ok = 0
    skipped = 0
    settled = 0

    def run_phase(
        phase_lanes: list[
            tuple[tuple[PackageManager, ...], list[Callable[[], TrailOutcome]]]
        ],
        phase_jobs: int,
        *,
        last: bool,
    ) -> None:
        """Drive the lanes of one phase through its own trail.

        The batch finishes on the last one. A held-back phase runs at `jobs=1`, which
        leaves the trail with no aggregate indicator: its outcomes echo as plain lines
        and the terminal stays still for a prompt.
        """
        nonlocal ok, skipped, settled
        with OperationTrail(
            [manager for lane_managers, _ in phase_lanes for manager in lane_managers],
            label=label,
            unit=unit,
            total=total,
            jobs=phase_jobs,
            coverage=coverage,
            settled=settled,
        ) as trail:
            # Each lane's tasks run serially on one worker, marking the trail as each
            # completes; distinct lanes run concurrently, sized by `effective_jobs`.
            list(
                run_lanes(
                    lambda task: trail.record(timed_task(task)),
                    [tasks for _managers, tasks in phase_lanes],
                    jobs=phase_jobs,
                )
            )
            ok += trail.ok_count
            skipped += trail.skip_count
            settled = trail.settled
            if not last:
                # Leaving the trail without a finisher erases the indicator and keeps
                # every outcome line: the batch is reported once, by the phase below.
                return
            if coverage:
                trail.finish(True, f"{done_label} {total} {unit}")
            else:
                trail.finish(*finisher(done_label, unit, ok, total, skipped))

    try:
        if main_lanes:
            run_phase(main_lanes, jobs, last=not tail_lanes)
        if tail_lanes:
            run_phase(tail_lanes, 1, last=True)
    finally:
        for lane_managers, _ in shared_caches:
            for manager in lane_managers:
                manager.run_cache = None


def merge_into_lock_lanes(
    pairs: list[tuple[PackageManager, Callable[[], TrailOutcome]]],
) -> list[tuple[tuple[PackageManager, ...], list[Callable[[], TrailOutcome]]]]:
    """Group `(manager, task)` pairs into {func}`dispatch` lanes.

    The lane is {func}`dispatch`'s unit of mutual exclusion: its tasks run serially,
    while distinct lanes run concurrently. Two rules put managers on one lane:

    - They share a {data}`~meta_package_manager.dispatch.SHARED_LOCK_FAMILIES` entry,
      so they contend for one backend lock.
    - Their folders nest: a folder of one holds, or sits in, a folder of the other.
      Each group of managers takes the {attr}`LockFamily.package_folders` of its
      family and the
      {attr}`~meta_package_manager.manager.PackageManager.package_folders` of each
      member. Such managers see each other's packages, so one running at the same
      time would change what the other lists between the two readings of its
      {class}`~meta_package_manager.cli.ChangeReport`.

    A manager not in any family keys on its own id, so its tasks still group together
    (a manager's own invocations cannot overlap either). First-seen order is
    preserved, both across lanes and within a lane's task list.

    Used by the mutating fan-outs only: the state changers through
    {func}`collect_per_package`, and `sync`/`cleanup`/`upgrade --all` through
    {func}`collect_from_managers`. The read commands take no backend lock and skip this,
    keeping one lane per manager.
    """
    groups: dict[object, list[PackageManager]] = {}
    for manager, _task in pairs:
        group = groups.setdefault(
            _LOCK_FAMILY_BY_MANAGER.get(manager.id, manager.id), []
        )
        if manager not in group:
            group.append(manager)
    keys = list(groups)
    # Each group joins the earliest group its folders nest with. The folders of a
    # group are read once, and only when there is another group to compare them
    # with: the probe of `pip` spawns its interpreter.
    roots = list(range(len(keys)))

    def root(index: int) -> int:
        while roots[index] != index:
            index = roots[index]
        return index

    if len(keys) > 1:
        folders = [_group_folders(key, groups[key]) for key in keys]
        for later in range(1, len(keys)):
            for earlier in range(later):
                if _folders_nest(folders[earlier], folders[later]):
                    first, second = sorted((root(earlier), root(later)))
                    roots[second] = first
    lane_of = {key: keys[root(index)] for index, key in enumerate(keys)}

    lanes: dict[
        object, tuple[list[PackageManager], list[Callable[[], TrailOutcome]]]
    ] = {}
    for manager, task in pairs:
        key = lane_of[_LOCK_FAMILY_BY_MANAGER.get(manager.id, manager.id)]
        lane_managers, lane_tasks = lanes.setdefault(key, ([], []))
        if manager not in lane_managers:
            lane_managers.append(manager)
        lane_tasks.append(task)
    return [(tuple(ms), ts) for ms, ts in lanes.values()]


def _group_folders(key: object, managers: Iterable[PackageManager]) -> tuple[Path, ...]:
    """Folders holding the packages of a group of managers.

    Those of its lock family, when `key` is one, then those of each manager.
    """
    folders = (
        [Path(folder) for folder in key.package_folders]
        if isinstance(key, LockFamily)
        else []
    )
    for manager in managers:
        folders.extend(manager.package_folders)
    return tuple(folders)


def _folders_nest(first: tuple[Path, ...], second: tuple[Path, ...]) -> bool:
    """Whether a folder of `first` holds, or sits in, a folder of `second`.

    A pure path comparison: no folder is read, and none needs to exist.
    """
    return any(
        one.is_relative_to(other) or other.is_relative_to(one)
        for one in first
        for other in second
    )


def collect_from_managers(
    label: str,
    done_label: str,
    managers: list[PackageManager],
    work: Callable[[PackageManager], tuple[str, dict]],
    *,
    report_state: bool = False,
    operation: str | None = None,
    ctx: Context | None = None,
) -> list[tuple[str, dict]]:
    """Run `work(manager)` for every manager concurrently, results in input order.

    The fan-out primitive for the read-only commands (`installed`/`outdated`/
    `search`) and the independent maintenance commands (`sync`/`cleanup`/
    `upgrade --all`). It adapts each manager into a {func}`dispatch` unit that runs
    `work` and stashes the `(id, data)` result in input position, so the returned
    list mirrors `managers` regardless of completion order. The maintenance commands
    (`report_state`) then merge lock-family members into shared serial lanes
    ({func}`merge_into_lock_lanes`); the read commands keep one lane per manager.

    `work` returns this manager's `(id, data)`; it must handle its own
    {class}`meta_package_manager.execution.CLIError` (each manager owns its
    subprocess and error list, so the call is thread-safe per manager). A truthy
    `data["errors"]` (or `data["failed"]`) marks that manager's trail line `✘`,
    and a truthy `data["skipped"]` marks it `⊘` (see `_state_outcome`);
    an optional `data["detail"]` suffixes its subject in parentheses (`cleanup`
    passes its categories, `upgrade --all` the host or cooldown that held a
    manager back or what moved, and each maintenance command closes on what it
    died of).

    :param report_state: maintenance commands set it (the trail is their output,
        which `upgrade --all` and `cleanup --orphans` follow with a change report on
        stdout).
        It flips the finisher to a success count, keeps the trail in the sequential
        fallback, and turns on lock-family serialization. Read commands leave it
        `False`: their table is the output, so the sequential fallback is silent and
        the finisher reports coverage. Passed to {func}`dispatch` as the inverse of
        `coverage`.
    """
    results: list[tuple[str, dict]] = [("", {})] * len(managers)

    def make_unit(index: int, manager: PackageManager) -> Callable[[], TrailOutcome]:
        def unit() -> TrailOutcome:
            manager_id, data = work(manager)
            results[index] = (manager_id, data)
            # The trail names the same subject the per-call spinner does, so a
            # manager reads alike whichever indicator is on screen. The stamp
            # survives the `acting_as` the work ran under, that context restoring
            # what `_select_managers` set for this subcommand.
            return TrailOutcome(
                manager.id,
                manager._active_operation,
                _state_outcome(data),
                detail=data.get("detail"),
            )

        return unit

    pairs = [(manager, make_unit(i, manager)) for i, manager in enumerate(managers)]
    # Mutating fan-outs (report_state) serialize lock families into shared lanes; the
    # read commands take no backend lock and keep one lane per manager.
    lanes: list[tuple[tuple[PackageManager, ...], list[Callable[[], TrailOutcome]]]]
    if report_state:
        lanes = merge_into_lock_lanes(pairs)
    else:
        lanes = [((manager,), [unit]) for manager, unit in pairs]
    dispatch(
        label,
        done_label,
        "managers",
        lanes,
        coverage=not report_state,
        operation=operation,
        ctx=ctx,
    )
    return results


def collect_per_package(
    label: str,
    done_label: str,
    tasks: list[tuple[PackageManager, Callable[[], TrailOutcome]]],
    *,
    operation: str | None = None,
    ctx: Context | None = None,
) -> None:
    """Run per-package operations across managers concurrently, serial within each.

    The fan-out primitive for the ordering-free state changers that act on many
    (package, manager) pairs: `remove`, `upgrade <packages>`, `restore` and the
    manager-tied specs of `install`. Takes a flat list of `(manager, task)` pairs
    and groups them into lanes by lock family ({func}`merge_into_lock_lanes`) — so a
    manager's own packages, and any lock-family peers, stay serial while unrelated
    managers run in parallel — then drives {func}`dispatch`. Each task returns its
    {class}`TrailOutcome` after doing its CLI call and recording any failure. The
    unmatched-package priority search of `install` is *not* routed here: it has genuine
    cross-manager ordering (stop at the first manager that has the package) and stays
    sequential on its own.
    """
    dispatch(
        label,
        done_label,
        "packages",
        merge_into_lock_lanes(tasks),
        operation=operation,
        ctx=ctx,
    )


def warn_jobs_ignored(ctx: Context) -> None:
    """Note that `--jobs` does not parallelize this run.

    Only `install` with at least one *untied* package reaches this: those packages
    need a priority search (install with the first manager that has the package, skip
    the rest), which is cross-manager-sequential, so the whole command runs serially.
    The other state changers (`remove`, `upgrade <packages>`, `restore`, and
    `install` of fully manager-tied specs) now fan out through
    {func}`collect_per_package`. When the user explicitly raised `mpm --jobs`
    above `1`, say so once at `INFO`: the request simply has no effect on this
    run, which is narration, not a problem.
    """
    if ctx.meta.get(JOBS, 1) <= 1:
        return
    if ctx.find_root().get_parameter_source("jobs") not in (
        ParameterSource.COMMANDLINE,
        ParameterSource.ENVIRONMENT,
    ):
        return
    logging.info(
        "This command dispatches managers sequentially by priority; "
        "--jobs does not parallelize it.",
    )
