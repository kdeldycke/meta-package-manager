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

"""Unit tests for the concurrent operation dispatch helpers.

These exercise {func}`meta_package_manager.dispatch.collect_from_managers`,
{func}`meta_package_manager.dispatch.collect_per_package` and the
{class}`meta_package_manager.dispatch.OperationTrail` they share, in isolation with
lightweight stand-ins for the click context and managers, so they need no real package
managers and stay hermetic. The context is passed explicitly as `ctx=` (the helpers
otherwise default to {func}`click_extra.get_current_context`).
"""

from __future__ import annotations

import dataclasses
import io
import re
import threading
import time
from pathlib import Path

import pytest
from click_extra import COLOR_ENVVARS, KO_GLYPH, OK_GLYPH, LogLevel, strip_ansi
from click_extra.context import JOBS, VERBOSITY_LEVEL

import meta_package_manager.dispatch
from meta_package_manager.dispatch import (
    SHARED_LOCK_FAMILIES,
    OperationTrail,
    TrailOutcome,
    collect_from_managers,
    collect_per_package,
    finisher,
    merge_into_lock_lanes,
)
from meta_package_manager.execution import CLIExecutor
from meta_package_manager.platforms import DISTRIBUTION_FOLDERS
from meta_package_manager.pool import pool
from meta_package_manager.sudo import _SUDO_CACHE_WARM


@pytest.fixture(autouse=True)
def capable_term(monkeypatch):
    """Pin `TERM` to a terminal the progress indicator can draw on.

    Every test below fakes an interactive terminal with `TTYStringIO`, whose
    `isatty()` says yes while `TERM` keeps whatever the environment holds. No
    real terminal pairs those: a developer shell carries a capable `TERM` and
    the tests pass, an RPM or Debian build sandbox carries `TERM=unknown` and
    click-extra silences the aggregate indicator, taking the `✓`/`✘` trail with
    it. Five tests then fail for a reason no user meets, since `mpm` itself
    prints the trail under `unknown` and `dumb` alike.

    Pinned for the module rather than per test, so a test added later inherits
    a terminal instead of the build host's.
    """
    monkeypatch.setenv("TERM", "xterm-256color")


class FakeContext:
    """Minimal stand-in exposing only the `meta` keys the helper reads."""

    def __init__(self, jobs: int, verbosity: str = "INFO") -> None:
        self.meta = {
            JOBS: jobs,
            VERBOSITY_LEVEL: LogLevel[verbosity],
        }


ALL_OPERATIONS = CLIExecutor.internal_sudo_operations
"""The operations an internal escalator may run its own `sudo` in, by default."""


class StubManager:
    """Minimal stand-in exposing what `dispatch` reads off a manager.

    `internal_sudo` and `resets_sudo_timestamp` default off, and
    `internal_sudo_operations` to every mutating operation, as they do on a real
    manager: `dispatch` reads them on every lane to decide which are held back to
    the sequential tail, so a stub without them would be a manager no scheduler
    could place. `_active_operation` defaults to `None` for the same reason, that
    being the class-level default of `CLIExecutor._active_operation`. The trail
    reads it to name each line. `package_folders` defaults to none, as on the base
    manager, so a stub joins a lane by its lock family alone unless a test gives it
    folders.
    """

    run_cache = None
    _active_operation: str | None = None
    package_folders: tuple[Path, ...] = ()

    def __init__(
        self,
        manager_id: str,
        progress: bool = False,
        internal_sudo: bool = False,
        resets_sudo_timestamp: bool = False,
        internal_sudo_operations: frozenset[str] = ALL_OPERATIONS,
    ) -> None:
        self.id = manager_id
        self.progress = progress
        self.internal_sudo = internal_sudo
        self.resets_sudo_timestamp = resets_sudo_timestamp
        self.internal_sudo_operations = internal_sudo_operations


class TTYStringIO(io.StringIO):
    """An in-memory text buffer that claims to be an interactive terminal."""

    def isatty(self) -> bool:
        return True


def _squeeze(output: str) -> str:
    """Collapse the progress bar's column padding to single spaces.

    A concurrent batch renders its aggregate indicator as a determinate bar,
    which click lays out as ``{label}  [###---]  {done}/{total}  {unit}`` with
    two-space gutters. Squeezing them lets the tally assertions read the way the
    label was written, without pinning click's internal spacing.
    """
    return re.sub(r" {2,}", " ", output)


def _record_thread(threads, lock):
    """Build a `work` callable that records the thread each call runs on."""

    def work(manager):
        with lock:
            threads.append(threading.current_thread())
        return manager.id, {}

    return work


@pytest.mark.parametrize(
    ("jobs", "verbosity", "manager_count"),
    (
        (1, "INFO", 4),  # --jobs 1 forces sequential.
        (4, "DEBUG", 4),  # DEBUG forces sequential for readable logs.
        (4, "INFO", 1),  # A single manager has nothing to parallelize.
    ),
)
def test_runs_sequentially_in_main_thread(jobs, verbosity, manager_count):
    ctx = FakeContext(jobs=jobs, verbosity=verbosity)
    managers = [StubManager(f"m{i}") for i in range(manager_count)]
    threads: list = []
    collect_from_managers(
        "Testing",
        "Tested",
        managers,  # ty: ignore[invalid-argument-type]
        _record_thread(threads, threading.Lock()),
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    assert threads, "work was never called"
    assert all(thread is threading.main_thread() for thread in threads)


def test_runs_concurrently_off_the_main_thread():
    ctx = FakeContext(jobs=4)
    managers = [StubManager(f"m{i}") for i in range(4)]
    threads: list = []
    collect_from_managers(
        "Testing",
        "Tested",
        managers,  # ty: ignore[invalid-argument-type]
        _record_thread(threads, threading.Lock()),
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    assert len(threads) == 4
    assert all(thread is not threading.main_thread() for thread in threads)


def test_preserves_input_order_despite_completion_order():
    """Results follow the manager order, even when later managers finish first."""
    ctx = FakeContext(jobs=4)
    managers = [StubManager(f"m{i}") for i in range(8)]

    def work(manager):
        index = int(manager.id[1:])
        # Earlier managers sleep longest, so completion order reverses input order.
        time.sleep(0.01 * (len(managers) - index))
        return manager.id, {"index": index}

    results = collect_from_managers(
        "Testing",
        "Tested",
        managers,  # ty: ignore[invalid-argument-type]
        work,
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    assert [manager_id for manager_id, _ in results] == [f"m{i}" for i in range(8)]


@pytest.mark.parametrize(
    ("jobs", "count", "progress"),
    (
        # Concurrent mode mutes per-manager spinners: one aggregate stands in.
        pytest.param(4, 4, False, id="concurrent"),
        # Sequential mode leaves the per-manager spinner gate untouched.
        pytest.param(1, 3, True, id="sequential"),
    ),
)
def test_per_manager_spinners_follow_the_job_count(jobs, count, progress):
    ctx = FakeContext(jobs=jobs)
    managers = [StubManager(f"m{i}", progress=True) for i in range(count)]
    collect_from_managers(
        "Testing",
        "Tested",
        managers,  # ty: ignore[invalid-argument-type]
        lambda manager: (manager.id, {}),
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    assert all(manager.progress is progress for manager in managers)


def test_empty_manager_list_returns_empty():
    ctx = FakeContext(jobs=4)
    assert (
        collect_from_managers(
            "Testing",
            "Tested",
            [],
            lambda manager: (manager.id, {}),
            ctx=ctx,  # ty: ignore[invalid-argument-type]
        )
        == []
    )


@pytest.mark.parametrize(
    ("ok", "total", "skipped", "outcome", "summary"),
    (
        pytest.param(3, 3, 0, True, "Picked 3/3 fruits", id="all-succeeded"),
        pytest.param(1, 2, 0, False, "Picked 1/2 fruits", id="one-failed"),
        pytest.param(
            1, 7, 6, True, "Picked 1/1 fruits, 6 skipped", id="skips-left-out"
        ),
        pytest.param(
            0, 3, 2, False, "Picked 0/1 fruits, 2 skipped", id="skips-and-failure"
        ),
        pytest.param(0, 2, 2, None, "Picked 0/0 fruits, 2 skipped", id="all-skipped"),
    ),
)
def test_finisher(ok, total, skipped, outcome, summary):
    """The count leaves the skips out, and a batch of skips alone closes on `⊘`."""
    assert finisher("Picked", "fruits", ok, total, skipped) == (outcome, summary)


def test_no_finisher_line_off_terminal(capsys):
    """Off a terminal the aggregate progress bar never draws, so no finisher leaks.

    The indicator emits its kept line unconditionally, so the gate must keep it
    out of pipes, captured output and serialized runs.
    """
    ctx = FakeContext(jobs=4)
    managers = [StubManager(f"m{i}", progress=True) for i in range(4)]
    collect_from_managers(
        "Searching",
        "Searched",
        managers,  # ty: ignore[invalid-argument-type]
        lambda manager: (manager.id, {}),
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    assert "Searched" not in capsys.readouterr().err


def test_finisher_line_when_progress_bar_shown(monkeypatch):
    """A slow batch on a terminal shows the running count, a ✓ trail and a finisher."""
    # Zero the show-delay so the bar draws at once, and point it at a fake TTY.
    monkeypatch.setattr(meta_package_manager.dispatch, "SPINNER_DELAY", 0.0)
    tty = TTYStringIO()
    monkeypatch.setattr("sys.stderr", tty)

    ctx = FakeContext(jobs=4)
    managers = [StubManager(f"m{i}", progress=True) for i in range(4)]

    def slow_work(manager):
        time.sleep(0.1)  # Outlast the zeroed delay so the bar draws a frame.
        return manager.id, {}

    collect_from_managers(
        "Searching",
        "Searched",
        managers,  # ty: ignore[invalid-argument-type]
        slow_work,
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    output = _squeeze(tty.getvalue())
    # The bar draws its label and seeded running count before any manager lands...
    assert "Searching [" in output
    assert "0/4 managers" in output
    # ...and fills to its full length as they land.
    assert "4/4 managers" in output
    # ...leaves a ✓ trail line naming every manager as it completes (no errors)...
    assert all(f"m{i}" in output for i in range(4))
    assert OK_GLYPH in output
    # ...then settles on the persistent past-tense finisher once all have.
    assert "Searched 4 managers" in output


def test_failure_trail_marks_errored_managers(monkeypatch):
    """A manager whose result carries errors gets a ✘ trail line; others get ✓."""
    monkeypatch.setattr(meta_package_manager.dispatch, "SPINNER_DELAY", 0.0)
    tty = TTYStringIO()
    monkeypatch.setattr("sys.stderr", tty)

    ctx = FakeContext(jobs=4)
    managers = [StubManager(f"m{i}", progress=True) for i in range(4)]

    def work(manager):
        time.sleep(0.1)  # Outlast the zeroed delay so the bar draws a frame.
        # A non-empty "errors" list marks a manager as failed in the trail.
        errors = ["boom"] if manager.id == "m2" else []
        return manager.id, {"errors": errors}

    collect_from_managers(
        "Searching",
        "Searched",
        managers,  # ty: ignore[invalid-argument-type]
        work,
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    output = tty.getvalue()
    assert KO_GLYPH in output  # The failure glyph, for m2.
    assert OK_GLYPH in output  # The success glyph, for the other managers.


@pytest.mark.parametrize(
    ("item", "detail", "expected"),
    (
        (None, None, "brew.sync"),
        (None, "cache", "brew.sync (cache)"),
        ("jq", None, "brew.sync: jq"),
        ("jq", "not found", "brew.sync: jq (not found)"),
    ),
)
def test_trail_outcome_text(monkeypatch, item, detail, expected):
    """Subject, then the package for a package-keyed line, then a detail."""
    for envvar in COLOR_ENVVARS:
        monkeypatch.delenv(envvar, raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    outcome = TrailOutcome("brew", "sync", True, item, detail)
    assert str(outcome) == expected
    assert str(dataclasses.replace(outcome, seconds=2.25)) == f"{expected} (2.2s)"


def test_trail_detail_composes_on_the_subject(monkeypatch):
    """A `detail` renders as a parenthesized suffix, never in the subject's place.

    `cleanup` passes its categories and `upgrade --all` the cooldown that held a
    manager. Both used to replace the line's whole text, so those lines named
    the bare manager while every other trail line named `manager.operation`.
    """
    monkeypatch.setattr(meta_package_manager.dispatch, "SPINNER_DELAY", 0.0)
    tty = TTYStringIO()
    monkeypatch.setattr("sys.stderr", tty)

    ctx = FakeContext(jobs=4)
    managers = [StubManager(f"m{i}", progress=True) for i in range(2)]
    for manager in managers:
        manager._active_operation = "cleanup"

    def work(manager):
        time.sleep(0.1)  # Outlast the zeroed delay so the bar draws a frame.
        return manager.id, {"detail": "cache"} if manager.id == "m0" else {}

    collect_from_managers(
        "Cleaning up",
        "Cleaned",
        managers,  # ty: ignore[invalid-argument-type]
        work,
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    output = strip_ansi(tty.getvalue())
    # Every line closes on its duration, the detail sitting before it when present.
    assert re.search(rf"{OK_GLYPH} m0\.cleanup \(cache\) \(\d+\.\ds\)", output)
    assert re.search(rf"{OK_GLYPH} m1\.cleanup \(\d+\.\ds\)", output)


def test_trail_includes_managers_that_finish_before_the_indicator_shows(monkeypatch):
    """Managers that complete within the show delay still get a trail line.

    Regression: the per-manager echo was gated on the live `shown` state, so a
    manager that finished before the indicator first drew was dropped from the
    trail (a 6-manager batch where the quick ones beat the 1s delay showed only
    the 3 slow ones, above a "Checked 6 managers" finisher). Outcomes are now
    buffered and flushed once the indicator appears, so the ledger stays complete.
    """
    # A show delay the fast managers beat but the slow ones outlast (so the bar
    # still draws and the trail surfaces at all).
    monkeypatch.setattr(meta_package_manager.dispatch, "SPINNER_DELAY", 0.2)
    tty = TTYStringIO()
    monkeypatch.setattr("sys.stderr", tty)

    ctx = FakeContext(jobs=6)
    managers = [StubManager(f"m{i}", progress=True) for i in range(6)]

    def work(manager):
        # m0, m1, m2 finish before the show delay; m3, m4, m5 finish after it.
        time.sleep(0.03 if int(manager.id[1:]) < 3 else 0.4)
        return manager.id, {}

    collect_from_managers(
        "Checking",
        "Checked",
        managers,  # ty: ignore[invalid-argument-type]
        work,
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    output = tty.getvalue()
    # Every manager — fast and slow alike — appears, not just the slow three.
    assert all(f"m{i}" in output for i in range(6))
    assert "Checked 6 managers" in output


# ---------------------------------------------------------------------------
# Per-package fan-out: collect_per_package (and the dispatch engine beneath it).
# It takes flat (manager, task) pairs and groups them into per-manager lanes.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("jobs", "verbosity", "manager_count"),
    (
        (1, "INFO", 4),  # --jobs 1 forces sequential.
        (4, "DEBUG", 4),  # DEBUG forces sequential for readable logs.
        (4, "INFO", 1),  # A single manager has nothing to parallelize.
    ),
)
def test_per_package_runs_sequentially_in_main_thread(jobs, verbosity, manager_count):
    ctx = FakeContext(jobs=jobs, verbosity=verbosity)
    threads: list = []
    lock = threading.Lock()

    def make_task(manager_id):
        def task():
            with lock:
                threads.append(threading.current_thread())
            return TrailOutcome(manager_id, "remove", True)

        return task

    tasks = [(StubManager(f"m{i}"), make_task(f"m{i}")) for i in range(manager_count)]
    collect_per_package("Doing", "Done", tasks, ctx=ctx)  # ty: ignore[invalid-argument-type]
    assert threads, "no task was called"
    assert all(thread is threading.main_thread() for thread in threads)


def test_per_package_runs_concurrently_off_the_main_thread():
    ctx = FakeContext(jobs=4)
    threads: list = []
    lock = threading.Lock()

    def make_task(manager_id):
        def task():
            with lock:
                threads.append(threading.current_thread())
            return TrailOutcome(manager_id, "remove", True)

        return task

    tasks = [(StubManager(f"m{i}"), make_task(f"m{i}")) for i in range(4)]
    collect_per_package("Doing", "Done", tasks, ctx=ctx)  # ty: ignore[invalid-argument-type]
    assert len(threads) == 4
    assert all(thread is not threading.main_thread() for thread in threads)


def test_per_package_tasks_of_one_manager_share_a_thread():
    """A manager's own tasks run serially on one worker, never overlapping.

    The core safety invariant: a package manager cannot run two of its own
    invocations at once, so each lane's tasks stay on a single thread. Repeating the
    same manager instance across pairs groups its tasks into one lane.
    """
    ctx = FakeContext(jobs=4)
    threads_by_manager: dict = {}
    lock = threading.Lock()

    def make_task(manager_id):
        def task():
            time.sleep(0.01)
            with lock:
                threads_by_manager.setdefault(manager_id, []).append(
                    threading.current_thread()
                )
            return TrailOutcome(manager_id, "remove", True)

        return task

    managers = [StubManager(f"m{i}") for i in range(4)]
    tasks = [(manager, make_task(manager.id)) for manager in managers for _ in range(3)]
    collect_per_package("Doing", "Done", tasks, ctx=ctx)  # ty: ignore[invalid-argument-type]
    assert set(threads_by_manager) == {f"m{i}" for i in range(4)}
    for manager_id, threads in threads_by_manager.items():
        assert len(threads) == 3, manager_id
        assert len(set(threads)) == 1, f"{manager_id} tasks split across threads"


def test_per_package_empty_is_a_noop():
    ctx = FakeContext(jobs=4)
    # No tasks: returns without dispatching anything (and raises nothing).
    collect_per_package("Doing", "Done", [], ctx=ctx)  # ty: ignore[invalid-argument-type]


def test_per_package_finisher_when_progress_bar_shown(monkeypatch):
    """A slow concurrent batch shows the running count, a ✓ trail and a finisher."""
    monkeypatch.setattr(meta_package_manager.dispatch, "SPINNER_DELAY", 0.0)
    tty = TTYStringIO()
    monkeypatch.setattr("sys.stderr", tty)

    ctx = FakeContext(jobs=4)

    def make_task(manager_id, k):
        def task():
            time.sleep(0.1)  # Outlast the zeroed delay so the bar draws a frame.
            return TrailOutcome(manager_id, "remove", True, f"pkg{k}")

        return task

    managers = [StubManager(f"m{i}", progress=True) for i in range(3)]
    tasks = [(m, make_task(m.id, k)) for m in managers for k in range(2)]
    collect_per_package("Removing", "Removed", tasks, ctx=ctx)  # ty: ignore[invalid-argument-type]
    output = _squeeze(tty.getvalue())
    assert "Removing [" in output
    assert "0/6 packages" in output  # 3 managers × 2 packages.
    assert OK_GLYPH in output
    assert "Removed 6/6 packages" in output


def test_per_package_failure_trail_marks_failed_tasks(monkeypatch):
    """A failed task gets a ✘ line; the finisher reports the success count."""
    monkeypatch.setattr(meta_package_manager.dispatch, "SPINNER_DELAY", 0.0)
    tty = TTYStringIO()
    monkeypatch.setattr("sys.stderr", tty)

    ctx = FakeContext(jobs=4)

    def make_task(manager_id, ok):
        def task():
            time.sleep(0.1)
            return TrailOutcome(manager_id, "remove", ok)

        return task

    managers = [StubManager(f"m{i}", progress=True) for i in range(3)]
    # m1's single task fails; the other two succeed.
    tasks = [(m, make_task(m.id, m.id != "m1")) for m in managers]
    collect_per_package("Removing", "Removed", tasks, ctx=ctx)  # ty: ignore[invalid-argument-type]
    output = tty.getvalue()
    assert KO_GLYPH in output  # m1.
    assert OK_GLYPH in output  # m0 and m2.
    assert "Removed 2/3 packages" in output


def test_per_package_finisher_survives_off_terminal(capsys):
    """Off a terminal the finisher still prints: the record must reach a log.

    The animated aggregate indicator cannot draw on a pipe, so the plain lines
    take over. That is the whole point of the split, and it is why a CI log or
    a redirected run keeps an account of what happened.
    """
    ctx = FakeContext(jobs=4)
    managers = [StubManager(f"m{i}", progress=True) for i in range(4)]
    tasks = [(m, lambda mid=m.id: TrailOutcome(mid, "remove", True)) for m in managers]
    collect_per_package("Removing", "Removed", tasks, ctx=ctx)  # ty: ignore[invalid-argument-type]
    assert "Removed" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Lock-family serialization: SHARED_LOCK_FAMILIES members collapse into one lane,
# so they never run concurrently and share a command cache (merge_into_lock_lanes
# and CLIExecutor.run_cache). "brew" and "cask" are one such family.
# ---------------------------------------------------------------------------


def _thread_recorder(barrier, rendezvous_ids):
    """Build a `(work, threads_by_id)` pair recording each manager's thread.

    The managers named in `rendezvous_ids` meet on `barrier` before recording:
    their lanes are then provably in flight at the same time, which is what
    pins them to distinct threads. Sleep-based overlap was racy here: a lane
    finishing before another starts lets the pool reuse its thread, as seen on
    free-threaded builds. A family lane may only contribute *one* manager to
    the rendezvous, its members being serialized on that single lane.
    """
    threads_by_id: dict = {}
    lock = threading.Lock()

    def work(manager):
        if manager.id in rendezvous_ids:
            barrier.wait()
        with lock:
            threads_by_id.setdefault(manager.id, []).append(threading.current_thread())
        return manager.id, {}

    return work, threads_by_id


def test_lock_family_members_share_one_lane_when_mutating():
    """brew and cask (one family) run on a single worker; an outsider gets its own."""
    ctx = FakeContext(jobs=4)
    managers = [StubManager("brew"), StubManager("cask"), StubManager("gem")]
    # brew (family lane) and gem (own lane) must overlap; cask serializes
    # behind brew on the family lane and stays out of the rendezvous.
    work, threads_by_id = _thread_recorder(
        threading.Barrier(2, timeout=5), {"brew", "gem"}
    )
    collect_from_managers(
        "Syncing",
        "Synced",
        managers,  # ty: ignore[invalid-argument-type]
        work,
        report_state=True,
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    # Each manager still ran exactly once.
    assert {mid: len(threads) for mid, threads in threads_by_id.items()} == {
        "brew": 1,
        "cask": 1,
        "gem": 1,
    }
    # brew and cask shared a worker (same lane); gem ran on a different one.
    assert threads_by_id["brew"] == threads_by_id["cask"]
    assert threads_by_id["gem"] != threads_by_id["brew"]


def test_lock_family_not_serialized_for_reads():
    """Reads take no backend lock, so family members keep separate lanes and threads."""
    ctx = FakeContext(jobs=4)
    managers = [StubManager("brew"), StubManager("cask"), StubManager("gem")]
    threads_by_id: dict = {}
    lock = threading.Lock()
    # The barrier releases only once all three reads are in flight, which both proves
    # the lanes run concurrently and pins each to a distinct thread. The sleep-based
    # overlap of _thread_recorder is racy here: a lane finishing before the last
    # submit lets the pool reuse its thread, as seen on free-threaded builds.
    barrier = threading.Barrier(3, timeout=5)

    def work(manager):
        barrier.wait()
        with lock:
            threads_by_id.setdefault(manager.id, []).append(threading.current_thread())
        return manager.id, {}

    # report_state defaults to False: the read path keeps one lane per manager.
    collect_from_managers(
        "Listing",
        "Listed",
        managers,  # ty: ignore[invalid-argument-type]
        work,
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    threads = [recorded[0] for recorded in threads_by_id.values()]
    assert len(set(threads)) == 3


def test_lock_family_members_share_one_lane_in_collect_per_package():
    """A family's tasks serialize across its managers in the per-package fan-out too."""
    ctx = FakeContext(jobs=4)
    threads_by_id: dict = {}
    lock = threading.Lock()
    # Same rendezvous as _thread_recorder: brew's and gem's lanes must be in
    # flight together, pinning them to distinct threads, while cask serializes
    # behind brew on the family lane and stays out of the barrier.
    barrier = threading.Barrier(2, timeout=5)

    def make_task(manager_id, rendezvous=False):
        def task():
            if rendezvous:
                barrier.wait()
            with lock:
                threads_by_id.setdefault(manager_id, []).append(
                    threading.current_thread()
                )
            return TrailOutcome(manager_id, "remove", True)

        return task

    tasks = [
        (StubManager("brew"), make_task("brew", rendezvous=True)),
        (StubManager("cask"), make_task("cask")),
        (StubManager("gem"), make_task("gem", rendezvous=True)),
    ]
    collect_per_package("Removing", "Removed", tasks, ctx=ctx)  # ty: ignore[invalid-argument-type]
    assert threads_by_id["brew"] == threads_by_id["cask"]
    assert threads_by_id["gem"] != threads_by_id["brew"]


def test_lock_family_lane_shares_a_run_cache():
    """A multi-manager family lane injects one shared run_cache, cleared afterwards."""
    ctx = FakeContext(jobs=4)
    brew, cask, gem = StubManager("brew"), StubManager("cask"), StubManager("gem")
    seen_caches: dict = {}

    def work(manager):
        seen_caches[manager.id] = manager.run_cache
        return manager.id, {}

    collect_from_managers(
        "Syncing",
        "Synced",
        [brew, cask, gem],  # ty: ignore[invalid-argument-type]
        work,
        report_state=True,
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )
    # brew and cask saw the very same cache; the solo gem lane saw none.
    assert seen_caches["brew"] is seen_caches["cask"]
    assert seen_caches["brew"] is not None
    assert seen_caches["gem"] is None
    # The cache is torn down once the lane completes.
    assert brew.run_cache is None
    assert cask.run_cache is None


# ---------------------------------------------------------------------------
# Folder lanes: managers whose package folders nest share one lane, so neither one
# changes what the other lists between the two readings of its change report.
# ---------------------------------------------------------------------------


def _stub_in(manager_id, *folders):
    """A stub manager whose packages sit in `folders`."""
    stub = StubManager(manager_id)
    stub.package_folders = tuple(Path(folder) for folder in folders)
    return stub


def _lane_ids(managers):
    """The IDs of each lane that `merge_into_lock_lanes` builds, one task each."""
    pairs = [
        (manager, lambda mid=manager.id: TrailOutcome(mid, "sync", True))
        for manager in managers
    ]
    return [
        tuple(manager.id for manager in lane_managers)
        for lane_managers, _tasks in merge_into_lock_lanes(pairs)  # ty: ignore[invalid-argument-type]
    ]


@pytest.mark.parametrize(
    ("folders", "lanes"),
    (
        pytest.param(
            ("/usr/lib/python3.14/site-packages",),
            [("dnf5", "pip"), ("gem",)],
            id="distribution-python",
        ),
        pytest.param(
            ("/usr/local/lib/python3.14/site-packages",),
            [("dnf5",), ("pip",), ("gem",)],
            id="usr-local",
        ),
        pytest.param(
            ("/home/user/venv/lib/python3.14/site-packages",),
            [("dnf5",), ("pip",), ("gem",)],
            id="virtual-environment",
        ),
        pytest.param((), [("dnf5",), ("pip",), ("gem",)], id="no-folder"),
    ),
)
def test_package_folders_join_the_lane_of_a_family(folders, lanes):
    """A manager whose folders sit in those of a family runs on the family's lane."""
    managers = (StubManager("dnf5"), _stub_in("pip", *folders), StubManager("gem"))
    assert _lane_ids(managers) == lanes


def test_nested_folders_chain_lanes_in_first_seen_order():
    """Nesting merges lanes transitively, and the merged lane keeps the task order."""
    tree, other = _stub_in("tree", "/srv/tree"), _stub_in("other", "/srv/other")
    both = _stub_in("both", "/srv/tree/inner", "/srv/other/inner")
    alone = _stub_in("alone", "/srv/alone")
    order: list[str] = []

    def task(label):
        return lambda: order.append(label) or TrailOutcome(label, "sync", True)

    pairs = [
        (tree, task("tree-1")),
        (alone, task("alone-1")),
        (other, task("other-1")),
        (both, task("both-1")),
        (tree, task("tree-2")),
    ]
    lanes = merge_into_lock_lanes(pairs)
    assert [tuple(m.id for m in managers) for managers, _ in lanes] == [
        ("tree", "other", "both"),
        ("alone",),
    ]
    for _managers, tasks in lanes:
        for lane_task in tasks:
            lane_task()
    assert order == ["tree-1", "other-1", "both-1", "tree-2", "alone-1"]


def test_pkcon_shares_the_lane_of_its_backend():
    """`pkcon` drives the native backend, so it waits for the manager of that backend."""
    managers = (pool["pkcon"], StubManager("zypper"), StubManager("gem"))
    assert _lane_ids(managers) == [("pkcon", "zypper"), ("gem",)]


@pytest.mark.parametrize(
    "manager_id",
    sorted(
        mid
        for mid, manager in pool.items()
        if manager.fixed_package_folders == DISTRIBUTION_FOLDERS
    ),
)
def test_distribution_managers_wait_for_the_system_python(manager_id):
    """Each manager declaring the distribution's folders waits for a system `pip`."""
    system_pip = _stub_in("pip", "/usr/lib/python3.14/site-packages")
    assert _lane_ids((pool[manager_id], system_pip)) == [(manager_id, "pip")]


def test_equal_folders_share_one_lane():
    """Two managers on one environment, like `pip` and `uv` on one venv, share a lane."""
    venv = "/home/user/venv/lib/python3.14/site-packages"
    assert _lane_ids((_stub_in("pip", venv), _stub_in("uv", venv))) == [("pip", "uv")]


def test_one_group_reads_no_folders():
    """A batch of one group has nothing to compare, so it probes no folder."""

    class Unprobed(StubManager):
        @property
        def package_folders(self):  # ty: ignore[incompatible-property-override]
            raise AssertionError("folders read for a single group")

    assert _lane_ids((Unprobed("dnf5"), Unprobed("yum"))) == [("dnf5", "yum")]


@pytest.mark.parametrize("family", SHARED_LOCK_FAMILIES, ids=lambda f: f.backend)
def test_family_folders_are_absolute(family):
    """A relative folder would nest with nothing, and silently schedule nothing."""
    assert all(folder.startswith("/") for folder in family.package_folders)


def test_distribution_folders_leave_usr_local_out():
    """`/usr/local` belongs to the site, not to the distribution."""
    usr_local = Path("/usr/local")
    for folder in map(Path, DISTRIBUTION_FOLDERS):
        assert not folder.is_relative_to(usr_local)
        assert not usr_local.is_relative_to(folder)


@pytest.mark.parametrize(
    ("operation", "escalates_in", "warm", "resets", "held_back"),
    (
        pytest.param(
            "upgrade_all",
            ALL_OPERATIONS,
            False,
            False,
            True,
            id="prompting-operation-is-held-back",
        ),
        pytest.param(
            "sync",
            ALL_OPERATIONS,
            False,
            False,
            True,
            id="sync-of-a-tool-that-escalates-there",
        ),
        pytest.param(
            "sync",
            frozenset({"install", "remove", "upgrade", "upgrade_all"}),
            False,
            False,
            False,
            id="non-prompting-operation-stays-concurrent",
        ),
        pytest.param(
            "upgrade_all",
            ALL_OPERATIONS,
            True,
            False,
            False,
            id="warm-cache-serves-the-escalation",
        ),
        pytest.param(
            "upgrade_all",
            ALL_OPERATIONS,
            True,
            True,
            True,
            id="tool-drops-the-warm-cache",
        ),
    ),
)
def test_internal_escalator_runs_in_a_sequential_tail(
    monkeypatch, operation, escalates_in, warm, resets, held_back
):
    """A manager escalating internally runs once the concurrent batch is done.

    Its hidden `sudo` prompt then lands on a terminal nothing else writes to.

    The tail runs at `jobs=1`, which `run_lanes` executes inline, so the held-back
    manager is the one that ran on the calling thread. An operation in which the
    tool never escalates keeps every manager in the concurrent phase, on a pool
    worker. So does a warm credential cache, unless the tool drops it before its
    own `sudo`.
    """
    assert not _SUDO_CACHE_WARM.is_set()
    monkeypatch.setattr("sys.stderr", TTYStringIO())

    ctx = FakeContext(jobs=4)
    managers = [
        StubManager(
            "cask",
            internal_sudo=True,
            resets_sudo_timestamp=resets,
            internal_sudo_operations=escalates_in,
        ),
        StubManager("gem"),
        StubManager("pip"),
    ]
    threads: dict = {}
    lock = threading.Lock()

    def work(manager):
        with lock:
            threads[manager.id] = threading.current_thread()
        return manager.id, {}

    if warm:
        _SUDO_CACHE_WARM.set()
    try:
        collect_from_managers(
            "Upgrading",
            "Upgraded",
            managers,  # ty: ignore[invalid-argument-type]
            work,
            report_state=True,
            operation=operation,
            ctx=ctx,  # ty: ignore[invalid-argument-type]
        )
    finally:
        _SUDO_CACHE_WARM.clear()

    assert set(threads) == {"cask", "gem", "pip"}
    assert (threads["cask"] is threading.current_thread()) is held_back
    # The managers that cannot prompt stay concurrent either way.
    assert threads["gem"] is not threading.current_thread()
    assert threads["pip"] is not threading.current_thread()


def test_sequential_tail_reports_one_batch_wide_finisher(monkeypatch):
    """Two phases, one finisher: the tail closes the batch with the whole tally.

    A held-back manager then never reads as a second run of its own.
    """
    assert not _SUDO_CACHE_WARM.is_set()
    monkeypatch.setattr(meta_package_manager.dispatch, "SPINNER_DELAY", 0.0)
    tty = TTYStringIO()
    monkeypatch.setattr("sys.stderr", tty)

    ctx = FakeContext(jobs=4)
    managers = [
        StubManager("cask", progress=True, internal_sudo=True),
        StubManager("gem", progress=True),
        StubManager("pip", progress=True),
    ]

    def work(manager):
        return manager.id, {}

    collect_from_managers(
        "Upgrading",
        "Upgraded",
        managers,  # ty: ignore[invalid-argument-type]
        work,
        report_state=True,
        operation="upgrade_all",
        ctx=ctx,  # ty: ignore[invalid-argument-type]
    )

    output = _squeeze(tty.getvalue())
    assert output.count("Upgraded") == 1
    assert "Upgraded 3/3 managers" in output
    # The held-back manager still leaves its own outcome line.
    assert "cask" in output


def test_outcome_events_count_the_whole_batch(monkeypatch, progress_events):
    """Each outcome prints its event, and the count goes on into the second phase."""
    assert not _SUDO_CACHE_WARM.is_set()
    tty = TTYStringIO()
    monkeypatch.setattr("sys.stderr", tty)
    managers = [
        StubManager("cask", internal_sudo=True),
        StubManager("gem"),
        StubManager("pip"),
    ]
    for manager in managers:
        manager._active_operation = "upgrade_all"
    results = {
        "cask": {},
        "gem": {"errors": ["boom"]},
        "pip": {"skipped": True, "detail": "cooldown"},
    }

    collect_from_managers(
        "Upgrading",
        "Upgraded",
        managers,  # ty: ignore[invalid-argument-type]
        lambda manager: (manager.id, results[manager.id]),
        report_state=True,
        operation="upgrade_all",
        ctx=FakeContext(jobs=4),  # ty: ignore[invalid-argument-type]
    )

    events = progress_events(tty.getvalue())
    assert [(event["done"], event["total"]) for event in events] == [
        (1, 3),
        (2, 3),
        (3, 3),
    ]
    assert events[-1]["manager"] == "cask"
    assert {
        event["manager"]: (event["status"], event["detail"]) for event in events
    } == {
        "cask": ("ok", None),
        "gem": ("failed", None),
        "pip": ("skipped", "cooldown"),
    }
    for event in events:
        assert event["event"] == "outcome"
        assert event["operation"] == "upgrade_all"
        assert event["package"] is None
        assert event["seconds"] >= 0


# ---------------------------------------------------------------------------
# OperationTrail: the sequential ✓/✘ ledger (drives install's priority search
# and every sequential fallback).
# ---------------------------------------------------------------------------


def test_operation_trail_echoes_marks_and_finisher_on_tty(monkeypatch):
    """On a TTY the ledger echoes a ✓/✘ line per mark, plus a finisher.

    The finisher carries an elapsed time only under `--time`: upstream gates it
    on `OperationTrail`'s `timer` argument, which mpm leaves at its `None`
    default so the flag decides. It used to clock unconditionally.
    """
    tty = TTYStringIO()
    monkeypatch.setattr("sys.stderr", tty)
    trail = OperationTrail([StubManager("brew", progress=True)])  # ty: ignore[invalid-argument-type]
    trail.mark(True, "brew.install: foo")
    trail.mark(False, "bar failed with brew")
    trail.finish(False, "Installed 1/2 packages")
    output = tty.getvalue()
    assert "brew.install: foo" in output
    assert "bar failed with brew" in output
    assert OK_GLYPH in output
    assert KO_GLYPH in output
    assert "Installed 1/2 packages" in output


def test_operation_trail_silent_without_progress(capsys):
    """Progress off is the one thing that silences the ledger.

    The control for the two tests around it: they assert the lines survive a
    pipe, and this pins what still suppresses them. It guards the `visible`
    argument the trail is built with, which is not interchangeable with `live`:
    the latter only moves the aggregate indicator, and where that cannot draw
    each outcome line prints instead, so gating on it would silence nothing.
    """
    trail = OperationTrail([StubManager("brew", progress=False)])  # ty: ignore[invalid-argument-type]
    trail.mark(True, "brew.install: foo")
    trail.finish(True, "Installed 1/1 packages")
    assert capsys.readouterr().err == ""


def test_operation_trail_echoes_off_terminal(capsys):
    """Off a terminal the sequential ledger prints rather than staying silent.

    Its lines only ever append, so they survive a pipe where an animation
    redrawing in place could not. Progress off is what silences them, through
    `visible`, not the absence of a terminal.
    """
    trail = OperationTrail([StubManager("brew", progress=True)])  # ty: ignore[invalid-argument-type]
    trail.mark(True, "brew.install: foo")
    trail.finish(True, "Installed 1/1 packages")
    output = capsys.readouterr().err
    assert "brew.install: foo" in output
    assert "Installed 1/1 packages" in output
