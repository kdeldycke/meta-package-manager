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

from extra_platforms import NUTYX

from ..capabilities import search_capabilities, version_not_implemented
from ..manager import PackageManager
from ..platforms import DISTRIBUTION_FOLDERS

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package


class Cards(PackageManager):
    """The package manager of NuTyX.

    cards installs the binary packages of the NuTyX depots, and also builds a
    port from its recipe. mpm drives the binary side alone.

    A NuTyX port splits into a base package and sub-packages named after it,
    like `nano.doc` or `nano.fr`. Each one installs, upgrades and lists on its
    own, so a sub-package is a package of its own for mpm too.
    """

    name = "cards"

    homepage_url = "https://nutyx.org"
    repository_url = "https://github.com/NuTyX/cards"

    keywords = ("nutyx",)

    platforms = NUTYX

    fixed_package_folders = DISTRIBUTION_FOLDERS
    """The packages of NuTyX install into the folders of the distribution."""

    default_sudo = True
    privileged_operations = frozenset(
        {"cleanup", "install", "remove", "sync", "upgrade", "upgrade_all"},
    )

    version_cli = "pkginfo"
    """`cards` prints its own version only inside the usage screen it shows
    for a missing command. `pkginfo` belongs to the same suite and reports the
    same version."""

    version_regexes = (r"pkginfo \(cards\) (?P<version>\S+)",)
    """
    ```{code-block} shell-session

    $ pkginfo --version
    pkginfo (cards) 3.7.0
    ```
    """

    _INSTALLED_REGEXP = re.compile(
        r"^\s*(?:MAN|AUTO): \(\S+\) (?P<package_id>\S+) (?P<version>\S+)\s*$",
        re.MULTILINE,
    )
    """A `MAN` row is a package installed on request, an `AUTO` row one
    installed as a dependency."""

    _SEARCH_REGEXP = re.compile(
        r"^\(\S+\) (?P<package_id>\S+) (?P<version>\S+) ?(?P<description>.*?)\s*$",
        re.MULTILINE,
    )

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        `cards list` leaves out the packages installed as dependencies, where
        `pkginfo --installed` lists them all.

        ```{code-block} shell-session

        $ pkginfo --installed
        AUTO: (gui) aalib 1.4rc5-6
         MAN: (base) bash 5.3.15-1
         MAN: (base) cards 3.7.0-1
         MAN: (base) glibc 2.44-1
         MAN: (cli) nano 9.2-1
        ```
        """
        output = self.run_cli(
            "--installed",
            override_cli_path=self.sibling_cli("pkginfo", same_dir=True),
            must_succeed=True,
        )
        for match in self._INSTALLED_REGEXP.finditer(output):
            yield self.package(
                id=match.group("package_id"),
                installed_version=match.group("version"),
            )

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        Only the *Out of Date Packages* table lists a version. The packages of
        the other sections keep their version: a newer build of it, or a
        removal.

        ```{code-block} shell-session

        $ cards diff

        Number of Packages:                       709
        Unchanged Packages:                       382
        Added packages (new dependencies):        0

        Out of Date Packages (different version): 326
        Name:                                  Installed:      Available:
        cards                                  3.7.0-1         3.7.1-1
        coreutils                              9.11-2          9.12-1
        dbus                                   1.16.2-8        1.16.2-9
        firefox                                155.0.1-1       162.0-1
        gzip                                   1.14-2          1.15-1

        Obsoletes Packages (will be removed):     1
        gtk2

        Available space on your system:           52.96 Gbytes

        Total download size:                       1.30 Gbytes
        Total size of reinstalled packages:        4.39 Gbytes
        Total size of remove packages:             4.25 Gbytes
        Total amount of added bytes:              139.33 Mbytes

        Percentage of obsoletes packages: 47 %

        Use the command: sudo cards upgrade --proceed
        when you're ready to upgrade your system.
        ```
        """
        output = self.run_cli("diff", must_succeed=True)

        _, marker, section = output.partition("Out of Date Packages")
        if not marker:
            return
        # Skip the rest of the section title, then the column headers.
        for line in section.splitlines()[2:]:
            fields = line.split()
            # A blank line ends the table.
            if len(fields) != 3:
                break
            package_id, installed_version, latest_version = fields
            yield self.package(
                id=package_id,
                installed_version=installed_version,
                latest_version=latest_version,
            )

    @search_capabilities(extended_support=True, exact_support=False)
    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        `--name` matches the query in package names alone. Without it, cards
        also matches it in descriptions. The version that cards prints here
        leaves out the release that the other listings append to it. cards
        colors the names, and mpm strips the colors before it reads them.

        ```{caution}
        Search does not support exact matching.
        ```

        ```{code-block} shell-session

        $ cards search --name tree
        (gui) libostree 2026.4 Operating system and container binary deployment and upgrades
        (gui) libostree.devel 2026.4
        (gui) libostree.service 2026.4
        (gui) mimetreeparser 26.08.3 Parser for MIME trees
        (gui) mimetreeparser.devel 26.08.3
        (cli) tree 2.3.2 A directory listing program displaying a depth indented list of files
        (cli) tree.man 2.3.2
        ```
        """
        output = self.run_cli(
            "search",
            None if extended else "--name",
            query,
            must_succeed=True,
        )
        for match in self._SEARCH_REGEXP.finditer(output):
            yield self.package(
                id=match.group("package_id"),
                latest_version=match.group("version"),
                description=match.group("description") or None,
            )

    @version_not_implemented
    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        ```{code-block} shell-session

        $ sudo cards install tree
        ```
        """
        return self.run_cli("install", package_id, sudo=True)

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all outdated packages.

        Without `--proceed`, cards upgrades nothing and prints a summary when
        more than a fifth of the installed packages would be removed.

        ```{code-block} shell-session

        $ sudo cards upgrade --proceed
        ```
        """
        return self.build_cli("upgrade", "--proceed", sudo=True)

    @version_not_implemented
    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade one package.

        ```{code-block} shell-session

        $ sudo cards install --upgrade tree
        ```
        """
        return self.build_cli("install", "--upgrade", package_id, sudo=True)

    def remove(self, package_id: str) -> str:
        """Remove one package.

        ```{code-block} shell-session

        $ sudo cards remove tree
        ```
        """
        return self.run_cli("remove", package_id, sudo=True)

    def sync(self) -> None:
        """Download the package lists of the depots.

        ```{code-block} shell-session

        $ sudo cards sync
        ```
        """
        self.run_cli("sync", sudo=True)

    def cleanup_cache(self) -> None:
        """Delete the downloaded archives of the installed packages.

        ```{code-block} shell-session

        $ sudo cards purge
        ```
        """
        self.run_cli("purge", sudo=True)
