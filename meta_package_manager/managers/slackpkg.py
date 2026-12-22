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

import re
from typing import ClassVar

from extra_platforms import SLACKWARE

from ..capabilities import search_capabilities, version_not_implemented
from ..execution import CLIError
from ..manager import PackageManager
from ..platforms import DISTRIBUTION_FOLDERS

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from ..package import Package


class Slackpkg(PackageManager):
    """The package manager of Slackware.

    slackpkg installs, upgrades and removes the packages of an official
    Slackware mirror, through Slackware's own `installpkg`, `upgradepkg` and
    `removepkg`. It shares their database of installed packages with
    {doc}`slapt-get </managers/slapt-get>`.

    slackpkg needs a mirror before mpm can drive it: uncomment one line of
    `/etc/slackpkg/mirrors`, then run `slackpkg update gpg` and
    `slackpkg update` once. On a mirror of Slackware -current, that first run
    also asks to confirm the development tree, and records the answer in
    `/var/lib/slackpkg/current`. mpm answers none of these questions itself.

    slackpkg lists the installed packages against the package list of the
    mirror. So a package that the mirror no longer carries, or one built
    locally, appears in neither the installed nor the outdated packages.
    """

    operation_notes: ClassVar = {
        "cleanup": (
            "After an install, slackpkg deletes the package it downloaded, unless "
            "`DELALL` is off in `/etc/slackpkg/slackpkg.conf`."
        ),
    }

    name = "slackpkg"

    homepage_url = "https://slackpkg.org"
    repository_url = "https://github.com/piterpunk/slackpkg"
    wikipedia_url = "https://en.wikipedia.org/wiki/Slackpkg"
    logo = "slackware"

    platforms = SLACKWARE

    fixed_package_folders = DISTRIBUTION_FOLDERS
    """The packages of Slackware install into the folders of the distribution."""

    default_sudo = True
    privileged_operations = frozenset(
        {"install", "remove", "sync", "upgrade", "upgrade_all"},
    )

    pre_args = (
        "-dialog=off",
        "-batch=on",
        "-default_answer=y",
        "-spinning=off",
    )
    """Turns off the menus and the spinner, and answers yes to the confirmation
    of each operation. slackpkg has no other form of these options."""

    version_cli_options = ()
    """slackpkg prints its version at the top of the usage screen it shows when
    called with no argument, before it reads its configuration."""

    version_regexes = (r"slackpkg - version (?P<version>\S+)",)
    """
    ```{code-block} shell-session

    $ slackpkg
    slackpkg - version 15.0.10

    Usage:
    	slackpkg [OPTIONS] {install|remove|search|file-search|
    			    download|upgrade|reinstall} {PATTERN|FILE}
    	slackpkg [OPTIONS] {generate-template|install-template|remove-template}
    			   TEMPLATENAME
    	slackpkg [OPTIONS] info PACKAGE
    	slackpkg [OPTIONS] update [gpg]
    	slackpkg [OPTIONS] {clean-system|upgrade-all|install-new}
    	slackpkg [OPTIONS] {new-config|check-updates|show-changelog|help}

    If you need more information try to use 'slackpkg help' or look the
    slackpkg's manpage.
    ```
    """

    _CATCH_ALL_PATTERN = "-"
    """A search pattern that matches each package of the mirror.

    slackpkg greps its pattern in each row of its package list, and the full
    name of each package carries dashes between its fields.
    """

    _SEARCH_ROW_REGEXP = re.compile(
        r"^\[(?P<status>uninstalled| installed |  upgrade  )\] - "
        r"(?P<packages>.+?)(?: --> (?P<latest>\S+))?\s*$",
        re.MULTILINE,
    )
    """A search row gives the status of the package, then its full name. An
    upgradable package also gives the full name of the mirror's version, after
    `-->`."""

    _FULL_NAME_REGEXP = re.compile(
        r"^(?P<name>.+)-(?P<version>[^-]+)-(?P<arch>[^-]+)-(?P<build>[^-]+)$",
    )
    """A Slackware package is named `{name}-{version}-{arch}-{build}`, and only
    the name can hold a dash."""

    _CONCURRENT_RUN_REFUSAL = "Another instance of slackpkg is running"
    """What slackpkg prints, with exit code `0`, when it finds the lock file of
    another run in `/var/lock`."""

    @classmethod
    def _split_full_name(cls, full_name: str) -> tuple[str, str] | None:
        """Split a full package name into its ID and version.

        The version keeps the build number, since a new build of the same
        version is an upgrade of its own.
        """
        match = cls._FULL_NAME_REGEXP.match(full_name)
        if not match:
            return None
        return match["name"], f"{match['version']}-{match['build']}"

    def _search_rows(self, pattern: str) -> Iterator[re.Match[str]]:
        """Yield the rows of a `search` for `pattern`.

        A package installed in several versions puts the arrow and the version of
        the mirror on a line of its own, which is joined back to its row first.
        """
        output = self.run_cli(
            "search", pattern, auto_extra_args=True, must_succeed=True
        )
        output = re.sub(r"\n\s+-->", " -->", output)
        yield from self._SEARCH_ROW_REGEXP.finditer(output)

    @staticmethod
    def _exact_pattern(package_id: str) -> str:
        """Build a pattern that selects `package_id` and no other package.

        slackpkg selects each package whose row in its list holds the pattern
        as a whole word. A bare `glibc` then also selects `glibc-i18n` and
        `glibc-zoneinfo`. This pattern matches the full name of the package
        instead, which ends with the space before the next field of the row.
        """
        name = re.sub(r"([.*\[\]\\^$])", r"\\\1", package_id)
        return f"{name}-[^-]*-[^-]*-[^-]*[[:space:]]"

    def _raise_concurrent_run_refusal(self, output: str) -> None:
        """Raise the refusal slackpkg reports with exit code `0`.

        slackpkg refuses every operation but its searches while it finds a lock
        file in `/var/lock`. The failure is relayed at `WARNING` and recorded in
        {attr}`~meta_package_manager.execution.CLIExecutor.cli_errors`, as the
        executor's own failure gate does for a non-zero exit.
        """
        if self._CONCURRENT_RUN_REFUSAL not in output:
            return
        exception = CLIError(
            0,
            output,
            "slackpkg refuses to run while it finds the lock file of another "
            "slackpkg run: remove /var/lock/slackpkg.* if none is running.",
        )
        self._relay_failure(exception)
        self.cli_errors.append(exception)
        raise exception

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        A search for a pattern that each package of the mirror holds gives the
        status of every package of the mirror's list.

        ```{code-block} shell-session

        $ slackpkg -dialog=off -batch=on -default_answer=y -spinning=off search -

        Looking for - in package list. Please wait... DONE

        The list below shows all packages with name matching "-".

        [  upgrade  ] - AMF-headers-1.5.2-noarch-1 --> AMF-headers-1.5.3-noarch-1
        [  upgrade  ] - Cython-3.2.5-aarch64-1 --> Cython-3.3.2-aarch64-2
        [uninstalled] - aha-0.5.1-aarch64-2
        [ installed ] - ca-certificates-20261118-noarch-1
        [  upgrade  ] - sed-4.10-aarch64-1 --> sed-4.10-aarch64-2

        You can search specific files using "slackpkg file-search file".
        ```
        """
        for row in self._search_rows(self._CATCH_ALL_PATTERN):
            if row["status"] == "uninstalled":
                continue
            for full_name in row["packages"].split(" / "):
                split = self._split_full_name(full_name)
                if split:
                    package_id, version = split
                    yield self.package(id=package_id, installed_version=version)

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        The rows of the `upgrade` status, out of the same search as
        {attr}`installed`.

        ```{code-block} shell-session

        $ slackpkg -dialog=off -batch=on -default_answer=y -spinning=off search -

        Looking for - in package list. Please wait... DONE

        The list below shows all packages with name matching "-".

        [  upgrade  ] - AMF-headers-1.5.2-noarch-1 --> AMF-headers-1.5.3-noarch-1
        [  upgrade  ] - Cython-3.2.5-aarch64-1 --> Cython-3.3.2-aarch64-2
        [uninstalled] - aha-0.5.1-aarch64-2
        [ installed ] - ca-certificates-20261118-noarch-1
        [  upgrade  ] - sed-4.10-aarch64-1 --> sed-4.10-aarch64-2

        You can search specific files using "slackpkg file-search file".
        ```
        """
        for row in self._search_rows(self._CATCH_ALL_PATTERN):
            if row["status"] != "  upgrade  " or not row["latest"]:
                continue
            latest = self._split_full_name(row["latest"])
            if not latest:
                continue
            for full_name in row["packages"].split(" / "):
                split = self._split_full_name(full_name)
                if split:
                    package_id, version = split
                    yield self.package(
                        id=package_id,
                        installed_version=version,
                        latest_version=latest[1],
                    )

    @search_capabilities(extended_support=False, exact_support=False)
    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        slackpkg looks for the query in each row of its package list, which
        also holds the version and the folder of each package: a query of
        `sed` matches `cups-browsed`.

        ```{caution}
        Search does not support extended or exact matching.
        ```

        ```{code-block} shell-session

        $ slackpkg -dialog=off -batch=on -default_answer=y -spinning=off search sed

        Looking for sed in package list. Please wait... DONE

        The list below shows all packages with name matching "sed".

        [  upgrade  ] - cups-browsed-2.1.1-aarch64-1 --> cups-browsed-2.1.1-aarch64-2
        [  upgrade  ] - sed-4.10-aarch64-1 --> sed-4.10-aarch64-2

        You can search specific files using "slackpkg file-search file".
        ```
        """
        for row in self._search_rows(query):
            # The mirror's version is the one after the arrow, or the only one.
            full_name = row["latest"] or row["packages"].split(" / ")[0]
            split = self._split_full_name(full_name)
            if split:
                package_id, version = split
                yield self.package(id=package_id, latest_version=version)

    @version_not_implemented
    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        The pattern selects the package and none of the packages whose name
        starts with its ID.

        ```{code-block} shell-session

        $ sudo slackpkg -dialog=off -batch=on -default_answer=y -spinning=off install 'aha-[^-]*-[^-]*-[^-]*[[:space:]]'
        ```
        """
        output = self.run_cli("install", self._exact_pattern(package_id), sudo=True)
        self._raise_concurrent_run_refusal(output)
        return output

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all outdated packages.

        ```{code-block} shell-session

        $ sudo slackpkg -dialog=off -batch=on -default_answer=y -spinning=off upgrade-all
        ```
        """
        return self.build_cli("upgrade-all", sudo=True)

    @version_not_implemented
    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade one package.

        ```{code-block} shell-session

        $ sudo slackpkg -dialog=off -batch=on -default_answer=y -spinning=off upgrade 'sed-[^-]*-[^-]*-[^-]*[[:space:]]'
        ```
        """
        return self.build_cli("upgrade", self._exact_pattern(package_id), sudo=True)

    def upgrade(
        self,
        package_id: str | None = None,
        version: str | None = None,
        *,
        outdated_ids: Iterable[str] | None = None,
    ) -> str:
        """Upgrade one or all packages, and raise the concurrent-run refusal."""
        output = super().upgrade(package_id, version, outdated_ids=outdated_ids)
        self._raise_concurrent_run_refusal(output)
        return output

    def remove(self, package_id: str) -> str:
        """Remove one package.

        ```{code-block} shell-session

        $ sudo slackpkg -dialog=off -batch=on -default_answer=y -spinning=off remove 'aha-[^-]*-[^-]*-[^-]*[[:space:]]'
        ```
        """
        output = self.run_cli("remove", self._exact_pattern(package_id), sudo=True)
        self._raise_concurrent_run_refusal(output)
        return output

    def sync(self) -> None:
        """Download the package lists of the mirror.

        ```{code-block} shell-session

        $ sudo slackpkg -dialog=off -batch=on -default_answer=y -spinning=off update
        ```
        """
        output = self.run_cli("update", sudo=True)
        self._raise_concurrent_run_refusal(output)
