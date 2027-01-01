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
"""The maintenance subcommands: the state changers and diagnostics.

`install`, `upgrade`, `remove`, `sync`, `cleanup` and `doctor`, plus
their machinery: the cooldown gate, the sourced-operation dispatch that
resolves each package spec to its source managers, and the cleanup
category selection.

The `mpm` group itself, and the per-package action engine `restore` also
drives, live in {mod}`meta_package_manager.cli`. `restore` builds its tasks
through {func}`tied_install_tasks`, cooldown gate included.

```{todo}
Add a `--force`/`--reinstall` flag to `install`.
```
"""

from __future__ import annotations

import functools
import logging
import threading
import time

from click_extra import (
    SERIALIZATION_FORMATS,
    STRING,
    ParameterSource,
    argument,
    columns_option,
    echo,
    option,
    pass_context,
)
from click_extra import (
    get_current_theme as theme,
)
from click_extra.context import TABLE_FORMAT

from .capabilities import (
    Operations,
    cleanup_orphan_is_synthesized,
    implements,
    implements_method,
    supports_cleanup_cache,
    supports_cleanup_repair,
)
from .cli import (
    MAINTENANCE,
    ChangeReport,
    exit_on_failed_managers,
    exit_on_failures,
    fail_unless_zero_exit,
    failure_detail,
    install_action,
    mpm,
    outcome_detail,
    package_label,
    package_task,
    run_manager_action,
    serialized_errors,
)
from .dispatch import (
    OperationTrail,
    TrailOutcome,
    collect_from_managers,
    collect_per_package,
    finisher,
    timed_task,
    warn_jobs_ignored,
)
from .execution import CLIError, operation_subject
from .specifier import Solver, Specifier
from .sudo import diagnose_escalation, inspect_install_root, prime_sudo
from .tables import (
    CHANGE_REPORT_COLUMNS,
    PackageOutcome,
    column_specs,
    print_serialized,
)

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping

    from click_extra import Context

    from .manager import PackageManager
    from .sudo import EscalationDiagnosis


UPGRADE_RESULTS = (
    PackageOutcome.UPGRADED,
    PackageOutcome.INSTALLED,
    PackageOutcome.DOWNGRADED,
    PackageOutcome.COOLDOWN,
    PackageOutcome.NO_PASSWORD,
    PackageOutcome.STILL_OUTDATED,
)
"""The outcomes a full upgrade counts on each manager's trail line, the upgrades
first.

`installed` counts the versions that the upgrade added beside the older ones of
a package it was to move, like a new build of the kernel. The rows go through
`_upgrade_results()` first, which leaves out the dependencies that the
upgrade pulled in."""

SWEEP_RESULTS = (PackageOutcome.REMOVED,)
"""The outcome an orphan sweep counts on each manager's trail line."""

DRY_RUN_HINT = (
    "--dry-run also simulates the read-only queries, so it cannot find which "
    "manager provides a package. Run with --plan to resolve it."
)
"""Why `--dry-run` leaves a package untied to a manager unresolved, and the option
that resolves it."""


def _simulates_reads(manager: PackageManager) -> bool:
    """Whether `--dry-run` simulates the read-only queries of `manager`.

    `--plan` runs them for real, even when `--dry-run` is also set.
    """
    return manager.dry_run and not manager.plan


def cooldown_permits(manager: PackageManager) -> bool:
    """Decide whether a release-introducing operation may run on `manager`.

    Returns `True` when no cooldown is active, when the manager can enforce it
    (natively, or through the per-package {meth}`release_date
    <meta_package_manager.manager.PackageManager.release_date>` probe), or when
    the manager's resolved {class}`~meta_package_manager.cooldown.CooldownPolicy`
    waives the requirement (`best-effort`) or exempts it outright (`off`).
    Returns `False` (after logging the skip) when an active cooldown cannot be
    enforced and the fail-closed default still holds, so the caller leaves the
    manager alone rather than letting a freshly-published version slip in.

    The skip message names both remedies, the one-shot keyword and the
    persistent configuration key: opting out of a supply-chain safeguard is a
    standing policy decision, not something to re-type on every run.
    """
    if manager.skipped_by_cooldown:
        logging.warning(
            "Skipped: cannot enforce the release-age cooldown. Run it anyway with "
            "`--cooldown best-effort`, or set `[mpm.cooldown] policy = "
            '"best-effort"` in your configuration file.',
            extra={"label": manager.subject},
        )
        return False
    if manager.cooldown is not None and not manager.supports_cooldown:
        logging.warning(
            "Cannot enforce the release-age cooldown; running without the "
            "supply-chain safeguard.",
            extra={"label": manager.subject},
        )
    return True


def _maintenance_work(
    operation: Callable[[PackageManager], object],
) -> Callable[[PackageManager], tuple[str, dict]]:
    """Build a `work` callable for a maintenance command's fan-out.

    Runs `operation(manager)` and returns the manager ID with the `_trail_data`
    of the CLI errors raised during the run, so a manager that grows its error
    list is marked `✘` in the trail, and makes the command exit `1` (see
    {func}`~meta_package_manager.cli.exit_on_failed_managers`). `sync` uses it
    as is, and `cleanup` and `upgrade --all` each build a variant with the
    details of their own.

    The work announces nothing: each command it runs logs its `$` line at `INFO`,
    labeled with the manager and the operation, like `info:brew.sync: $ brew
    update`.
    """

    def work(manager: PackageManager) -> tuple[str, dict]:
        with manager.new_errors() as errors:
            operation(manager)
        return manager.id, _trail_data(errors)

    return work


def _upgrade_results(
    rows: list[dict[str, object]], expected: Collection[str] | None
) -> list[dict[str, object]]:
    """The rows of a full upgrade that its trail line counts.

    An `installed` row counts only for a package in `expected`, the IDs the
    upgrade was to move: a version it added beside the older ones. The
    `installed` row of a dependency the upgrade pulled in stays in the table
    alone, as a consequence rather than a result.
    """
    return [
        row
        for row in rows
        if row["status"] != PackageOutcome.INSTALLED
        or (expected is not None and row["id"] in expected)
    ]


def _trail_data(
    errors: list[CLIError], *details: str, counted: Collection[str] = ()
) -> dict:
    """Build the `data` a maintenance fan-out hands back for one manager.

    {func}`~meta_package_manager.dispatch.collect_from_managers` reads it: the
    `errors` mark the trail line of the manager `✘`, and the detail suffixes it
    in parentheses. The `details` of the command come first, then what the
    operation died of when {func}`~meta_package_manager.cli.failure_detail`
    knows it, unless that cause is one of the `counted` outcomes: a line
    counting `1 no password` does not repeat `no password`. A line with nothing
    to say gets no detail.
    """
    data: dict = {"errors": errors}
    cause = failure_detail(errors)
    parts = [*details, cause] if cause and cause not in counted else details
    if parts:
        data["detail"] = ", ".join(parts)
    return data


def _acting_managers(
    ctx: Context,
    operation: Operations,
    selected_managers: Iterable[PackageManager],
    tied_ids: Iterable[str | None],
) -> dict[str, PackageManager]:
    """Map the ID of each manager that a command can run to the manager.

    A package tied to no manager can go to each selected one. When every package is
    tied, the command runs the managers that the specifiers name and no other, so
    {func}`~meta_package_manager.sudo.prime_sudo` asks no password for the rest of
    the selection.

    A specifier can name a manager outside the selection, like `gem` in `mpm --pip
    install pkg:gem/papaya`. A manager gets the options of the run, like
    `--dry-run`, from the selection, so these go through a selection of their own.
    It drops none of them, as the user asked for each one by name: the command fails
    the packages of a manager that the host cannot run.

    :param tied_ids: the manager that each specifier names, or `None`.
    """
    tied_ids = tuple(tied_ids)
    managers = {
        manager.id: manager
        for manager in selected_managers
        if manager.id in tied_ids or None in tied_ids
    }
    named_ids = [mid for mid in tied_ids if mid and mid not in managers]
    if named_ids:
        for manager in ctx.obj.selected_managers(
            keep=named_ids,
            drop=(),
            drop_not_found=False,
            drop_unimplemented=False,
            implements_operation=operation,
        ):
            managers[manager.id] = manager
    return managers


def _dispatch_sourced_operation(
    ctx: Context,
    packages_specs: tuple[str, ...],
    *,
    operation: Operations,
    action: Callable[[PackageManager, Specifier], str | None],
    verb: str,
    label: str,
    done_label: str,
    apply_cooldown: bool = False,
    report_outdated: bool = False,
) -> None:
    """Resolve each package spec to its source managers, then fan `action` out.

    The shared engine behind `upgrade <packages>` and `remove`. Both resolve every
    spec to the managers that can act on it — the manager named in the spec, or every
    selected manager that reports the package installed — then run `action` per
    (package, manager) concurrently across managers and serially within each (see
    {func}`meta_package_manager.dispatch.collect_per_package`). A package no manager
    recognizes is skipped with an error; any genuine failure exits non-zero with a
    `critical` summary, matching `install`. A package tied to a manager that the
    host cannot run is such a failure, like a pURL whose type no selected manager
    handles, and `mpm` runs no command for it.

    The `sudo` prompt comes between the two steps, for the managers that got a package.

    `apply_cooldown` gates each manager through {func}`cooldown_permits` first, so a
    release-introducing `upgrade` skips a manager that cannot honor an active cooldown;
    `remove` (which introduces nothing) leaves it `False`. The gate decides once per
    manager, so a manager with several packages to act on warns once.

    The command closes on the change report of each manager it acted with (see
    {class}`~meta_package_manager.cli.ChangeReport`). `report_outdated` reads the
    outdated listing first, so the report also names each requested package the
    command left behind: `upgrade` sets it.
    """
    selected_managers = tuple(
        ctx.obj.selected_managers(implements_operation=operation),
    )
    manager_ids = tuple(manager.id for manager in selected_managers)
    solver = Solver(packages_specs, manager_priority=manager_ids)
    specs = tuple(solver.resolve_package_specs())
    managers = _acting_managers(
        ctx,
        operation,
        selected_managers,
        (spec.manager_id for _package_id, spec in specs),
    )

    # Subset of selected managers implementing `installed`, queried to discover which
    # manager(s) a spec untied to one was installed with. A manager with no inventory
    # (`sheldon`, `zeroinstall`) still acts on a spec tied to it.
    sourcing_managers = tuple(
        manager
        for manager in selected_managers
        if implements(manager, Operations.installed)
    )

    # The run reads the inventory to source the specs, and the outdated listing for a
    # report naming what the command left behind.
    operations = [operation, Operations.installed]
    if report_outdated:
        operations.append(Operations.outdated)
    # The sudo prompt waits for the inventories, which tell who has the packages. A
    # definition can mark its own as privileged: the prompt then comes first, for every
    # manager that can act.
    if any(
        Operations.installed.name in manager.privileged_operations
        for manager in sourcing_managers
    ):
        prime_sudo(ctx, managers.values(), operations=operations)

    # Collect every (package, manager) attempt that genuinely failed, to exit non-zero.
    # A pURL that no selected manager handles failed already.
    failures = [*solver.unserved_specs]
    # Group every (package, manager) pair by manager: managers run in parallel while
    # each manager's own packages are processed one at a time (see
    # collect_per_package).
    failures_lock = threading.Lock()
    tasks: list[tuple[PackageManager, Callable[[], TrailOutcome]]] = []
    # The tasks that run no command, so no inventory reading frames them: `✘` for a
    # manager the host cannot run, `⊘` for one the cooldown skips.
    idle_tasks: list[tuple[PackageManager, Callable[[], TrailOutcome]]] = []
    # The package IDs each manager acts on, the ones an upgrade expects to move.
    requested: dict[str, set[str]] = {}
    permits = functools.cache(cooldown_permits)
    unresolved_in_simulation = False
    for package_id, spec in specs:
        source_manager_ids = set()
        # Use the manager from the spec.
        if spec.manager_id:
            source_manager_ids.add(spec.manager_id)
        # Package is not bound to a manager by the user's specifiers.
        else:
            logging.info(
                f"{spec} not tied to a manager. Search all managers recognizing it.",
            )
            # Find all the managers that have the package installed. The read runs
            # under the `installed` stamp, scoped so that the gate below labels its
            # warning with the operation of the command.
            for manager in sourcing_managers:
                with manager.acting_as(Operations.installed.name):
                    installed = package_id in manager.installed_ids
                if installed:
                    logging.info(
                        f"{package_id} has been installed "
                        f"with {theme().invoked_command(manager.id)}.",
                    )
                    source_manager_ids.add(manager.id)
            # A manager keeping no inventory can never be found this way, so when it
            # is the only one selected the package goes to it directly.
            if (
                not source_manager_ids
                and not sourcing_managers
                and len(manager_ids) == 1
            ):
                logging.info(
                    f"{theme().invoked_command(manager_ids[0])} keeps no inventory "
                    f"to look {package_id} up in. Hand it over as is.",
                )
                source_manager_ids.add(manager_ids[0])

        if not source_manager_ids:
            logging.error(
                f"{package_id} is not recognized by any of the selected managers. "
                "Skip it.",
            )
            if any(_simulates_reads(manager) for manager in sourcing_managers):
                unresolved_in_simulation = True
            continue

        # Announce the managers we will act with (also the non-TTY signal).
        logging.info(
            f"{verb.capitalize()} {package_id} "
            "with "
            + ", ".join(map(theme().invoked_command, sorted(source_manager_ids))),
        )
        # One task per (package, manager); a package acted on by two managers tallies as
        # two. A manager that the host cannot run gets a `✘` task instead. For upgrade,
        # one that cannot honor an active cooldown gets a `⊘` task.
        for manager_id in sorted(source_manager_ids):
            manager = managers[manager_id]
            if not manager.runnable:
                failures.append(package_label(spec))
                idle_tasks.append((
                    manager,
                    _refusal_task(manager, spec, operation.name),
                ))
                continue
            if apply_cooldown and not permits(manager):
                idle_tasks.append((
                    manager,
                    _cooldown_skip_task(manager.id, spec, operation.name),
                ))
                continue
            requested.setdefault(manager.id, set()).add(package_id)
            tasks.append((
                manager,
                package_task(
                    manager,
                    spec,
                    failures_lock,
                    action=action,
                    verb=verb,
                    operation=operation.name,
                    record_failure=lambda s: failures.append(package_label(s)),
                ),
            ))

    # Authenticate sudo once if any manager with a package to act on will escalate, so
    # a password prompt never stalls the concurrent fan-out below.
    prime_sudo(
        ctx,
        [managers[manager_id] for manager_id in requested],
        operations=operations,
    )

    report = ChangeReport()
    collect_per_package(
        label,
        done_label,
        report.bracket(tasks, outdated=requested if report_outdated else None)
        + idle_tasks,
        operation=operation.name,
    )
    report.show(ctx)
    if unresolved_in_simulation:
        logging.warning(DRY_RUN_HINT)

    exit_on_failures(ctx, verb, failures)


def _attempt_install(manager: PackageManager, spec: Specifier) -> str:
    """Try installing one `spec` with one `manager`, returning the trail status.

    Thin adapter of {func}`run_manager_action` for the sequential install
    paths, whose callers map the returned status (`installed`, `failed`,
    `not_listed` or `cooldown`) onto their `✓`/`✘`/`⊘` ledger and decide the
    retry/stop semantics (the tied loop records every miss; the untied priority
    search falls through to the next manager). The `cooldown` status reports a
    package held back by the per-package release-age probe: `⊘` on the trail,
    and never a recorded failure, so it cannot force a non-zero exit on its own.
    The `not_listed` status reports a package the registry does not list, which
    counts as a miss.
    """
    hold = manager.cooldown_hold(spec.package_id)
    if hold and hold.unlisted:
        logging.info(
            f"Could not install {package_label(spec)}: {hold.reason}.",
            extra={"label": manager.subject},
        )
        return "not_listed"
    if hold:
        logging.warning(
            f"Hold {package_label(spec)}: {hold.reason}.",
            extra={"label": manager.subject},
        )
        return "cooldown"
    installed = run_manager_action(
        manager,
        spec,
        action=install_action,
        verb="install",
        operation=Operations.install.name,
    )
    return "installed" if installed else "failed"


def _cooldown_skip_task(
    manager_id: str, spec: Specifier, operation: str
) -> Callable[[], TrailOutcome]:
    """Build the task marking a package `⊘` on a manager the cooldown skips.

    {func}`cooldown_permits` already logged why. The task runs no command, and
    the skip is never a recorded failure, so it cannot force a non-zero exit on
    its own.

    :param operation: the name of the operation the skip stands for, which the
        trail line names: `install` or `upgrade`.
    """

    def task() -> TrailOutcome:
        return TrailOutcome(
            manager_id, operation, None, package_label(spec), "cooldown"
        )

    return task


def _refusal_task(
    manager: PackageManager, spec: Specifier, operation: str
) -> Callable[[], TrailOutcome]:
    """Build the task marking a package `✘` on a manager the host cannot run.

    A specifier names that manager, so the package has no other candidate: the
    caller records it as a failure. The task runs no command. It gives the reason on
    the trail line, and in the log for the modes that hide the trail.

    :param operation: the name of the operation the refusal stands for, which the
        trail line names: `install`, `remove` or `upgrade`.
    """

    def task() -> TrailOutcome:
        subject = operation_subject(manager.id, operation)
        item = package_label(spec)
        reason = manager.unavailable_reason
        logging.info(
            f"Could not {operation} {item}: {reason}.", extra={"label": subject}
        )
        return TrailOutcome(manager.id, operation, False, item, reason)

    return task


def tied_install_tasks(
    packages_per_managers: Mapping[str | None, Iterable[Specifier]],
    managers: Mapping[str, PackageManager],
    failures_lock: threading.Lock,
    unresolved_labels: list[str],
    *,
    permits: Callable[[PackageManager], bool] = cooldown_permits,
) -> tuple[
    list[tuple[PackageManager, Callable[[], TrailOutcome]]],
    list[tuple[PackageManager, Callable[[], TrailOutcome]]],
]:
    """Build one install task per package tied to a manager.

    The solver ties the specs of `install`, and the section of a manifest ties
    those of `restore`. The specs tied to no manager, under the `None` key, get
    no task.

    A tied package has exactly one candidate manager, so a miss is final: the
    task records it in `unresolved_labels` (forcing a non-zero exit) and marks
    the `✘` trail. A package tied to a manager that the host cannot run is a miss
    too, through `_refusal_task`. A package held by the cooldown is `⊘`, and never
    unresolved. A manager that cannot honor an active cooldown gets its tied
    packages dropped once, through `_cooldown_skip_task`.

    :param managers: the manager of each ID that a spec is tied to, with the
        options of the run.
    :param permits: the cooldown gate of the run. `install` passes the gate that
        its priority search reuses, so a manager the cooldown skips warns once.
    :return: the install tasks, then the ones of the managers that the host cannot
        run or the cooldown skips. These run no command, so the caller keeps them
        out of the inventory readings of
        {class}`~meta_package_manager.cli.ChangeReport`.
    """
    tasks: list[tuple[PackageManager, Callable[[], TrailOutcome]]] = []
    idle_tasks: list[tuple[PackageManager, Callable[[], TrailOutcome]]] = []
    for manager_id, package_specs in packages_per_managers.items():
        if not manager_id:
            continue
        manager = managers[manager_id]
        runnable = manager.runnable
        permitted = runnable and permits(manager)
        for spec in package_specs:
            if permitted:
                task = package_task(
                    manager,
                    spec,
                    failures_lock,
                    action=install_action,
                    verb="install",
                    operation=Operations.install.name,
                    record_failure=lambda s: unresolved_labels.append(package_label(s)),
                )
                tasks.append((manager, task))
            elif runnable:
                task = _cooldown_skip_task(manager_id, spec, Operations.install.name)
                idle_tasks.append((manager, task))
            else:
                unresolved_labels.append(package_label(spec))
                task = _refusal_task(manager, spec, Operations.install.name)
                idle_tasks.append((manager, task))
    return tasks, idle_tasks


@mpm.command(
    short_help="Install a package.",
    section=MAINTENANCE,
    examples=[
        ("Install with the first manager carrying the package", "mpm install jq"),
        ("Install with one manager only", "mpm --brew install jq"),
        ("Pin the version to install", "mpm install jq@1.7.1"),
        ("Name the manager in the specifier itself", "mpm install pkg:npm/left-pad"),
    ],
)
@argument(
    "packages_specs",
    type=STRING,
    nargs=-1,
    required=True,
    help="A mix of plain <package_id>, simple <package_id@version> specifiers or full "
    "<pkg:npm/left-pad> purls.",
)
@columns_option(columns=column_specs(CHANGE_REPORT_COLUMNS))
@pass_context
def install(ctx, packages_specs):
    """Install one or more packages.

    This subcommand is sensible to the order of the package managers selected by the
    user.

    Installation will first proceed for all the packages tied to a specific manager,
    which is the case for packages provided with precise package specifiers (like
    purl).

    For every other package, mpm will try to find the best manager to install it with,
    even when a single manager is selected.

    Installation will be attempted with each manager, in the order they were selected.
    If a search for the package ID returns no result from the highest-priority manager,
    we will skip the installation and try the next available managers in the order of
    their priority.
    """
    # Cast generator to tuple because of reuse.
    selected_managers = tuple(
        ctx.obj.selected_managers(implements_operation=Operations.install),
    )
    manager_ids = tuple(manager.id for manager in selected_managers)
    logging.info(
        "Installation priority: > "
        f"{' > '.join(map(theme().invoked_command, manager_ids))}",
    )

    solver = Solver(packages_specs, manager_priority=manager_ids)
    packages_per_managers = solver.resolve_specs_group_by_managers()
    unmatched_packages = packages_per_managers.get(None, set())
    managers = _acting_managers(
        ctx, Operations.install, selected_managers, packages_per_managers
    )

    # Authenticate sudo once up front if any of these managers will escalate, covering
    # both the concurrent tied-package fan-out and the sequential priority search below.
    # The run also reads the inventory, for its report and to mark a dependency as
    # explicit.
    prime_sudo(
        ctx,
        managers.values(),
        operations=(Operations.install, Operations.installed, Operations.search),
    )

    # Collect the label of every requested spec that no manager could install, to
    # raise a non-zero exit code at the end of the command. A pURL that no selected
    # manager handles is one already.
    unresolved_labels = [*solver.unserved_specs]
    failures_lock = threading.Lock()
    # The tied packages and the priority search below share one gate, which
    # decides once per manager.
    permits = functools.cache(cooldown_permits)
    tasks, idle_tasks = tied_install_tasks(
        packages_per_managers,
        managers,
        failures_lock,
        unresolved_labels,
        permits=permits,
    )
    # Frames each manager's installs with two inventory readings (see ChangeReport).
    # The idle tasks run no command, so no reading frames them.
    report = ChangeReport()

    # Packages tied to a manager (purls) install concurrently across managers, serial
    # within each (see collect_per_package). An untied package needs a priority search
    # (install with the first manager that has it, skip the rest), which is
    # cross-manager-sequential; its presence drops the whole command onto the
    # sequential path below.
    if not unmatched_packages:
        collect_per_package(
            "Installing",
            "Installed",
            report.bracket(tasks) + idle_tasks,
            operation=Operations.install.name,
        )
        report.show(ctx)
        exit_on_failures(ctx, "install", unresolved_labels)
        return

    # Untied packages present: the priority search cannot fan out, so run sequentially
    # (see warn_jobs_ignored).
    warn_jobs_ignored(ctx)

    # Leave a per-package ✓/✘ ledger plus a persistent finisher (see OperationTrail),
    # keyed by package and its resolving manager.
    total = sum(len(specs) for specs in packages_per_managers.values())
    op = OperationTrail(selected_managers, total=total)
    installed_count = 0

    # Install all packages deterministically tied to a specific manager, through the
    # very tasks the concurrent path runs, one at a time. Each manager opens on its
    # first attempt, here or in the priority search below, and all close at the end.
    for manager, task in tasks:
        report.open(manager)
        outcome = timed_task(task)
        installed_count += outcome.ok is True
        op.record(outcome)
    # The idle tasks run no command, so they open no manager.
    for _manager, task in idle_tasks:
        op.record(timed_task(task))

    # Drop managers that cannot honor an active cooldown (once, not per package).
    eligible_managers = tuple(m for m in selected_managers if permits(m))

    def trail(
        spec: Specifier,
        manager_id: str,
        status: str,
        seconds: float,
        cause: str | None = None,
    ) -> None:
        """Map an install attempt to a `✓`/`✘`/`⊘` ledger line through `op`.

        `status` is `installed` (✓), `cooldown` (⊘), or `not_found` /
        `not_listed` / `simulated` / `failed` (✘). `seconds` is how long the
        attempt took, closing the line the way every other trail line closes.
        `cause` is what a `failed` attempt died of, when
        {func}`~meta_package_manager.cli.failure_detail` knows it.

        A miss settles the package on the last manager alone: before that one, the
        next manager tries the package.
        """
        detail = {
            "not_found": "not found",
            "not_listed": "not listed",
            "simulated": "dry-run",
            "cooldown": "cooldown",
        }.get(status, cause)
        missed = status not in ("installed", "cooldown")
        op.record(
            TrailOutcome(
                manager_id,
                Operations.install.name,
                None if status == "cooldown" else not missed,
                package_label(spec),
                detail,
                seconds,
            ),
            settled=not missed or manager_id == eligible_managers[-1].id,
        )

    simulated_search = False
    for spec in unmatched_packages:
        installed = False
        held = False
        for manager in eligible_managers:
            start = time.monotonic()
            # Is the package available on this manager? The per-attempt reason is INFO
            # narration; the ✘ trail line below names the manager that missed.
            matches = None
            try:
                # refiltered_search runs the read-only `search` operation. Stamp it
                # as such for the duration of the query so it resolves the read-only
                # timeout and does not arm the mutating stall watchdog: an internal
                # escalator (cask) would otherwise misread a slow search as a hidden
                # password prompt.
                with manager.acting_as(Operations.search.name):
                    matches = tuple(
                        manager.refiltered_search(
                            extended=False,
                            exact=True,
                            query=spec.package_id,
                        ),
                    )
            except NotImplementedError:
                logging.info(
                    "Does not implement search operation.",
                    extra={"label": manager.subject},
                )
                logging.info(
                    f"{spec.package_id} existence unconfirmed, "
                    "try to directly install it...",
                )
            except CLIError:
                logging.info(
                    f"Could not search for {spec.package_id}.",
                    extra={"label": manager.subject},
                )
                trail(spec, manager.id, "not_found", time.monotonic() - start)
                continue
            else:
                if not matches and _simulates_reads(manager):
                    logging.info(
                        f"Search for {spec.package_id} only simulated.",
                        extra={"label": manager.subject},
                    )
                    trail(spec, manager.id, "simulated", time.monotonic() - start)
                    simulated_search = True
                    continue
                if not matches:
                    logging.info(
                        f"No {spec.package_id} package found.",
                        extra={"label": manager.subject},
                    )
                    trail(spec, manager.id, "not_found", time.monotonic() - start)
                    continue
                # Prevents any incomplete or bad implementation of exact search.
                if len(matches) != 1:
                    msg = "Exact search returned multiple packages."
                    raise ValueError(msg)

            report.open(manager)
            with manager.new_errors() as errors:
                status = _attempt_install(manager, spec)
            # A package held by the cooldown ends the search: the highest-
            # priority manager providing it has answered, and falling through
            # to another ecosystem would sidestep the safeguard.
            if status == "cooldown":
                held = True
                trail(spec, manager.id, "cooldown", time.monotonic() - start)
                break
            # On a miss, fall through to the next manager in priority order.
            if status in ("failed", "not_listed"):
                trail(
                    spec,
                    manager.id,
                    status,
                    time.monotonic() - start,
                    failure_detail(errors),
                )
                continue
            # Stop at the first (highest-priority) manager that provides the package.
            installed = True
            installed_count += 1
            trail(spec, manager.id, "installed", time.monotonic() - start)
            break

        if not installed and not held:
            unresolved_labels.append(package_label(spec))

    op.finish(*finisher("Installed", "packages", installed_count, total, op.skip_count))
    report.close_all()
    report.show(ctx)
    if simulated_search:
        logging.warning(DRY_RUN_HINT)

    # Fail with a non-zero exit code if any requested package went uninstalled by every
    # selected manager.
    exit_on_failures(ctx, "install", unresolved_labels)


@mpm.command(
    aliases=["update"],
    short_help="Upgrade packages.",
    section=MAINTENANCE,
    examples=[
        ("Upgrade every outdated package of every manager", "mpm upgrade --all"),
        ("Upgrade two packages wherever they are installed", "mpm upgrade curl jq"),
        (
            "Sit out the first days of each new release",
            'mpm --cooldown "7 days" upgrade --all',
        ),
    ],
)
@option(
    "-A",
    "--all",
    is_flag=True,
    default=False,
    help="Upgrade all outdated packages. "
    "Will make the command ignore package IDs provided as parameters.",
)
@columns_option(columns=column_specs(CHANGE_REPORT_COLUMNS))
@argument(
    "packages_specs",
    type=STRING,
    nargs=-1,
    help="A mix of plain <package_id>, simple <package_id@version> specifiers or full "
    "<pkg:npm/left-pad> purls.",
)
@pass_context
def upgrade(ctx, all, packages_specs):
    """Upgrade one or more outdated packages.

    All outdated package will be upgraded by default if no specifiers are provided as
    arguments. I.e. assumes -A/--all option if no [PACKAGES_SPECS]....

    Packages recognized by multiple managers will be upgraded with each of them. You can
    fine-tune this behavior with more precise package specifiers (like purl) and/or
    tighter selection of managers.

    Packages unrecognized by any selected manager will be skipped.
    """
    if not all and not packages_specs:
        logging.info("No package provided, assume -A/--all option.")
        all = True

    # Full upgrade: one ✓/✘ ledger line per manager plus a finisher (see
    # OperationTrail). A manager fails its line if it grows cli_errors while running.
    if all:
        if packages_specs:
            # Deduplicate and sort specifiers for terseness.
            logging.info(
                f"Ignore {', '.join(sorted(set(packages_specs)))} specifiers "
                "and proceed to a full upgrade...",
            )
        managers = list(
            ctx.obj.selected_managers(implements_operation=Operations.upgrade_all)
        )
        # A host can block the full upgrade of a manager, like Omarchy blocks
        # pacman's. The manager then runs no command, and its trail line is `⊘`.
        blocked: set[str] = set()
        for manager in managers:
            skip_reason = manager.upgrade_all_skip_reason
            if skip_reason:
                logging.warning(
                    f"Skipped: {skip_reason}", extra={"label": manager.subject}
                )
                blocked.add(manager.id)
        runnable = [manager for manager in managers if manager.id not in blocked]
        # A full upgrade can fall back to upgrading the packages one by one, and
        # reads the inventory and the outdated listing for its report.
        prime_sudo(
            ctx,
            runnable,
            operations=(
                Operations.upgrade_all,
                Operations.upgrade,
                Operations.installed,
                Operations.outdated,
            ),
        )
        report = ChangeReport(runnable)

        def upgrade_all_work(manager: PackageManager) -> tuple[str, dict]:
            if manager.id in blocked:
                return manager.id, {"skipped": True, "detail": "blocked by host"}
            # cooldown_permits() already logs the reason at WARNING when it blocks;
            # mark the manager ⊘ without running its CLI.
            if not cooldown_permits(manager):
                return manager.id, {"skipped": True, "detail": "cooldown"}
            # Two inventory readings frame the native upgrade (see ChangeReport).
            # The outdated listing rides along to name what did not move, and is
            # handed to the upgrade so the paths enumerating it do not list twice.
            expected = report.open(manager, outdated=True)
            with manager.new_errors() as errors:
                output = manager.upgrade(
                    outdated_ids=None if expected is None else tuple(expected),
                )
            if output:
                logging.info(output, extra={"label": manager.subject})
            rows = report.close(manager)
            if rows is None:
                return manager.id, _trail_data(errors)
            results = _upgrade_results(rows, expected)
            # What moved, then what the upgrade died of when mpm knows it.
            return manager.id, _trail_data(
                errors,
                outcome_detail(results, UPGRADE_RESULTS),
                counted={str(row["status"]) for row in results} & set(UPGRADE_RESULTS),
            )

        # Full upgrade is independent per manager, so fan out concurrently with a
        # ✓/✘ trail and a success-count finisher (see collect_from_managers).
        results = collect_from_managers(
            "Upgrading",
            "Upgraded",
            managers,
            upgrade_all_work,
            report_state=True,
            operation=Operations.upgrade_all.name,
        )
        report.show(ctx)
        exit_on_failed_managers(ctx, "upgrade", results)
        ctx.exit()

    _dispatch_sourced_operation(
        ctx,
        packages_specs,
        operation=Operations.upgrade,
        action=lambda m, s: m.upgrade(s.package_id, version=s.version),
        verb="upgrade",
        label="Upgrading",
        done_label="Upgraded",
        apply_cooldown=True,
        report_outdated=True,
    )


@mpm.command(
    aliases=["uninstall"],
    short_help="Remove a package.",
    section=MAINTENANCE,
    examples=[
        ("Remove a package from every manager carrying it", "mpm remove jq"),
        ("Remove it and the dependencies it pulled in", "mpm remove --orphans jq"),
    ],
)
@option(
    "--orphans",
    is_flag=True,
    default=False,
    help="Also remove the dependencies the package pulled in that no other package "
    "needs, using each manager's native cascade verb. Managers without one remove the "
    "package only.",
)
@argument(
    "packages_specs",
    type=STRING,
    nargs=-1,
    required=True,
    help="A mix of plain <package_id>, simple <package_id@version> specifiers or full "
    "<pkg:npm/left-pad> purls.",
)
@columns_option(columns=column_specs(CHANGE_REPORT_COLUMNS))
@pass_context
def remove(ctx, orphans, packages_specs):
    """Remove one or more packages.

    Packages recognized by multiple managers will be remove with each of them. You can
    fine-tune this behavior with more precise package specifiers (like purl) and/or
    tighter selection of managers.

    Packages unrecognized by any selected manager will be skipped. A manager keeping
    no inventory, like sheldon, recognizes none, so when it is the only one selected
    it is handed every package as is.

    With `--orphans`, each package is removed together with the dependencies it alone
    pulled in, mapped to the manager's native cascade verb (``apt remove
    --auto-remove`, `pacman --remove --recursive`, `dnf autoremove``, ...). Managers
    with no such verb remove the package only.
    """

    def remove_action(manager: PackageManager, spec: Specifier) -> str | None:
        # --orphans routes to the native cascade verb, falling back to the plain
        # removal (with an INFO capability-skip) for managers that lack one. The
        # NotImplementedError is caught here so it never reaches package_task, which
        # would otherwise record the package as a failure.
        if orphans:
            try:
                return manager.remove_orphan(spec.package_id)
            except NotImplementedError:
                logging.info(
                    "Does not implement orphan removal, removing the package only.",
                    extra={"label": manager.subject},
                )
        return manager.remove(spec.package_id)

    _dispatch_sourced_operation(
        ctx,
        packages_specs,
        operation=Operations.remove,
        action=remove_action,
        verb="remove",
        label="Removing",
        done_label="Removed",
    )


@mpm.command(
    short_help="Sync local package info.",
    section=MAINTENANCE,
    examples=[
        ("Refresh the package metadata of every manager", "mpm sync"),
        ("Refresh one manager only", "mpm --apt sync"),
    ],
)
@pass_context
def sync(ctx):
    """Sync local package metadata and info from external sources."""
    managers = list(ctx.obj.selected_managers(implements_operation=Operations.sync))
    prime_sudo(ctx, managers, operations=(Operations.sync,))

    # Sync is independent per manager, so fan out concurrently with a ✓/✘ trail and
    # a success-count finisher (see collect_from_managers).
    results = collect_from_managers(
        "Syncing",
        "Synced",
        managers,
        _maintenance_work(lambda m: m.sync()),
        report_state=True,
    )
    exit_on_failed_managers(ctx, "sync", results)


DEFAULT_CLEANUP_CATEGORIES = frozenset({"cache", "repair"})
"""Categories a plain `cleanup` (no category flag) runs.

The orphan sweep is deliberately absent: it removes packages, where cache
pruning and state repair only reclaim disk and fix metadata. Keeping it
strictly behind an explicit `--orphans` makes the default non-destructive
and identical on every manager, native sweep or not, mirroring how `remove`
keeps its cascade behind the same flag.
"""


def _cleanup_steps(
    manager: PackageManager,
    selected: frozenset[str],
    explicit_orphans: bool,
) -> list[tuple[str, Callable[[], None]]]:
    """The `(category, step)` pairs `manager` runs for the `selected` categories.

    A manager runs exactly the category methods it natively overrides, in category
    order. The synthesized orphan sweep engages only on an explicit positive
    `--orphans` (`explicit_orphans`): a skip flag subtracts from the native
    categories and must never make a manager remove packages its plain `cleanup`
    would have left alone. The category names feed the per-manager narration and
    the `✓`/`✘` trail labels, so the run discloses which categories each
    manager was dispatched.
    """
    steps: list[tuple[str, Callable[[], None]]] = []
    if "orphans" in selected and (
        implements_method(manager, "cleanup_orphan")
        or (explicit_orphans and cleanup_orphan_is_synthesized(manager))
    ):
        steps.append(("orphans", manager.cleanup_orphan))
    if "cache" in selected and supports_cleanup_cache(manager):
        steps.append(("cache", manager.cleanup_cache))
    if "repair" in selected and supports_cleanup_repair(manager):
        steps.append(("repair", manager.cleanup_repair))
    return steps


@mpm.command(
    short_help="Cleanup local data.",
    section=MAINTENANCE,
    examples=[
        ("Prune caches and repair local state", "mpm cleanup"),
        ("Also remove the packages nothing requires", "mpm cleanup --orphans"),
        ("Prune caches and nothing else", "mpm cleanup --skip-repair"),
    ],
)
@option(
    "--orphans/--skip-orphans",
    "orphans",
    default=False,
    help="Remove orphaned packages (those nothing depends on anymore) using each "
    "manager's system-wide sweep, native or synthesized from its orphan listing. "
    "The only category removing packages, so it never runs unless requested.",
)
@option(
    "--cache/--skip-cache",
    "cache",
    default=True,
    help="Prune caches, downloads and other left-over artifacts. The broadest "
    "category: for most managers the whole cleanup amounts to it.",
)
@option(
    "--repair/--skip-repair",
    "repair",
    default=True,
    help="Verify and repair the manager's local installation state (like "
    "`flatpak repair`).",
)
@columns_option(columns=column_specs(CHANGE_REPORT_COLUMNS))
@pass_context
def cleanup(ctx, orphans, cache, repair):
    """Cleanup local data and temporary artifacts.

    The work decomposes into cumulative categories, each with a two-sided flag pair:
    `--orphans/--skip-orphans` (system-wide orphan sweep), `--cache/--skip-cache`
    (caches, downloads and left-overs) and `--repair/--skip-repair` (local state
    verification). Positive flags narrow the run to exactly the listed categories;
    skip flags subtract from the default selection.

    A plain `cleanup` runs the cache and repair categories and never removes a
    package: the orphan sweep is the one destructive category, so it only runs on an
    explicit `--orphans`, uniformly across managers, just as `remove` keeps its
    dependency cascade behind the same flag. A manager with no native sweep verb but
    a native orphan listing gets the sweep synthesized: list the orphans, remove them
    one by one, and repeat until none are left. Managers supporting none of the
    selected categories are skipped.

    A sweep that upgrades packages first, like the one of emerge, is skipped
    under a cooldown the manager cannot enforce.
    """
    flags = {"orphans": orphans, "cache": cache, "repair": repair}
    # The cache and repair pairs default to True so --help renders their default as
    # the positive flag name ([default: cache]), while the destructive orphans pair
    # defaults to False and renders [default: skip-orphans]. Whether the user
    # actually touched a flag is recovered from its parameter source: an untouched
    # pair follows the collective selection rule instead of counting as a positive
    # or a skip. A value from the command line, an environment variable or a
    # configuration file all count as explicit. Each two-sided pair resolves to one
    # value (the last flag wins in click), so positives and skips are disjoint by
    # construction.
    explicit = {
        category
        for category in flags
        if ctx.get_parameter_source(category) is not ParameterSource.DEFAULT
    }
    positives = {
        category for category, value in flags.items() if value and category in explicit
    }
    skips = {
        category
        for category, value in flags.items()
        if not value and category in explicit
    }
    if positives:
        selected = frozenset(positives)
    else:
        selected = DEFAULT_CLEANUP_CATEGORIES - skips
        if not selected:
            ctx.fail("Every cleanup category is skipped.")

    managers = list(ctx.obj.selected_managers(implements_operation=Operations.cleanup))

    explicit_orphans = "orphans" in positives
    # Keep only the managers with at least one step to run for the selection: a
    # manager implementing solely the orphan category (cave, pkg-tools) is thus
    # skipped by the non-destructive default and reached through --orphans.
    managers = [m for m in managers if _cleanup_steps(m, selected, explicit_orphans)]

    # The orphan sweep lists the orphans, removes them, and reads the inventory for
    # its report. The cooldown skips one that upgrades packages first, so its manager
    # needs a password for its other steps alone.
    sweep = (Operations.orphans, Operations.remove, Operations.installed)
    prime_sudo(
        ctx,
        [
            manager
            for manager in managers
            if not (manager.cleanup_orphan_upgrades and manager.skipped_by_cooldown)
            or _cleanup_steps(manager, selected - {"orphans"}, explicit_orphans)
        ],
        operations=(Operations.cleanup, *(sweep if "orphans" in selected else ())),
    )
    report = ChangeReport(managers)

    def cleanup_work(manager: PackageManager) -> tuple[str, dict]:
        # A bespoke variant of _maintenance_work: managers run different category
        # subsets, so the trail label discloses each manager's own dispatch
        # (`✓ brew.cleanup (cache)`).
        steps = _cleanup_steps(manager, selected, explicit_orphans)
        categories = [category for category, _step in steps]
        # A sweep that upgrades packages first passes the gate of an upgrade.
        if (
            "orphans" in categories
            and manager.cleanup_orphan_upgrades
            and not cooldown_permits(manager)
        ):
            steps = [step for step in steps if step[0] != "orphans"]
            if not steps:
                return manager.id, {"skipped": True, "detail": "cooldown"}
            categories[categories.index("orphans")] = "orphans: cooldown"
        # The orphan sweep is the one category removing packages, so two
        # inventory readings frame the run to report what it removed (see
        # ChangeReport). Its count joins the category on the trail line.
        sweeps = "orphans" in categories
        if sweeps:
            report.open(manager)
        with manager.new_errors() as errors:
            for _category, step in steps:
                step()
        if sweeps:
            rows = report.close(manager)
            if rows is not None:
                categories[categories.index("orphans")] = (
                    f"orphans: {outcome_detail(rows, SWEEP_RESULTS)}"
                )
        return manager.id, _trail_data(errors, *categories)

    # Cleanup is independent per manager, so fan out concurrently with a ✓/✘ trail
    # and a success-count finisher (see collect_from_managers).
    results = collect_from_managers(
        "Cleaning up",
        "Cleaned",
        managers,
        cleanup_work,
        report_state=True,
    )
    report.show(ctx)
    exit_on_failed_managers(ctx, "cleanup", results)


def _doctor_document(
    escalation: EscalationDiagnosis,
    managers: Iterable[PackageManager],
    diagnoses: Mapping[str, dict],
) -> dict[str, dict]:
    """Shape the report of `doctor` for the serialization formats.

    It opens on the `escalation` of the host. An entry per manager follows, keyed
    by its ID like in the payloads of the other commands.

    :param managers: every selected manager. One with no diagnostic verb is not in
        `diagnoses`, and its `result` is `none`.
    :param diagnoses: what `doctor` found, keyed by manager ID.
    """
    document: dict[str, dict] = {
        "escalation": {
            "escalator": escalation.escalator.id if escalation.escalator else None,
            "ready": escalation.ready,
            "report": "\n".join(escalation.lines()),
        },
    }
    for manager in managers:
        result, output, install_root = "none", "", None
        diagnosis = diagnoses.get(manager.id)
        if diagnosis:
            result = "failed" if diagnosis["failed"] else "ok"
            output = diagnosis["report"]
            root = diagnosis["root"]
            if root:
                install_root = {"path": str(root.path), "owner": root.owner_name}
        document[manager.id] = {
            "id": manager.id,
            "name": manager.name,
            "result": result,
            "output": output,
            "install_root": install_root,
            "errors": serialized_errors(manager),
        }
    return document


@mpm.command(
    aliases=["check", "diagnose"],
    short_help="Diagnose managers health.",
    section=MAINTENANCE,
    examples=[
        ("Relay the self-diagnosis of every manager", "mpm doctor"),
        ("Diagnose one manager", "mpm --brew doctor"),
        ("Print the report as JSON", "mpm --table-format json doctor"),
    ],
)
@pass_context
def doctor(ctx):
    """Run each manager's native self-diagnosis and relay its report.

    Read-only: nothing is modified. Each manager runs its own diagnostic verb
    (`brew doctor`, `pip check`, `pacman --database --check`, `npm doctor`,
    ...), its health is read from that command's exit code, and its report — the
    diagnosis being the product, not something `mpm` can parse — is relayed
    verbatim to `<stdout>`, one section per manager with findings.

    The trail marks each manager `✓` (healthy) or `✘` (problems found), and the
    run exits non-zero when any manager reports problems, so the command can gate a
    CI job. `-0`/`--zero-exit` keeps the exit code at `0`. Managers with no
    diagnostic verb are skipped. When none of the selected managers has one, the
    escalation report below is the whole diagnosis, and the run exits `0`.

    A first section reports how privilege escalation stands: the escalator mpm
    drives, whether its credentials are ready, whether a password prompt would
    hold for the whole run, and the fix when they are not. It never prompts, and
    never changes the exit code.

    With a serialization `--table-format` like `json`, the whole report is one
    document: an `escalation` entry, then one entry per selected manager. Its
    `result` is `ok`, `failed`, or `none` for a manager with no diagnostic verb.
    """
    # Escalation belongs to the host, so every selected manager counts, not only
    # those with a diagnostic verb. Probed before priming, which could warm the
    # credentials it reports on.
    selected = list(ctx.obj.selected_managers(allow_empty=True))
    escalation = diagnose_escalation(selected)
    # A serialized document is printed whole, once every manager answered.
    serialized = ctx.meta[TABLE_FORMAT] in SERIALIZATION_FORMATS
    if not serialized:
        echo("Privilege escalation:")
        for line in escalation.lines():
            echo(line)
        echo()
    # An empty selection stays the usual error, after the text report. Selected
    # managers that all lack a diagnostic verb are not one: the escalation is
    # then the whole diagnosis, and nothing runs below.
    managers = list(
        ctx.obj.selected_managers(
            implements_operation=Operations.doctor,
            allow_empty=bool(selected),
        ),
    )
    if not managers:
        logging.warning("None of the selected managers has a diagnostic verb.")
    prime_sudo(ctx, managers, operations=(Operations.doctor,))

    def doctor_work(manager: PackageManager) -> tuple[str, dict]:
        healthy, report = manager.doctor()
        # Resolved here so the probes overlap with the diagnoses in the same
        # concurrent fan-out. Informational only: ownership never flips health.
        return manager.id, {
            "failed": not healthy,
            "report": report.strip(),
            "root": inspect_install_root(manager),
        }

    # The diagnosis is independent per manager, so fan out concurrently with a
    # ✓/✘ trail and a success-count finisher; reports are relayed afterwards, in
    # manager order, so concurrent runs never interleave their output.
    results = collect_from_managers(
        "Diagnosing", "Diagnosed", managers, doctor_work, report_state=True
    )

    diagnoses = dict(results)
    if serialized:
        print_serialized(ctx, _doctor_document(escalation, selected, diagnoses))
    else:
        for manager_id, diagnosis in diagnoses.items():
            report = diagnosis["report"]
            root = diagnosis["root"]
            if report or root:
                echo(f"{theme().invoked_command(manager_id)}:")
                if root:
                    echo(f"Install root: {root.path} (owned by {root.owner_name})")
                if report:
                    echo(report)
                echo()

    unhealthy = [
        manager_id for manager_id, diagnosis in diagnoses.items() if diagnosis["failed"]
    ]
    if unhealthy:
        plural = "s" if len(unhealthy) > 1 else ""
        fail_unless_zero_exit(
            ctx,
            f"{len(unhealthy)} manager{plural} reported problems "
            f"({', '.join(sorted(unhealthy))}).",
        )
