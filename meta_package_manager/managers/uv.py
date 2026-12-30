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

from __future__ import annotations

import logging
import os
import re
import subprocess
from functools import cached_property
from pathlib import Path

from extra_platforms import ALL_PLATFORMS

from ..execution import READ_ONLY_TIMEOUT
from ..manager import PackageManager
from .pip import _externally_managed, _package_folders

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from ..package import Package


class UVBase(PackageManager):
    """Virtual base shared by the `UV` and `UVX` managers defined below."""

    logo = "uv"

    requirement = ">=0.5.0"
    """[0.5.0](https://github.com/astral-sh/uv/releases/tag/0.5.0) is the first
    version to introduce `pip list --outdated` command.
    """

    platforms = ALL_PLATFORMS

    # Declare this manager as virtual, i.e. not tied to a real CLI.
    virtual = True

    cooldown_env_var = "UV_EXCLUDE_NEWER"
    """uv honors a release-age cooldown through its `exclude-newer` resolver option.

    `UV_EXCLUDE_NEWER` mirrors the `--exclude-newer` flag and is read by every resolving
    subcommand (`pip install`, `pip list --outdated`, `tool install`, `tool upgrade`),
    so a single environment variable covers install, upgrade and outdated at once. uv
    accepts an RFC 3339 timestamp, which is exactly what the default
    {meth}`meta_package_manager.execution.CLIExecutor.cooldown_env_value` produces.

    ```{note}
    The environment variable is the only mechanism that reaches these
    subcommands, which is why the cutoff is injected rather than written to a
    config file. [`uv pip` and `uv tool` operate at the user level and ignore
    project-local configuration](https://docs.astral.sh/uv/concepts/configuration-files/):
    a `[tool.uv]` table in the `pyproject.toml` of whatever directory the user
    happens to stand in is never consulted. Only user-level and system-level
    `uv.toml` are, and `UV_EXCLUDE_NEWER` outranks both.
    ```

    ```{caution}
    Because the variable outranks those files, injecting it *replaces* any
    standing `exclude-newer` the user configured rather than tightening it: a
    cooldown looser than their own policy silently widens it for the duration of
    the run. See {doc}`/cooldown`, section "The cooldown is authoritative, not a
    floor".
    ```

    uv exposes no environment variable for the companion `--exclude-newer-package`
    flag, so a per-package exemption cannot be injected the way this cutoff is.

    See uv's [`exclude-newer` setting](https://docs.astral.sh/uv/reference/settings/#exclude-newer).
    """

    pre_args = ("--color", "never", "--no-progress")
    """`--color never` keeps ANSI escapes out of the output mpm parses, and
    `--no-progress` hides the spinners and progress bars uv draws.

    Source: the global options of `uv help`.
    """

    version_regexes = (r"uv\s+(?P<version>\S+)",)
    """
    ```{code-block} shell-session

    $ uv --version
    uv 0.2.21 (ebfe6d8fc 2024-07-03)
    ```
    """

    def _build_package_spec(self, package_id: str, version: str | None = None) -> str:
        """Build package specification with optional version constraint."""
        package_specs = package_id
        if version:
            package_specs += f"=={version}"
        return package_specs


class UV(UVBase):
    """Python packages managed with uv's `uv pip` interface.

    Installed and outdated packages are read with `uv pip list` (adding
    `--outdated` and `--format=json`), acting on whatever environment uv
    resolves, exactly as a bare `uv pip` call in the same shell would. The
    `--outdated` listing sets the `>=0.5.0` version floor, the first uv
    release to ship it. The release-age cooldown rides on uv's
    `--exclude-newer` resolver option, which every resolving subcommand
    honors, so one cutoff covers install, upgrade and outdated together.

    Outside a virtual environment, `uv pip` reads the packages of a system
    Python. When that Python is externally managed ({pep}`668`), like the
    system Python of Arch Linux or Debian, `mpm` considers `uv` unavailable:
    the distribution's package manager owns those packages, and `uv pip install`
    does not install into that Python.

    ```{hint}
    Package specs are passed unquoted, working around [uv parse failures on quoted specs](https://github.com/kdeldycke/meta-package-manager/issues/1653).
    ```
    """

    name = "Python uv"
    documentation_url = "https://docs.astral.sh/uv/"
    repository_url = "https://github.com/astral-sh/uv"

    @property
    def unavailable_reason(self) -> str | None:
        """Add a refusal of an externally managed Python to the base conditions.

        Outside a virtual environment, `uv pip list` reads a system Python, while
        `uv pip install` asks for a virtual environment. On Omarchy `4.5.0`, uv
        `0.13.9` listed 13 outdated packages of `/usr` that pacman owns, and each
        upgrade failed with `No virtual environment found`. `mpm` skips such a
        Python, as {class}`~meta_package_manager.managers.pip.Pip` does.

        A Python that is not externally managed stays a target, like the one of
        a container where `UV_SYSTEM_PYTHON` lets `uv pip install` write to it.
        """
        reason = super().unavailable_reason
        if reason is None and (python := self._externally_managed_python):
            return (
                f"uv pip targets {python}, an externally managed Python: the system "
                "package manager owns its packages"
            )
        return reason

    @cached_property
    def _externally_managed_python(self) -> Path | None:
        """The Python that `uv pip` reads, if {pep}`668` locks it, else `None`.

        That Python, from `_target_python`, runs the externally managed probe of
        the `pip` manager.

        Errs on the side of keeping the manager: a probe that fails returns `None`.
        """
        python = self._target_python
        if python is None:
            return None
        timeout = self.timeout if self.timeout is not None else READ_ONLY_TIMEOUT
        return python if _externally_managed(python, timeout) else None

    @cached_property
    def package_folders(self) -> tuple[Path, ...]:
        """The folders of the Python that `uv pip` reads, from `_target_python`.

        Read by the probe the `pip` manager runs, so `uv` and `pip` on one Python
        share a lane, and both join the lane of `dnf5` on the system Python of
        Fedora.
        """
        python = self._target_python
        if python is None:
            return ()
        timeout = self.timeout if self.timeout is not None else READ_ONLY_TIMEOUT
        return _package_folders(python, timeout)

    @cached_property
    def _target_python(self) -> Path | None:
        """The Python that a bare `uv pip` call reads and writes, or `None`.

        `uv python find` with the `default` request names the interpreter of a
        bare `uv pip` call: the active virtual environment, a `.venv` in the
        current directory or a parent, then a system Python. The explicit request
        and `--no-project` keep a `.python-version` pin and a `requires-python`
        out of the lookup, as `uv pip list` ignores both.

        A call that fails, times out or prints an unexpected answer returns `None`, and
        so does a host without `uv`.
        """
        if self.cli_path is None:
            return None
        timeout = self.timeout if self.timeout is not None else READ_ONLY_TIMEOUT
        try:
            found = subprocess.run(
                (
                    str(self.cli_path),
                    *self.pre_args,
                    "python",
                    "find",
                    "--no-project",
                    "default",
                ),
                capture_output=True,
                encoding="UTF-8",
                errors="replace",
                stdin=subprocess.DEVNULL,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            logging.debug(
                f"Cannot tell which Python uv pip targets: {error}",
                extra={"label": self.id},
            )
            return None
        lines = found.stdout.splitlines()
        if found.returncode != 0 or len(lines) != 1:
            return None
        return Path(lines[0])

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ uv --color never --no-progress pip list --format=json
        [
          {
            "name": "markupsafe",
            "version": "2.1.5"
          },
          {
            "name": "meta-package-manager",
            "version": "5.17.0",
            "editable_project_location": "/Users/kde/meta-package-manager"
          },
          {
            "name": "myst-parser",
            "version": "3.0.1"
          }
        ]
        ```
        """
        output = self.run_cli("pip", "list", "--format=json", must_succeed=True)
        yield from self.parse_json_items(
            output,
            fields={"package_id": "name", "installed_version": "version"},
        )

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        ```{code-block} shell-session

        $ uv --color never --no-progress pip list --outdated --format=json
        [
          {
            "name": "lark-parser",
            "version": "0.7.8",
            "latest_version": "0.12.0",
            "latest_filetype": "wheel"
          },
          {
            "name": "types-setuptools",
            "version": "75.3.0.20241107",
            "latest_version": "75.3.0.20241112",
            "latest_filetype": "wheel"
          }
        ]
        ```
        """
        output = self.run_cli(
            "pip", "list", "--outdated", "--format=json", must_succeed=True
        )
        yield from self.parse_json_items(
            output,
            fields={
                "package_id": "name",
                "installed_version": "version",
                "latest_version": "latest_version",
            },
        )

    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        ```{code-block} shell-session

        $ uv --color never --no-progress pip install arrow
        ```
        """
        package_specs = self._build_package_spec(package_id, version)
        return self.run_cli("pip", "install", package_specs)

    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade the package provided as parameter.

        ```{code-block} shell-session

        $ uv --color never --no-progress pip install --upgrade arrow
        ```
        """
        package_specs = self._build_package_spec(package_id, version)
        return self.build_cli("pip", "install", "--upgrade", package_specs)

    def remove(self, package_id: str) -> str:
        """Remove one package.

        ```{code-block} shell-session

        $ uv --color never --no-progress pip uninstall arrow
        ```
        """
        return self.run_cli("pip", "uninstall", package_id)

    def cleanup_cache(self) -> None:
        """Removes things we don't need anymore.

        ```{warning}
        Skipped when `mpm` itself was launched by `uv run` or `uvx`: the
        parent `uv` process keeps a lock on its cache for as long as its child
        lives, so each cache command below would wait on its own ancestor for
        `UV_LOCK_TIMEOUT` (300 seconds by default), fail, and stall the whole
        cleanup for ten minutes. `uv` advertises itself to its children
        through the `UV` environment variable, which is the marker detected
        here.
        ```

        ```{code-block} shell-session

        $ uv --color never --no-progress cache clean
        Clearing cache at: /Users/kde/Library/Caches/uv
        Removed 97279 files (2.0GiB)
        ```

        ```{code-block} shell-session

        $ uv --color never --no-progress cache prune
        No cache found at: /Users/kde/.cache/uv
        ```
        """
        if os.environ.get("UV"):
            logging.warning(
                "mpm runs under uv, which locks its own cache: skip cache cleanup.",
                extra={"label": self.subject},
            )
            return
        self.run_cli("cache", "clean", auto_extra_args=True)
        self.run_cli("cache", "prune", auto_extra_args=True)


class UVX(UVBase):
    """uv's tool manager for isolated Python applications, like `pipx`.

    mpm drives the `uv tool` subcommands; each application lives in its own
    venv. Installed and outdated tools are parsed from the plain-text
    `tool list` and `tool list --outdated` output: unlike the `uv pip`
    interface, `uv tool` emits no JSON. The `--outdated` listing sets the
    `>=0.10.10` version floor, the first uv release to ship it. The
    release-age cooldown rides on uv's `--exclude-newer` resolver option,
    covering install, upgrade and outdated through one cutoff.

    ```{hint}
    Package specs are passed unquoted, working around [uv parse failures on quoted specs](https://github.com/kdeldycke/meta-package-manager/issues/1653).
    ```
    """

    name = "Python uvx"

    documentation_url = "https://docs.astral.sh/uv/guides/tools/"
    repository_url = "https://github.com/astral-sh/uv"

    brewfile_entry_type = "uv"
    """Mapped to Homebrew Bundle's `uv` entry type, which installs via
    `uv tool install`: the same mechanism {class}`UVX` wraps, while the
    pip-style {class}`UV` manager has no Brewfile counterpart. See
    {doc}`/dump`, section "`uv` mapping".
    """

    requirement = ">=0.10.10"
    """[0.10.10](https://github.com/astral-sh/uv/releases/tag/0.10.10) is the first
    version to introduce `tool list --outdated` command.
    """

    cli_names = ("uv",)

    _INSTALLED_REGEXP = re.compile(
        r"^(?P<package_id>\S+)\s+v(?P<installed_version>\S+)$",
    )
    _OUTDATED_REGEXP = re.compile(
        r"^(?P<package_id>\S+)\s+v(?P<installed_version>\S+)"
        r"\s+\[latest:\s+(?P<latest_version>\S+)\]$",
    )
    _PINNED_HINT_REGEXP = re.compile(
        r"^hint: (?P<hint>`\S+` is pinned to .+)$",
        re.MULTILINE,
    )

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ uv --color never --no-progress tool list
        pycowsay v0.0.0.1
        - pycowsay
        ```
        """
        output = self.run_cli("tool", "list")
        yield from self.parse_regex_lines(self._INSTALLED_REGEXP, output)

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        ```{code-block} shell-session

        $ uv --color never --no-progress tool list --outdated
        pycowsay v0.0.0.1 [latest: 0.0.0.2]
        - pycowsay
        ```
        """
        output = self.run_cli("tool", "list", "--outdated", must_succeed=True)
        yield from self.parse_regex_lines(self._OUTDATED_REGEXP, output)

    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        ```{code-block} shell-session

        $ uv --color never --no-progress tool install pycowsay
        ```
        """
        package_specs = self._build_package_spec(package_id, version)
        return self.run_cli("tool", "install", package_specs)

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all packages.

        ```{code-block} shell-session

        $ uv --color never --no-progress tool upgrade --all
        Updated pycowsay v0.0.0.1 -> v0.0.0.2
            - pycowsay
        ```
        """
        return self.build_cli("tool", "upgrade", "--all")

    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade the package provided as parameter.

        ```{code-block} shell-session

        $ uv --color never --no-progress tool upgrade pycowsay
        ```
        """
        package_specs = self._build_package_spec(package_id, version)
        return self.build_cli("tool", "upgrade", package_specs)

    def upgrade(
        self,
        package_id: str | None = None,
        version: str | None = None,
        *,
        outdated_ids: Iterable[str] | None = None,
    ) -> str:
        """Upgrade one or all tools, and relay the hint of each pinned tool.

        uv leaves a tool installed with an exact version pin at its version, and
        exits `0`. It prints the reason on `<stderr>`, which mpm keeps at `DEBUG`
        after a successful run. mpm relays each such hint at `WARNING`, as it
        names the command that removes the pin. A range constraint, like
        `cowsay<6`, holds a tool back with no hint.

        ```{code-block} shell-session

        $ uv --color never --no-progress tool upgrade pycowsay
        Nothing to upgrade

        hint: `pycowsay` is pinned to `0.0.0.1` (installed with an exact version pin); reinstall with `uv tool install pycowsay@latest` to upgrade to a new version.
        ```
        """
        output = super().upgrade(package_id, version, outdated_ids=outdated_ids)
        if self._last_run is not None:
            _code, _stdout, stderr = self._last_run
            for match in self._PINNED_HINT_REGEXP.finditer(stderr):
                logging.warning(match["hint"], extra={"label": self.subject})
        return output

    def remove(self, package_id: str) -> str:
        """Remove one package.

        ```{code-block} shell-session

        $ uv --color never --no-progress tool uninstall pycowsay
        ```
        """
        return self.run_cli("tool", "uninstall", package_id)
