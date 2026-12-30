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
"""Fixtures, configuration and helpers for tests."""

from __future__ import annotations

import errno
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from operator import attrgetter
from pathlib import Path

import pytest
from extra_platforms import is_any_windows
from extra_platforms.pytest import skip_hermetic_build
from pytest import fixture

from meta_package_manager.cli import mpm
from meta_package_manager.dispatch import merge_into_probe_lanes
from meta_package_manager.execution import PROGRESS_EVENTS
from meta_package_manager.managers.dnf import DNF, DNF5, YUM
from meta_package_manager.pool import ManagerPool, manager_classes, pool
from meta_package_manager.sudo import _running_as_root
from meta_package_manager.version import parse_version

from .destructive_plan import destructive_group
from .fake_manager import ChangingFakeManager, FakeManager, TimingOutFakeManager

TYPE_CHECKING = False
if TYPE_CHECKING:
    from _pytest.config import Config

PROJECT_ROOT = Path(__file__).parent.parent
"""Repository root, holding the committed artifacts the `test_docs` guards
check and the `.git` directory whose presence marks a developer checkout."""


def pytest_addoption(parser):
    """Add custom command line options.

    Based on [Pytest's documentation examples](https://docs.pytest.org/en/latest/example/simple.html#control-skipping-of-tests-according-to-command-line-option).

    By default, runs non-destructive tests and skips destructive ones.
    """
    parser.addoption(
        "--run-destructive",
        action="store_true",
        default=False,
        help="Run the subset of tests that are marked as destructive.",
    )
    parser.addoption(
        "--skip-destructive",
        action="store_true",
        default=False,
        help="Skip the subset of tests that are marked as destructive. "
        "Takes precedence over --run-destructive.",
    )

    parser.addoption(
        "--run-non-destructive",
        action="store_true",
        default=True,
        help="Run the subset of tests that are marked as non-destructive.",
    )
    parser.addoption(
        "--skip-non-destructive",
        action="store_true",
        default=False,
        help="Skip the subset of tests that are marked as non-destructive. "
        "Takes precedence over --run-non-destructive.",
    )


def pytest_configure(config):
    """Register custom markers."""
    config.addinivalue_line(
        "markers",
        "destructive: mark test as being destructive, "
        "i.e. modifying the system they run on.",
    )
    config.addinivalue_line(
        "markers",
        "destructive_all_managers: mark a destructive test as driving every "
        "available manager in one invocation, which no lock-family grouping "
        "can isolate: CI runs these on their own, sequentially, after the "
        "parallel destructive step.",
    )
    config.addinivalue_line(
        "markers",
        "integration: mark test as driving a real package manager or the mpm "
        "CLI end-to-end. It cannot run in a hermetic build sandbox; writable-"
        '$HOME builders select the hermetic layer with -m "not integration".',
    )
    config.addinivalue_line(
        "markers",
        "host_environment: mark test as needing something only a real host "
        "offers: a login shell, a passwd entry for the build user, or a sudo "
        "policy. A hermetic build sandbox has none of them, so these are "
        "skipped there alongside the integration layer.",
    )
    config.addinivalue_line(
        "markers",
        "repo_maintenance: mark test as a sync guard comparing a committed "
        "artifact against a regeneration from the installed tooling. Only "
        "meaningful in a git checkout of the repository, not a packager build.",
    )
    # pytest-xdist declares the `xdist_group` marker the suite sets. A packager
    # build without the plugin must still collect, which `strict_markers` blocks.
    if not config.pluginmanager.hasplugin("xdist"):
        config.addinivalue_line(
            "markers",
            "xdist_group(name): run the tests sharing a name on one pytest-xdist "
            "worker. Inert without the plugin.",
        )


def solve_destructive_options(config: Config) -> tuple[bool, bool]:
    """Solve the destructive options to determine which tests to run."""
    run_destructive: bool = config.getoption("--run-destructive")
    run_non_destructive: bool = config.getoption("--run-non-destructive")

    # Skip options take precedence over run options.
    if config.getoption("--skip-destructive"):
        run_destructive = False
    if config.getoption("--skip-non-destructive"):
        run_non_destructive = False

    if not run_destructive and not run_non_destructive:
        msg = (
            "Both destructive and non-destructive tests were skipped. No tests to run."
        )
        raise ValueError(msg)

    return run_destructive, run_non_destructive


def pytest_collection_modifyitems(config, items):
    """Apply collection-time markers and skips.

    On top of the command-line destructive-test selection, this classifies the
    integration layer and quarantines the repo-maintenance guards, so a
    downstream packager can run the suite with a single selection and no
    per-module ignore list. See
    https://mpm.run/cli/packaging/
    """
    run_destructive, run_non_destructive = solve_destructive_options(config)

    # Skip destructive tests.
    if not run_destructive:
        skip_destructive = pytest.mark.skip(reason="skip destructive tests")
        for item in items:
            if "destructive" in item.keywords:
                item.add_marker(skip_destructive)

    # Skip non-destructive tests.
    if not run_non_destructive:
        skip_non_destructive = pytest.mark.skip(reason="skip non-destructive tests")
        for item in items:
            if "destructive" not in item.keywords:
                item.add_marker(skip_non_destructive)

    # Repo-maintenance guards regenerate a committed artifact from the installed
    # tooling and compare: only meaningful while developing mpm, where the
    # tooling versions are pinned. A `.git` directory marks that checkout; a
    # packager building from a tarball or sdist has none.
    in_git_checkout = (PROJECT_ROOT / ".git").exists()

    for item in items:
        # Tag the integration layer: tests driving a real package manager
        # (`test_manager_*`) or the `mpm` CLI end-to-end (`test_cli*`). A machine-
        # readable marker lets writable-$HOME builders (Alpine, Debian, RPM mock)
        # select `-m "not integration"` instead of hand-listing modules, and
        # frees the classification from the module-naming convention.
        # Keyed on the test name as well as the module: `test_cli_cooldown_*`
        # drives the CLI end-to-end from `test_cooldown.py`, whose name matches
        # no convention, and exits 2 on `No manager selected` in a sandbox.
        if item.path.name.startswith((
            "test_manager_",
            "test_cli",
        )) or item.name.startswith("test_cli_"):
            item.add_marker(pytest.mark.integration)

        # The integration layer has no package managers to drive in a hermetic
        # build sandbox. Auto-skip it inside one (detected by `extra_platforms`
        # through `HOME=/homeless-shelter`, as Guix and Nixpkgs both set) so
        # those distributors run a plain `pytest` with no ignores.
        if item.get_closest_marker("integration") or item.get_closest_marker(
            "host_environment"
        ):
            item.add_marker(skip_hermetic_build)

        # Drop the repo-maintenance guards outside a developer checkout.
        if item.get_closest_marker("repo_maintenance") and not in_git_checkout:
            item.add_marker(
                pytest.mark.skip(reason="repo-maintenance guard: not a git checkout"),
            )

    # Give every destructive test its scheduling group, so the destructive CI
    # step can run `--dist=loadgroup` without two workers racing one package
    # manager, one backend lock, or one install target: tests sharing a group
    # serialize on a single worker, while groups spread across workers. The
    # cross-manager tests drive every available manager in one invocation, so
    # no grouping can isolate them: they carry `destructive_all_managers` and
    # run in a sequential CI step of their own.
    violations = []
    for item in items:
        all_managers = "destructive_all_managers" in item.keywords
        if all_managers and "destructive" not in item.keywords:
            # The marker only makes sense on a destructive test: anything else
            # would smuggle a cross-manager mutation into the parallel
            # non-destructive slice.
            violations.append(item.nodeid)
            continue
        if all_managers or "destructive" not in item.keywords:
            continue
        # An explicit group (from a test hardcoding its manager) wins.
        if item.get_closest_marker("xdist_group"):
            continue
        callspec = getattr(item, "callspec", None)
        manager_id = callspec.params.get("manager_id") if callspec else None
        if manager_id is None:
            violations.append(item.nodeid)
            continue
        item.add_marker(pytest.mark.xdist_group(name=destructive_group(manager_id)))
    if violations:
        msg = (
            "Every destructive test needs a scheduling group: parametrize it "
            "with manager_id, mark it with an explicit xdist_group, or mark "
            "it (and only a destructive test) with destructive_all_managers. "
            "Offenders: " + ", ".join(sorted(violations))
        )
        raise pytest.UsageError(msg)


def pytest_report_header(config: Config, start_path: Path) -> tuple[str, ...]:
    """Display destructive options status in test report header."""
    run_destructive = config.getoption("--run-destructive")
    skip_destructive = config.getoption("--skip-destructive")
    run_non_destructive = config.getoption("--run-non-destructive")
    skip_non_destructive = config.getoption("--skip-non-destructive")
    run_destructive_tests, run_non_destructive_tests = solve_destructive_options(config)
    return (
        f"--run-destructive={run_destructive}",
        f"--skip-destructive={skip_destructive}",
        f"--run-non-destructive={run_non_destructive}",
        f"--skip-non-destructive={skip_non_destructive}",
        f"Run destructive tests: {run_destructive_tests}",
        f"Run non-destructive tests: {run_non_destructive_tests}",
    )


@fixture(autouse=True, scope="session")
def warm_manager_probes():
    """Resolve every pool manager's availability before the first test runs.

    The pool is a module-global singleton shared by every test of the process,
    and a manager's version probe caches its first result on the instance. The
    click-extra `runner` fixture pins `HOME` (and its platform equivalents) to
    an empty directory for the duration of each CLI invocation, so a probe
    first fired from inside a test spawns into a crippled environment: the
    GitHub runners' rustup shim at `~/.cargo/bin/cargo`, for one, cannot
    resolve a toolchain without `$HOME/.rustup` and answers with an error
    instead of a version, caching cargo as unavailable for every later test
    on that worker. Warming the whole pool here, before any test and outside
    any runner isolation, seeds those caches from the real environment.

    A session fixture rather than a collection-time probe, because a probe
    that answers differently on two xdist workers leaves them with diverging
    parametrize lists and aborts the session. Running after collection keeps
    the workers agreeing on the test list, and once per worker keeps the cost
    to one pass.

    Not routed through {func}`~meta_package_manager.dispatch.warm_availability`,
    which sizes its thread pool from the active click context: a pytest session
    has none, so that helper returns before probing anything. The lane grouping
    it relies on is reused directly instead, since managers sharing a version
    probe must still take turns rather than spawn the same command at once.

    Threaded because a probe is a subprocess wait rather than work: sequentially
    it cost up to 69 seconds of every worker's startup on the slower runners,
    enough to show up in the suite's own slowest-tests report.
    """
    lanes = merge_into_probe_lanes(pool.values())

    def probe(lane):
        for manager in lane:
            manager.available  # noqa: B018

    with ThreadPoolExecutor(max_workers=min(8, len(lanes))) as executor:
        # Consume the iterator so an exception in a lane surfaces here.
        list(executor.map(probe, lanes))


@fixture(autouse=True)
def isolate_user_config(isolated_app_dir):
    """Hide the developer's real `mpm` configuration from the test suite.

    Any `config.toml` in the host configuration folder bleeds into every
    in-process CLI invocation: a local `cpan = false`, for instance, silently
    drops the manager from the default selection, so `check_manager_selection`
    assertions that expect the full default set fail locally while passing in
    CI, which has no such file.

    Autouse alias of click-extra's
    {func}`~click_extra.pytest.isolated_app_dir` fixture, which repoints
    {func}`click.get_app_dir`-based config discovery at a fresh empty
    directory. `HOME` is left intact so the integration layer keeps
    detecting the real package managers, and the override does not propagate
    to subprocesses. Tests that exercise config loading pass ``--config
    <path>`` explicitly, which bypasses the default search pattern and is
    therefore left untouched.

    The eager pre-load of `main()` escapes it: {mod}`meta_package_manager.config`
    binds `get_app_dir` at import, out of the reach of this fixture. A test
    driving that pre-load patches `meta_package_manager.config.get_app_dir`
    itself.
    """
    return isolated_app_dir


@fixture(autouse=True)
def run_as_regular_user(monkeypatch):
    """Make `mpm` see a regular user, even when the suite runs as root.

    As root, `mpm` drops the privilege escalator from every command, so a test
    that expects a `sudo`, `doas` or `run0` prefix passes only for a regular
    user. A container build runs the suite as root, like `abuild -F` does. A
    test of the root case patches `os.geteuid` itself, which takes precedence
    for its duration.

    The patch stays in the test process: a subprocess sees the real user.
    """
    if _running_as_root():
        monkeypatch.setattr("os.geteuid", lambda: 1000)


@fixture(autouse=True)
def isolate_local_lib(monkeypatch):
    """Hide the developer's local::lib from the test suite.

    local::lib exports `PERL_MM_OPT` and `PERL_LOCAL_LIB_ROOT` from a shell
    startup file. Either one turns on the local::lib rule of `cpan`, which
    then keeps only the modules of that directory: a test replaying a
    documented `cpan -O` would list nothing on such a machine. A test of the
    rule sets the variables itself.
    """
    monkeypatch.delenv("PERL_MM_OPT", raising=False)
    monkeypatch.delenv("PERL_LOCAL_LIB_ROOT", raising=False)


@fixture(autouse=True)
def no_app_suggestion(monkeypatch):
    """Keep the link to mpm.app out of the CLI runs of the test suite.

    {func}`meta_package_manager.cli.app_suggestion_applies` also passes for an AI
    agent off a terminal: a suite that an agent runs on a Mac without mpm.app
    would end each CLI run with the link. A test of the link patches it back.
    """
    monkeypatch.setattr(
        "meta_package_manager.cli.app_suggestion_applies", lambda: False
    )


@fixture
def invoke(runner):
    yield partial(runner.invoke, mpm)


@fixture
def progress_events(monkeypatch):
    """Print the progress events for one test, and return their reader.

    The reader takes what the test printed on `<stderr>`, and returns the events it
    holds. It skips every other line, as the documentation tells a program to do.
    """
    monkeypatch.setattr(PROGRESS_EVENTS, "enabled", True)

    def read(stderr: str) -> list[dict]:
        return [
            json.loads(line) for line in stderr.splitlines() if line.startswith("{")
        ]

    return read


@fixture
def stub_run_cli(monkeypatch):
    """Replace a manager's `run_cli` with a canned-output stub.

    Returns a `stub(manager, output)` callable: every `run_cli` call on
    `manager` then returns `output` without spawning a subprocess. The
    workhorse of the output-parsing tests (`test_manager_*`). To assert on
    the arguments a manager builds instead, see {func}`capture_run_cli`.
    """

    def stub(manager, output: str) -> None:
        monkeypatch.setattr(manager, "run_cli", lambda *args, **kwargs: output)

    return stub


@fixture
def capture_run_cli(monkeypatch):
    """Replace a manager's `run_cli` with a positional-argument recorder.

    Returns a `capture(manager, output="")` callable, which patches the
    manager and hands back the list every call's positional arguments are
    appended to, so a test can assert on the exact CLI the manager builds.
    """

    def capture(manager, output: str = "") -> list[tuple]:
        calls: list[tuple] = []

        def fake_run_cli(*args, **kwargs):
            calls.append(args)
            return output

        monkeypatch.setattr(manager, "run_cli", fake_run_cli)
        return calls

    return capture


@fixture
def patch_pool_with(monkeypatch, request):
    """Return a function installing a fake manager into the pool for one test.

    The function replaces `pool.select_managers` with a generator yielding its
    `fake`, mirroring the runtime knobs (timeout, stop_on_error, dry_run, plan)
    that `_select_managers` would forward, so the CLI exercises the same code path
    it does against real managers. It also registers the fake in the pool, so a
    specifier can name it, and de-registers it at teardown. Both steps go through
    {meth}`~meta_package_manager.pool.ManagerPool.add_manager` and
    {meth}`~meta_package_manager.pool.ManagerPool.remove_manager`, which evict the
    pool's cached ID lists: a fake left in `all_manager_ids` after its test
    crashes the next test recomputing `maintained_manager_ids` from it.

    Any `peers` handed after the fake are selected and registered with it, in
    that order, for a test that needs several managers in one run. The function
    still returns the first fake.
    """

    def install(fake, *peers):
        fakes = (fake, *peers)

        def fake_select_managers(*args, **kwargs):
            # Mirror the per-operation stamping done by the real _select_managers
            # so CLI tests resolve timeouts the same way production does.
            op = kwargs.get("implements_operation")
            for selected in fakes:
                for option in ManagerPool.ALLOWED_EXTRA_OPTION:
                    if option in kwargs:
                        setattr(selected, option, kwargs[option])
                selected._active_operation = op.name if op else None
                yield selected

        monkeypatch.setattr(pool, "select_managers", fake_select_managers)
        for registered in fakes:
            pool.add_manager(registered)
            request.addfinalizer(partial(pool.remove_manager, registered.id))
        return fake

    return install


@fixture
def fake_pool(patch_pool_with):
    """Yield a single deterministic fake manager from the pool.

    It is a {class}`~tests.fake_manager.FakeManager`.

    Use for CLI plumbing tests (stats lines, table rendering, exit codes)
    that need a stable package set regardless of host PATH.
    """
    return patch_pool_with(FakeManager())


@fixture
def slow_fake_pool(patch_pool_with):
    """Yield a fake manager whose `outdated` exceeds `--timeout`.

    It is a {class}`~tests.fake_manager.TimingOutFakeManager`.

    Use only for tests that need to verify
    {meth}`meta_package_manager.execution.CLIExecutor.run` catches
    {exc}`subprocess.TimeoutExpired` and logs the expected warning.
    """
    return patch_pool_with(TimingOutFakeManager())


@fixture
def changing_fake_pool(patch_pool_with):
    """Yield a fake manager whose inventory changes when a command acts on it.

    It is a {class}`~tests.fake_manager.ChangingFakeManager`.

    Use for the tests of the change report closing the commands that install,
    remove or upgrade packages.
    """
    return patch_pool_with(ChangingFakeManager())


@fixture
def queries_through_a_cli(monkeypatch):
    """Answer `installed` and `search` through a command, as a real manager does.

    The fixture patches the two queries of
    {class}`~tests.fake_manager.ChangingFakeManager`.

    `--dry-run` simulates that command, where `--plan` runs it.
    """

    def installed(manager):
        script = f"print({' '.join(sorted(manager.inventory))!r})"
        for package_id in manager.run(str(manager.cli_path), "-c", script).split():
            yield manager.package(
                id=package_id, installed_version=manager.inventory[package_id]
            )

    def search(manager, query, extended, exact):
        output = manager.run(str(manager.cli_path), "-c", f"print({query!r})")
        for package_id in output.split():
            yield manager.package(id=package_id, latest_version="1.0.0")

    monkeypatch.setattr(ChangingFakeManager, "installed", property(installed))
    monkeypatch.setattr(ChangingFakeManager, "search", search)


@fixture
def started_commands(monkeypatch):
    """List each command that the test starts, and let none of them run.

    A command fails to start like one whose binary is missing.
    """
    started = []

    def refuse(args, *_, **__):
        started.append(args)
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), args[0])

    monkeypatch.setattr(subprocess, "Popen", refuse)
    return started


@fixture
def rpm_host(monkeypatch, tmp_path):
    """Return a function that makes `dnf`, `dnf5` and `yum` the whole pool.

    The function takes the binary that each of these commands links to. The host
    lacks the commands it does not receive. `mpm` can use each manager whose
    command exists, except `dnf` on the binary of dnf5, whose version is too high.

    No version probe runs. The managers are new instances, so no value that a test
    caches on them reaches the next test. Each one passes for supported, as the
    suite also runs on macOS. Each command passes for executable, as its binary is
    an empty file.
    """
    if is_any_windows():
        pytest.skip("A symlink needs privileges on Windows.")

    def install(**binaries):
        folder = tmp_path / "bin"
        folder.mkdir()
        managers = (DNF(), DNF5(), YUM())
        for manager in managers:
            command = None
            binary = binaries.get(manager.id)
            if binary:
                command = folder / manager.id
                (tmp_path / binary).touch()
                command.symlink_to(tmp_path / binary)
            version = "5.4.8.0" if binary == "dnf5" else "4.24.0"
            vars(manager).update(
                supported=True,
                cli_path=command,
                executable=bool(command),
                version=parse_version(version) if command else None,
                available=bool(command) and (manager.id, binary) != ("dnf", "dnf5"),
            )
            monkeypatch.setitem(pool.register, manager.id, manager)
        for id_list in (
            "all_manager_ids",
            "default_manager_ids",
            "maintained_manager_ids",
        ):
            monkeypatch.setitem(vars(pool), id_list, tuple(m.id for m in managers))

    return install


@fixture
def fedora_host(rpm_host):
    """Give the pool the RPM commands of Fedora 41 and later: links to dnf5."""
    rpm_host(dnf="dnf5", dnf5="dnf5", yum="dnf5")


@fixture
def subcmd():
    """Set the subcommand arguments in all CLI calls of `test_cli_*.py` files.

    Must returns a string or an iterable of strings. Defaults to `None`, which allows
    tests relying on this fixture to selectively skip running.
    """
    return


# Collection of pre-computed parametrized decorators.

all_managers = pytest.mark.parametrize("manager", pool.values(), ids=attrgetter("id"))

all_manager_ids = pytest.mark.parametrize("manager_id", pool.all_manager_ids)
maintained_manager_ids = pytest.mark.parametrize(
    "manager_id",
    pool.maintained_manager_ids,
)
default_manager_ids = pytest.mark.parametrize("manager_id", pool.default_manager_ids)
unsupported_manager_ids = pytest.mark.parametrize(
    "manager_id",
    pool.unsupported_manager_ids,
)

manager_classes_params = pytest.mark.parametrize(
    "manager_class",
    manager_classes,
    ids=attrgetter("name"),
)
