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

from extra_platforms import PALDO

from ..capabilities import version_not_implemented
from ..manager import PackageManager
from ..platforms import DISTRIBUTION_FOLDERS

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package


class Upkg(PackageManager):
    """The package manager of paldo.

    upkg turns the XML specifications of the paldo repository into a bash
    script, then runs that script. mpm installs the binary packages alone, as
    `upkg-install` does.

    `upkg-remove` plans each removal against the whole system: its script also
    upgrades every package that the repository updated. So mpm removes the
    package alone, through the `--force` mode of `upkg-remove`, which the
    script of upkg itself runs for each package it removes. That mode does not
    check whether another installed package needs the removed one.
    """

    operation_notes: ClassVar = {
        "outdated": "No command of upkg lists the packages it would upgrade.",
        "search": (
            "The search command of upkg matches the files of the installed "
            "packages, not the packages of the repository."
        ),
        "upgrade": "The upgrade command of upkg takes no package.",
        "upgrade_all": (
            "On a new install of paldo stable, the upgrade command of upkg stops "
            "on `Invalid package selection, cowardly refusing to remove bash.`, "
            "so mpm leaves it out."
        ),
        "sync": "Each run of upkg fetches the specifications it needs.",
    }

    name = "upkg"

    homepage_url = "https://www.paldo.org"
    wikipedia_url = "https://en.wikipedia.org/wiki/Upkg"

    keywords = ("paldo",)

    platforms = PALDO

    fixed_package_folders = DISTRIBUTION_FOLDERS
    """The packages of paldo install into the folders of the distribution."""

    default_sudo = True
    privileged_operations = frozenset({"install", "remove"})

    version_regexes = (r"Upkg (?P<version>\S+)",)
    """
    ```{code-block} shell-session

    $ upkg --version
    Upkg 1.4.1
    ```
    """

    _INSTALLED_REGEXP = re.compile(
        r"^-\s+(?P<package_id>.+?)-[^-\s]+-glibc-[^-\s]+-gcc-[^-\s]+-[^-\s]+-"
        r"(?P<version>\S+)$",
        re.MULTILINE,
    )
    """An installed package reads `{id}-{arch}-glibc-{version}-gcc-{version}-{build}`,
    then its own version: the middle fields name the toolchain that built it. A
    tagged package, like the kernel, keeps its tag in its ID, as the package
    database of upkg does."""

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ upkg-list
        -  Authen-SASL-x86_64-glibc-2.43-gcc-16-1-2.16-2
        -  ImageMagick-x86_64-glibc-2.43-gcc-16-1-7.1.2-22-1
        -  bash-completion-x86_64-glibc-2.43-gcc-16-1-2.16.0-1
        -  bash-x86_64-glibc-2.43-gcc-16-1-5.3-2
        -  glibc-x86_64-glibc-2.43-gcc-16-1-2.43-3
        -  linux-7.2.7-paldo1-x86_64-x86_64-glibc-2.43-gcc-16-1-7.2.7-1
        -  linux-firmware-x86_64-glibc-2.43-gcc-16-1-20260919-1
        -  linux-headers-x86_64-glibc-2.43-gcc-16-1-7.2-1
        -  nano-x86_64-glibc-2.43-gcc-16-1-9.1-1
        ```
        """
        output = self.run_cli(
            override_cli_path=self.sibling_cli("upkg-list", same_dir=True),
            must_succeed=True,
        )
        for match in self._INSTALLED_REGEXP.finditer(output):
            yield self.package(
                id=match.group("package_id"),
                installed_version=match.group("version"),
            )

    @version_not_implemented
    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package with the dependencies it lacks.

        The script asks to confirm its plan, and takes an empty answer as a yes.

        ```{code-block} shell-session

        $ sudo upkg-install tree
        ```
        """
        return self.run_cli(
            package_id,
            override_cli_path=self.sibling_cli("upkg-install", same_dir=True),
            sudo=True,
        )

    def remove(self, package_id: str) -> str:
        """Remove one package.

        ```{code-block} shell-session

        $ sudo upkg-remove --force tree
        ```
        """
        return self.run_cli(
            "--force",
            package_id,
            override_cli_path=self.sibling_cli("upkg-remove", same_dir=True),
            sudo=True,
        )
