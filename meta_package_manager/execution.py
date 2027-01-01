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
"""CLI-execution engine shared by every package manager.

Runs *one* manager's CLI in one subprocess: the
{class}`meta_package_manager.execution.CLIExecutor` mixin (which
{class}`meta_package_manager.manager.PackageManager` inherits) locates the binary
and runs it, the {class}`meta_package_manager.execution.CLIError` exception carries
a failed call's result, and {func}`meta_package_manager.execution.highlight_cli_name`
themes a binary's name.

Scheduling *many* managers at once is the next altitude up, and lives in
{mod}`meta_package_manager.dispatch`: the concurrent fan-out primitives, the
lock families and the shared `✓`/`✘` trail. The `sudo` machinery that cuts
across both altitudes (credential priming, the keepalive, the hidden-prompt stall
watchdog) lives in {mod}`meta_package_manager.sudo`: this module only consumes
it, to wrap escalated commands and diagnose their failures.

```{note}
The name and intent mirror {mod}`click_extra.execution` from the sibling
[click-extra](https://github.com/kdeldycke/click-extra) project, where the
generic layers now live: the concurrency primitives (`run_jobs`/`run_lanes`
driven by `mpm --jobs`), the single-subprocess engine
({func}`click_extra.execution.run_cli`, which disclosed invocations and
streams output to the logs), and the Ctrl+C machinery
({func}`click_extra.execution.install_interrupt_handler` terminating the
in-flight children registered by `run_cli`). This module keeps what is
package-manager policy: per-operation timeouts, sudo escalation, cooldown
enforcement and dry-run.
```

```{todo}
Narrow the color gate of `_styling_enabled` to the still-call line of
`CLIExecutor._spawn`, and paint the spinner label and the trail lines
unconditionally. {data}`~meta_package_manager.execution.ITALIC_CAPABLE_TERMS`
stays: that gate is about the terminal, not about color.
```
"""

from __future__ import annotations

import errno
import json
import logging
import math
import os
import random
import re
import shlex
import shutil
import stat
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import cache, cached_property
from pathlib import Path
from textwrap import dedent, indent, shorten
from types import MappingProxyType
from typing import ClassVar, Final

from click_extra import (
    INDENT,
    Spinner,
    Style,
    args_cleanup,
    echo,
    format_cli_prompt,
    format_duration,
    highlight_bin_name,
    invocation_color,
    is_a_tty,
    resolve_color_env,
    run_cli,
    strip_ansi,
    style,
)
from click_extra import (
    get_current_theme as theme,
)
from click_extra.execution import PROMPT
from extra_platforms import UNIX, current_platform, is_any_windows

from .cooldown import CooldownPolicy
from .shell_env import FORCED_LOCALE_ENV
from .sudo import (
    ESCALATION,
    ESCALATORS,
    UNANSWERED_PROMPT_DETAIL,
    _hidden_prompt_risk,
    _is_permission_failure,
    _is_prompt_timeout,
    _is_sudo_auth_failure,
    _resolved_sudo,
    _running_as_root,
    _spends_warm_cache,
    _StallWatchdog,
)
from .version import parse_version

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Mapping
    from datetime import timedelta
    from typing import Any

    from click_extra.envvar import TEnvVars
    from click_extra.execution import TArg, TNestedArgs

    from .sudo import Escalator
    from .version import TokenizedString

BUSY_WINERROR: Final = 1920
"""The Windows error code of a start that can pass a moment later.

`ERROR_CANT_ACCESS_FILE`: Windows refuses to start `winget` with it while other
processes start `winget`. It can also refuse for good, so the code is one of the
{data}`UNRUNNABLE_WINERRORS` too, for a CLI refused at each of its
{data}`START_ATTEMPTS`.
"""

DIAGNOSIS_HEAD_LINES: Final = 3
"""Leading lines of a failed command's report relayed at `WARNING`.

Some CLIs open with their error and print a backtrace after it: RubyGems names
the exception and its message first, then every frame. A tail alone then holds
frames and no reason. The head stays short, since it is noise for the CLIs that
conclude with their error.
"""

DIAGNOSIS_TAIL_LINES: Final = 10
"""Trailing lines of a failed command's report relayed at `WARNING`.

Most CLIs conclude with their actual error, so the tail is where the diagnosis
lives; the cap keeps a verbose failure (a source build's compiler spew) from
flooding the default view. The raw streams are always available in full, live,
at `DEBUG`.
"""

START_ATTEMPTS: Final = 5
"""How many times to start a CLI that another process keeps from starting.

Windows can refuse the start ({data}`BUSY_WINERROR`), or the CLI can stop before
it reads its command
({attr}`~meta_package_manager.execution.CLIExecutor.start_failure_code`). Neither
changes the system, so an install is as safe to start again as a query.

Of 96 `winget` processes that started 24 at a time, all passed with five attempts.
With two attempts 13 failed, and with one attempt 89 (winget `1.29.290`).
"""

START_PAUSE: Final = 0.2
"""Longest pause between two of the {data}`START_ATTEMPTS`, in seconds.

Each pause is random. After a fixed one, the processes that kept each other from
starting would all start again at the same moment.
"""

UNRUNNABLE_ERRNOS: Final[frozenset[int]] = frozenset({
    errno.EACCES,
    errno.EISDIR,
    errno.ENOENT,
    errno.ENOEXEC,
    errno.EPERM,
})
"""`OSError` numbers meaning the CLI cannot be spawned, rather than that it failed.

Each marks the manager unavailable and yields empty output: something was found at
that path, and it is not a program this host can run. `ENOEXEC` is raised for a
wrong-architecture binary, a truncated download, or a text file carrying the
executable bit, and CPython gives it to `WinError` 193 too. GitHub's
`ubuntu-26.04-arm` image ships one, an x86 `pnpm` at `/usr/local/bin/pnpm`, and the
pool probes every manager it can see, so without this set that one binary aborts
every `mpm` run on the host.

Anything outside this set and {data}`UNRUNNABLE_WINERRORS` (a file-descriptor
ceiling, an out-of-memory refusal) describes the machine rather than the CLI, and
still propagates.
"""

UNRUNNABLE_WINERRORS: Final[frozenset[int]] = frozenset({
    216,  # ERROR_EXE_MACHINE_TYPE_MISMATCH.
    225,  # ERROR_VIRUS_INFECTED.
    740,  # ERROR_ELEVATION_REQUIRED.
    1260,  # ERROR_ACCESS_DISABLED_BY_POLICY.
    1920,  # ERROR_CANT_ACCESS_FILE.
    4551,  # ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION.
    14001,  # ERROR_SXS_CANT_GEN_ACTCTX.
})
"""The Windows error codes that mean the same as {data}`UNRUNNABLE_ERRNOS`.

CPython has no `errno` for them. It gives them all `EINVAL`, which it also gives to
the codes that describe the machine, so the set holds the codes themselves.
"""

WIN_DEFAULT_PATHEXT: Final = ".COM;.EXE;.BAT;.CMD;.VBS;.JS;.WS;.MSC"
"""Executable suffixes to search on Windows when `%PATHEXT%` is unset.

A copy of CPython's own `shutil._WIN_DEFAULT_PATHEXT`, which
{meth}`CLIExecutor.search_all_cli` reads to mirror {func}`shutil.which`'s
behaviour. That attribute is private, so it can be renamed or dropped by any
release without notice, so reading it unguarded leaves every manager detection
on Windows one `AttributeError` away from failing. This constant is the
fallback; `test_windows_pathext_tracks_cpython` compares the two on every
platform and every interpreter the matrix covers, so a divergence surfaces as
a named test failure rather than as a Windows-only crash.
"""


class CLIError(Exception):
    """An error occurred when running package manager CLI."""

    detail: str | None
    """The cause in a word or two, as the `✘` trail line of the failed attempt
    shows it in parentheses.

    It stays `None` for a failure whose cause `mpm` does not know: the glyph
    already says the attempt failed. See
    {func}`~meta_package_manager.cli.failure_detail`.
    """

    def __init__(
        self,
        code: int | None,
        output: str,
        error: str,
        detail: str | None = None,
    ) -> None:
        """The exception internally keeps the result of CLI execution."""
        super().__init__()
        self.code = code
        self.output = output
        self.error = error
        self.detail = detail

    def __str__(self) -> str:
        """Human-readable error."""
        indented_output = indent(str(self.output), INDENT)
        indented_error = indent(str(self.error), INDENT)
        return indent(
            dedent(
                f"""
                Return code: {self.code}
                Output:
                {indented_output}
                Error:
                {indented_error}""",
            ),
            INDENT,
        )

    def __repr__(self) -> str:
        error_excerpt = shorten(
            " ".join(self.error.split()),
            width=60,
            placeholder="(...)",
        )
        return f"<{self.__class__.__name__}({self.code}, {error_excerpt!r})>"

    @property
    def diagnosis(self) -> str:
        """The command's own account of its failure, capped for log relay.

        Prefers `<stderr>`, the conventional stream for error reporting, and
        falls back on `<stdout>` for the tools that report failures there
        (steamcmd); a command that died silently is reduced to its exit code.
        Only the first {data}`DIAGNOSIS_HEAD_LINES` and the last
        {data}`DIAGNOSIS_TAIL_LINES` lines are kept, around a counter of the
        truncated ones: an error either concludes a stream or opens it.
        """
        report = self.error.strip() or self.output.strip()
        if not report:
            return f"Exited {self.code} with no output."
        lines = report.splitlines()
        hidden = len(lines) - DIAGNOSIS_HEAD_LINES - DIAGNOSIS_TAIL_LINES
        if hidden > 0:
            plural = "lines" if hidden > 1 else "line"
            lines = [
                *lines[:DIAGNOSIS_HEAD_LINES],
                f"(...) {hidden} {plural} truncated.",
                *lines[-DIAGNOSIS_TAIL_LINES:],
            ]
        return "\n".join(lines)


_MUTATING_OPERATIONS: Final[frozenset[str]] = frozenset(
    {"install", "upgrade", "upgrade_all", "remove", "sync", "cleanup"},
)
"""State-changing operations, matched against `_active_operation`.

Under `mpm --plan` their CLI calls are captured into {data}`PLAN_RECORDER`
instead of being executed, while the read-only queries (`installed`, `outdated`,
`search`) still run so the plan resolves against real system state. `restore`
re-stamps `install` on the manager, so it is covered here.

The match is on the operation in flight, never on the command: a read issued
from *inside* a mutating method is captured too, and hands its caller an empty
string. A helper whose result the command cannot be built without therefore
passes `force_exec=True` (`Ports._resolve_origin`), or runs under
{meth}`CLIExecutor.acting_as` re-stamped with the read it performs (the
`install` flow does this around its candidate search).

The same match tells {meth}`CLIExecutor.run` which calls outdate the reads of a
shared {attr}`CLIExecutor.run_cache`.
"""

VERSION_PROBE: Final = "version"
"""Pseudo-operation stamped on `_active_operation` during
version detection.

Not a member of {class}`meta_package_manager.capabilities.Operations` (no
subcommand routes it), but it participates in the same per-operation machinery:
{data}`OPERATION_TIMEOUTS` binds it to the short read-only cap, and
{meth}`CLIExecutor.run` demotes its command disclosure to `DEBUG` so the
per-candidate probes cannot drown the `INFO` narration.
"""

YES_ANSWERS: Final = "y\n" * 32
"""What a command run with `answer_yes` reads on its `stdin`: one answer per line.

A command reads one line per question and leaves the rest unread, so the count
only has to exceed the questions of one command. `pacman` asks one per cache
directory, plus one.
"""

_DIAGNOSIS_EXEMPT_OPERATIONS: Final[frozenset[str]] = frozenset(
    {"doctor", VERSION_PROBE},
)
"""Operations whose failed runs skip the `WARNING` diagnosis relay.

Version probes fire for every candidate manager on selection, so a broken
binary would otherwise warn on every single run: their failures stay at
`DEBUG` with the rest of the discovery narration. `doctor` relays each
manager's full report verbatim on its own terms and reclaims the failure-gate
entry (see {meth}`meta_package_manager.manager.PackageManager.doctor`): the
relay would print the same findings twice.
"""


def format_plan_command(
    cmd_args: Iterable[str],
    extra_env: TEnvVars | None = None,
    answer_yes: bool = False,
) -> str:
    """Render a captured `mpm --plan` command as a copy-pasteable shell line.

    Unlike {func}`click_extra.execution.format_cli_prompt` (styled, and prefixed
    with a `$` prompt sigil for logs and dry-runs), this returns a plain, unstyled,
    shell-quoted line: the forced environment assignments followed by the resolved
    binary and its arguments, ready to paste into a terminal or pipe into a shell.
    A command run with `answer_yes` reads its answers from `yes`: in a plan piped
    into a shell, it would otherwise read the commands that follow as its answers.
    See the plan-mode branch of {meth}`CLIExecutor.run`.
    """
    env_prefix = "".join(
        f"{name}={shlex.quote(str(value))} "
        for name, value in (extra_env or {}).items()
    )
    command = " ".join(shlex.quote(str(arg)) for arg in cmd_args)
    answers = "yes | " if answer_yes else ""
    return f"{answers}{env_prefix}{command}"


@cache
def _disclose_forced_locale() -> None:
    """Log at `DEBUG`, once per process, the locale every command runs in.

    See {data}`~meta_package_manager.shell_env.FORCED_LOCALE_ENV`.
    """
    if FORCED_LOCALE_ENV:
        logging.debug(
            f"Run every command with LC_ALL={FORCED_LOCALE_ENV['LC_ALL']} and "
            "LANGUAGE unset, unless a manager sets its own."
        )


class _PlanRecorder:
    """Thread-safe sink for the mutating commands captured under `mpm --plan`.

    {meth}`CLIExecutor.run` records into it from the fan-out's worker threads
    (hence the lock); the CLI drains it once, on the main thread, when the context
    closes (see the plan-mode wiring in {func}`meta_package_manager.cli.mpm`).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._commands: list[tuple[str, str]] = []

    def reset(self) -> None:
        """Drop any commands left over from a previous in-process invocation."""
        with self._lock:
            self._commands.clear()

    def record(self, manager_id: str, command: str) -> None:
        """Store one captured `command` attributed to `manager_id`."""
        with self._lock:
            self._commands.append((manager_id, command))

    def render(self) -> tuple[str, ...]:
        """Return the captured commands grouped by manager ID.

        The sort is stable, so each manager keeps the order its commands were
        captured in (a manager runs its own commands serially), while the managers
        themselves are ordered deterministically regardless of the concurrent
        capture order across the fan-out.
        """
        with self._lock:
            ordered = sorted(self._commands, key=lambda entry: entry[0])
        return tuple(command for _manager_id, command in ordered)


PLAN_RECORDER: Final = _PlanRecorder()
"""Process-wide sink for {meth}`CLIExecutor.run`'s plan-mode captures.

A module-level singleton because `run` executes in the fan-out's worker threads,
where the click context is not reliably reachable. See `_PlanRecorder`.
"""


class _ProgressEvents:
    """Sink of the events that `mpm --progress-format json` prints.

    `docs/output-formats.md` lists the events and their keys.
    {meth}`CLIExecutor.run` prints those of a command,
    {func}`~meta_package_manager.sudo.prime_sudo` those of the password prompt it
    raises, and {class}`~meta_package_manager.dispatch.OperationTrail` one for each
    line of its trail.
    """

    enabled: bool = False
    """Whether this run prints the events.

    The `mpm` group sets it on each invocation, so a previous in-process one cannot
    leak into this one.
    """

    def emit(self, event: str, *, new_line: bool = False, **fields: object) -> None:
        """Print one event on `<stderr>`, as a JSON object on its own line.

        A non-ASCII character prints as an escape, so the event passes through any
        encoding of `<stderr>`, like the `cp1252` of a Windows pipe.

        :param new_line: break the current line first, for an event that would
            otherwise share the line of a password prompt.
        """
        if not self.enabled:
            return
        text = json.dumps({"event": event, **fields})
        try:
            echo(f"\n{text}" if new_line else text, err=True)
        except OSError:
            # The program that reads the events is gone. The managers still have
            # work to finish: an error here would end the thread that reads the
            # output of a command, which then blocks on a full pipe.
            self.enabled = False


PROGRESS_EVENTS: Final = _ProgressEvents()
"""Process-wide sink of the progress events.

A module-level singleton for the same reason as {data}`PLAN_RECORDER`.

```{todo}
Contribute the `--progress-format` option, this sink and the events of a command and
of a trail to [click-extra](https://github.com/kdeldycke/click-extra), beside the
`--progress` option, the `run_cli` function and the `OperationTrail` class they
extend. Do it once a front end uses the events of a released `mpm`, since it can still
ask for other keys. `mpm` then keeps what names a manager, an operation or a package,
and the password prompts.
```
"""


class _OutputEvents(logging.Logger):
    """Print an `output` event for each line that a command prints.

    {func}`click_extra.execution.run_cli` logs these lines as they come, to the
    logger it is given. This one prints the event, then hands the record to the
    logger that `run_cli` would have used.
    """

    def __init__(self, manager_id: str, forward: logging.Logger) -> None:
        """Stand between a command of `manager_id` and its `forward` logger."""
        super().__init__("mpm-output-events", logging.DEBUG)
        self._manager_id = manager_id
        self._forward = forward
        self._caller = threading.get_ident()

    def handle(self, record: logging.LogRecord) -> None:
        """Print the event of an output line, then forward the record.

        `run_cli` logs the output lines from its reader threads, and its own
        narration, like the command line, from the thread that calls it.
        """
        if record.thread != self._caller:
            PROGRESS_EVENTS.emit(
                "output", manager=self._manager_id, line=record.getMessage()
            )
        if self._forward.isEnabledFor(record.levelno):
            self._forward.handle(record)


def highlight_cli_name(path: Path | None, match_names: Iterable[str]) -> str | None:
    """Highlight the binary name in the provided `path`.

    The name is only highlighted when it matches one of the recognized
    `match_names`, so an unrecognized binary stays plain. Matching is
    insensitive to case on Windows and case-sensitive on other platforms, thanks
    to `os.path.normcase`.

    The rendering is delegated to
    {func}`click_extra.execution.highlight_bin_name`, the same helper behind
    the `$`-prompt and spawn-trace log lines, so the `mpm managers` table and
    the logs can never drift apart.
    """
    if path is None:
        return None

    if any(
        os.path.normcase(ref_name).startswith(os.path.normcase(path.name))
        for ref_name in match_names
    ):
        return highlight_bin_name(str(path))
    return str(path)


_SHIM_OWNERS: list[type[CLIExecutor]] = []
"""The classes that {meth}`CLIExecutor.search_all_cli` asks about each candidate.

Each one defines {meth}`~CLIExecutor.owns_missing_shim`, and
`CLIExecutor.__init_subclass__` adds it when the class is created, so this module
names no manager.
"""


READ_ONLY_TIMEOUT: Final = 120
"""Default timeout (seconds) for read-only probes and queries.

These operations only inspect state, so a short cap lets a wedged binary fail fast
instead of stalling the whole run. The value is generous enough for legitimately
slow scans (a `guix search` from a development checkout, which evaluates every
package definition) while still being far below {data}`MUTATING_TIMEOUT`.
"""

MUTATING_TIMEOUT: Final = 500
"""Default timeout (seconds) for operations that change system state.

Installs, upgrades, removals, channel syncs and cleanups routinely build from
source, download large archives or pull entire channels, so they need a long cap.
Kept identical to the historical global default so these operations behave exactly
as before when no explicit `--timeout` is given.
"""

DEFAULT_TIMEOUT: Final = MUTATING_TIMEOUT
"""Fallback timeout (seconds) for a CLI call whose operation is unknown.

Defaults to the conservative {data}`MUTATING_TIMEOUT`: when in doubt, wait
rather than risk killing a legitimate long-running command.
"""

OPERATION_TIMEOUTS: Final[dict[str, int]] = {
    VERSION_PROBE: READ_ONLY_TIMEOUT,
    "installed": READ_ONLY_TIMEOUT,
    "outdated": READ_ONLY_TIMEOUT,
    "orphans": READ_ONLY_TIMEOUT,
    "search": READ_ONLY_TIMEOUT,
    "install": MUTATING_TIMEOUT,
    "upgrade": MUTATING_TIMEOUT,
    "upgrade_all": MUTATING_TIMEOUT,
    "remove": MUTATING_TIMEOUT,
    "sync": MUTATING_TIMEOUT,
    "cleanup": MUTATING_TIMEOUT,
    # Read-only by contract, but deep integrity scans (`pkg check --checksums`)
    # outlast the read-only cap, and a timeout kill would misreport as ill health.
    "doctor": MUTATING_TIMEOUT,
}
"""Per-operation timeout defaults, applied only when the user has set no explicit
`--timeout` (or per-manager `timeout` override).

Keyed by the {class}`meta_package_manager.capabilities.Operations` member name,
plus the special `"version"` detection probe. The keys are validated against the
`Operations` enum by the test suite so the two never drift apart. An operation
absent from this map resolves to {data}`DEFAULT_TIMEOUT`.
"""

SPINNER_DELAY: Final = 0.1
"""Seconds a CLI call must run before its progress spinner appears.

Kept short so the spinner surfaces almost immediately on any call that is not
instant: prompt feedback makes `mpm` feel responsive from the start rather than
stalled during the first second. Only the quickest calls (cached version probes,
trivial metadata queries) finish within this delay and stay silent; anything
slower (a `guix search`, a source build) shows the spinner right away.
"""

STILL_CALL_MARKER: Final = "·"
"""Marker opening the static line a call held still prints in place of its spinner.

A call that may raise a hidden `sudo` prompt cannot animate (see
`_hidden_prompt_risk`), so it prints its spinner's label once instead, before
the child starts. Deliberately not a spinner frame: a frozen `⠋` reads as a
hung animation, where a neutral dot reads as a line that is not meant to move.
"""

STILL_CALL_HINT: Final = "may ask for your password"
"""Hint closing the static line of a call held still, faint like a timer.

It says why the line does not move and what may appear below it. It says
"may", since most such calls never escalate, and it never tells the user to
type, for the reason the stall notice does not: the prompt may never come.
"""

ITALIC_CAPABLE_TERMS: Final = ("xterm", "tmux")
"""`TERM` prefixes whose terminfo declares the italic capability (`sitm`).

An allow-list, because the terminals that *lack* italic outnumber the ones that
have it: `infocmp` reports no `sitm` for the `screen`, `linux`, `vt`, `ansi`,
`rxvt`, `Eterm`, `cons25` and `sun` entries, against `xterm` and `tmux` which
declare `sitm=\\E[3m`. Missing the capability is not benign: SGR `3` is then
undefined rather than ignored, and some terminals render it as reverse video.

The two prefixes cover what modern emulators actually export, `xterm-256color`
being the default of iTerm2, Apple Terminal, VS Code and Alacritty, and
`xterm-kitty` / `xterm-ghostty` the exceptions that ship their own entry. A
terminal outside them (`wezterm`, an `alacritty` entry where it is installed)
loses the italic and keeps the plain rendering, which costs emphasis and never
correctness. See `_spinner_label()`.
"""


def _styling_enabled() -> bool:
    """Whether the spinner label may carry ANSI attributes.

    {func}`click_extra.style` is {func}`click.style` and paints unconditionally,
    so the label resolves the gate itself, in the order a spinner resolves its
    own: the invocation's color first, then the environment through
    {func}`~click_extra.color.resolve_color_env`, then TTY detection on the
    stream the spinner draws to. The invocation's color comes through
    {func}`~click_extra.color.invocation_color`, not `ctx.color`: trail lines are
    composed on the dispatch's worker threads, which the thread-local command
    context does not reach, so `--no-color` would otherwise stop at the main
    thread.

    The still-call line of `CLIExecutor._spawn` is what needs the gate.
    {func}`click.echo` prints it, and strips escapes off a terminal alone: on a
    worker thread it cannot read the invocation's color. A spinner frame and a
    trail line no longer depend on it, since
    {class}`click_extra.spinner.Spinner` and
    {class}`click_extra.trail.OperationTrail` drop every escape when color is
    off, the ones embedded in a label or a trail message included. The module
    docstring holds the plan to narrow this gate.
    """
    color = invocation_color()
    if color is not None:
        return color
    from_env = resolve_color_env()
    if from_env is not None:
        return from_env
    return is_a_tty(sys.stderr)


def _lean_command(
    cmd_args: Iterable[str],
    cli_path: Path | str | None = None,
    pre_args: tuple[str, ...] = (),
    post_args: tuple[str, ...] = (),
) -> str:
    """Render an argv as the command a spinner label shows.

    Three reductions turn the resolved argv into something that fits a terminal
    line, none of which drop an argument that varies with the operation:

    - The binary is shown by its base name, the directory it was found in being
      what {attr}`~CLIExecutor.cli_path` already answers.
    - {attr}`~CLIExecutor.pre_args` and {attr}`~CLIExecutor.post_args` are
      dropped. They are the manager's static plumbing (`npm`'s `--no-fund
      --no-audit`, `cargo`'s `--color never`) and its scope selector (`--cask`,
      `--formula`, `--global`), and the label's own manager ID already names
      that scope. It takes `npm`'s longest call from 127 columns to 62.
    - The escalation prefix, when one is present, is kept: a call that runs
      through `sudo` should say so.

    The strip is opportunistic, matching the actual prefix and suffix rather than
    slicing by length, so a call that built its argv with `auto_pre_args=False`
    (the version probe) keeps every argument instead of losing a real one.

    ```{caution}
    The result is legible, not runnable: dropping `--formula` widens a `brew
    search` to casks, and dropping `--global` repoints `npm` at the local
    project. `--verbosity INFO` discloses the complete invocation (see
    {func}`click_extra.execution.format_cli_prompt`), and that stays the
    channel to reproduce a call by hand.
    ```

    :param cmd_args: the resolved argv, escalation prefix included.
    :param cli_path: the manager binary, used to split the escalation prefix off.
        Defaults to reading the first argument as the binary.
    :param pre_args: the manager's leading plumbing, dropped when it matches.
    :param post_args: the manager's trailing plumbing, dropped when it matches.
    :return: the rendered command, shell-quoted, or an empty string for an empty
        argv.
    """
    args = [str(arg) for arg in cmd_args]
    if not args:
        return ""
    # Everything ahead of the manager's own binary is the escalator and its
    # arguments: rendered as-is, since a privileged call must read as one.
    split = args.index(str(cli_path)) if str(cli_path) in args else 0
    escalation, binary, body = args[:split], args[split], args[split + 1 :]
    if pre_args and body[: len(pre_args)] == list(pre_args):
        body = body[len(pre_args) :]
    if post_args and body[-len(post_args) :] == list(post_args):
        body = body[: -len(post_args)]
    # The escalator is a binary too, and reads as one by its base name.
    if escalation:
        escalation = [Path(escalation[0]).name, *escalation[1:]]
    return " ".join(shlex.quote(arg) for arg in (*escalation, Path(binary).name, *body))


def operation_subject(manager_id: str, operation: str | None = None) -> str:
    """Name what a manager is doing, as a `manager.operation` attribute path.

    The subject both live indicators show: the per-call spinner of
    `CLIExecutor._make_spinner` and the `✓`/`✘` trail line of
    {func}`~meta_package_manager.dispatch.collect_from_managers`, so one manager
    reads the same whichever of the two is on screen. Shared rather than spelled
    twice, a drift between them being invisible until both are watched at once.

    Only the *subject* is shared. The trail keeps naming the manager alone in its
    command half's place, a trail line covering a whole task where a spinner
    covers one invocation: `cleanup` dispatches several commands per manager, and
    picking one of them to print would be arbitrary.

    :param operation: the stamped `CLIExecutor._active_operation`. A call made
        outside any operation falls back to the bare manager ID.
    """
    return f"{manager_id}.{operation}" if operation else str(manager_id)


def _spinner_label(subject: str, command: str) -> str:
    """Compose the two halves a spinner label shows, styled when allowed.

    The subject is the mpm-side attribute path the call runs under
    (`cask.upgrade_all`), the command is what the system is running right now
    (`brew upgrade --quiet --yes`). Both are needed because neither answers on
    its own: one mpm operation drives several invocations, so the subject alone
    goes static across them, while the command alone drops the manager a shared
    binary is acting for (`brew` serves both `brew` and `cask`).

    The subject takes the theme's `invoked_command` slot, the same paint the
    `✓`/`✘` trail gives a manager ID (see
    {func}`~meta_package_manager.dispatch.collect_from_managers`), so one manager
    reads the same whichever of the two indicators is on screen. The command
    takes italic instead of a color, marking it as the verbatim thing being
    executed: every hue on this stream already carries a status (green for a
    success, red for a failure, yellow for a warning, blue for a debug line), and
    a command is none of them. Italic degrades to plain on a terminal that
    declares no `sitm` (see {data}`ITALIC_CAPABLE_TERMS`), where the painted
    subject still separates the halves, and both degrade to plain text when
    {func}`_styling_enabled` says no.

    :param subject: the mpm-side attribute path, never empty.
    :param command: the rendered command, or an empty string to label the subject
        alone.
    :return: the label, ANSI escape sequences included when styling applies.
    """
    if not _styling_enabled():
        return f"{subject}: {command}" if command else subject
    styled = theme().invoked_command(subject)
    if not command:
        return styled
    if os.environ.get("TERM", "").startswith(ITALIC_CAPABLE_TERMS):
        return f"{styled}: {style(command, italic=True)}"
    return f"{styled}: {command}"


def elapsed_clock(seconds: float) -> str:
    """Render how long a finished call took the way a running spinner shows it.

    The same ` (2.3s)` fragment the spinner's timer draws, faint when styling
    is allowed, so a `✓`/`✘` trail line closes on the clock its spinner was
    counting.

    The elapsed time is the least important part of the line, and the faint
    attribute (SGR `2`) says so without spending a color: every hue on this
    stream already carries a status, which is the same reason
    `_spinner_label()` leaves the command uncolored. Faint also beats
    `bright_black` for the job, that being a color rather than an attribute.
    """
    clock = f" ({format_duration(seconds)})"
    return style(clock, dim=True) if _styling_enabled() else clock


class CLIExecutor:
    """Locate a manager's CLI on the system and run it.

    Mixin inherited by {class}`meta_package_manager.manager.PackageManager`. Owns the
    CLI-invocation configuration (names, search paths, environment, arguments, timeout)
    and the engine that searches for the binary, executes it, captures and normalizes
    its output, accumulates errors, and parses its self-reported version.
    """

    cli_names: tuple[str, ...]
    """List of CLI names the package manager is known as.

    This list of recognized CLI names is ordered by priority. That way we can influence
    the search of the right binary.

    ..hint::
        This was helpful in the case of the Python transition from 2.x to 3.x, where
        multiple versions of the same executable were named `python` or `python3`.

    By default, this property's value is derived from the manager's ID (see the
    `MetaPackageManager.__init__` method above).
    """

    cli_search_path: tuple[str, ...] = ()
    """List of additional path to help {program}`mpm` hunt down the package manager CLI.

    Must be a list of strings whose order dictates the search sequence.

    Most of the time unnecessary:
    {attr}`meta_package_manager.execution.CLIExecutor.cli_path` works well on all
    platforms.
    """

    extra_env: ClassVar[TEnvVars | None] = None
    """Additional environment variables to add to the current context.

    Automatically applied on each
    {meth}`meta_package_manager.execution.CLIExecutor.run_cli` calls. An
    `extra_env` override in `[mpm.overrides.<id>]` adds its variables to these,
    and its value wins for a name both set.

    They sit over {data}`~meta_package_manager.shell_env.FORCED_LOCALE_ENV`,
    which every spawned command gets: a manager setting `LC_ALL` here replaces
    the forced locale.
    """

    pre_cmds: tuple[str, ...] = ()
    """Global list of pre-commands to add before before invoked CLI.

    Automatically added to each
    {meth}`meta_package_manager.execution.CLIExecutor.run_cli` call.

    Used to prepend [sudo](https://www.sudo.ws) or other system utilities.
    """

    pre_args: tuple[str, ...] = ()
    post_args: tuple[str, ...] = ()
    """Global list of options used before and after the invoked package manager CLI.

    Automatically added to each
    {meth}`meta_package_manager.execution.CLIExecutor.run_cli` call.

    Essentially used to force silencing, low verbosity or no-color output.
    """

    operation_extra_args: Mapping[str, tuple[str, ...]] = MappingProxyType({})
    """User arguments for the commands of one operation, keyed by operation name.

    Filled from the `extra_args` of each `[mpm.overrides.<id>.operations.<name>]`
    table of the configuration. {meth}`build_cli` adds the entry of the operation in
    flight (see `_operation_key`) after the command's own arguments, before
    {attr}`post_args`. An entry reaches the commands of its operation alone, where
    {attr}`post_args` reaches every call: a flag that one subcommand accepts and the
    others reject, like `brew upgrade --greedy`, breaks nothing else.
    """

    version_cli_options: tuple[str, ...] = ("--version",)
    """CLI options used to produce the version of the package manager.

    The raw output produced by the package manager CLI will be parsed with the
    {attr}`version_regexes <meta_package_manager.execution.CLIExecutor.version_regexes>`
    below to extract the version number.
    """

    version_cli: str | None = None
    """Alternate binary probed for the manager's version, instead of the main CLI.

    Some manager suites expose no version flag on any of their own binaries (OpenBSD's
    `pkg_add`/`pkg_info`, Solaris' `pkgadd`/`pkginfo`): they ship with the base
    system and are versioned with the OS itself. Naming a `version_cli` (like
    `uname`) makes the version probe run that binary with
    {attr}`version_cli_options` and parse its output with
    {attr}`version_regexes`, while every operation keeps using the manager's own
    {attr}`cli_path`. The binary is resolved with
    {meth}`~meta_package_manager.execution.CLIExecutor.which`; the version resolves
    to `None` (manager not {attr}`fresh
    <meta_package_manager.manager.PackageManager.fresh>`) when it is not found.
    """

    version_regexes: tuple[str, ...] = (r"(?P<version>\S+)",)
    """Regular expressions used to extract the version number.

    This property must be a tuple of strings, each of which is a valid regular
    expression that must contain a
    [group](https://docs.python.org/3/howto/regex.html#non-capturing-and-named-groups)
    named `<version>`.

    The first of these regexes producing a match and returning non-empty `<version>`
    group will be used as the version string of the package manager.

    That version string will then be sanitized and normalized by
    {attr}`meta_package_manager.execution.CLIExecutor.version`.

    By default match the first part that is space-separated.

    ```{caution}
    These regexes are compiled with {data}`re.MULTILINE` only. They are
    *not* compiled with {data}`re.VERBOSE`, so literal whitespace in the
    pattern is significant and matches whitespace in the CLI output.
    ```
    """

    version_from_stderr: bool = False
    """Search `<stderr>` too for the version, after `<stdout>`.

    Some tools print their version on `<stderr>` and leave `<stdout>` empty:
    LURE reaches Go's builtin `println`, and roswell prints its banner there.
    The probe reads the return value of {meth}`run_cli`, which is `<stdout>`
    alone, so it would find nothing and leave such a manager permanently
    unavailable.

    Both streams are searched, `<stdout>` first, rather than `<stderr>` alone: a
    version that moves to `<stdout>` in a later release must not take the
    manager offline. Off by default on purpose. A tool that prints nothing on
    `<stdout>` when broken often prints a warning on `<stderr>`, and the default
    {attr}`version_regexes` would read a version out of that warning.
    """

    stderr_noise: re.Pattern[str] | None = None
    """Lines of `<stderr>` that report no failure, like a tool's routine warnings.

    The failure gate of
    {meth}`~meta_package_manager.execution.CLIExecutor.run` drops them before it
    reads `<stderr>`. A non-zero exit whose `<stderr>` holds nothing else then
    reads as a status, the way a silent `<stderr>` already does, and the
    diagnosis of a real failure keeps only the lines that explain it. The run
    snapshot keeps the whole stream. `None` keeps every line.
    """

    start_failure_code: int | None = None
    """Exit code of a CLI that stopped before it read its command.

    A run that ends on this code with no output did nothing, so
    {meth}`~meta_package_manager.execution.CLIExecutor.run` starts it again, up to
    {data}`~meta_package_manager.execution.START_ATTEMPTS` times in all. If the last
    attempt ends the same way, the run is a failure, although its `<stderr>` is
    empty. `None` names no such code.
    """

    stop_on_error: bool = False
    """Tell the manager to either raise or continue on errors."""

    dry_run: bool = False
    """Do not actually perform any action, just simulate CLI calls."""

    plan: bool = False
    """Capture state-changing CLI calls for inspection instead of running them.

    Set by `mpm --plan`. Unlike {attr}`dry_run` (which simulates *every* call,
    read-only queries included), plan mode lets the read-only queries (`installed`,
    `outdated`, `search`) run for real so the resolved plan reflects actual
    system state, and records only the state-changing commands (see
    `_MUTATING_OPERATIONS`) into {data}`PLAN_RECORDER`.
    """

    timeout: int | None = None
    """Maximum number of seconds to wait for a CLI call to complete.

    `None` means the user expressed no explicit preference: the effective cap is
    then resolved per-operation by `_resolve_timeout()` from
    {data}`OPERATION_TIMEOUTS`. A non-`None` value (the `--timeout` flag or a
    per-manager override) wins for every operation.
    """

    _active_operation: str | None = None
    """Name of the operation this manager is currently performing.

    Stamped by `_select_managers`
    just before the manager is handed to a subcommand, and by the {attr}`version`
    probe. Consumed by {meth}`_resolve_timeout` to pick a per-operation default.
    `None` (no known operation) falls back to {data}`DEFAULT_TIMEOUT`.
    """

    _operation_key: str | None = None
    """Name of the operation whose command the manager builds now, as the
    `[mpm.overrides.<id>.operations]` table spells it.

    Stamped by the wrapper
    {class}`~meta_package_manager.manager.MetaPackageManager` puts around each
    operation method (see
    {data}`~meta_package_manager.manager.OPERATION_KEYS_BY_METHOD`), and read by
    {meth}`active_extra_args`. It is finer than `_active_operation`: one `cleanup`
    runs three categories, `install` also runs `mark_explicit`, and the one-by-one
    fallback of `upgrade_all` builds `upgrade_one` commands. `None` outside the
    operation methods.
    """

    _dormant_sudo: bool = False
    """Whether the command just built carries a privileged marker the policy left off.

    Stamped by {meth}`build_cli` when an operation passes `sudo=True` but
    {func}`~meta_package_manager.sudo._resolved_sudo` keeps escalation off (the dormant
    markers of `pip`, `npm`, `gem` and `cpan`). Consumed by the failure gate of
    {meth}`~meta_package_manager.execution.CLIExecutor.run`, which turns the permission
    error such a call is prone to into the hint naming the scoped opt-in. Per-call
    state, safe for the same reason `_active_operation` is: a manager instance runs one
    command at a time (see `SHARED_LOCK_FAMILIES` in
    {mod}`meta_package_manager.dispatch`).
    """

    progress: bool = False
    """Whether CLI calls may show a progress spinner while they block.

    Set by the CLI to an interactive, human-facing run only (a TTY, no serialized
    output, not at DEBUG verbosity). Even when `True` the spinner still
    self-suppresses off a TTY: see `_make_spinner()`. Defaults to `False` so
    programmatic use stays silent.
    """

    cooldown: timedelta | None = None
    """Minimum age a release must have before it can be installed or upgraded.

    When set, the manager refuses to bring in any package version published more
    recently than `cooldown` ago. This is a mitigation against supply-chain
    attacks: a malicious release is typically detected and pulled within days of
    publication, so a waiting period keeps freshly-published (and potentially
    compromised) versions out of the system. `None` disables the gate.

    The pool's selection sets it on every manager per run, from `--cooldown` and the
    `[mpm.cooldown]` configuration. A `cooldown` key in a `[mpm.overrides.<id>]`
    section pins it for one manager and keeps precedence over that resolution.
    `--cooldown off` still lifts a pinned window through
    {attr}`~meta_package_manager.execution.CLIExecutor.cooldown_policy`, unless an
    override pins the policy too.

    Only managers able to enforce a release-age limit honor this, natively
    through {attr}`cooldown_env_var` or through the per-package release-date
    probe of
    {meth}`~meta_package_manager.manager.PackageManager.release_date`; see
    {attr}`supports_cooldown`.
    """

    cooldown_policy: CooldownPolicy | None = None
    """Per-manager enforcement posture of an active release-age {attr}`cooldown`.

    `None` (the default) inherits the policy resolved from `--cooldown` and the
    `[mpm.cooldown]` configuration, which the pool's selection applies to every
    manager per run. Pin it explicitly through a `[mpm.overrides.<id>]` override,
    which keeps precedence over the global resolution: `enforce` holds the
    manager fail-closed even under a best-effort run, `best-effort` waives the
    requirement and runs it without the safeguard, and `off` exempts it from
    the gate entirely, suppressing the cutoff injection even where the manager
    could honor one.
    """

    sudo: bool | None = None
    """User escalation policy: run this manager's privileged commands with `sudo`.

    `None` (the default) means the user expressed no preference, so the built-in
    {attr}`default_sudo` decides. `True`/`False` force escalation on or off for
    every operation this manager marks privileged (a `build_cli(..., sudo=True)` call).
    Set globally by `mpm --sudo` / `mpm --no-sudo` and per manager by the
    `[mpm.overrides.<id>] sudo` config key, the latter winning (see
    `_select_managers`).

    Only privileged operations are ever escalated, and only on a host carrying an
    escalator. Carrying one is the whole platform test, Windows included, since `gsudo`
    and Microsoft's `sudo.exe` give it one. A manager that escalates *internally*
    ({attr}`internal_sudo`) has no such markers and is never wrapped in `sudo` by `mpm`:
    its own `sudo` reuses the credential cache when
    {func}`~meta_package_manager.sudo.prime_sudo` finds it already warm, and is
    otherwise covered by the silent-call notice in
    {meth}`~meta_package_manager.execution.CLIExecutor.run`.
    """

    default_sudo: bool = False
    """Built-in escalation default, used when
    {attr}`~meta_package_manager.execution.CLIExecutor.sudo` is `None`.

    `False` on the base: most managers install into user-writable trees and never need
    root. The system package managers whose privileged operations require root (`apt`,
    `dnf`, `pacman`, `zypper`, ...) set this to `True` so their
    `build_cli(..., sudo=True)` operations escalate out of the box, while staying
    switchable off through {attr}`~meta_package_manager.execution.CLIExecutor.sudo`
    (`--no-sudo` or config) for rootless setups.
    """

    internal_sudo: bool = False
    """Marks a manager whose CLI invokes `sudo` itself mid-run.

    Homebrew `cask` runs it from installer artifacts, `fink` re-execs its
    root commands through it, and the AUR helpers call `sudo pacman` for their
    install steps. mpm never wraps such a manager's commands: either none of its
    operations carry a `build_cli(..., sudo=True)` marker (`cask`, `fink`),
    or its `default_sudo = False` policy leaves the markers it inherits
    unescalated (the AUR helpers). Running the tool under `sudo` is often
    forbidden outright (`brew` refuses root, `makepkg` refuses to build).
    Consumed by {func}`~meta_package_manager.sudo.prime_sudo`, whose
    opportunistic probe keeps an already-warm credential cache alive for these
    internal escalations, and by the silent-call notice in
    {meth}`~meta_package_manager.execution.CLIExecutor.run`, which flags a
    possibly-hidden password prompt on a cold cache.

    Forcing `sudo = true` on such a manager (config key or `--sudo`) still
    never wraps its commands, but does promote it into the up-front prompt path of
    {func}`~meta_package_manager.sudo.prime_sudo`, unless the tool drops the
    cached credentials itself
    ({attr}`~meta_package_manager.execution.CLIExecutor.resets_sudo_timestamp`).
    """

    internal_sudo_operations: ClassVar[frozenset[str]] = _MUTATING_OPERATIONS
    """Operations in which an internal escalator may run its own `sudo`.

    Every mutating operation by default: `fink` re-execs `fink selfupdate` and
    `fink cleanup` through `sudo` like its installs, `shelly` escalates in each
    mutating verb, and the AUR helpers call `sudo pacman` to refresh their
    databases. (`restore` stamps `"install"`, so it is covered.) A manager
    narrows the set when some of its commands never escalate, like `cask`.

    Matched against `_active_operation` by `_hidden_prompt_risk` and
    `_spends_warm_cache`. On a terminal with a cold credential cache, a call in
    one of these operations runs last, without a spinner and under the stall
    watchdog, so the prompt of the tool's own `sudo` is answerable. Detached
    like any other call, that `sudo` [has no terminal to ask
    on](https://github.com/sudo-project/sudo/blob/f2f340938e51f9f12b29b72507d9edca8cb98abc/src/tgetpass.c#L128-L146)
    and gives up at once. On a warm cache, the call stays in the session of the
    terminal, where that `sudo` can spend the cached credentials. `mpm` handles
    a tool that drops them itself ({attr}`resets_sudo_timestamp`) as on a cold
    cache.

    Only read on a manager marked {attr}`internal_sudo`.
    """

    resets_sudo_timestamp: bool = False
    """Marks an internal escalator whose CLI drops the cached credentials itself.

    Homebrew runs `sudo --reset-timestamp` on purpose, [when a command first
    needs `sudo`](https://github.com/Homebrew/brew/blob/357e0b1b4e2b30a8e67fcee28058ef2b9057384d/Library/Homebrew/system_command.rb#L145-L155),
    and at the start of every command before `7.0.8`. A warm cache therefore
    never spares the prompt of its own `sudo`. So `_hidden_prompt_risk` holds
    for such a manager whatever the cache holds: a call that can prompt still
    runs last, without a spinner and under the stall watchdog. A forced
    `sudo = true` asks no password up front for it either:
    {func}`~meta_package_manager.sudo.prime_sudo` warns that the policy does
    nothing.

    Only read on a manager marked {attr}`internal_sudo`.
    """

    privileged_operations: ClassVar[frozenset[str]] = frozenset()
    """Operations with at least one command this manager marks privileged.

    Keyed by the {class}`~meta_package_manager.capabilities.Operations` member
    name, like
    {attr}`~meta_package_manager.manager.PackageManager.operation_notes`. An
    operation belongs here when a method implementing it passes `sudo=True` to
    {meth}`~meta_package_manager.execution.CLIExecutor.run_cli` or
    {meth}`~meta_package_manager.execution.CLIExecutor.build_cli`, with the
    method-to-operation map of
    {data}`~meta_package_manager.capabilities.METHOD_OPERATIONS`. Those commands
    are the only ones the escalation policy
    ({attr}`~meta_package_manager.execution.CLIExecutor.sudo`, else
    {attr}`~meta_package_manager.execution.CLIExecutor.default_sudo`) wraps in
    the escalator. A definition derives the set from the operations it marks
    `sudo = true`.

    {func}`~meta_package_manager.sudo.prime_sudo` reads it to prompt only for
    the managers that escalate a command of the current run. With
    `[mpm.overrides.gem] sudo = true`, `mpm sync` asks for no password: the
    `gem sources --update` command of `sync` carries no marker.
    `test_privileged_operations` holds the set to the markers in the method
    bodies.
    """

    cooldown_env_var: ClassVar[str | None] = None
    """Environment variable this manager reads to honor a {attr}`cooldown`.

    `None` (the default) means the manager has no native release-age mechanism
    to feed through the environment; it may still honor a cooldown through the
    per-package release-date probe (see `_probes_release_date`). A
    subclass that sets this string advertises native support (see
    {attr}`supports_cooldown`); the value produced by {meth}`cooldown_env_value`
    is then injected into the environment of every CLI call.
    """

    windows_creation_flags: int = 0
    """Additional Windows process creation flags OR-ed with `CREATE_NO_WINDOW`.

    Use this on individual managers to control how their subprocess is attached
    to the calling process's console. For example, setting this to
    `subprocess.DETACHED_PROCESS` (`0x8`) fully detaches the child from the
    parent's console. Any grandchild process (like a COM server or installer EXE)
    that calls `GenerateConsoleCtrlEvent(0)` on exit will then fail silently
    because there is no console to broadcast to.

    No-op on non-Windows platforms (`getattr` returns `0` for Windows-only flags).
    """

    windows_processes_to_cleanup: tuple[str, ...] = ()
    """Windows process image names to forcibly terminate after each CLI call.

    When a package manager spawns grandchild processes that outlive the direct
    subprocess (like winget's `WindowsPackageManagerServer.exe` COM server),
    those orphans can linger and consume resources. List the image names here so
    they are killed after `communicate()` returns.

    No-op on non-Windows platforms.
    """

    cli_errors: list[CLIError]
    """Accumulate all CLI errors encountered by the package manager.

    Every {class}`CLIError` produced by
    {meth}`~meta_package_manager.execution.CLIExecutor.run` lands here, whether or not
    it is also raised: a failure the caller goes on to swallow
    ({meth}`~meta_package_manager.manager.PackageManager.installed_or_empty` and its
    peers) is still a failure this manager committed, and the end-of-run summary, the
    serialized `errors` payload and the ✓/✘ trail all read this list to say so.

    Recording only the non-raising half made a manager's visibility hinge on
    whether its query happened to pass `must_succeed`: {command}`mpm list` printed
    "Could not list installed packages." and still scored the manager ✓, leaving
    it out of the closing count.

    A failed {data}`VERSION_PROBE` stays out, whether its binary answered with an
    error or could not be spawned at all, and is the only thing that does.
    The probe is a liveness question about whatever binary {attr}`cli_path`
    resolved in `PATH`, not work the user asked for, and
    {attr}`~meta_package_manager.manager.PackageManager.unavailable_reason`
    already reports its answer. Kept here, it named a manager mpm had correctly
    dropped in the end-of-run summary of every command, on every host where an
    unrelated binary shadows a manager's name: PearCleaner's `pear` symlink had
    {command}`mpm outdated` warn about a PHP manager the user never installed
    ([issue 2119](https://github.com/kdeldycke/meta-package-manager/issues/2119)).
    A probe that never completed keeps its entry, a timeout or an interrupt
    being plumbing rather than a verdict: that path appends from `_spawn` and
    never reaches the gate.
    """

    _last_run: tuple[int, str, str] | None = None
    """`(exit code, <stdout>, <stderr>)` of the most recent completed run.

    The run is {meth}`~meta_package_manager.execution.CLIExecutor.run`.

    `None` until a run completes, and reset to `None` at the start of each run, so a
    spawn that never finished (timeout, interrupt, missing binary) leaves no stale
    result behind. Consumed by
    {meth}`meta_package_manager.manager.PackageManager.doctor`, whose health verdict is
    the exit code alone and whose report merges both streams: the return value of
    {meth}`~meta_package_manager.execution.CLIExecutor.run` carries neither. Safe to
    read right after the call under mpm's dispatch model, where a manager never runs two
    of its own invocations at once.
    """

    run_cache: dict[tuple, tuple[int, str, str]] | None = None
    """Optional cache that de-duplicates identical CLI runs across a lane's managers.

    `None` by default, which disables caching: every
    {meth}`~meta_package_manager.execution.CLIExecutor.run` call spawns its own
    subprocess. Two callers install a shared dict, each for the duration of one lane:

    - {func}`meta_package_manager.dispatch.dispatch`, on every multi-manager
      lock-family lane (see
      {data}`meta_package_manager.dispatch.SHARED_LOCK_FAMILIES`), so `brew` and
      `cask` both running `brew update` for {command}`mpm sync` spawn it once.
    - {func}`meta_package_manager.dispatch.warm_availability`, on every
      version-probe lane (see
      {func}`meta_package_manager.dispatch.merge_into_probe_lanes`), so `brew` and
      `cask` both probing `brew --version` spawn it once too.

    The replay still walks {meth}`~meta_package_manager.execution.CLIExecutor.run`'s
    logging and failure gate, so a failed shared command is attributed to every member.
    Keyed on the resolved command line, its environment and whether the operation in
    flight changes the system (see `_MUTATING_OPERATIONS`), so only genuinely identical
    invocations collapse.

    A cached read holds until the lane changes the system. A state-changing command
    that runs for real first drops every read its lane cached, so the next one
    spawns again and observes what the command did. The two readings of
    {class}`~meta_package_manager.cli.ChangeReport` depend on it: both run one
    command line, and a second reading replayed from the first reports that
    nothing moved. The results of state-changing commands stay for the whole
    lane, their replay being the purpose of the cache, and are never served to a
    read. A command that `mpm --plan` captures or `mpm --dry-run` simulates changes
    nothing, and drops nothing.

    ```{caution}
    Not thread-safe, and it does not need to be: both callers bind a cache to a lane,
    and {func}`click_extra.jobs.run_lanes` runs a lane's items serially on a
    single worker. Handing one dict to managers that run *concurrently* would race
    two peers into spawning the same command anyway, losing the de-duplication rather
    than corrupting anything, so the lane is what makes the cache work at all.
    ```
    """

    def __init__(self) -> None:
        """Initialize `cli_errors` list."""
        self.cli_errors = []

    @property
    def supports_cooldown(self) -> bool:
        """Whether this manager can enforce a release-age {attr}`cooldown`.

        Either natively, by injecting {attr}`cooldown_env_var` into every CLI
        call, or through the per-package release-date probe advertised by
        `_probes_release_date`.
        """
        return self.cooldown_env_var is not None or self._probes_release_date()

    @property
    def skipped_by_cooldown(self) -> bool:
        """Whether the {attr}`cooldown` keeps this manager from any new release.

        That is a manager that cannot enforce an active window (see
        {attr}`supports_cooldown`), under the `enforce` policy, which is the default.
        {func}`~meta_package_manager.cli_maintenance.cooldown_permits` logs the skip,
        and {func}`~meta_package_manager.sudo.prime_sudo` asks no password for it.
        """
        return (
            self.cooldown is not None
            and not self.supports_cooldown
            and self.cooldown_policy in (None, CooldownPolicy.enforce)
        )

    def _probes_release_date(self) -> bool:
        """Whether a per-package release-date probe backs the {attr}`cooldown`.

        Always `False` at this level: the executor knows nothing of package
        operations. {class}`~meta_package_manager.manager.PackageManager`
        overrides this to advertise the managers implementing the
        {meth}`~meta_package_manager.manager.PackageManager.release_date`
        probe, which is what lets a manager without any native release-age
        knob still enforce the gate package by package.
        """
        return False

    def cooldown_env_value(self) -> str:
        """Render {attr}`cooldown` as the value of {attr}`cooldown_env_var`.

        Defaults to the RFC 3339 timestamp of the most recent release date still
        allowed, i.e. now minus the cooldown. Managers whose environment variable
        expects another format (a number of minutes, a bare day count, ...) override
        this.
        """
        assert self.cooldown is not None
        cutoff = datetime.now(tz=UTC) - self.cooldown
        return cutoff.isoformat()

    def cooldown_rounded_up(self, unit_seconds: int) -> str:
        """Render {attr}`cooldown` as a count of `unit_seconds`-long units.

        The count is an integer, rounded up.

        Helper for the {meth}`cooldown_env_value` overrides of managers whose native
        release-age knob expects a unit count rather than the default RFC 3339 timestamp
        (npm's day-based `min-release-age`, pnpm's minute-based `minimumReleaseAge`).
        Sub-unit cooldowns round up so the gate over-protects rather than silently
        collapsing to `0` (the "no cooldown" sentinel).
        """
        assert self.cooldown is not None
        return str(math.ceil(self.cooldown.total_seconds() / unit_seconds))

    def cooldown_env(self) -> TEnvVars:
        """Environment fragment enforcing the {attr}`cooldown`, empty when inactive.

        Returns an empty mapping unless a {attr}`cooldown` is set *and* the manager
        supports it *and* its {attr}`cooldown_policy` has not exempted it (`off`).
        Merged into the environment of every
        {meth}`~meta_package_manager.execution.CLIExecutor.run` call.
        """
        if (
            self.cooldown is None
            or self.cooldown_env_var is None
            or self.cooldown_policy is CooldownPolicy.off
        ):
            return {}
        return {self.cooldown_env_var: self.cooldown_env_value()}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """Register a subclass that defines `owns_missing_shim`.

        See `_SHIM_OWNERS`.
        """
        super().__init_subclass__(**kwargs)
        if "owns_missing_shim" in vars(cls):
            _SHIM_OWNERS.append(cls)

    @classmethod
    def owns_missing_shim(cls, file: Path) -> bool:
        """Whether `file` is a shim of this manager for a tool it has not installed.

        Running such a shim installs the tool, and a version probe is such a run,
        so {meth}`~meta_package_manager.execution.CLIExecutor.search_all_cli` skips
        `file` when any manager claims it. `False` on the base. A manager that
        serves its tools through shims overrides it, like
        {class}`~meta_package_manager.managers.mise.Mise`.

        A host-probing method: the documentation generators must never call it.
        """
        return False

    def search_all_cli(
        self,
        cli_names: Iterable[str],
        env=None,
    ) -> Generator[Path, None, None]:
        """Search for all binary files matching the CLI names, in all environment path.

        This is like our own implementation of `shutil.which()`, with the difference
        that it is capable of returning all the possible paths of the provided file
        names, in all environment path, not just the first one that match. And on
        Windows, prevents matching of CLI in the current directory, which takes
        precedence on other paths.

        Returns all files matching any `cli_names`, by iterating over all folders in
        this order:

        * folders provided by {attr}`cli_search_path
          <meta_package_manager.execution.CLIExecutor.cli_search_path>`,
        * then in all the default places specified by the environment variable (i.e.
          `os.getenv("PATH")`).

        Only returns files that exist and are not empty. Inaccessible search paths
        and candidates are skipped. So is a shim that a manager serves for a tool it
        has not installed, as running it would install the tool: see
        {meth}`~meta_package_manager.execution.CLIExecutor.owns_missing_shim`.

        ```{caution}

        Symlinks are not resolved, because some manager like [Homebrew on Linux relies
        on some sort of symlink-based
        trickery](https://github.com/kdeldycke/meta-package-manager/pull/188) to set
        environment variables.
        ```
        """
        # Check CLI names are not path, but plain filenames.
        for cli_name in cli_names:
            assert not os.path.dirname(
                cli_name,
            ), f"CLI name {cli_name} contains path separator {os.path.sep}."

        # Validates each search path.
        for cli_search_path in self.cli_search_path:
            assert os.pathsep not in cli_search_path, (
                f"Search path {cli_search_path} contains "
                f"environment path separator {os.pathsep}."
            )

        # By default, the filename to search for is the case-sensitive CLI name.
        search_filenames = list(cli_names)
        # But on Windows, there is this special `PATHEXT` environment variable to
        # tell you what file suffixes are executable. We have to search for any
        # variation of the CLI name with any of these suffixes.
        # Code below is inspired by the original implementation of `shutil.which()`:
        # https://github.com/python/cpython/blob/8d46c7e/Lib/shutil.py#L1478-L1491
        on_windows = is_any_windows()
        if on_windows:
            # `_WIN_DEFAULT_PATHEXT` is private, so fall back to our own copy
            # rather than crash the whole detection if a release drops it.
            win_pathext = getattr(shutil, "_WIN_DEFAULT_PATHEXT", WIN_DEFAULT_PATHEXT)
            pathext_source = os.getenv("PATHEXT") or win_pathext
            pathext = list(
                dict.fromkeys(ext for ext in pathext_source.split(os.pathsep) if ext)
            )
            search_filenames = []
            for cli_name in cli_names:
                # See if the given file matches any of the expected path extensions.
                # This will allow us to short circuit when given "python.exe".
                # If it does match, only test that one, otherwise we have to try
                # others.
                if any(cli_name.lower().endswith(ext.lower()) for ext in pathext):
                    search_filenames.append(cli_name)
                else:
                    search_filenames.extend(f"{cli_name}{ext}" for ext in pathext)
        search_filenames = list(dict.fromkeys(search_filenames))

        # Normalize only for deduplication; keep the original paths for discovery.
        search_path_list: list[Path] = []
        seen_search_paths: set[str] = set()
        # Manager-specific search path takes precedence over default environment.
        for raw_path in (*self.cli_search_path, *os.get_exec_path(env=env)):
            search_path = Path(raw_path)
            try:
                # Unlike `Path.resolve()` before Python 3.13, `os.path.realpath()`
                # returns a symlink loop as is instead of raising `RuntimeError`.
                normalized_path = os.path.normcase(os.path.realpath(search_path))
                if normalized_path in seen_search_paths:
                    continue
                seen_search_paths.add(normalized_path)
                if not search_path.is_dir():
                    continue
            except OSError as error:
                logging.debug(f"Skip CLI search path {search_path}: {error}")
                continue
            search_path_list.append(search_path)

        logging.debug(
            "Search for "
            + ", ".join(theme().invoked_command(cli) for cli in search_filenames)
            + " in:\n"
            + "\n".join(str(p) for p in search_path_list)
        )

        for search_path in search_path_list:
            for filename in search_filenames:
                file = search_path / filename
                # Windows App Execution Aliases can be reparse points without
                # a regular file's type or size, so accept them without stat().
                try:
                    if on_windows:
                        # Only a native Windows Python fills `st_file_attributes`.
                        attributes = getattr(file.lstat(), "st_file_attributes", 0)
                        if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                            logging.debug(
                                "CLI found at "
                                f"{highlight_cli_name(file, cli_names)} "
                                "(reparse point)"
                            )
                            yield file
                            continue
                    file_stat = file.stat()
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError as error:
                    # Skip any other failure, a symlink loop included, as
                    # `shutil.which()` does.
                    logging.debug(f"Skip CLI candidate {file}: {error}")
                    continue
                if not stat.S_ISREG(file_stat.st_mode) or not file_stat.st_size:
                    continue
                owner = next(
                    (owner for owner in _SHIM_OWNERS if owner.owns_missing_shim(file)),
                    None,
                )
                if owner is not None:
                    logging.debug(
                        f"Skip CLI candidate {file}: a shim of {owner.__name__} for a "
                        "tool it has not installed."
                    )
                    continue
                logging.debug(f"CLI found at {highlight_cli_name(file, cli_names)}")
                yield file

    def which(self, cli_name: str) -> Path | None:
        """Emulates the `which` command.

        Based on the `search_all_cli()` method.
        """
        for cli_path_found in self.search_all_cli([cli_name]):
            return cli_path_found
        return None

    def sibling_cli(self, name: str, *, same_dir: bool = False) -> Path:
        """Resolve the path of a sibling binary of the manager's main CLI.

        Some managers ship as a suite of binaries (`xbps-install`/`xbps-query`,
        `pkg_add`/`pkg_info`, emerge's `qlist`): an operation then runs a
        sibling instead of the main CLI. By default the sibling is searched like the
        main CLI itself ({meth}`which`, honoring {attr}`cli_search_path`), and
        a missing binary raises {exc}`FileNotFoundError` rather than silently
        falling back to the wrong program.

        `same_dir=True` instead takes the sibling from the directory of
        {attr}`cli_path`, without an existence probe: suites installing all
        their binaries side by side (XBPS, Nix) guarantee the neighbor, and
        resolving it from the same directory can never mix two installations. A
        genuinely missing file then surfaces at spawn time.
        """
        if same_dir:
            assert self.cli_path is not None
            return self.cli_path.parent / name
        sibling_path = self.which(name)
        if not sibling_path:
            msg = f"{name} not found"
            raise FileNotFoundError(msg)
        return sibling_path

    @cached_property
    def cli_path(self) -> Path | None:
        """Fully qualified path to the canonical package manager binary.

        Try each CLI names provided by {attr}`cli_names
        <meta_package_manager.manager.PackageManager.cli_names>`, in each system path
        provided by {attr}`cli_search_path
        <meta_package_manager.execution.CLIExecutor.cli_search_path>`. In that order.
        Then returns the first match.

        Executability of the CLI will be separately assessed later by the
        {attr}`meta_package_manager.execution.CLIExecutor.executable` property below.
        """
        if self.cli_names is not None:
            for cli_path in self.search_all_cli(self.cli_names):
                return cli_path
        return None

    @cached_property
    def version(self) -> TokenizedString | None:
        """Invoke the manager and extract its own reported version string.

        Returns a parsed and normalized version in the form of a
        {class}`meta_package_manager.version.TokenizedString` instance, read from
        {attr}`~meta_package_manager.execution.CLIExecutor.version_output`.
        """
        output = self.version_output
        if output is None:
            return None
        return self._parse_version(output)

    @cached_property
    def version_output(self) -> str | None:
        """Text of the version probe, which the version regexes search.

        `None` when no probe ran. The probe is skipped on platforms where the
        manager is not supported, even if
        {attr}`~meta_package_manager.execution.CLIExecutor.cli_path` resolved to an
        executable: that binary almost certainly belongs to a different tool that
        happens to share the same name, like GNU `make` on macOS getting matched by
        the FreeBSD `ports` manager, so probing it would either misreport the version
        or surface confusing error output.

        Kept apart from {attr}`~meta_package_manager.execution.CLIExecutor.version`
        so a probe whose output no
        {attr}`~meta_package_manager.execution.CLIExecutor.version_regexes` pattern
        reads can still be shown: `mpm --<id> managers` prints it beside the override
        to test.
        """
        # `supported` is declared on the `PackageManager` subclass, not on
        # this mixin: ty does not see it, but every concrete instance does.
        if not self.supported:  # ty: ignore[missing-attribute]
            return None
        if not self.executable:
            return None
        return self._probe_version()

    def _version_cli_path(self) -> Path | None:
        """The binary that the version probe runs in place of the manager's CLI.

        `None` when {attr}`version_cli` names no binary, or when
        {meth}`~meta_package_manager.execution.CLIExecutor.which` does not find
        it. A manager overrides this to pick one binary among several of that
        name, like the interpreter of its own script.
        """
        if not self.version_cli:
            return None
        return self.which(self.version_cli)

    def _probe_version(self) -> str | None:
        """Run the version probe and return the text to search for the version.

        `None` when the probe cannot run at all: an alternate {attr}`version_cli`
        binary that does not resolve leaves the version unknowable. The returned
        text is `<stdout>`, followed by `<stderr>` when
        {attr}`version_from_stderr` asks for it.
        """
        # An alternate version binary must resolve, or the version is unknowable.
        version_cli_path = None
        if self.version_cli:
            version_cli_path = self._version_cli_path()
            if not version_cli_path:
                logging.debug(f"Version binary {self.version_cli!r} not found.")
                return None
        # Version detection is a fast liveness probe, so tag it as a read-only
        # operation: a wedged binary then trips the short timeout instead of the
        # long mutating one. Safe to leave set: `_select_managers` re-stamps the
        # real operation before any subcommand runs, and an explicit `--timeout`
        # still wins inside `_resolve_timeout`.
        self._active_operation = VERSION_PROBE
        output = self.run_cli(
            self.version_cli_options,
            override_cli_path=version_cli_path,
            auto_pre_cmds=False,
            auto_pre_args=False,
            auto_post_args=False,
            auto_extra_args=False,
            force_exec=True,
        )
        if not self.version_from_stderr:
            return output
        error = self._last_run[2] if self._last_run else ""
        return "\n".join(stream for stream in (output, error) if stream)

    def _parse_version(self, output: str) -> TokenizedString | None:
        """Extract the version from the probe's `output` with {attr}`version_regexes`.

        The first regex producing a non-empty `<version>` group wins. `None`
        when no regex matches, which reads as a manager whose version is
        unknown.
        """
        for regex in self.version_regexes:
            logging.debug(f"Use {regex!r} to extract the version.")
            parts = re.search(regex, output, re.MULTILINE)
            if parts:
                version_string = parts.groupdict().get("version")
                logging.debug(f"Extracted version: {version_string!r}")
                if version_string:
                    parsed_version = parse_version(version_string)
                    logging.debug(f"Parsed version: {parsed_version!r}")
                    if parsed_version:
                        return parsed_version
        # The output goes to the log, so a `--verbosity DEBUG` report carries
        # what a new pattern has to read.
        logging.debug(f"No version found in the probe output: {output!r}")
        return None

    @cached_property
    def executable(self) -> bool:
        """Is the package manager CLI can be executed by the current user?"""
        if not self.cli_path:
            return False
        if not os.access(self.cli_path, os.X_OK):
            logging.debug(
                f"{highlight_cli_name(self.cli_path, self.cli_names)} "
                "is not allowed to be executed.",
            )
            return False
        return True

    @property
    def subject(self) -> str:
        """The `manager.operation` path naming what this manager is doing now.

        Labels every line logged inside an operation (`warning:brew.install:`)
        and names the spinner and the trail line of the same call, so one call
        reads alike on all three. Outside any operation it is the bare ID: see
        {func}`operation_subject`. A line about the manager itself, logged while
        no operation runs (discovery, selection, capability checks), labels it
        with the bare {attr}`~meta_package_manager.manager.PackageManager.id`
        instead.
        """
        return operation_subject(
            self.id,  # ty: ignore[missing-attribute]
            self._active_operation,
        )

    @contextmanager
    def acting_as(
        self,
        operation: str | None = None,
        *,
        stop_on_error: bool | None = None,
    ) -> Generator[None, None, None]:
        """Temporarily adjust the manager's execution state, restoring it on exit.

        `operation` re-stamps `_active_operation` (the per-operation
        timeout and watchdog key) for the duration of the block; `None` leaves
        the current stamp untouched. `stop_on_error` likewise overrides the
        failure policy when set: the per-package state changers run their action
        under `stop_on_error=True` so a botched operation raises and is recorded
        by the caller instead of being silently accumulated.

        The public seam for callers needing a scoped state override: the CLI
        layer must never poke `_active_operation` or {attr}`stop_on_error`
        directly.
        """
        previous_operation = self._active_operation
        previous_stop = self.stop_on_error
        if operation is not None:
            self._active_operation = operation
        if stop_on_error is not None:
            self.stop_on_error = stop_on_error
        try:
            yield
        finally:
            self._active_operation = previous_operation
            self.stop_on_error = previous_stop

    @contextmanager
    def operation_key_scope(self, key: str) -> Generator[None, None, None]:
        """Stamp `_operation_key` with `key` for the duration of the block.

        The previous key comes back on exit. An operation method called from inside
        another, like an `outdated` listing that reads `installed`, thus gets its own
        entry, and the caller gets its entry back after.
        """
        previous = self._operation_key
        self._operation_key = key
        try:
            yield
        finally:
            self._operation_key = previous

    @contextmanager
    def new_errors(self) -> Generator[list[CLIError], None, None]:
        """Collect the {attr}`cli_errors` this manager accumulates inside the block.

        The yielded list is filled when the block exits, whatever the exit: a
        fan-out task reads it after the operation ran to decide whether the
        manager failed its `✓`/`✘` trail line. Only the errors of this block
        are reported, since the pool's instances live for the whole process
        and carry the errors of every previous invocation.
        """
        errors: list[CLIError] = []
        start = len(self.cli_errors)
        try:
            yield errors
        finally:
            errors.extend(self.cli_errors[start:])

    def _resolve_timeout(self) -> int:
        """Resolve the timeout (in seconds) for the current CLI call.

        Precedence, most specific first:

        1. An explicit {attr}`timeout` (the user's `--timeout` flag or a
           per-manager `timeout` override) wins for every operation.
        2. Otherwise the per-operation default keyed on `_active_operation`
           (see {data}`OPERATION_TIMEOUTS`).
        3. An unknown operation falls back to {data}`DEFAULT_TIMEOUT`.
        """
        if self.timeout is not None:
            return self.timeout
        if self._active_operation is None:
            return DEFAULT_TIMEOUT
        return OPERATION_TIMEOUTS.get(self._active_operation, DEFAULT_TIMEOUT)

    def _call_label(self, cmd_args: Iterable[str] = ()) -> str:
        """Name a call on the terminal as `subject: command`.

        Shared by the call's spinner and by the static line a call held still
        prints in its place, so both read the same. See {func}`_spinner_label`
        for the two halves and {func}`_lean_command` for what the rendering drops.

        :param cmd_args: the resolved argv of the call. An empty one labels the
            manager and its operation alone.
        """
        command = _lean_command(cmd_args, self.cli_path, self.pre_args, self.post_args)
        return _spinner_label(self.subject, command)

    def _make_spinner(
        self,
        cmd_args: Iterable[str] = (),
        *,
        animate: bool = True,
    ) -> Spinner:
        """Build a (not-yet-started) progress spinner for the current CLI call.

        The label names both layers of a blocking call, rendering as
        `cask.upgrade_all: brew upgrade --quiet --yes`: the mpm-side attribute
        path the call runs under, then the invocation the system is running for
        it (see {func}`_spinner_label` for why one half cannot stand alone, and
        {func}`_lean_command` for what the rendering drops). The spinner is
        disabled unless {attr}`progress` is set; even then it only animates on a
        TTY (see {class}`click_extra.Spinner`), so it stays silent when output is
        piped or captured.

        :param cmd_args: the resolved argv this spinner covers. An empty one
            labels the manager and its operation alone.
        :param animate: pass `False` to hold the line still whatever
            {attr}`progress` says, for a call whose child may print a prompt of
            its own onto it (see
            `_hidden_prompt_risk`).
        """
        # Append the elapsed time so a long call (a slow `guix search`) reads as
        # "⠙ guix.search: guix search jq (12.3s)" rather than looking stuck. The
        # timer is faint, parentheses included, like the clock closing a trail
        # line: see elapsed_clock().
        return Spinner(
            self._call_label(cmd_args),
            delay=SPINNER_DELAY,
            live="auto" if self.progress and animate else "never",
            timer=True,
            timer_style=Style(dim=True),
        )

    def _cleanup_windows_processes(self) -> None:
        """Terminate the grandchildren this manager leaves behind on Windows.

        See {attr}`windows_processes_to_cleanup`.

        No-op on non-Windows platforms and for managers with no cleanup list.
        """
        if not is_any_windows():
            return
        for proc_name in self.windows_processes_to_cleanup:
            subprocess.run(
                ("taskkill", "/F", "/T", "/IM", proc_name),
                capture_output=True,
                timeout=5,
                check=False,
            )

    def run(
        self,
        *args: TArg | TNestedArgs,
        extra_env: TEnvVars | None = None,
        must_succeed: bool = False,
        answer_yes: bool = False,
    ) -> str:
        """Run a shell command, return the output and accumulate error messages.

        `args` is allowed to be a nested structure of iterables, in which case it will
        be recursively flatten, then `None` will be discarded, and finally each item
        casted to strings.

        Running commands with that method takes care of:
          * disclosing the invocation at `INFO` (the reproducible `$`-prompt
            line with forced environment variables) and streaming the raw output
            live to `DEBUG`, prefixed with the manager ID, via
            {func}`click_extra.execution.run_cli`
          * flagging, on a terminal, the call of an internal escalator that
            goes silent while it may be blocked on a hidden password prompt (see
            `_hidden_prompt_risk` and `_StallWatchdog`)
          * detaching every other call into its own POSIX session and process
            group, so a timeout or Ctrl+C reaps the whole process tree and a
            wedged grandchild cannot linger as an orphan; the flagged call
            above keeps the controlling terminal so its `sudo` prompt stays
            answerable
          * removing ANSI escape codes from
            {attr}`subprocess.CompletedProcess.stdout` and
            {attr}`subprocess.CompletedProcess.stderr`
          * returning ready-to-use normalized strings (dedented and stripped)
          * letting `mpm --dry-run` and `mpm --stop-on-error` have
            expected effect on execution

        The exception above has two more members, which both spend the
        credential cache: a call mpm escalates itself, and the call of an
        internal escalator that may run its own `sudo` on a warm cache (see
        `_spends_warm_cache`). `sudo` keys that cache to the terminal and to its
        session, which a session of its own would hide.

        A call mpm escalates itself leads no process group of its own. So its
        timeout sends `SIGTERM` to `sudo` alone, which forwards it to the command
        it runs. A command that exits on `SIGTERM` ends there. A command that
        ignores it survives the `SIGKILL` that follows the grace period: `sudo`
        cannot forward a `SIGKILL`, and an unprivileged mpm cannot signal the
        command `sudo` runs as root. Such a command keeps its locks. An
        `apt upgrade` that ignores `SIGTERM` keeps `/var/lib/dpkg/lock-frontend`,
        and the next `apt` or `aptitude` call fails on a lock mpm already
        declared finished. A `sleep` shows both outcomes (click-extra `10.4.0`,
        `sudo` `1.9.17p2`).

        :param must_succeed: if `True`, raise
            {class}`meta_package_manager.execution.CLIError` when the command
            fails, regardless of the user-facing {attr}`stop_on_error`
            preference, rather than accumulating the error for an end-of-run
            summary. Use for calls whose output is parsed (JSON, XML, regex),
            where a swallowed failure would be indistinguishable from empty
            results. A non-zero exit that leaves `<stderr>` empty, or holding
            only {attr}`stderr_noise`, is tolerated as a benign status code
            (`npm` and `pnpm outdated` exit `1` when updates exist); only the
            per-package state changers, which run
            under a patched {attr}`stop_on_error`, treat every non-zero exit
            as a failure. See the failure gate below for details.
        :param answer_yes: if `True`, answer yes to each question that the
            command reads from its `stdin`, instead of leaving that `stdin`
            empty. Use for a tool whose non-interactive option takes the default
            answer of a question, where that default is "no".
        """
        # Reset the last-run snapshot so an early return (timeout, interrupt,
        # missing binary) cannot leave a stale result for the consumers below.
        self._last_run = None
        # Casting to string helps serialize Path and Version objects.
        clean_args = args_cleanup(*args)
        # Whether mpm is escalating this call itself, as opposed to a manager
        # escalating internally. Drives both the session isolation of the spawn
        # below and the tailored credential hint of the failure gate.
        escalator = next(
            (
                e
                for e in ESCALATORS
                if clean_args[: len(e.escalate_args)] == e.escalate_args
            ),
            None,
        )
        is_escalation = escalator is not None
        # Enforce the release-age cooldown by injecting the manager's dedicated
        # environment variable into every call (harmless for operations that ignore
        # it, like removal or cache cleanup).
        cooldown_env = self.cooldown_env()
        if cooldown_env:
            extra_env = {**(extra_env or {}), **cooldown_env}
        # Forced variables reach the escalator's own process, and an escalator
        # that hands the command to a fresh one loses them there: `run0` forks
        # its payload off the service manager, inheriting nothing. Carrying them
        # across is the escalator's own dialect, so it splices its own argument.
        # Done here rather than in `build_cli`, which assembles the argv without
        # ever seeing an environment, and after the cooldown merge so the gate
        # travels too.
        if escalator is not None:
            clean_args = escalator.forward_env(
                clean_args, {**FORCED_LOCALE_ENV, **(extra_env or {})}
            )
        cli_msg = format_cli_prompt(
            clean_args, extra_env, prompt=f"{PROMPT}yes |" if answer_yes else None
        )

        code = 0
        output = ""
        error = ""

        # The invocation is disclosed at INFO so `--verbosity INFO` shows (and lets the
        # user reproduce) every CLI mpm runs on the system. The version-detection probes
        # stay at DEBUG: they are discovery, fired for every candidate manager, and
        # would drown the narration.
        command_level = (
            logging.DEBUG if self._active_operation == VERSION_PROBE else logging.INFO
        )

        # Within a lane sharing a cache, key this run on its resolved command line and
        # environment so a peer that already ran the identical command serves it from
        # cache instead of spawning a redundant (and lock-contending) subprocess.
        # The key ends on whether the operation in flight changes the system: a
        # read is then never served the result of a state change, and the spawn
        # branch below can tell the reads it has to drop.
        # See CLIExecutor.run_cache for the two lane kinds that install one.
        cache = self.run_cache
        mutating = self._active_operation in _MUTATING_OPERATIONS
        cache_key = (
            tuple(clean_args),
            tuple(sorted((extra_env or {}).items())),
            answer_yes,
            mutating,
        )
        cached = cache.get(cache_key) if cache is not None else None

        if cached is not None:
            # Replay the peer's result: the subprocess is skipped, but the failure
            # gate below still runs, so this manager is marked like the peer. Logged
            # at the level the command disclosure it stands in for would have used:
            # it explains why this manager shows no prompt line of its own.
            code, output, error = cached
            logging.log(
                command_level,
                f"Reuse peer result: {cli_msg}",
                extra={"label": self.subject},
            )
        elif self.plan and mutating:
            # Plan mode: record the state-changing command for inspection instead
            # of running it. A read dispatched as its own operation (and any
            # force_exec call, which patches plan off) falls through to real
            # execution below, so the plan resolves against actual system state.
            # A read issued from inside a mutating method does not: the stamp is
            # what is tested here. See _MUTATING_OPERATIONS and PLAN_RECORDER.
            # `id` is declared on the `PackageManager` subclass, not this mixin.
            plan_command = format_plan_command(clean_args, extra_env, answer_yes)
            PLAN_RECORDER.record(self.id, plan_command)  # ty: ignore[missing-attribute]
        elif self.dry_run and not self.plan:
            logging.warning(f"Dry-run: {cli_msg}", extra={"label": self.subject})
        else:
            # A state-changing command is about to run for real, so what the
            # lane's reads observed stops being true: drop them, and the next
            # identical read spawns again. Done ahead of the spawn because a
            # timeout or an interrupt returns below with no result, from a command
            # that may have changed the system all the same. The results of
            # state-changing commands stay: replaying them to the lane's peers is
            # what the cache is for.
            if cache is not None and mutating:
                for stale_key in [key for key in cache if not key[-1]]:
                    del cache[stale_key]
            # The unit name of an escalated call carries a serial, drawn here so
            # it reaches neither a plan nor the cache key above.
            # `id` is declared on the `PackageManager` subclass, not this mixin.
            spawn_args = (
                escalator.name_unit(clean_args, self.id)  # ty: ignore[missing-attribute]
                if escalator is not None
                else clean_args
            )
            spawned = self._spawn(
                spawn_args,
                extra_env,
                command_level=command_level,
                is_escalation=is_escalation,
                must_succeed=must_succeed,
                answer_yes=answer_yes,
            )
            if spawned is None:
                return ""
            code, output, error = spawned

        # Publish a freshly produced result — real or dry-run — so the lane's peers
        # replay it instead of re-running, collapsing identical invocations even under
        # --dry-run (where the first member logs the command and the rest are silent
        # cache hits). Skipped when this run was itself a hit. Normalization below is
        # idempotent, so caching the raw result here is equivalent.
        if cache is not None and cached is None:
            cache[cache_key] = (code, output, error)

        # Normalize messages. The raw streams were already narrated live to DEBUG
        # by run_cli, so nothing is re-dumped here: what follows only shapes the
        # returned value for parsing.
        if error:
            error = dedent(strip_ansi(error).strip())
        if output:
            output = dedent(strip_ansi(output).strip())

        # Snapshot the completed run for consumers needing more than the returned
        # <stdout>: the exit code and <stderr> (see the attribute docstring).
        self._last_run = (code, output, error)

        # Detect a failed run.
        #
        # By default a non-zero exit code is only treated as a failure when the
        # command *also* wrote to <stderr>. Many read-only CLIs use a non-zero
        # code as a status while writing their payload to <stdout> and leaving
        # <stderr> empty: `npm` and `pnpm outdated` exit 1 when updates
        # exist. Flagging those would break the parsing of their output, so a
        # silent <stderr> earns the benefit of the doubt. So does a <stderr>
        # holding only the manager's declared `stderr_noise`: `yarn outdated`
        # exits 1 the same way, and repeats its routine warnings there.
        #
        # The per-package state changers (install/remove/upgrade <packages>/
        # restore) cannot afford that tolerance. They run under a patched
        # `stop_on_error` with `must_succeed` left False, and there a
        # non-zero exit is a genuine failure even when the tool reported it on
        # <stdout> and left <stderr> empty: steamcmd prints "not logged in to
        # Steam" this way on Windows, so a failed install was mistaken for a
        # success. For them the <stderr> condition is dropped. So it is for a
        # CLI that stopped before it read its command: see `start_failure_code`.
        if error and self.stderr_noise:
            noise = self.stderr_noise
            error = "\n".join(
                line for line in error.splitlines() if not noise.search(line)
            ).strip()
        strict = self.stop_on_error and not must_succeed
        failed = bool(code) and (
            strict or bool(error) or self._stopped_at_start(code, output, error)
        )
        if failed:
            exception = CLIError(code, output, error)
            # The tool's own `sudo` stopped waiting for a password: the same
            # cause as a timeout of mpm on that prompt, under the same name.
            if _is_prompt_timeout(f"{error}\n{output}"):
                exception.detail = UNANSWERED_PROMPT_DETAIL
            self._relay_failure(exception, escalator=escalator)
            # Accumulate before deciding whether to raise: the error is recorded
            # whether or not it also propagates. A rejected version probe is the
            # one exemption: see the `cli_errors` docstring for why, and note it
            # is narrower than `_DIAGNOSIS_EXEMPT_OPERATIONS`, since `doctor`
            # reclaims its own entry and keeps the one of a run that never
            # completed.
            if self._active_operation != VERSION_PROBE:
                self.cli_errors.append(exception)
            if must_succeed or self.stop_on_error:
                raise exception

        return output

    def _spawn(
        self,
        clean_args: tuple[str, ...],
        extra_env: TEnvVars | None,
        *,
        command_level: int,
        is_escalation: bool,
        must_succeed: bool,
        answer_yes: bool,
    ) -> tuple[int, str, str] | None:
        """Run `clean_args` in a subprocess and return its `(code, stdout, stderr)`.

        The one place a child process is started. Returns `None` when the call
        produced no result {meth}`run` can gate: a binary that cannot be spawned
        (which also marks the manager as not {attr}`executable`), a timeout, or
        an interrupt on Windows. Each is recorded in {attr}`cli_errors` first, and
        the first two raise when the caller asked for `must_succeed` or the
        manager runs under {attr}`stop_on_error`. A {data}`VERSION_PROBE` whose
        binary cannot be spawned does neither: it has its answer, that the
        manager cannot run.

        Everywhere else, an interrupt is a Ctrl+C of the user. It propagates, so
        that no command starts after it.
        """
        subject = self.subject
        # `id` is declared on the `PackageManager` subclass, not this mixin.
        manager_id = self.id  # ty: ignore[missing-attribute]
        effective_timeout = self._resolve_timeout()
        # A call of an internal escalator (cask, fink) may block on a hidden
        # `sudo` password prompt: _hidden_prompt_risk() holds the conditions.
        # Two things follow, and both must hold for the prompt to be
        # answerable: the spinner stays still, leaving the terminal line the
        # tool writes its prompt on, and the stall watchdog flags the silence
        # for a prompt that never appears.
        hidden_prompt = _hidden_prompt_risk(self, self._active_operation)
        spinner = self._make_spinner(clean_args, animate=not hidden_prompt)
        if hidden_prompt and self.progress:
            # A still spinner leaves the terminal blank for as long as the call
            # runs, which for a cask upgrade is tens of seconds. Name the call
            # once instead, on a line of its own: ended before the child starts,
            # it leaves a prompt the tool raises at the start of a fresh line,
            # and nothing redraws over it afterwards. The line stays on screen,
            # since a prompt may sit below it by the time the call ends.
            hint = f" ({STILL_CALL_HINT})"
            if _styling_enabled():
                hint = style(hint, dim=True)
            label = self._call_label(clean_args)
            echo(f"{STILL_CALL_MARKER} {label}{hint}", err=True)
        watchdog = None
        if hidden_prompt:
            watchdog = _StallWatchdog(
                subject,
                # The prompt holds the terminal line, with no line break after it.
                on_prompt=lambda: PROGRESS_EVENTS.emit(
                    "waiting-for-password", new_line=True, manager=manager_id
                ),
            )
        # The tee routes each streamed record through the armed watchdog before the
        # root logger. `None` is run_cli's default, the untouched root-logger path.
        log = watchdog.tee if watchdog is not None else None
        if PROGRESS_EVENTS.enabled and self._active_operation in _MUTATING_OPERATIONS:
            log = _OutputEvents(manager_id, log or logging.getLogger())
        # The version probes stay out: one runs for each candidate manager.
        reported = self._active_operation != VERSION_PROBE
        exit_code = None
        try:
            # run_cli() owns the spawn: it registers the child in click-extra's
            # live-process registry (so the SIGINT handler installed by mpm's
            # CLI terminates it on Ctrl+C), streams the raw output to DEBUG
            # logs line by line (prefixed with the manager ID), and enforces
            # the timeout. The spinner wraps the whole call; its 0.1s delay
            # keeps it invisible while the invocation line is disclosed.
            #
            # The raw output stays at DEBUG for a mutating operation too, by
            # decision. A line-pumped stream cannot reproduce a raw passthrough,
            # each `\r` progress redraw becoming a prefixed line of its own, and
            # it would swamp the INFO narration:
            # https://github.com/kdeldycke/meta-package-manager/issues/1938
            # A failed run is the exception, since its output is its diagnosis
            # and the run cannot be repeated at DEBUG: _relay_failure() promotes
            # the tail to WARNING:
            # https://github.com/kdeldycke/meta-package-manager/issues/1968
            # Should live output be wanted with concurrency, run_cli() takes a
            # per-call `output_level` to pass here, keyed on `_active_operation`.
            # The forced locale reaches the child alone: the disclosed
            # command line and the plan keep the manager's own variables, so
            # the locale is disclosed once per process instead.
            _disclose_forced_locale()
            if answer_yes:
                # run_cli() discloses the command alone.
                logging.log(
                    command_level,
                    "Answer yes to each question of the next command.",
                    extra={"label": subject},
                )
            if reported:
                PROGRESS_EVENTS.emit(
                    "started",
                    manager=manager_id,
                    operation=self._active_operation,
                    command=format_plan_command(clean_args, extra_env, answer_yes),
                )
            start = time.monotonic()
            try:
                with spinner:
                    result = self._start(
                        clean_args,
                        input=YES_ANSWERS if answer_yes else None,
                        extra_env={**FORCED_LOCALE_ENV, **(extra_env or {})},
                        timeout=effective_timeout,
                        label=subject,
                        command_level=command_level,
                        windows_creation_flags=self.windows_creation_flags,
                        # Detach the child into its own POSIX session and
                        # process group, so timeout and Ctrl+C kill the
                        # whole tree and a wedged grandchild (mas) cannot
                        # linger as an orphan. Three kinds of call keep the
                        # controlling terminal instead. The one the armed
                        # watchdog marks, whose internal sudo could not
                        # otherwise reach /dev/tty. Then the two that spend
                        # the credential cache, which sudo keys per terminal
                        # and per session (tty_tickets), so a session of its
                        # own hides the very cache prime_sudo() just probed:
                        # mpm's own escalations, and the call of an internal
                        # escalator that may run its own sudo on a warm cache.
                        # No-op on Windows.
                        start_new_session=not (
                            is_escalation
                            or watchdog is not None
                            or _spends_warm_cache(self, self._active_operation)
                        ),
                        log=log,
                    )
                exit_code = result.returncode
            finally:
                # Disarm on every exit of the spawn: success, spawn failure,
                # timeout and Ctrl+C all stop the notice thread before their
                # handlers below log their own diagnosis.
                if watchdog is not None:
                    watchdog.stop()
                if reported:
                    PROGRESS_EVENTS.emit(
                        "finished",
                        # A prompt that nobody answered still holds the line.
                        new_line=watchdog is not None and watchdog.prompt_unanswered,
                        manager=manager_id,
                        operation=self._active_operation,
                        exit=exit_code,
                        seconds=round(time.monotonic() - start, 3),
                    )
        except OSError as ex:
            # Something is at that path but cannot be spawned: it vanished
            # between the availability check and execution (only a .bat
            # wrapper found on Windows while the underlying binary is
            # absent), it is not executable by this user, or it is not a
            # program this machine can run at all. See UNRUNNABLE_ERRNOS and
            # UNRUNNABLE_WINERRORS.
            if (
                ex.errno not in UNRUNNABLE_ERRNOS
                and getattr(ex, "winerror", None) not in UNRUNNABLE_WINERRORS
            ):
                raise
            self.executable = False
            msg = f"{clean_args[0]} cannot be executed: {ex.strerror}."
            if self._active_operation == VERSION_PROBE:
                logging.debug(msg)
                return None
            logging.warning(msg, extra={"label": subject})
            exception = CLIError(None, "", msg)
            self.cli_errors.append(exception)
            if must_succeed or self.stop_on_error:
                raise exception
            return None
        except subprocess.TimeoutExpired:
            # The spinner was stopped by the `with` teardown as the exception
            # propagated, so the warning below lands on a clean line. run_cli
            # already killed the child: its whole POSIX process group when
            # detached into its own session, its whole tree on Windows.
            self._cleanup_windows_processes()
            msg = f"Timed out after {effective_timeout}s."
            detail = None
            if watchdog is not None and watchdog.prompt_unanswered:
                # The prompt still holds the terminal line, with no line break
                # after it: end that line, so the warning starts on its own.
                echo(err=True)
                msg = (
                    f"Timed out after {effective_timeout}s on an unanswered "
                    "password prompt. Run the command again and answer the prompt."
                )
                detail = UNANSWERED_PROMPT_DETAIL
            logging.warning(msg, extra={"label": subject})
            exception = CLIError(None, "", msg, detail)
            self.cli_errors.append(exception)
            if must_succeed or self.stop_on_error:
                raise exception
            return None
        except KeyboardInterrupt:
            # run_cli stopped the child before re-raising; the spinner was
            # stopped by the `with` teardown.
            if not is_any_windows():
                raise
            # An installer can broadcast a CTRL_C_EVENT to its whole console as
            # it ends, and nothing tells it from a Ctrl+C. So the run goes on
            # with the next command. See windows_creation_flags.
            msg = "Subprocess interrupted by a console signal."
            logging.warning(msg, extra={"label": subject})
            self.cli_errors.append(CLIError(None, "", msg))
            return None
        self._cleanup_windows_processes()
        return result.returncode, result.stdout or "", result.stderr or ""

    def _start(
        self,
        clean_args: tuple[str, ...],
        **options: Any,
    ) -> subprocess.CompletedProcess[str]:
        """Call {func}`~click_extra.execution.run_cli` until the CLI starts.

        Starts it again while another process keeps it from starting, as
        {data}`START_ATTEMPTS` describes. The last attempt returns or raises
        whatever it meets.
        """
        for _ in range(START_ATTEMPTS - 1):
            try:
                result = run_cli(clean_args, **options)
            except OSError as ex:
                if getattr(ex, "winerror", None) != BUSY_WINERROR:
                    raise
            else:
                if not self._stopped_at_start(
                    result.returncode, result.stdout, result.stderr
                ):
                    return result
            logging.debug(
                f"{clean_args[0]} did not start. Start it again.",
                extra={"label": self.subject},
            )
            time.sleep(random.uniform(0, START_PAUSE))
        return run_cli(clean_args, **options)

    def _stopped_at_start(self, code: int, output: str, error: str) -> bool:
        """Did the CLI stop before it read its command?

        See {attr}`start_failure_code`.
        """
        return code == self.start_failure_code and not (output or error)

    def _relay_failure(
        self,
        exception: CLIError,
        *,
        escalator: Escalator | None = None,
    ) -> None:
        """Log what a failed run has to say, the moment it happened.

        Four notices, each gated on what the failure looks like: the credential
        hint of an escalation that could not authenticate, the command's own
        diagnosis otherwise, what to do about a password prompt its `sudo`
        gave up on, and the opt-in hint when a dormant privileged marker meets
        a permission refusal.

        `escalator` is the one mpm wrapped the command in, or `None` for a
        command it ran as is.
        """
        error = exception.error
        # `id` is declared on the `PackageManager` subclass, not this mixin.
        manager_id = self.id  # ty: ignore[missing-attribute]
        # A non-interactive escalation that could not authenticate is a
        # missing-credential problem, not a real command failure. Point the user
        # at the fix the escalator needs, under the manager's label (this also
        # answers "which one just asked for my password?"). The tailored message
        # stands in for the generic diagnosis relay below: the raw "password is
        # required" tail carries less than the fix.
        if escalator is not None and _is_sudo_auth_failure(error):
            logging.warning(
                f"Needs administrator rights, but {escalator.id} could not "
                "authorize the command without a password prompt. "
                f"{escalator.remedy}",
                extra={"label": self.subject},
            )
        # Relay the command's own account of the failure at WARNING, the
        # moment it happened: the diagnosis is in hand right here, and a
        # mutating operation cannot be re-run at DEBUG to regenerate it (the
        # failed run may have half-applied its changes, and a cooldown may
        # block the retry). Only a *failed* run earns the relay: a successful
        # command's <stderr> chatter stays at DEBUG. Also skipped at DEBUG
        # verbosity, where run_cli already streamed the raw output inline.
        # See https://github.com/kdeldycke/meta-package-manager/issues/1968.
        elif (
            self._active_operation not in _DIAGNOSIS_EXEMPT_OPERATIONS
            and logging.getLogger().getEffectiveLevel() > logging.DEBUG
        ):
            logging.warning(exception.diagnosis, extra={"label": self.subject})
        # The relay above quotes the tool on the prompt its own `sudo` gave up
        # on. This adds what to do, as the timeout of that prompt words it.
        if exception.detail == UNANSWERED_PROMPT_DETAIL:
            logging.warning(
                "Failed on an unanswered password prompt. Run the command again "
                "and answer the prompt.",
                extra={"label": self.subject},
            )
        # A dormant privileged marker meeting a permission refusal: the
        # marker predicted exactly this failure, so name the opt-in. On top
        # of the relay above, which carries the tool's own account, usually
        # naming the very directory it could not write.
        if (
            self._dormant_sudo
            and _is_permission_failure(error)
            and not _running_as_root()
        ):
            logging.warning(
                "The failed operation is marked privileged, but escalation "
                "is off for this manager. Opt in with "
                f"`mpm --{manager_id} --sudo`, or a "
                f"`[mpm.overrides.{manager_id}] sudo = true` "
                "entry in your configuration file.",
                extra={"label": self.subject},
            )

    def active_extra_args(self, enabled: bool = True) -> tuple[str, ...]:
        """The user's `extra_args` for the operation in flight.

        Empty when `enabled` is `False` (a call site passing `auto_extra_args=False`),
        outside the operation methods, or when the user set nothing for this
        operation. {meth}`build_cli` calls it, and so does each manager that
        overrides {meth}`build_cli` without calling the base one.
        """
        if not enabled or self._operation_key is None:
            return ()
        return self.operation_extra_args.get(self._operation_key, ())

    def build_cli(
        self,
        *args: TArg | TNestedArgs,
        auto_pre_cmds: bool = True,
        auto_pre_args: bool = True,
        auto_post_args: bool = True,
        auto_extra_args: bool = True,
        override_pre_cmds: TNestedArgs | None = None,
        override_cli_path: Path | None = None,
        override_pre_args: TNestedArgs | None = None,
        override_post_args: TNestedArgs | None = None,
        sudo: bool = False,
    ) -> tuple[str, ...]:
        """Build the package manager CLI.

        The command combines the custom `*args` with the global parameters of the
        package manager.

        Returns a tuple of strings.

        Helps the construction of CLI's repeating patterns and makes the code easier to
        read. Just pass the specific `*args` and the full CLI string will be composed
        out of the globals, following this schema:

        ```{code-block} shell-session

        $ [<pre_cmds>|sudo --non-interactive] <cli_path> <pre_args> <*args> <extra_args> <post_args>
        ```

        * {attr}`self.pre_cmds <meta_package_manager.execution.CLIExecutor.pre_cmds>`
          is added before the CLI path.

        * {attr}`self.cli_path <meta_package_manager.execution.CLIExecutor.cli_path>`
          is used as the main binary to execute.

        * {attr}`self.pre_args <meta_package_manager.execution.CLIExecutor.pre_args>`
          and {attr}`self.post_args
          <meta_package_manager.execution.CLIExecutor.post_args>`  globals are added
          before and after the provided `*args`.

        * The user's `extra_args` for the operation in flight (see
          {meth}`active_extra_args`) come right after the provided `*args`.

        Each additional set of elements can be disabled with their respective flag:

        * `auto_pre_cmds=False`  to skip the automatic addition of
          {attr}`self.pre_cmds <meta_package_manager.execution.CLIExecutor.pre_cmds>`
        * `auto_pre_args=False`  to skip the automatic addition of
          {attr}`self.pre_args <meta_package_manager.execution.CLIExecutor.pre_args>`
        * `auto_post_args=False` to skip the automatic addition of
          {attr}`self.post_args <meta_package_manager.execution.CLIExecutor.post_args>`
        * `auto_extra_args=False` to skip the user's `extra_args`, for a helper
          command an operation runs besides its own (`brew tap` before an install).

        Each global set of elements can be locally overridden with:

        * `override_pre_cmds=tuple()`
        * `override_cli_path=str`
        * `override_pre_args=tuple()`
        * `override_post_args=tuple()`

        An empty tuple is an override too: it leaves its set out of the command.

        On UNIX, an operation marked privileged (`sudo=True`) is escalated only when
        the per-manager policy opts in ({attr}`sudo`, falling back to
        {attr}`default_sudo`). It is then run through [sudo](https://www.sudo.ws)
        with `--non-interactive` (it spends the credential cache warmed by
        {func}`~meta_package_manager.sudo.prime_sudo` and fails fast rather than
        blocking on a password prompt).
        When escalation applies, `override_pre_cmds` is not allowed to be set and
        `auto_pre_cmds` is forced to `False`. A non-UNIX host never escalates.
        """
        # Apply delegation overrides if set by a DelegatedMethod descriptor.
        delegate_path = getattr(self, "_delegate_cli_path", None)
        if delegate_path is not None:
            override_cli_path = override_cli_path or delegate_path
            auto_post_args = False

        params: list[TArg | TNestedArgs] = []

        # Resolve whether this privileged operation is actually escalated: the caller
        # marks the operation as needing root (`sudo`), the per-manager policy opts in
        # (the `sudo` override, else `default_sudo`), and the host carries an
        # escalator. Which binary escalates is a machine-level fact, held
        # process-wide rather than per manager: see ESCALATION.
        escalator = ESCALATION.resolve()
        policy_escalates = _resolved_sudo(self)
        # Carrying an escalator is the whole platform test, Windows included: a
        # host with no escalator cannot escalate whatever it runs. prime_sudo()
        # has already warned about that, so the command runs unprivileged and
        # fails on the manager's own permission error rather than on a missing
        # binary. Root has nothing to escalate either, and wrapping its commands
        # only adds ways to fail: `pkexec` needs a running polkit authority,
        # which an OpenRC host may lack.
        escalate = bool(
            sudo
            and policy_escalates
            and escalator is not None
            and not _running_as_root()
        )
        # A privileged marker the policy left dormant, remembered for the
        # failure gate of run(): a permission error is then the marker's
        # prediction coming true, worth the hint naming the opt-in.
        self._dormant_sudo = bool(
            sudo and not policy_escalates and current_platform() in UNIX
        )
        # Sudo replaces any pre-command, be it overridden or automatic.
        # The non-interactive prefix spends the credential cache warmed up front by
        # prime_sudo() and fails fast instead of blocking on an invisible /dev/tty
        # password prompt buried in the concurrent fan-out.
        if escalate:
            if override_pre_cmds:
                msg = "Pre-commands not allowed if sudo is requested."
                raise ValueError(msg)
            if auto_pre_cmds:
                auto_pre_cmds = False
            assert escalator is not None
            params.extend(escalator.escalate_args)
            params.extend(escalator.supported_options())
        elif override_pre_cmds is not None:
            params.extend(override_pre_cmds)  # ty: ignore[invalid-argument-type]
        elif auto_pre_cmds:
            params.extend(self.pre_cmds)

        if override_cli_path:
            params.append(override_cli_path)
        else:
            params.append(self.cli_path)

        if override_pre_args is not None:
            params.extend(override_pre_args)  # ty: ignore[invalid-argument-type]
        elif auto_pre_args:
            params.extend(self.pre_args)

        if args:
            params.extend(args)

        params.extend(self.active_extra_args(auto_extra_args))

        if override_post_args is not None:
            params.extend(override_post_args)  # ty: ignore[invalid-argument-type]
        elif auto_post_args:
            params.extend(self.post_args)

        return args_cleanup(params)  # ty: ignore[invalid-argument-type]

    def run_cli(
        self,
        *args: TArg | TNestedArgs,
        auto_extra_env: bool = True,
        auto_pre_cmds: bool = True,
        auto_pre_args: bool = True,
        auto_post_args: bool = True,
        auto_extra_args: bool = True,
        override_extra_env: TEnvVars | None = None,
        override_pre_cmds: TNestedArgs | None = None,
        override_cli_path: Path | None = None,
        override_pre_args: TNestedArgs | None = None,
        override_post_args: TNestedArgs | None = None,
        force_exec: bool = False,
        must_succeed: bool = False,
        answer_yes: bool = False,
        sudo: bool = False,
    ) -> str:
        """Build and run the package manager CLI.

        The command combines the custom `*args` with the global parameters of the
        package manager.

        After the CLI is built with the
        {meth}`meta_package_manager.execution.CLIExecutor.build_cli` method, it is
        executed with the {meth}`meta_package_manager.execution.CLIExecutor.run`
        method, augmented with environment variables from {attr}`self.extra_env
        <meta_package_manager.execution.CLIExecutor.extra_env>`.

        All parameters are the same as
        {meth}`meta_package_manager.execution.CLIExecutor.build_cli`, plus:

        * `auto_extra_env=False` to skip the automatic addition of
          {attr}`self.extra_env <meta_package_manager.execution.CLIExecutor.extra_env>`
        * `override_extra_env=dict()` to locally overrides the later
        * `force_exec` ignores the `mpm --dry-run`, `mpm --stop-on-error`
          and `mpm --plan` options to force the execution and completion of the
          command. It is used for reads whose output is needed regardless (version
          detection, `yarn global dir`), which must run for real even when the
          user asked to simulate or to only plan mutations.
        * `must_succeed` raises on non-zero exit regardless of `mpm --stop-on-error`.
          See {meth}`~meta_package_manager.execution.CLIExecutor.run` for details.
        * `answer_yes` answers yes to each question of the command. See
          {meth}`~meta_package_manager.execution.CLIExecutor.run` for details.
        """
        cli = self.build_cli(
            *args,
            auto_pre_cmds=auto_pre_cmds,
            auto_pre_args=auto_pre_args,
            auto_post_args=auto_post_args,
            auto_extra_args=auto_extra_args,
            override_pre_cmds=override_pre_cmds,
            override_cli_path=override_cli_path,
            override_pre_args=override_pre_args,
            override_post_args=override_post_args,
            sudo=sudo,
        )

        # Prepare the full list of CLI arguments.
        extra_env = None
        if override_extra_env is not None:
            extra_env = override_extra_env
        elif auto_extra_env:
            extra_env = self.extra_env

        # Temporarily lift the --dry-run, --stop-on-error and --plan user options
        # to force this read to run and complete (see the force_exec note in the
        # docstring above), restoring them right after.
        if force_exec:
            previous = (self.dry_run, self.stop_on_error, self.plan)
            self.dry_run = self.stop_on_error = self.plan = False
            try:
                return self.run(
                    *cli,
                    extra_env=extra_env,
                    must_succeed=must_succeed,
                    answer_yes=answer_yes,
                )
            finally:
                self.dry_run, self.stop_on_error, self.plan = previous

        return self.run(
            *cli,
            extra_env=extra_env,
            must_succeed=must_succeed,
            answer_yes=answer_yes,
        )
