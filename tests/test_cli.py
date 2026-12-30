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

"""Common tests for all CLI basic features and templates for subcommands.

A test class earns its place here by sharing tests, never by grouping them.
The module keeps two template classes, {class}`CLITableTests` and
{class}`CLIQueryTests`. Each one gives its subclasses a battery of inherited
behavior tests, for the price of a `subcmd` fixture and a little per-command
data. All other tests are functions: a module inheriting no template writes
module-level tests, the file being the grouping. Shared assertion logic is a
module-level helper ({func}`check_packages_payload`,
{func}`check_filtered_ids`), and the parametrize data of a command stays in the
file of that command. A subcommand with no specific behavior needs no
`test_cli_*.py` file.

The two templates stay classes by decision. A command×behavior parametrize was
assessed and rejected: it pulls the specifics of each command out of its own
file, into one central cross-product that is harder to read and to extend.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
import re
import signal
import subprocess
import sys
from functools import partial
from pathlib import Path
from textwrap import dedent
from types import SimpleNamespace

import pytest
from click_extra import (
    SERIALIZATION_FORMATS,
    TableFormat,
    get_current_theme,
    strip_ansi,
)
from extra_platforms import current_platform, is_any_windows

from meta_package_manager import __version__, bar_plugin
from meta_package_manager.capabilities import Operations, implements
from meta_package_manager.cli import (
    APP_AGENT_NOTE,
    APP_URL,
    BAR_PLUGIN_DEPRECATION,
    UNMAINTAINED_MARKER,
    XKCD_MANAGER_ORDER,
    _debug_rerun_command,
    app_suggestion_applies,
)
from meta_package_manager.execution import CLIError
from meta_package_manager.package import Package
from meta_package_manager.pool import ManagerPool, pool
from meta_package_manager.specifier import Specifier
from meta_package_manager.sudo import UNANSWERED_PROMPT_DETAIL

from .conftest import default_manager_ids
from .fake_manager import ChangingFakeManager, FakeManager

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Iterator

TEST_CONF_FILE = """\
# Comment

top_level_param = "to_ignore"

[mpm]
verbosity = "DEBUG"
blahblah = 234
manager = ["uv", "npm", "gem"]

[garbage]

[mpm.search]
exact = true
dummy_parameter = 3
"""


def check_manager_selection(
    result,
    selected: Iterable[str] = pool.default_manager_ids,
    reference_set: Collection[str] = pool.default_manager_ids,
    strict_selection_match: bool = True,
    *,
    signals: Callable[[str, str, str], Iterator[bool]],
):
    """Check that user-selected managers are found in CLI's output.

    To establish that `mpm` CLI is properly selecting managers, we search for
    signals in CLI logs, by matching regular expressions against `<stdout>` and
    `<stderr>`. This strategy close the gap of testing internal code testing and
    end user experience.

    `signals` is the per-subcommand strategy answering *"did this manager show
    up?"*, taking `(manager_id, stdout, stderr)` and yielding booleans roughly
    sorted from most specific to more forgiving. Each test module defines its
    own and binds it here once, conventionally as
    ``check_selection = partial(check_manager_selection, signals=...)``, so the
    call sites read as assertions rather than as plumbing.

    `strict_selection_match` check that all selected managers are properly
    reported in CLI output and none are missing.

    ```{caution}

    At this stage of the CLI execution, the order in which the managers are
    reported doesn't matter because:

    - `<stdout>` and `<stderr>` gets mangled
    - [paging is async](https://github.com/kdeldycke/meta-package-manager/issues/528)
    - we may introduce [parallel execution of managers in the future](https://github.com/kdeldycke/meta-package-manager/issues/529)

    This explain the use of `set()` everywhere in this method.
    ```
    """
    found_managers = set()
    skipped_managers = set()

    # Strip colors to simplify checks.
    stdout = strip_ansi(result.stdout)
    stderr = strip_ansi(result.stderr)

    for mid in reference_set:
        signals_eval = signals(mid, stdout, stderr)
        if True in signals_eval:
            found_managers.add(mid)
        else:
            skipped_managers.add(mid)

    # Check consistency of reported findings.
    assert len(found_managers) + len(skipped_managers) == len(reference_set)
    assert found_managers.union(skipped_managers) == set(reference_set)

    # Compare managers reported by the CLI and those expected.
    if strict_selection_match:
        assert found_managers == set(selected)
    # Partial reporting of found manager is allowed in certain cases like install
    # command, which is only picking one manager among the user's selection.
    else:
        assert set(found_managers).issubset(selected)


def assert_no_manager_selected(result) -> None:
    """Assert the run stopped on the `No manager selected.` exit-`2` guard.

    Shared by every subcommand test that deselects all managers (or selects
    only managers lacking the operation) and expects the run to refuse to
    proceed.
    """
    assert result.exit_code == 2
    assert not result.stdout
    assert "critical: No manager selected.\n" in result.stderr


def report_rows(stdout: str) -> dict[str, str]:
    """Map each package ID of a change report table to its row.

    Whitespace runs collapse to one space: a terminal that paints a glyph wider
    than it advances gets one more space after it.
    """
    return {
        line.split()[1]: " ".join(line.split())
        for line in strip_ansi(stdout).splitlines()
        if "fake-pkg-" in line
    }


def check_report(stdout: str, expected: dict[str, tuple[str, ...]]) -> None:
    """Assert the change report holds exactly the `expected` rows.

    Each row carries its words.
    """
    rows = report_rows(stdout)
    assert set(rows) == set(expected)
    for package_id, words in expected.items():
        assert all(word in rows[package_id] for word in words), rows[package_id]


def check_filtered_ids(result, expected_ids: set[str]) -> None:
    """Assert the serialized payload reports exactly `expected_ids`."""
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    package_ids = {pkg["id"] for info in data.values() for pkg in info["packages"]}
    assert package_ids == expected_ids


# CLI behavior shared by all subcommands is exercised once, on a single
# non-destructive subcommand (like `mpm installed` or `mpm managers`): the
# selection logic and code path is the same for all of them, so repeating the
# test per subcommand would only slow the suite down.


def test_executable_module():
    """Try running the CLI as a Python module.

    Use the current Python executable so we don't have to worry about missing
    dependencies.

    `<stderr>` holds what `extra-platforms` prints by itself on this host, and
    nothing more. That is nothing, except on a Linux distribution that
    `extra-platforms` does not recognize: each run then prints a request to
    report it.
    """
    process = subprocess.run(
        (sys.executable, "-m", "meta_package_manager", "--version"),
        capture_output=True,
        encoding="UTF-8",
        check=False,
    )
    detection = subprocess.run(
        (
            sys.executable,
            "-c",
            "import extra_platforms; extra_platforms.current_platform()",
        ),
        capture_output=True,
        encoding="UTF-8",
        check=False,
    )
    assert process.returncode == 0
    assert process.stderr == detection.stderr
    # click_extra appends `+<git_short_hash>` to `.dev` versions at
    # runtime, so accept the optional local version identifier suffix.
    # Newer versions of click_extra also append a Python version/platform
    # line, so match that optional trailing line too.
    assert re.fullmatch(
        # click-extra 8.0's --color defaults to the tri-state `auto`, which
        # strips ANSI codes for non-interactive output. subprocess.run captures
        # via pipes (non-TTY), so the version screen comes through uncolored.
        rf"mpm, version {re.escape(__version__)}(\+[0-9a-f]+)?\n"
        rf"(Python [^\n]+\n)?",
        process.stdout,
    )


@pytest.mark.parametrize(
    ("argv", "restrict_to", "expected"),
    (
        (
            ("mpm", "--apt", "upgrade", "papers"),
            None,
            "mpm --verbosity DEBUG --apt upgrade papers",
        ),
        # An explicit verbosity is dropped, not duplicated: Click keeps the last
        # value of a repeated option, which sits after the one we insert.
        (
            ("mpm", "--verbosity", "WARNING", "upgrade", "--all"),
            None,
            "mpm --verbosity DEBUG upgrade --all",
        ),
        (("mpm", "--verbosity=INFO", "sync"), None, "mpm --verbosity DEBUG sync"),
        # Copy-pasteable: an argument needing quotes keeps them.
        (
            ("mpm", "install", "my package"),
            None,
            "mpm --verbosity DEBUG install 'my package'",
        ),
        # A narrowed re-run targets the managers that reported errors.
        (
            ("mpm", "upgrade", "claude-code"),
            ("pip", "pnpm"),
            "mpm --pip --pnpm --verbosity DEBUG upgrade claude-code",
        ),
        # A selector already in the argv is not duplicated.
        (
            ("mpm", "--pip", "upgrade", "claude-code"),
            ("pip", "pnpm"),
            "mpm --pnpm --verbosity DEBUG --pip upgrade claude-code",
        ),
    ),
)
def test_debug_rerun_command(monkeypatch, argv, restrict_to, expected):
    """The re-run hint of the error summary reproduces the current invocation."""
    ctx = SimpleNamespace(find_root=lambda: SimpleNamespace(info_name="mpm"))
    monkeypatch.setattr(sys, "argv", list(argv))
    assert _debug_rerun_command(ctx, restrict_to) == expected  # ty: ignore[invalid-argument-type]


def test_timeout(invoke, slow_fake_pool):
    """Check that timeout is handled gracefully: command exits 0 and logs a warning."""
    result = invoke("--timeout", "1", "outdated")
    assert result.exit_code == 0
    assert result.exception is None
    assert "Timed out after 1s." in result.stderr


@pytest.mark.parametrize(
    ("command", "method", "detail", "expected"),
    (
        pytest.param(
            "sync",
            "sync",
            UNANSWERED_PROMPT_DETAIL,
            "sync (no password)",
            id="sync-known-cause",
        ),
        pytest.param("sync", "sync", None, "sync", id="sync-plain-failure"),
        pytest.param(
            "cleanup",
            "cleanup_cache",
            UNANSWERED_PROMPT_DETAIL,
            "cleanup (cache, no password)",
            id="cleanup-known-cause",
        ),
        pytest.param(
            "cleanup",
            "cleanup_cache",
            None,
            "cleanup (cache)",
            id="cleanup-plain-failure",
        ),
    ),
)
def test_failed_maintenance_names_its_cause_on_the_trail(
    invoke, fake_pool, monkeypatch, command, method, detail, expected
):
    """The `✘` line of a failed `sync` or `cleanup` closes on its cause.

    The cause comes from its error, after the details of the command. A failure with no
    known cause keeps those details alone.
    """

    def failing(manager):
        # Recorded and not raised, as the failure gate of `run()` does for a
        # maintenance operation.
        manager.cli_errors.append(CLIError(None, "", "Timed out after 500s.", detail))

    monkeypatch.setattr(FakeManager, method, failing)
    result = invoke(command)
    stderr = strip_ansi(result.stderr)
    assert f"✘ {fake_pool.id}.{expected} " in stderr
    assert (UNANSWERED_PROMPT_DETAIL in stderr) is bool(detail)


@pytest.mark.parametrize(
    ("flag", "exit_code"), ((None, 1), ("--zero-exit", 0), ("-0", 0))
)
@pytest.mark.parametrize(
    ("command", "method"), (("sync", "sync"), ("cleanup", "cleanup_cache"))
)
def test_failed_maintenance_gates_the_exit_code(
    invoke, fake_pool, monkeypatch, command, method, flag, exit_code
):
    """A failed `sync` or `cleanup` exits `1`, unless `-0`/`--zero-exit` is set.

    The critical summary names the failed manager either way.
    """

    def failing(manager):
        # Recorded and not raised, as the failure gate of `run()` does for a
        # maintenance operation.
        manager.cli_errors.append(CLIError(1, "", "The river froze over."))

    monkeypatch.setattr(FakeManager, method, failing)
    result = invoke(flag, command)
    assert result.exit_code == exit_code
    summary = f"critical: The {command} failed for 1 manager ({fake_pool.id}).\n"
    assert summary in strip_ansi(result.stderr)


@pytest.mark.parametrize(
    ("summary_arg", "active_summary"),
    (("--summary", True), ("--no-summary", False), (None, True)),
)
def test_summary(invoke, fake_pool, summary_arg, active_summary):
    """Test the result on all combinations of optional summary options."""
    result = invoke(summary_arg, "installed")
    assert result.exit_code == 0
    # With --no-summary at the default WARNING verbosity stderr can be empty, so
    # guard the last-line lookup instead of indexing into a possibly-empty list.
    lines = result.stderr.splitlines()
    summary_match = lines and re.match(
        r"\d+ packages total \((\w+: \d+(, )?)+\)\.",
        # Last line of stderr.
        lines[-1],
    )
    assert active_summary is bool(summary_match)


@pytest.mark.parametrize(
    ("args", "config"),
    (
        pytest.param(("--progress-format", "json"), None, id="option"),
        pytest.param((), '[mpm]\nprogress_format = "json"\n', id="configuration"),
        # The events do not depend on what turns the text off.
        pytest.param(
            ("--progress-format", "json", "--no-progress", "--accessible"),
            None,
            id="no-text-progress",
        ),
    ),
)
@pytest.mark.parametrize("table_format", ("github", "json"))
def test_progress_format_json(
    invoke,
    create_config,
    changing_fake_pool,
    progress_events,
    args,
    config,
    table_format,
):
    """`<stderr>` holds one event per line, and `<stdout>` the usual report."""
    mid = changing_fake_pool.id
    if config:
        args = ("--config", str(create_config("conf.toml", config)), *args)
    result = invoke("--table-format", table_format, *args, "upgrade", "--all")
    assert result.exit_code == 0
    assert "fake-pkg-alpha" in result.stdout

    events = progress_events(result.stderr)
    assert [event["event"] for event in events] == ["started", "finished", "outcome"]
    # The only text is the notice of `--config`, about the file it loads.
    texts = [line for line in result.stderr.splitlines() if not line.startswith("{")]
    assert [text.split()[0] for text in texts] == (["Load"] if config else [])
    assert {(event["manager"], event["operation"]) for event in events} == {
        (mid, "upgrade_all")
    }
    *_, finished, outcome = events
    assert finished["exit"] == 0
    assert outcome["status"] == "ok"
    assert outcome["detail"].startswith("1 upgraded")
    assert (outcome["done"], outcome["total"]) == (1, 1)


@pytest.mark.parametrize("args", ((), ("--progress-format", "text")))
def test_progress_format_text(invoke, changing_fake_pool, progress_events, args):
    """The control: without the option, or with its default, no event prints."""
    result = invoke(*args, "upgrade", "--all")
    assert progress_events(result.stderr) == []
    assert f"✓ {changing_fake_pool.id}.upgrade_all" in strip_ansi(result.stderr)


@pytest.mark.parametrize(
    ("macos", "terminal", "agent", "installed_in", "expected"),
    (
        pytest.param(True, True, False, None, True, id="terminal"),
        pytest.param(True, False, True, None, True, id="agent"),
        pytest.param(True, False, False, None, False, id="pipe"),
        pytest.param(False, True, False, None, False, id="not-macos"),
        pytest.param(True, True, False, "Applications", False, id="installed"),
        pytest.param(
            True, True, False, "home/Applications", False, id="installed-for-the-user"
        ),
    ),
)
def test_app_suggestion_applies(
    monkeypatch, tmp_path, macos, terminal, agent, installed_in, expected
):
    """A terminal or an AI agent on a Mac without mpm.app gets the link."""
    folders = ("Applications", "home/Applications")
    for folder in folders:
        (tmp_path / folder).mkdir(parents=True)
    if installed_in:
        (tmp_path / installed_in / "mpm.app").mkdir()
    monkeypatch.setattr(
        "meta_package_manager.cli.APP_FOLDERS",
        tuple(str(tmp_path / folder) for folder in folders),
    )
    monkeypatch.setattr("meta_package_manager.cli.is_macos", lambda: macos)
    monkeypatch.setattr("meta_package_manager.cli.is_any_agent", lambda: agent)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: terminal)
    assert app_suggestion_applies() is expected


@pytest.mark.parametrize(
    ("args", "config", "agent", "printed"),
    (
        pytest.param((), None, False, 2, id="terminal"),
        pytest.param((), None, True, 3, id="agent"),
        pytest.param(("--no-suggest-app",), None, False, 0, id="opt-out-option"),
        pytest.param(
            (), "[mpm]\nsuggest_app = false\n", False, 0, id="opt-out-configuration"
        ),
    ),
)
def test_app_suggestion(
    invoke, create_config, fake_pool, monkeypatch, args, config, agent, printed
):
    """The link to mpm.app closes the run, unless the user turned it off.

    An AI agent also gets {data}`~meta_package_manager.cli.APP_AGENT_NOTE`.
    """
    monkeypatch.setattr("meta_package_manager.cli.app_suggestion_applies", lambda: True)
    monkeypatch.setattr("meta_package_manager.cli.is_any_agent", lambda: agent)
    if config:
        args = ("--config", str(create_config("conf.toml", config)), *args)
    result = invoke(*args, "installed")
    assert result.exit_code == 0
    lines = strip_ansi(result.stderr).splitlines()
    starts = [index for index, line in enumerate(lines) if APP_URL in line]
    if not printed:
        assert not starts
        return
    # The link and its notes are the last lines of the run.
    assert starts == [len(lines) - printed]
    assert (APP_AGENT_NOTE in lines[-1]) is agent


@pytest.mark.parametrize("table_format", ("github", "json"))
def test_fatal_message_reaches_stderr_in_every_format(
    invoke, monkeypatch, table_format
):
    """A run stopping on a critical message reports it, in serialized output too.

    The payload goes to `<stdout>` and logs to `<stderr>`, so neither spoils the other.
    """
    monkeypatch.setattr(pool, "_select_managers", lambda *args, **kwargs: iter(()))
    result = invoke("--table-format", table_format, "installed")
    assert_no_manager_selected(result)


@pytest.mark.parametrize(("table_format", "noted"), (("github", False), ("json", True)))
def test_serialized_output_notes_ignored_columns(
    invoke, fake_pool, table_format, noted
):
    """A serialized document carries every field.

    A `--columns` selection is then reported as ignored there, and applied to a table.
    """
    result = invoke(
        "--verbosity",
        "INFO",
        "--table-format",
        table_format,
        "installed",
        "--columns",
        "package_id",
    )
    assert result.exit_code == 0
    assert ("Ignore the --columns option" in result.stderr) is noted


def managers_table_signals(mid: str, stdout: str, stderr: str) -> Iterator[bool]:
    """Signals telling whether `mid` shows up in the `mpm managers` table.

    Lives at module level so both the selection tests below and the dedicated
    `managers` subcommand suite (`tests.test_cli_managers`) share it through
    downward imports, instead of one test module importing the other sideways.
    """
    yield from (
        # Search in manager table.
        bool(
            re.search(
                rf"│\s+{mid}\s+│.+│\s+(✓|✘).+│\s+(✓|✘)",
                stdout,
            ),
        ),
    )


# Selection of the package managers to use, exercised on the `mpm managers`
# subcommand: a safe read-only operation that works on every platform. The
# selection logic and code path is shared by all subcommands, so there is no
# need to repeat these against each one. See the implementation in
# `meta_package_manager.pool.ManagerPool.select_managers()`.

check_managers_table_selection = partial(
    check_manager_selection, signals=managers_table_signals
)
"""Selection assertions reading the `mpm managers` table."""


@pytest.mark.parametrize("selector", ("--manager", "--exclude"))
def test_invalid_manager_selector(invoke, selector):
    result = invoke(selector, "unknown", "managers")
    assert result.exit_code == 2
    assert not result.stdout
    assert "Error: Invalid value for " in result.stderr
    assert selector in result.stderr


def test_unmaintained_marker_takes_the_deprecated_style(invoke):
    """The `(unmaintained)` marker of a selector is painted like `(DEPRECATED)`."""
    result = invoke("--color", "--help")
    assert result.exit_code == 0
    assert get_current_theme().deprecated(UNMAINTAINED_MARKER) in result.stdout


def test_default_all_managers(invoke):
    """Test all available managers are selected by default.

    With no selector to answer about, `managers` reports its default
    `detected` view, so the platform defaults whose CLI is missing are left
    out. The wider views are covered in `tests.test_cli_managers`.
    """
    result = invoke("managers")
    assert result.exit_code == 0
    check_managers_table_selection(
        result,
        {mid for mid in pool.default_manager_ids if pool[mid].available},
    )


@default_manager_ids
def test_manager_shortcuts(invoke, manager_id):
    """Test each manager selection shortcut."""
    result = invoke(f"--{manager_id}", "managers")
    assert result.exit_code == 0
    check_managers_table_selection(result, {manager_id})


def test_conf_file_overrides_defaults(invoke, create_config):
    conf_path = create_config("conf.toml", TEST_CONF_FILE)
    result = invoke("--config", str(conf_path), "managers", color=False)
    assert result.exit_code == 0
    check_managers_table_selection(result, ("uv", "npm", "gem"))
    assert "debug: " in result.stderr


def test_conf_file_cli_override(invoke, create_config):
    conf_path = create_config("conf.toml", TEST_CONF_FILE)
    result = invoke(
        "--config",
        str(conf_path),
        "--verbosity",
        "CRITICAL",
        "managers",
        color=False,
    )
    assert result.exit_code == 0
    check_managers_table_selection(result, ("uv", "npm", "gem"))
    assert "error: " not in result.stderr
    assert "warning: " not in result.stderr
    assert "info: " not in result.stderr
    assert "debug: " not in result.stderr


def test_conf_and_parameter_mix_keep_order(invoke, create_config):
    conf_path = create_config(
        "conf.toml",
        dedent("""\
            [mpm]
            npm = true
            flatpak = false
            manager = ["gem"]
            cargo = false
            pipx = true
            """),
    )
    result = invoke(
        "--uv", "--no-pip", "--config", str(conf_path), "managers", color=False
    )
    assert result.exit_code == 0
    check_managers_table_selection(result, ("uv", "npm", "gem", "pipx"))


# How `-m`/`--<id>` (keep) and `-x`/`--no-<id>` (drop) compose and override each
# other for operational subcommands. `installed --dry-run` is the stub: it is
# read-only, fast (the per-manager list invocation is replaced by a printed
# command line), works on every platform, and crucially still honors both keep
# and drop selectors. The `managers` subcommand intentionally ignores drops for
# its diagnostic inventory view, so it cannot stand in for general
# selection-precedence tests anymore.


def reached_manager_signals(mid: str, stdout: str, stderr: str) -> Iterator[bool]:
    """Detect whether `mpm` reached a manager during the invocation.

    Available managers appear in the `N package total (brew: 0, ...)`
    stats line; the manager id is matched by its `<mid>: <count>` slice
    instead of by tailing the stream because at `--verbosity DEBUG` a
    few `Reset <logger> to WARNING` lines trail the stats line.
    Unavailable ones surface as `Skipped: ...` lines tagged with the
    manager ID in their level prefix (`debug:<mid>:`): that message is
    demoted to DEBUG for implicit selection, so test invocations pass
    `--verbosity DEBUG` to keep both signals visible.
    """
    yield from (
        bool(re.search(rf"\b{re.escape(mid)}: \d+", stderr)),
        f":{mid}: Skipped:" in stderr,
        f":{mid}: Does not implement " in stderr,
    )


check_reached_selection = partial(
    check_manager_selection, signals=reached_manager_signals
)
"""Selection assertions reading the per-manager stats and skip lines."""


@pytest.mark.parametrize(
    ("args", "expected"),
    (
        pytest.param(("--manager", "uv"), {"uv"}, id="single_selector"),
        pytest.param(("--uv",), {"uv"}, id="single_flag_selector"),
        pytest.param(("--manager", "uv") * 2, {"uv"}, id="duplicate_selectors"),
        pytest.param(("--uv",) * 2, {"uv"}, id="duplicate_flag_selectors"),
        pytest.param(
            ("--manager", "uv", "--uv"),
            {"uv"},
            id="duplicate_mixed_selectors",
        ),
        pytest.param(
            ("--manager", "uv", "--manager", "gem"),
            {"uv", "gem"},
            id="multiple_selectors",
        ),
        pytest.param(
            ("--manager", "uv", "--gem"),
            {"uv", "gem"},
            id="multiple_mixed_selectors",
        ),
        pytest.param(
            ("--gem", "--uv"),
            {"uv", "gem"},
            id="ordered_selectors",
        ),
        pytest.param(
            ("--gem", "--manager", "uv"),
            {"uv", "gem"},
            id="ordered_mixed_selectors",
        ),
        pytest.param(
            ("--no-uv",),
            set(pool.default_manager_ids) - {"uv"},
            id="single_exclusion",
        ),
        pytest.param(
            ("--exclude", "uv"),
            set(pool.default_manager_ids) - {"uv"},
            id="deprecated_exclusion",
        ),
        pytest.param(
            ("--xkcd",),
            set(XKCD_MANAGER_ORDER) & set(pool.default_manager_ids),
            id="xkcd_preset",
        ),
        pytest.param(
            ("--no-uv",) * 2,
            set(pool.default_manager_ids) - {"uv"},
            id="duplicate_exclusions",
        ),
        pytest.param(
            ("--no-uv", "--no-gem"),
            set(pool.default_manager_ids) - {"uv", "gem"},
            id="multiple_exclusions",
        ),
        pytest.param(
            ("--uv", "--no-gem"),
            {"uv"},
            id="selector_priority_ordered",
        ),
        pytest.param(
            ("--no-gem", "--uv"),
            {"uv"},
            id="selector_priority_reversed",
        ),
        pytest.param(
            ("--uv", "--no-uv"),
            None,
            id="exclusion_precedence_ordered",
        ),
        pytest.param(
            ("--no-uv", "--uv"),
            None,
            id="exclusion_precedence_reversed",
        ),
    ),
)
def test_selector_precedence(invoke, args, expected):
    result = invoke("--verbosity", "DEBUG", *args, "--dry-run", "installed")
    if expected is None:
        assert result.exit_code == 2
        assert not result.stdout
        # `critical: No manager selected.` is checked anywhere in the
        # stream, not at the end: `--verbosity DEBUG` makes click_extra
        # append a couple of `Reset <logger>` trailing lines. ANSI codes
        # are stripped because color presence depends on the runner.
        assert "critical: No manager selected." in strip_ansi(result.stderr)
    else:
        # The selection reaches each manager it names, then ends on `No manager
        # selected.` when none of them lists packages on this host, like the
        # XKCD managers on Omarchy.
        listing = any(
            pool[mid].available and implements(pool[mid], Operations.installed)
            for mid in expected
        )
        assert result.exit_code == (0 if listing else 2)
        check_reached_selection(result, expected)


# A specifier like `pkg:yum/papaya` runs the manager it names, even outside the
# selection. That manager gets the options of the run like a selected one.


@pytest.mark.parametrize("command", ("install", "remove", "upgrade"))
@pytest.mark.parametrize(
    ("selection", "manager_id"),
    (
        pytest.param((), "yum", id="alias"),
        pytest.param(("--dnf5",), "yum", id="not-selected"),
        pytest.param(("--no-yum",), "yum", id="excluded"),
        pytest.param((), "dnf", id="unavailable"),
    ),
)
def test_dry_run_simulates_the_manager_of_a_specifier(
    invoke, fedora_host, selection, manager_id, command
):
    """The option logs each command of that manager, and runs none."""
    result = invoke(
        *selection,
        "--dry-run",
        "--no-sudo",
        command,
        f"pkg:{manager_id}/papaya",
        color=False,
    )
    assert result.exit_code == 0
    assert re.search(
        rf":{manager_id}\.{command}: Dry-run: \$ .*/{manager_id} .*{command} papaya",
        result.stderr,
    )


def test_manager_of_a_specifier_gets_every_option(invoke, fedora_host):
    """The control: the run sets each option of the selected manager."""
    invoke(
        "--dnf5",
        "--cooldown",
        "7 days",
        "--dry-run",
        "--no-sudo",
        "--plan",
        "--stop-on-error",
        "--timeout",
        "77",
        "remove",
        "pkg:yum/papaya",
    )
    selected, named = pool["dnf5"], pool["yum"]
    for option in sorted(ManagerPool.ALLOWED_EXTRA_OPTION):
        value = getattr(selected, option)
        assert value != getattr(type(selected), option), option
        assert getattr(named, option) == value, option


def test_specifier_names_a_manager_without_the_operation(
    invoke, fedora_host, monkeypatch
):
    """The package fails, and `--dry-run` covers the inventory of the manager too."""
    fake = FakeManager()
    monkeypatch.setitem(pool.register, fake.id, fake)
    monkeypatch.setitem(vars(pool), "all_manager_ids", (*pool.all_manager_ids, fake.id))
    result = invoke("--dry-run", "install", f"pkg:{fake.id}/papaya", color=False)
    assert result.exit_code == 1
    assert f"✘ {fake.id}.install: papaya" in result.stderr
    assert fake.dry_run


@pytest.mark.parametrize("command", ("install", "remove", "upgrade"))
@pytest.mark.parametrize(
    "options",
    (
        pytest.param((), id="real-run"),
        pytest.param(("--dry-run",), id="dry-run"),
        pytest.param(("--plan",), id="plan"),
        # The cooldown skips a package with `⊘`, which is no failure.
        pytest.param(("--cooldown", "7 days"), id="cooldown"),
    ),
)
@pytest.mark.parametrize(
    ("binaries", "supported", "reason"),
    (
        pytest.param(
            {"dnf5": "dnf5"},
            True,
            "no executable named 'yum' found in PATH",
            id="not-found",
        ),
        # The binary of that name is another tool, like `make` for `ports`.
        pytest.param(
            {"dnf5": "dnf5", "yum": "yum"},
            False,
            f"not supported on {current_platform().name}",
            id="not-supported",
        ),
    ),
)
def test_specifier_names_a_manager_the_host_cannot_run(
    invoke, rpm_host, started_commands, binaries, supported, reason, options, command
):
    """The package fails with the reason, and `mpm` runs nothing."""
    rpm_host(**binaries)
    vars(pool["yum"])["supported"] = supported
    result = invoke(*options, "--no-sudo", command, "pkg:yum/papaya", color=False)
    assert started_commands == []
    assert f"✘ yum.{command}: papaya ({reason})" in result.stderr
    assert f"critical: Could not {command}: papaya." in result.stderr
    assert result.exit_code == 1
    # A plan lists the commands to run on the standard output.
    assert not result.stdout


@pytest.mark.parametrize(
    ("command", "package"),
    (
        # An untied package goes through a search, after the tied ones.
        pytest.param("install", "guava", id="install-untied"),
        pytest.param("install", "pkg:changingfakemanager/guava", id="install-tied"),
        pytest.param("remove", "pkg:changingfakemanager/guava", id="remove"),
        pytest.param("upgrade", "pkg:changingfakemanager/guava", id="upgrade"),
    ),
)
def test_refused_package_leaves_the_others_alone(
    invoke, patch_pool_with, command, package
):
    """The run still acts on the packages of a manager that the host has."""
    absent = FakeManager()
    vars(absent).update(cli_path=None, executable=False)
    patch_pool_with(ChangingFakeManager(), absent)
    result = invoke(command, package, f"pkg:{absent.id}/papaya", color=False)
    assert f"✘ {absent.id}.{command}: papaya (no executable named" in result.stderr
    assert f"✓ changingfakemanager.{command}: guava" in result.stderr
    assert f"critical: Could not {command}: papaya." in result.stderr
    assert result.exit_code == 1


@pytest.mark.parametrize(
    ("command", "package"),
    (
        # An untied package goes through a search, after the tied ones.
        pytest.param("install", "guava", id="install-untied"),
        pytest.param("install", "pkg:changingfakemanager/guava", id="install-tied"),
        pytest.param("remove", "pkg:changingfakemanager/guava", id="remove"),
        pytest.param("upgrade", "pkg:changingfakemanager/guava", id="upgrade"),
    ),
)
def test_specifier_of_a_type_that_no_selected_manager_handles(
    invoke, changing_fake_pool, command, package
):
    """The package fails, and the run still acts on the others."""
    result = invoke(command, package, "pkg:pypi/papaya", color=False)
    assert (
        "error: None of the selected managers handles pkg:pypi/papaya, "
        "which needs one of: pip, pipx, pipxu, uv, uvx. Skip it.\n"
    ) in result.stderr
    assert f"✓ changingfakemanager.{command}: guava" in result.stderr
    assert f"critical: Could not {command}: pkg:pypi/papaya." in result.stderr
    assert result.exit_code == 1


@pytest.mark.parametrize("command", ("install", "remove", "upgrade"))
def test_specifier_of_a_type_without_a_manager(
    invoke, changing_fake_pool, started_commands, command
):
    """The command is a usage error, and leaves the other packages alone."""
    result = invoke(
        command,
        "pkg:changingfakemanager/fake-pkg-alpha",
        "pkg:swift/papaya",
        color=False,
    )
    assert started_commands == []
    assert result.exit_code == 2
    assert result.stderr.endswith(
        "Error: No manager handles the 'swift' type of 'pkg:swift/papaya'.\n"
    )
    assert not result.stdout


@pytest.mark.parametrize("command", ("install", "remove", "upgrade"))
def test_no_manager_runs_without_its_executable(
    invoke, monkeypatch, started_commands, command
):
    """A specifier can name any manager, so each one must fail the same way.

    Without its executable, a manager can build a command from its arguments
    alone, crash on the missing path, or ask a binary for a detail of the run.
    """
    named = []
    for manager_id, found in tuple(pool.items()):
        # A new instance holds no value that a probe of this host cached.
        manager = type(found)()
        vars(manager).update(supported=True, cli_path=None)
        monkeypatch.setitem(pool.register, manager_id, manager)
        # A pURL type that several managers share, like `npm`, names none of them.
        if len(Specifier.from_string(f"pkg:{manager_id}/papaya")) == 1:
            named.append(manager)
    # A command needs a manager to select.
    fake = ChangingFakeManager()
    monkeypatch.setitem(pool.register, fake.id, fake)
    monkeypatch.setitem(vars(pool), "all_manager_ids", (*pool.all_manager_ids, fake.id))
    monkeypatch.setitem(vars(pool), "default_manager_ids", (fake.id,))

    result = invoke(command, *(f"pkg:{m.id}/papaya-{m.id}" for m in named), color=False)
    assert started_commands == []
    assert named
    for manager in named:
        assert (
            f"✘ {manager.id}.{command}: papaya-{manager.id} "
            f"({manager.unavailable_reason})"
        ) in result.stderr
    assert result.exit_code == 1


def test_bar_plugin_path(invoke):
    """Away from the home folder, the plugin path prints in full.

    The option is deprecated: the path is the one of the notice that replaced
    the plugin.
    """
    result = invoke("--bar-plugin-path")
    assert result.exit_code == 0
    assert Path(result.stdout.strip()) == Path(bar_plugin.__file__).resolve()
    assert (
        "DeprecationWarning: The option '--bar-plugin-path' is deprecated. "
        f"{BAR_PLUGIN_DEPRECATION}"
    ) in result.stderr


def test_bar_plugin_path_shortens_the_home_folder(invoke):
    """Under the home folder, the plugin path starts with `~`."""
    plugin = Path(bar_plugin.__file__).resolve()
    home = str(plugin.parent.parent)
    result = invoke("--bar-plugin-path", env={"HOME": home, "USERPROFILE": home})
    assert result.exit_code == 0
    assert result.stdout.strip() == str(Path("~") / plugin.parent.name / plugin.name)


def test_bar_plugin_path_needs_a_source_install(invoke, monkeypatch):
    """A compiled binary carries no plugin file to point at."""
    monkeypatch.setattr("meta_package_manager.cli.__compiled__", True, raising=False)
    result = invoke("--bar-plugin-path")
    assert result.exit_code == 2
    assert not result.stdout
    assert (
        "Option --bar-plugin-path is only available for CLI installed from sources."
    ) in result.stderr


def check_packages_payload(
    result,
    optional_keys: frozenset[str] = frozenset(),
    reference_set: Collection[str] = pool.default_manager_ids,
) -> None:
    """Validate the serialized ``{manager: {id, name, errors, packages}}`` payload.

    The shared shape check of the package-reporting subcommands (`installed`,
    `outdated`, `search`) in `--table-format json` mode: every manager entry
    carries the standard keys (plus the subcommand's `optional_keys`, like
    `outdated`'s `upgrade_all_cli`), and every package serializes a subset of
    the {class}`~meta_package_manager.package.Package` fields as strings.

    `reference_set` defaults to the platform's real default managers, but a
    caller pinned to `fake_pool` (like `orphans`, with no implementing
    manager on every platform) overrides it to match.
    """
    assert result.exit_code == 0
    data = json.loads(result.stdout)

    assert data
    assert isinstance(data, dict)
    assert set(data).issubset(reference_set)

    for manager_id, info in data.items():
        assert isinstance(manager_id, str)
        assert isinstance(info, dict)

        keys = {"errors", "id", "name", "packages"}
        for key in optional_keys:
            if key in info:
                assert isinstance(info[key], str)
                keys.add(key)
        assert set(info) == keys

        assert isinstance(info["errors"], list)
        if info["errors"]:
            assert all(isinstance(error, str) for error in info["errors"])
        assert isinstance(info["id"], str)
        assert isinstance(info["name"], str)

        assert info["id"] == manager_id

        assert isinstance(info["packages"], list)
        for pkg in info["packages"]:
            assert isinstance(pkg, dict)

            fields = {f.name for f in dataclasses.fields(Package)}
            assert set(pkg).issubset(fields)

            for f in pkg:
                assert isinstance(pkg[f], str) or pkg[f] is None


class CLITableTests:
    """Test subcommands whose output is a configurable table.

    Any table output is also allowed to be rendered in all serialization formats.
    """

    columns_registry: tuple = ()
    """The subcommand's column registry (a `tables.py` `*_COLUMNS` constant).

    Set by each subclass so the generic `--columns` tests below resolve column
    IDs to their header labels from the same source of truth the CLI uses.
    """

    columns_test_pair: tuple[str, str] = ("manager_id", "package_id")
    """Two column IDs, guaranteed by the subcommand's registry, that the generic
    projection test selects in this order. Overridden by subclasses whose
    registry has no package columns."""

    def test_columns_projection(self, invoke, subcmd, fake_pool):
        """`--columns` restricts and reorders the table, SQL-SELECT-style."""
        first, second = self.columns_test_pair
        labels = {spec.id: spec.label for spec, _ in self.columns_registry}
        result = invoke(subcmd, "--columns", f"{first},{second}", color=False)
        assert result.exit_code == 0
        header = next(line for line in result.stdout.splitlines() if "│" in line)
        # Two columns only, in the selection's order.
        assert header.count("│") == 3
        assert 0 < header.index(labels[first]) < header.index(labels[second])

    def test_columns_unknown_id(self, invoke, subcmd, fake_pool):
        """An unknown column ID fails fast, listing the accepted ones."""
        result = invoke(subcmd, "--columns", "bogus")
        assert result.exit_code == 2
        assert "Unknown value(s): 'bogus'" in result.stderr
        assert self.columns_test_pair[0] in result.stderr

    def test_json_output(self, invoke, subcmd):
        """JSON output is expected to be parseable if read from `<stdout>`.

        Debug level messages are redirected to <stderr> and are not supposed to
        interfere with this behavior.

        The one serialization case kept on the real pool, deliberately: it is
        what proves a live inventory survives serialization, whatever package
        names, versions and encodings the host's managers report. The format
        matrix below runs on the fake pool, that property being a fact about
        the data rather than about each format.
        """
        result = invoke("--table-format", "json", "--verbosity", "DEBUG", subcmd)
        assert result.exit_code == 0
        assert "debug" in result.stderr
        json.loads(result.stdout)
        with pytest.raises(json.decoder.JSONDecodeError):
            json.loads(result.stderr)

    @pytest.mark.parametrize(
        "fmt",
        sorted(
            [f for f in SERIALIZATION_FORMATS if f != TableFormat.JSON],
            key=lambda f: f.value,
        ),
        ids=lambda f: f.value,
    )
    def test_serialized_output(self, invoke, subcmd, fake_pool, fmt):
        """All serialization formats produce parseable output on `<stdout>`.

        Debug messages go to `<stderr>` and must not leak into the structured output.
        Formats whose optional dependency is not installed are skipped.

        Runs on the fake pool: the subject is the serializer, not the inventory
        feeding it, and re-querying every installed manager once per format made
        this the most expensive block in the suite (`outdated` alone spent
        sixteen minutes of one Windows runner's time across its seven cases).
        {meth}`test_json_output` keeps the live inventory covered.
        """
        result = invoke("--table-format", fmt, "--verbosity", "DEBUG", subcmd)
        if result.exit_code == 1 and "requires an optional dependency" in str(
            result.exception
        ):
            pytest.skip(f"{fmt.value} extra not installed")
        assert result.exit_code == 0
        assert "debug" in result.stderr


@pytest.mark.parametrize("mode", TableFormat)
def test_all_table_rendering(invoke, fake_pool, mode):
    """Every table format renders an inventory without crashing.

    A module-level test rather than a {class}`CLITableTests` method, because it
    names its own subcommand instead of reading the `subcmd` fixture: inherited,
    it ran the *same* invocation once per subclass, so fifty formats became
    three hundred cases of which two hundred and fifty were byte-identical.

    The fake pool is what makes it an assertion rather than a coincidence. The
    real pool reports whatever the host happens to carry, so on a runner with an
    empty inventory every format rendered an empty table and the test proved
    nothing about formatting; the fake pool guarantees rows to render, on any
    host, at the price of no subprocess at all.
    """
    result = invoke("--table-format", mode, "installed")
    assert result.exit_code == 0


# The per-table resolution of --sort-by (field-to-column mapping, skipped
# absent fields, original order when none is carried) is covered upstream by
# click-extra's column_sort_key() test suite.


class CLIQueryTests:
    """Template for inventory subcommands taking an optional positional `QUERY`.

    Runs against the deterministic `fake_pool` package set. Subclasses keep
    their own `test_query_filter` parametrize — the case data *is* the
    per-command filtering semantics — and delegate each case's assertions to
    {func}`check_filtered_ids`.
    """

    def test_query_highlight(self, invoke, subcmd, fake_pool):
        """The matched substring is wrapped in the theme's green search style."""
        result = invoke("--color", subcmd, "alpha")
        assert result.exit_code == 0
        assert "\x1b[32malpha\x1b[0m" in result.stdout


REAL_POOL_TEMPLATE_TESTS = frozenset({"test_json_output"})
"""Template tests deliberately driving the host's own managers.

One per format family is the whole budget: proving a live inventory survives
serialization is a fact about the *data*, so it needs one serializer rather
than one case per serializer per subcommand. Everything else inherited runs on
`fake_pool`.
"""

TEMPLATE_TEST_METHODS = tuple(
    pytest.param(method, id=f"{template.__name__}.{name}")
    for template in (CLITableTests, CLIQueryTests)
    for name, method in vars(template).items()
    if name.startswith("test_")
)
"""Every test a subcommand inherits by subclassing a template."""

# An empty tuple would make the guards below vacuous rather than failing.
assert len(TEMPLATE_TEST_METHODS) >= 5


@pytest.mark.parametrize("method", TEMPLATE_TEST_METHODS)
def test_template_tests_read_their_subcommand(method):
    """A template test must take `subcmd`, or it is the same test N times.

    A method naming its own subcommand still gets inherited by every subclass,
    which runs the identical invocation once per subclass with nothing to tell
    the copies apart. `test_all_table_rendering` did exactly that: fifty
    formats collected as three hundred cases, two hundred and fifty of them
    byte-identical, each driving the real manager pool. Nothing in the run
    reported it, since duplicate work looks like coverage. A test that names
    its own subcommand belongs at module level, where it is collected once.
    """
    assert "subcmd" in inspect.signature(method).parameters, (
        f"{method.__qualname__} does not read the `subcmd` fixture, so every "
        "subclass would re-run the same invocation: move it to module level."
    )


@pytest.mark.parametrize("method", TEMPLATE_TEST_METHODS)
def test_template_tests_default_to_the_fake_pool(method):
    """A template test must take `fake_pool` unless it is a listed exception.

    Omitting the fixture is how a test silently acquires the host's real
    managers, and a template multiplies that by its subclasses. The exceptions
    are named in {data}`REAL_POOL_TEMPLATE_TESTS` so adding one is a decision
    rather than an oversight.
    """
    if method.__name__ in REAL_POOL_TEMPLATE_TESTS:
        return
    assert "fake_pool" in inspect.signature(method).parameters, (
        f"{method.__qualname__} drives the host's real managers for every "
        "subclass inheriting it: take `fake_pool`, or add it to "
        "REAL_POOL_TEMPLATE_TESTS with the reason it must stay live."
    )


_INTERRUPT_GUARD_PROBE = dedent("""
    import io, os, signal, sys

    import click

    from meta_package_manager.cli import install_teardown_interrupt_guard

    class FakeTTY(io.StringIO):
        def isatty(self):
            return True

    # The guard only arms on a terminal, which a captured subprocess is not.
    real_stderr = sys.stderr
    sys.stderr = FakeTTY()
    ctx = click.Context(click.Command("probe"))
    if sys.argv[1] == "armed":
        install_teardown_interrupt_guard(ctx)
    # The guard is armed by the close callback, not by the call above.
    ctx.close()
    sys.stderr = real_stderr

    os.kill(os.getpid(), signal.SIGINT)
    sys.exit(7)
""")
"""Send a process its own `SIGINT` after a context closed, with and without the guard.

Runs out of process because the guard exits through `os._exit`, which would take
the test session with it.
"""


@pytest.mark.skipif(is_any_windows(), reason="POSIX SIGINT delivery.")
@pytest.mark.parametrize(
    ("mode", "returncode", "quiet"),
    (
        pytest.param("armed", 128 + signal.SIGINT, True, id="guard-exits-in-silence"),
        pytest.param("bare", -signal.SIGINT, False, id="control-dumps-a-traceback"),
    ),
)
def test_teardown_interrupt_guard_exits_without_a_traceback(mode, returncode, quiet):
    """A Ctrl+C after teardown exits on the spot rather than unwinding through it.

    The guarded run *exits* with the shell's 128 + `SIGINT` and says nothing. The
    control is *killed by* the signal instead, CPython re-raising an uncaught
    `KeyboardInterrupt` as the signal that caused it, and prints a traceback of
    interpreter frames on the way out. That traceback is the whole defect: off a
    real terminal its frames are `threading`'s thread-join internals, which read as
    a crash to a user who only asked twice for the run to stop.
    """
    process = subprocess.run(
        (sys.executable, "-c", _INTERRUPT_GUARD_PROBE, mode),
        capture_output=True,
        encoding="UTF-8",
        check=False,
    )
    # Never 7: the probe must die on the signal, not run past it.
    assert process.returncode == returncode
    assert ("Traceback" not in process.stderr) is quiet
    assert ("KeyboardInterrupt" not in process.stderr) is quiet
