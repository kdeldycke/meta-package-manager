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

from extra_platforms import HAIKU

from ..capabilities import search_capabilities, version_not_implemented
from ..manager import PackageManager
from ..version import parse_version

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package


class Pkgman(PackageManager):
    """The package manager of Haiku.

    pkgman installs the packages of the Haiku and HaikuPorts repositories, and
    is the command-line twin of the HaikuDepot application.

    Haiku has two installation locations: the system one, where pkgman installs
    by default, and the home one, which `pkgman install --home` targets. mpm
    lists and changes the packages of the system location alone.

    Haiku runs every program as its single user, so no operation needs `sudo`.
    """

    operation_notes: ClassVar = {
        "cleanup": (
            "The cleanup command of pkgman deletes the earlier states of the "
            "system, which the boot loader can roll back to, so mpm never runs it."
        ),
    }

    name = "pkgman"

    homepage_url = "https://www.haiku-os.org"
    repository_url = "https://github.com/haiku/haiku"

    keywords = ("haiku",)

    platforms = HAIKU

    version_cli = "uname"
    """No binary of the suite reports a version, and pkgman ships with the base
    system. So its version is the revision of Haiku that `uname -v` reports."""

    version_cli_options = ("-v",)

    version_regexes = (r"^hrev(?P<version>\d\S*)",)
    """
    ```{code-block} shell-session

    $ uname -v
    hrev59866+79 Aug 25 2026 03:02:
    ```
    """

    _DETAILS_ROW_REGEXP = re.compile(
        r"^(?P<repository><system>|<home>|\S+)\s+(?P<package_id>\S+)\s+"
        r"(?P<version>\S+)\s+(?P<arch>\S+)\s*$",
        re.MULTILINE,
    )
    """A row of the `--details` table names the repository of the package, or
    its installation location between angle brackets."""

    _LOCATIONS = frozenset({"<system>", "<home>"})

    def _details(self, *args: str) -> Iterator[re.Match[str]]:
        """Yield the rows of a `search --details` table.

        The rows follow the line of dashes under the column headers. A search
        that matches nothing prints `No matching packages found.` instead of
        the table.
        """
        output = self.run_cli(
            "search", "--details", *args, auto_extra_args=True, must_succeed=True
        )
        _, separator, table = output.partition("\n---")
        if not separator:
            return
        yield from self._DETAILS_ROW_REGEXP.finditer(table.partition("\n")[2])

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ pkgman search --details --all --installed-only
        Repository  Name                      Version                  Arch
        ---------------------------------------------------------------------
        <system>    bash                      5.3.015-1                x86_64
        <system>    bc                        1.07.1-2                 x86_64
        <system>    be_book                   2008_10_26-7             any
        <system>    bepdf                     2.1.4-6                  x86_64
        <system>    brotli                    1.2.0-1                  x86_64
        <system>    bzip2                     1.0.8-3                  x86_64
        <system>    ca_root_certificates      2026_07_16-1             any
        <system>    coreutils                 9.11-2                   x86_64
        <system>    curl                      8.21.0-1                 x86_64
        <system>    dav1d                     1.5.4-2                  x86_64
        ```
        """
        for row in self._details("--all", "--installed-only"):
            if row["repository"] == "<system>":
                yield self.package(
                    id=row["package_id"],
                    installed_version=row["version"],
                )

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        pkgman has no listing of its upgrades, and `pkgman update` applies them
        once it lists them. So mpm reads the version of each package in each
        repository, and reports an installed package that a repository carries
        in a newer version.

        ```{code-block} shell-session

        $ pkgman search --details --all
        Repository  Name                                       Version                   Arch
        ---------------------------------------------------------------------------------------
        HaikuPorts  0ad                                        0.28.0-1                  x86_64
        HaikuPorts  0ad_data                                   0.28.0-1                  any
        <system>    bash                                       5.3.015-1                 x86_64
        HaikuPorts  bash                                       5.3.015-1                 x86_64
        <system>    curl                                       8.21.0-1                  x86_64
        HaikuPorts  curl                                       8.24.0-1                  x86_64
        <system>    git                                        2.54.0-1                  x86_64
        HaikuPorts  git                                        2.56.1-1                  x86_64
        <system>    haiku                                      r1~beta6_hrev59866_79-1   x86_64
        Haiku       haiku                                      r1~beta6_hrev59866_101-1  x86_64
        <system>    nano                                       9.1-1                     x86_64
        HaikuPorts  nano                                       9.1-1                     x86_64
        <system>    python3.14                                 3.14.7-1                  x86_64
        HaikuPorts  python3.14                                 3.14.11-1                 x86_64
        ```
        """
        installed: dict[tuple[str, str], str] = {}
        newest: dict[tuple[str, str], str] = {}
        for row in self._details("--all"):
            key = (row["package_id"], row["arch"])
            version = row["version"]
            if row["repository"] == "<system>":
                installed[key] = version
            elif row["repository"] not in self._LOCATIONS:
                best = newest.get(key)
                if best is None or parse_version(version) > parse_version(best):
                    newest[key] = version

        for (package_id, arch), version in installed.items():
            latest = newest.get((package_id, arch))
            if latest and parse_version(latest) > parse_version(version):
                yield self.package(
                    id=package_id,
                    installed_version=version,
                    latest_version=latest,
                )

    @search_capabilities(extended_support=True, exact_support=False)
    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        The `name` scope matches the query in package names alone, the `full`
        scope also in their summaries and descriptions. A package carried by
        several repositories is reported once, at its newest version.

        ```{caution}
        Search does not support exact matching.
        ```

        ```{code-block} shell-session

        $ pkgman search --details --search-scope=name nano
        Repository  Name                      Version  Arch
        -----------------------------------------------------
        <system>    nano                      9.1-1    x86_64
        HaikuPorts  nano                      9.1-1    x86_64
        HaikuPorts  nano_source               9.1-1    source
        HaikuPorts  nanosaur                  1.4.3-5  x86_64
        HaikuPorts  nanosaur_source           1.4.3-5  source
        HaikuPorts  nanosvgtranslator         1.1.0-1  x86_64
        HaikuPorts  nanosvgtranslator_source  1.1.0-1  source
        ```
        """
        newest: dict[str, str] = {}
        scope = "full" if extended else "name"
        for row in self._details(f"--search-scope={scope}", query):
            if row["repository"] in self._LOCATIONS:
                continue
            package_id, version = row["package_id"], row["version"]
            best = newest.get(package_id)
            if best is None or parse_version(version) > parse_version(best):
                newest[package_id] = version

        for package_id, version in newest.items():
            yield self.package(id=package_id, latest_version=version)

    @version_not_implemented
    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        `-y`, which has no long form, confirms the changes.

        ```{code-block} shell-session

        $ pkgman install -y nyancat
        ```
        """
        return self.run_cli("install", "-y", package_id)

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all outdated packages.

        ```{code-block} shell-session

        $ pkgman update -y
        ```
        """
        return self.build_cli("update", "-y")

    @version_not_implemented
    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade one package.

        ```{code-block} shell-session

        $ pkgman update -y nano
        ```
        """
        return self.build_cli("update", "-y", package_id)

    def remove(self, package_id: str) -> str:
        """Remove one package.

        ```{code-block} shell-session

        $ pkgman uninstall -y nyancat
        ```
        """
        return self.run_cli("uninstall", "-y", package_id)

    def sync(self) -> None:
        """Refresh the package lists of the repositories.

        ```{code-block} shell-session

        $ pkgman refresh
        ```
        """
        self.run_cli("refresh")
