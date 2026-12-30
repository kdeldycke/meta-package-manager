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

import email.message
import email.utils
import importlib.metadata
import json
import re
import subprocess
import sys
from functools import cached_property
from pathlib import Path
from typing import ClassVar, cast

from extra_platforms import ALL_PLATFORMS

from ..capabilities import version_not_implemented
from ..execution import READ_ONLY_TIMEOUT, VERSION_PROBE
from ..manager import PackageManager
from ..package import (
    EMPTY_METADATA,
    Dependency,
    DependencyScope,
    Originator,
    PackageMetadata,
    Supplier,
)

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Generator, Iterable, Iterator

    from ..package import Package
    from ..version import TokenizedString


_EXTERNALLY_MANAGED_PROBE = (
    "import os, sys, sysconfig; "
    "marker = os.path.join(sysconfig.get_path('stdlib'), 'EXTERNALLY-MANAGED'); "
    "print(1 if os.path.exists(marker) and sys.prefix == sys.base_prefix else 0)"
)
"""One-liner run inside a candidate interpreter to report whether {pep}`668` would
block `pip install` into its default scope.

Prints `1` when the interpreter is externally managed (an `EXTERNALLY-MANAGED`
marker sits in its `stdlib` directory) *and* is not a virtualenv
(`sys.prefix == sys.base_prefix`), the exact combination pip refuses to install
into without `--break-system-packages`. Prints `0` otherwise.
"""


_PIP_PROBE_MARKER = "mpm-pip-probe"
"""Sentinel {data}`_PIP_MODULE_PROBE` prefixes its answer with.

Separates *the interpreter ran our code* from *something else answered*, which a
bare `1`/`0` cannot: a Windows app-execution alias with no Python behind it
leaves `<stdout>` empty (see `Pip._pip_module_missing`), and empty output is not
the `0` it would need to print to be skipped. Without the marker such an alias
reads as a Python whose `pip` merely could not be located.
"""


_PIP_MODULE_PROBE = (
    "import importlib.util; "
    f"print('{_PIP_PROBE_MARKER}', 1 if importlib.util.find_spec('pip') else 0)"
)
"""One-liner run inside a candidate interpreter to report whether `pip` is importable.

Prints {data}`_PIP_PROBE_MARKER` followed by `1` when the interpreter can run
`python -m pip`, and by `0` when it cannot. Locates the module with
{func}`importlib.util.find_spec` instead of importing it, so the probe stays cheap
and free of pip's own import-time side effects.
"""


_PACKAGE_FOLDERS_PROBE = (
    "import importlib.metadata, json, os, site, sysconfig\n"
    "folders = [sysconfig.get_path(name) for name in ('purelib', 'platlib')]\n"
    "folders += getattr(site, 'getsitepackages', list)()\n"
    "if site.ENABLE_USER_SITE:\n"
    "    folders.append(site.getusersitepackages())\n"
    "folders += [str(d.locate_file('')) for d in importlib.metadata.distributions()]\n"
    "print(json.dumps(sorted({os.path.realpath(f) for f in folders if f})))"
)
"""Script run inside a candidate interpreter to name the folders of its packages.

Prints a JSON list of resolved paths: the folders `pip install` writes to, the site
folders of the interpreter, and the folder of every distribution `pip list` would
read, like an entry of `PYTHONPATH`. The standard library stays out: a virtual
environment reads the one of its base interpreter, often under `/usr/lib`, where
it lists no package.
"""


def _probe_interpreter(
    python_path: Path,
    code: str,
    timeout: float | None,
) -> subprocess.CompletedProcess[str] | None:
    """Run the `code` one-liner inside the candidate interpreter at `python_path`.

    The plumbing shared by the guards of the `pip` manager and by the {pep}`668`
    guard of the `uv` manager. Each hands over its own one-liner and reads the
    answer off the captured `<stdout>` and exit code. A `timeout` of `None`
    takes the {data}`~meta_package_manager.execution.READ_ONLY_TIMEOUT`
    read-only cap.

    The output decodes as UTF-8, and each byte that does not decode becomes
    a replacement character. The answers the guards read are ASCII, and a
    candidate can print anything around them.

    Returns `None` when the probe never ran to completion (a missing or
    non-executable file, an interpreter hanging past the timeout), so the
    caller keeps the candidate rather than hide a usable interpreter.
    """
    try:
        return subprocess.run(
            (str(python_path), "-c", code),
            capture_output=True,
            encoding="UTF-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=READ_ONLY_TIMEOUT if timeout is None else timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _externally_managed(python_path: Path, timeout: float | None) -> bool:
    """Whether {pep}`668` blocks `pip install` into the default scope of a Python.

    Runs {data}`_EXTERNALLY_MANAGED_PROBE` in the interpreter at `python_path`,
    through {func}`_probe_interpreter`. A probe that does not complete, or that
    prints anything but `1`, returns `False`.
    """
    result = _probe_interpreter(python_path, _EXTERNALLY_MANAGED_PROBE, timeout)
    return result is not None and result.stdout.strip() == "1"


def _package_folders(python_path: Path, timeout: float | None) -> tuple[Path, ...]:
    """The folders that hold the Python packages of an interpreter.

    Runs {data}`_PACKAGE_FOLDERS_PROBE` in the interpreter at `python_path`,
    through {func}`_probe_interpreter`. Shared by the `pip` manager and the `uv`
    manager for their
    {attr}`~meta_package_manager.manager.PackageManager.package_folders`.

    A probe that does not complete, or that prints anything but a list of paths on
    its last line, returns no folder: the manager then keeps a lane of its own, as
    it did before folders scheduled anything.
    """
    result = _probe_interpreter(python_path, _PACKAGE_FOLDERS_PROBE, timeout)
    if result is None or result.returncode != 0 or not result.stdout.strip():
        return ()
    try:
        folders = json.loads(result.stdout.strip().splitlines()[-1])
    except ValueError:
        return ()
    if not isinstance(folders, list) or not all(isinstance(f, str) for f in folders):
        return ()
    return tuple(Path(folder) for folder in folders)


_DEP_SPEC_SPLIT_REGEX = re.compile(
    r"^(?P<name>[A-Za-z0-9_.\-]+)(?P<extras>\[[^\]]+\])?(?P<rest>.*)$"
)


def _split_dep_spec(spec: str) -> tuple[str, str, str]:
    """Split a {pep}`508` requirement string into (name, extras, rest).

    Example: `"cryptography[ssh]>=42"` → `("cryptography", "[ssh]", ">=42")`.
    Used by {meth}`Pip._distribution_metadata` to extract just the
    dependency name for relationship resolution while preserving the
    version constraint as portable metadata.
    """
    match = _DEP_SPEC_SPLIT_REGEX.match(spec.strip())
    if not match:
        return "", "", ""
    return str(match["name"]), str(match["extras"] or ""), str(match["rest"]).strip()


_EXTRA_MARKER_REGEX = re.compile(r"\bextra\s*==")
"""Matches the `extra` comparison of a {pep}`508` environment marker.

A `Requires-Dist` entry whose marker compares `extra`, like
`pytest; extra == 'tests'`, installs only when the user asks for that extra, so
{meth}`Pip._distribution_metadata` records it as an optional dependency.
"""


_USER_INSTALL_REGEX = re.compile(
    r"^(?:Defaulting to user installation|User install by explicit request)",
    re.MULTILINE,
)
"""Matches the line where `pip install` says that it writes to the user directory.

pip prints the first sentence when the user cannot write to `site-packages`, and
the second one for a `user` setting. Its four other answers all open on
`Non-user install`.
"""


class Pip(PackageManager):
    """The pip package installer for Python, driven as `python -m pip`.

    Calling the module through the interpreter, not the `pip` executable, lets
    `pip` upgrade itself, an advantage on Windows in particular: see
    [why you should use `python -m pip`](https://snarky.ca/why-you-should-use-python-m-pip/).

    Installed and outdated packages are read from pip's `list --format=json`
    output. The `outdated` query adds `--not-required` to report only
    top-level packages, since upgrading a transitive dependency can break its
    parent's version constraints
    ([#1214](https://github.com/kdeldycke/meta-package-manager/issues/1214)).

    ```{note}

    All operations target the default pip scope (system site-packages, or the
    active virtualenv). Per-scope targeting (system vs user vs venv) and
    multi-binary discovery (multiple pythons via pyenv) are tracked in
    [#1725](https://github.com/kdeldycke/meta-package-manager/issues/1725).

    Where pip installs to the user directory by default, `mpm outdated` and
    `mpm upgrade --all` skip the packages outside that directory: pip would
    install a newer copy of each of them there, ahead of the copy of the
    system. pip takes the user directory when the user cannot write to the
    `site-packages` of its Python. Root owns the one of Fedora, so this applies
    there to every other user. A `user = true` setting of pip does the same.
    `mpm upgrade` still upgrades a package it names, and `mpm --sudo`, which runs
    pip as root, turns the rule off.
    ```

    ```{todo}
    Replace the user directory rule with per-scope targeting of system and user
    packages once
    [#1725](https://github.com/kdeldycke/meta-package-manager/issues/1725) ships.
    ```

    ```{note}

    Interpreter discovery probes the running Python first, so an `mpm`
    installed inside a virtualenv manages that virtualenv, then the Python(s)
    on `PATH`. Three kinds are skipped so the manager only targets a scope
    the user can install into: `mpm`'s own distributor-managed bundle
    (Homebrew stages it under a `Cellar` prefix), any externally-managed,
    non-virtualenv interpreter that {pep}`668` forbids `pip install` into,
    and any interpreter carrying no `pip` to drive. When every candidate is
    skipped, the manager reports as unavailable.
    ```

    ```{note}

    Installs, upgrades and removals are marked privileged, so a global
    install can escalate with `--sudo`, but escalation is off by default.
    The supply-chain cooldown needs pip `26.1`, the first release to honor
    `--uploaded-prior-to`; older pip silently ignores the release-age gate.
    ```
    """

    # PyPI disabled its server-side search API in 2020 under unmanageable
    # load, so `pip search` no longer works
    # (https://github.com/pypa/pip/issues/5216#issuecomment-744605466).
    operation_notes: ClassVar = {
        "search": (
            "PyPI disabled its server-side search API in 2020 "
            "([pypa/pip#5216]"
            "(https://github.com/pypa/pip/issues/5216#issuecomment-744605466)), "
            "so `pip search` no longer works."
        ),
        "outdated": (
            "Lists only the packages of the user directory when pip installs "
            "there by default."
        ),
        "upgrade_all": (
            "Upgrades only the packages of the user directory when pip installs "
            "there by default."
        ),
    }

    name = "Python pip"

    homepage_url = "https://pip.pypa.io"
    documentation_url = "https://pip.pypa.io/en/stable/cli/"
    repository_url = "https://github.com/pypa/pip"
    wikipedia_url = "https://en.wikipedia.org/wiki/Pip_(package_manager)"
    logo = "pypi"

    keywords = ("pypi",)

    platforms = ALL_PLATFORMS

    privileged_operations = frozenset({"install", "remove", "upgrade"})

    requirement = ">=26.1.0"
    """[26.1](https://github.com/pypa/pip/releases/tag/26.1) is the first version to
    ship `--uploaded-prior-to`, the release-age gate mpm uses for the supply-chain
    cooldown (see {attr}`cooldown_env_var`). Older pip releases silently ignore
    `PIP_UPLOADED_PRIOR_TO`, so the floor avoids advertising a gate that does
    nothing.
    """

    cooldown_env_var = "PIP_UPLOADED_PRIOR_TO"
    """pip honors a release-age cooldown through its `--uploaded-prior-to` resolver
    option.

    pip maps any `PIP_<UPPER_SNAKE>` environment variable to a config setting, so
    `PIP_UPLOADED_PRIOR_TO` sets the option without touching the user's `pip.conf`.
    The flag excludes from resolution any distribution uploaded after the given
    instant, which covers `install` and `upgrade` (with transitive dependencies).
    pip parses the RFC 3339 timestamp produced by the default
    {meth}`meta_package_manager.execution.CLIExecutor.cooldown_env_value`.

    See [pypa/pip#13674](https://github.com/pypa/pip/issues/13674).
    """

    # Targets `python3` CLI first to allow for some systems (like macOS) to keep the
    # default `python` CLI tied to the Python 2.x ecosystem.
    cli_names = ("python3", "python")

    pre_args = (
        "-m",
        "pip",  # Canonical call to Python's pip module.
        "--no-color",  # Suppress colored output.
    )

    version_cli_options = (*pre_args, "--version")
    version_regexes = (r"pip\s+(?P<version>\S+)",)
    """
    ```{code-block} shell-session

    $ python -m pip --no-color --version
    pip 26.2.1 from /tmp/mpm-pip/lib/python3.14/site-packages/pip (python 3.14)
    ```
    """

    def search_all_cli(
        self,
        cli_names: Iterable[str],
        env=None,
    ) -> Generator[Path, None, None]:
        """Yield the Python interpreters the pip manager may target.

        The running interpreter is probed first, so an `mpm` installed into a
        virtualenv manages that virtualenv's own packages, then the Python(s)
        found on `PATH`. Three kinds of interpreter are skipped, so the pip
        manager only ever targets a scope the user can actually install into:

        - mpm's own bundle, from a distributor or compiled by Nuitka (see
          `_running_from_bundled_app`),
        - any externally-managed, non-virtualenv interpreter {pep}`668` would
          forbid `pip install` into (see `_pip_install_blocked`), and
        - any interpreter carrying no `pip` at all (see
          `_pip_module_missing`).

        When every candidate is skipped the manager is left with no
        {attr}`~meta_package_manager.execution.CLIExecutor.cli_path` and reports as
        unavailable, which is correct: there is no user-managed pip environment to
        act on.

        ```{todo}

        Evaluate [findpython](https://github.com/frostming/findpython) (the
        maintained MIT rewrite of `pythonfinder`) to replace the discovery
        loop here. It would only cover discovery: the eligibility filters
        (`_running_from_bundled_app`, `_pip_install_blocked`,
        `_pip_module_missing`) stay mpm's job, since findpython locates
        interpreters but judges neither whether one carries `pip` nor whether
        `pip install` is allowed into it.
        ```
        """
        current_python = None
        current_exec = sys.executable
        # Skip the running interpreter when it is mpm's own bundled environment:
        # probing it would shadow the user's real Python and surface mpm and its
        # pinned dependencies as bogus pip upgrades.
        if current_exec and not self._running_from_bundled_app():
            current_python = Path(current_exec)
            # Still track it for the dedup below even when it is not a pip scope.
            if not self._pip_install_blocked(
                current_python
            ) and not self._pip_module_missing(current_python):
                yield current_python

        # Return the rest of the Python executables found on the system as usual,
        # skipping the one already covered above, any externally-managed,
        # non-virtualenv interpreter pip could not install into, and any that
        # carries no pip to drive.
        for py_path in super().search_all_cli(cli_names=cli_names, env=env):
            if (
                py_path == current_python
                or self._pip_install_blocked(py_path)
                or self._pip_module_missing(py_path)
            ):
                continue
            yield py_path

    @staticmethod
    def _running_from_bundled_app() -> bool:
        """Is `mpm` running from an application bundle of its own?

        Some distributors ship `mpm` inside a private virtualenv they own and
        manage, instead of installing it into a Python environment the user
        drives with pip. Homebrew is the canonical case: its formula stages
        `meta-package-manager` and every dependency under a `Cellar` prefix
        via `brew`, in a `--without-pip --system-site-packages` virtualenv
        whose interpreter {meth}`search_all_cli` would otherwise probe first.

        Treating that bundle as a pip scope is wrong twice over: it shadows the
        user's real Python (so `mpm --pip` reports only mpm's own closure), and
        it surfaces `meta-package-manager` itself, its pinned dependencies, and
        unrelated `--system-site-packages` leakage as outdated pip packages
        whose upgrade command would mutate the bundle behind the distributor's
        back. When this returns `True`, {meth}`search_all_cli` skips the
        running interpreter and falls through to the Python(s) on `PATH`.

        The standalone binaries are such a bundle too. Nuitka compiles `mpm` and
        its interpreter into one executable, whose interpreter carries no `pip`.
        In the onefile binaries of the releases, `sys.executable` names a
        `python` file that the extraction folder does not hold. Probed first, it
        would leave the manager with no usable interpreter, whatever the `PATH`
        holds.

        Detection keys on three fingerprints, each conclusive on its own:

        - Nuitka defines `__compiled__` in the globals of each module it
          compiles,
        - `sys.prefix` sits under a `Cellar` directory (covering the
          `/opt/homebrew`, `/usr/local` and Linuxbrew prefixes), or
        - `meta-package-manager`'s `INSTALLER` dist-info record is `brew`.

        ```{note}

        Other standalone-app installers (`pipx`, `uv tool`) also place
        `mpm` in a private virtualenv, but are not detected here: they
        leave an `INSTALLER` of `pip` or `uv` and live outside
        `Cellar`, so these signals alone cannot tell them apart from a
        deliberate user install. `_pip_module_missing` catches them
        instead, on the conclusive signal that such a virtualenv carries no
        `pip` to drive. See [#1767](https://github.com/kdeldycke/meta-package-manager/issues/1767).
        ```
        """
        if "__compiled__" in globals():
            return True
        if "/Cellar/" in sys.prefix:
            return True
        try:
            installer = (
                importlib.metadata.distribution("meta-package-manager").read_text(
                    "INSTALLER",
                )
                or ""
            )
        except importlib.metadata.PackageNotFoundError:
            return False
        return installer.strip().lower() == "brew"

    def _pip_install_blocked(self, python_path: Path) -> bool:
        """Would {pep}`668` block `pip install` into `python_path`'s default scope?

        Runs the candidate interpreter with {data}`_EXTERNALLY_MANAGED_PROBE` to
        decide whether it is an externally-managed, non-virtualenv interpreter: the
        kind a system or distribution package manager owns, where pip refuses to
        install. {meth}`search_all_cli` drops such interpreters so the pip manager
        only ever targets a Python the user can actually install into, instead of
        surfacing that environment's distro-managed packages as outdated pip upgrades
        whose installation pip would reject.

        Errs on the side of keeping a candidate: a probe that times out, crashes, or
        prints anything unexpected returns `False`, leaving discovery untouched
        rather than hiding a usable interpreter.
        """
        return _externally_managed(python_path, self.timeout)

    def _pip_module_missing(self, python_path: Path) -> bool:
        """Does `python_path` carry no `pip`, leaving `python -m pip` unrunnable?

        Runs the candidate interpreter with {data}`_PIP_MODULE_PROBE`. Every
        operation of this manager is a `python -m pip` call, so an interpreter
        without the module is not a pip scope at all: {meth}`search_all_cli` drops
        it and falls through to the next candidate, instead of selecting it and
        then failing every operation against it.

        This is what excludes the private virtualenv a standalone-app installer
        builds for `mpm` itself. `uv tool install` and `pipx` seed no `pip` there,
        so the environment `mpm` runs from is skipped on the one signal that is
        conclusive, where the `_running_from_bundled_app` fingerprints cannot
        tell such an install apart from a deliberate one. A virtualenv the user
        does drive with `pip` keeps its `pip`, so it stays a candidate and the
        running interpreter is still preferred.

        It also drops a candidate that is no interpreter at all. Windows keeps
        `python.exe` and `python3.exe` app-execution aliases on `PATH` whether or
        not a Store Python is installed, and `search_all_cli` has to keep yielding
        such aliases, `winget.exe` being one. An alias with nothing behind it
        prints its advert to `<stderr>` and exits `9009`, so a probe that failed
        without ever reaching {data}`_PIP_PROBE_MARKER` is read as unusable rather
        than as a Python whose `pip` went missing.

        Errs on the side of keeping a candidate everywhere else: a probe that times
        out, crashes before running, or exits `0` saying something unexpected
        returns `False`, leaving discovery untouched rather than hiding a usable
        interpreter.
        """
        result = _probe_interpreter(python_path, _PIP_MODULE_PROBE, self.timeout)
        if result is None:
            return False
        stdout = result.stdout or ""
        if f"{_PIP_PROBE_MARKER} 1" in stdout:
            return False
        if f"{_PIP_PROBE_MARKER} 0" in stdout:
            return True
        # The marker never appeared, so the binary did not run the probe. A
        # non-zero exit settles that it cannot: nothing to drive `python -m pip`
        # with. A zero exit is left alone, being unexplained rather than refuted.
        return result.returncode != 0

    @cached_property
    def version(self) -> TokenizedString | None:
        """Print Python's own version before Pip's.

        This gives much more context to the user about the environment when a Python
        executable is found but Pip is not.

        Runs:

        ```{code-block} shell-session

        $ python --version --version
        Python 3.10.10 (Feb  8 2023, 05:34) [Clang 14.0.0 (clang-1400.0.29.202)]
        ```
        """
        if self.executable:
            # Tag this as a version probe so it inherits the short read-only timeout
            # rather than the long mutating default, matching the base `version`
            # property. `python --version` should never need the conservative cap.
            self._active_operation = VERSION_PROBE
            self.run_cli(
                ("--version", "--version"),
                auto_pre_cmds=False,
                auto_pre_args=False,
                auto_post_args=False,
                force_exec=True,
                auto_extra_args=False,
            )

        # XXX The sentence below gets modernized with `super().version` by ruff.
        # See: https://beta.ruff.rs/docs/rules/#pyupgrade-up
        # But we're explicitly using the old syntax to bypass `cached_property`.
        return super(Pip, self).version  # noqa: UP008

    @cached_property
    def install_root(self) -> Path | None:
        """The `site-packages` directory of the python driving this pip.

        Asked of the interpreter itself, so `override_pre_args` drops the
        `-m pip` plumbing every other operation rides:

        ```{code-block} console

        $ python3 -c "import sysconfig; print(sysconfig.get_paths()['purelib'])"
        /usr/lib/python3/dist-packages
        ```
        """
        output = self.run_cli(
            "-c",
            "import sysconfig; print(sysconfig.get_paths()['purelib'])",
            override_pre_args=(),
            force_exec=True,
            auto_extra_args=False,
        ).strip()
        return Path(output) if output else None

    @cached_property
    def package_folders(self) -> tuple[Path, ...]:
        """The folders of the Python that this pip drives.

        Read by `_package_folders`. The system Python of Fedora lists the
        packages of RPM under `/usr/lib`, inside
        {data}`~meta_package_manager.platforms.DISTRIBUTION_FOLDERS`, so `pip`
        there shares the lane of `dnf5`. A virtual environment lists its own
        folders, and keeps a lane of its own.
        """
        if not self.cli_path:
            return ()
        return _package_folders(self.cli_path, self.timeout)

    def _probe_user_install_dir(self) -> Path | None:
        """The user directory, if `pip install` writes there by default, else `None`.

        The hook behind
        {attr}`~meta_package_manager.manager.PackageManager.user_install_dir`.
        pip decides in this order:

        1. A `user` setting wins, from a `pip.conf` file or from `PIP_USER`.
        2. Without it, pip installs to the user directory when the user cannot
           write to `site-packages`. A virtual environment never does, as it
           turns the user directory off.

        A dry run makes pip print its choice, which it takes before it looks for
        the package. That package is `pip` itself, which is always installed, so
        the run needs no index. A `user` setting shows at the second `--verbose`
        only. On Fedora 44, with pip `26.3.1`:

        ```{code-block} console

        $ python3 -m pip --no-color install --dry-run --verbose --verbose --no-index pip
        Using pip 26.3.1 from /usr/local/lib/python3.14/site-packages/pip (python 3.14)
        Defaulting to user installation because normal site-packages is not writeable
        (...)
        $ python3 -m site --user-site
        /home/user/.local/lib/python3.14/site-packages
        ```
        """
        output = self.run_cli(
            "install",
            "--dry-run",
            "--verbose",
            "--verbose",
            "--no-index",
            "pip",
            force_exec=True,
            auto_extra_args=False,
        )
        if not _USER_INSTALL_REGEX.search(output):
            return None
        user_site = self.run_cli(
            "-m",
            "site",
            "--user-site",
            override_pre_args=(),
            force_exec=True,
            auto_extra_args=False,
        ).strip()
        return Path(user_site) if user_site else None

    def _packages_in(self, directory: Path) -> frozenset[str]:
        """Names of the packages in the user directory, which pip finds by itself.

        `--path` would take `directory`, but pip refuses it next to a `user`
        setting that applies to all its commands, like `PIP_USER`.

        ```{code-block} console

        $ python3 -m pip --no-color list --user --format=json
        [{"name": "pip", "version": "26.3"}]
        ```
        """
        output = self.run_cli(
            "list",
            "--user",
            "--format=json",
            force_exec=True,
            must_succeed=True,
            auto_extra_args=False,
        )
        return frozenset(package["name"] for package in self.parse_json(output) or ())

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ python -m pip --no-color list --format=json --verbose --quiet
        [
         {
            "version": "1.3",
            "name": "backports.functools-lru-cache",
            "location": "/usr/local/lib/python3.7/site-packages",
            "installer": "pip"
          },
          {
            "version": "0.9999999",
            "name": "html5lib",
            "location": "/usr/local/lib/python3.7/site-packages",
            "installer": "pip"
          },
          {
            "name": "setuptools",
            "version": "46.0.0",
            "location": "/usr/local/lib/python3.7/site-packages",
            "installer": ""
          },
          {
            "version": "2.8",
            "name": "Jinja2",
            "location": "/usr/local/lib/python3.7/site-packages",
            "installer": ""
          }
        ]
        ```
        """
        # --quiet is required here to silence warning and error messages
        # mangling the JSON content.
        output = self.run_cli(
            "list", "--format=json", "--verbose", "--quiet", must_succeed=True
        )

        data = self.parse_json(output)
        if data:
            for package in data:
                yield self.package(
                    id=package["name"],
                    installed_version=package["version"],
                )

    def package_metadata_batch(
        self,
        packages: Iterable[Package],
    ) -> Iterator[tuple[Package, PackageMetadata]]:
        """Enrich installed pip packages via {mod}`importlib.metadata`.

        Each installed distribution exposes its `METADATA` file (the
        `Core Metadata` from {pep}`621`) plus `RECORD`, `WHEEL`,
        and `INSTALLER` files in its `.dist-info` directory. This
        method reads them in-process: no shell-outs, no network, fast
        enough to enumerate hundreds of distributions in a fraction of a
        second.

        Maps `Home-page` / `Project-URL` lines into the portable
        `homepage` / `vcs_url` / `issue_tracker_url` slots, walks
        `Requires-Dist` into typed {class}`meta_package_manager.package.Dependency`
        edges, and promotes the upstream author or maintainer to
        {class}`meta_package_manager.package.Originator`.
        """
        package_list = list(packages)
        if not package_list:
            return

        for package in package_list:
            try:
                dist = importlib.metadata.distribution(package.id)
            except importlib.metadata.PackageNotFoundError:
                yield package, EMPTY_METADATA
                continue
            try:
                yield package, self._distribution_metadata(dist)
            except Exception:  # noqa: BLE001
                yield package, EMPTY_METADATA

    @staticmethod
    def _distribution_metadata(
        dist: importlib.metadata.Distribution,
    ) -> PackageMetadata:
        """Translate an `importlib.metadata.Distribution` into package metadata.

        The result is a {class}`~meta_package_manager.package.PackageMetadata`.
        """
        # `Distribution.metadata` returns an `email.message.Message` at
        # runtime, but the typeshed protocol omits `.get()` on the older
        # Python versions we still support.
        meta = cast("email.message.Message", dist.metadata)

        homepage = meta.get("Home-page") or None
        vcs_url = None
        issue_tracker_url = None
        # PEP 621 split the legacy Home-page header into the Project-URL
        # multi-value field with a `label, url` payload. The exact
        # labels vary across PyPI projects, so match on conventional
        # substrings while staying case-insensitive.
        for raw in meta.get_all("Project-URL") or ():
            if "," not in raw:
                continue
            label, _, url = raw.partition(",")
            label_key = label.strip().lower()
            url = url.strip()
            if not url:
                continue
            if not homepage and label_key in {"home", "homepage", "documentation"}:
                homepage = url
            if not vcs_url and label_key in {
                "source",
                "repository",
                "source code",
                "code",
                "github",
            }:
                vcs_url = url
            if not issue_tracker_url and label_key in {
                "issues",
                "issue tracker",
                "bug tracker",
                "tracker",
                "bugs",
            }:
                issue_tracker_url = url

        # Core metadata 2.4 moved the license to an SPDX expression in
        # `License-Expression`, which readers prefer when `License` is set too.
        license_str = meta.get("License-Expression") or meta.get("License") or None
        if license_str and "\n" in license_str:
            # Some projects dump the full license text here. Truncate to
            # the first line so the SPDX parser has a fighting chance.
            license_str = license_str.splitlines()[0].strip()

        # An address field holds RFC 822 addresses, comma-separated, each bare or
        # as `Name <address>`. The first one gives the address, and its name
        # stands in for a missing `Author`: PEP 621 writes an author with both a
        # name and an address to `Author-email` alone.
        address_field = meta.get("Author-email") or meta.get("Maintainer-email")
        addresses = email.utils.getaddresses([address_field]) if address_field else []
        address_name, address = addresses[0] if addresses else ("", "")
        author_name = meta.get("Author") or meta.get("Maintainer") or address_name
        originator = None
        if author_name:
            originator = Originator(name=author_name, email=address or None)

        # Requires-Dist lines look like `cryptography>=42.0; python_version<'3.13'`.
        # The name lands in `target_id` and the version constraint beside it,
        # while the environment marker decides the scope alone.
        deps: list[Dependency] = []
        for raw in meta.get_all("Requires-Dist") or ():
            spec, _, marker = raw.partition(";")
            name, _, constraint = _split_dep_spec(spec)
            if name:
                deps.append(
                    Dependency(
                        target_id=name,
                        scope=(
                            DependencyScope.OPTIONAL
                            if _EXTRA_MARKER_REGEX.search(marker)
                            else DependencyScope.RUNTIME
                        ),
                        version_constraint=constraint or None,
                    )
                )

        extras: dict[str, object] = {}
        for keyword_header in ("Keywords",):
            value = meta.get(keyword_header)
            if value:
                extras[f"pip.{keyword_header.lower()}"] = value
        classifiers = meta.get_all("Classifier") or ()
        if classifiers:
            extras["pip.classifiers"] = list(classifiers)

        return PackageMetadata(
            download_url=meta.get("Download-URL") or None,
            homepage=homepage,
            vcs_url=vcs_url,
            issue_tracker_url=issue_tracker_url,
            license_declared=license_str,
            license_concluded=license_str,
            supplier=Supplier(name="PyPI", url="https://pypi.org"),
            originator=originator,
            summary=meta.get("Summary") or None,
            description=meta.get("Summary") or None,
            dependencies=tuple(deps),
            extras=extras,
        )

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        ```{note}

        The `--not-required` flag filters out transitive dependencies,
        restricting results to top-level packages only. Upgrading transitive
        dependencies can break version constraints of their parent packages.
        See [#1214](https://github.com/kdeldycke/meta-package-manager/issues/1214).
        ```

        ```{code-block} shell-session

        $ python -m pip --no-color list --format=json --outdated \
        > --not-required --verbose --quiet
        [
          {
            "latest_filetype": "wheel",
            "version": "0.7.9",
            "name": "alabaster",
            "latest_version": "0.7.10",
            "location": "/usr/local/lib/python3.7/site-packages",
            "installer": "pip"
          },
          {
            "latest_filetype": "wheel",
            "version": "0.9999999",
            "name": "html5lib",
            "latest_version": "0.999999999",
            "location": "/usr/local/lib/python3.7/site-packages",
            "installer": "pip"
           },
          {
            "latest_filetype": "wheel",
            "version": "2.8",
            "name": "Jinja2",
            "latest_version": "2.9.5",
            "location": "/usr/local/lib/python3.7/site-packages",
            "installer": "pip"
           },
          {
            "latest_filetype": "wheel",
            "version": "0.5.3",
            "name": "mccabe",
            "latest_version": "0.6.1",
            "location": "/usr/local/lib/python3.7/site-packages",
            "installer": "pip"
           },
          {
            "latest_filetype": "wheel",
            "version": "2.2.0",
            "name": "pycodestyle",
            "latest_version": "2.3.1",
            "location": "/usr/local/lib/python3.7/site-packages",
            "installer": "pip"
           },
          {
            "latest_filetype": "wheel",
            "version": "2.1.3",
            "name": "Pygments",
            "latest_version": "2.2.0",
            "location": "/usr/local/lib/python3.7/site-packages",
            "installer": ""
           }
        ]
        ```
        """
        # --quiet is required here to silence warning and error messages
        # mangling the JSON content.
        output = self.run_cli(
            "list",
            "--format=json",
            "--outdated",
            "--not-required",
            "--verbose",
            "--quiet",
            must_succeed=True,
        )

        data = self.parse_json(output)
        if data:
            for package in data:
                yield self.package(
                    id=package["name"],
                    installed_version=package["version"],
                    latest_version=package["latest_version"],
                )

    # No search operation: PyPI disabled its server-side search API in 2020 because of
    # unmanageable load, so `pip search` no longer works.
    # See https://github.com/pypa/pip/issues/5216#issuecomment-744605466.

    @version_not_implemented
    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        ```{code-block} shell-session

        $ python -m pip --no-color install arrow
        Collecting arrow
          Using cached arrow-1.1.1-py3-none-any.whl (60 kB)
        Collecting python-dateutil>=2.7.0
          Using cached python_dateutil-2.8.2-py2.py3-none-any.whl (247 kB)
        Requirement already satisfied: six>=1.5 in python3.9/site-packages (1.16.0)
        Installing collected packages: python-dateutil, arrow
        Successfully installed arrow-1.1.1 python-dateutil-2.8.2
        ```
        """
        # Marked privileged so --sudo / `[mpm.overrides.pip] sudo = true` can escalate
        # global installs; dormant by default (pip's default_sudo is False).
        return self.run_cli("install", package_id, sudo=True)

    @version_not_implemented
    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade the package provided as parameter.

        ```{code-block} shell-session

        $ python -m pip --no-color install --upgrade six
        Collecting six
          Using cached six-1.15.0-py2.py3-none-any.whl (10 kB)
        Installing collected packages: six
          Attempting uninstall: six
            Found existing installation: six 1.14.0
            Uninstalling six-1.14.0:
              Successfully uninstalled six-1.14.0
        Successfully installed six-1.15.0
        ```

        ```{note}

        Pip lacks support of a proper full upgrade command. Raising an error let the
        parent class upgrade packages one by one.

        See [pypa/pip#59](https://github.com/pypa/pip/issues/59).
        ```
        """
        return self.build_cli("install", "--upgrade", package_id, sudo=True)

    def remove(self, package_id: str) -> str:
        """Remove one package.

        ```{code-block} shell-session

        $ python -m pip --no-color uninstall --yes arrow
        ```
        """
        return self.run_cli("uninstall", "--yes", package_id, sudo=True)

    def cleanup_cache(self) -> None:
        """Removes things we don't need anymore.

        ```{code-block} shell-session

        $ python -m pip --no-color cache purge
        ```
        """
        self.run_cli("cache", "purge")

    def doctor_cli(self) -> tuple[str, ...]:
        """Generates the CLI running the native self-diagnosis.

        `check` verifies that installed packages have compatible dependencies,
        reporting conflicts on `<stdout>` and exiting non-zero on any.

        ```{code-block} shell-session

        $ python -m pip --no-color check
        No broken requirements found.
        ```
        """
        return self.build_cli("check")
