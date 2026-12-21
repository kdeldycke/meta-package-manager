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

from extra_platforms import LINUX_LIKE

from ..capabilities import search_capabilities, version_not_implemented
from ..manager import PackageManager
from ..platforms import DISTRIBUTION_FOLDERS

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package


class XBPS(PackageManager):
    """X Binary Package System used by Void Linux.

    XBPS is split across several sibling binaries: `xbps-query` for
    read-only operations, `xbps-install` for installs, sync and
    upgrades, and `xbps-remove` for uninstalls and cache cleanup.
    """

    name = "Void XBPS"

    documentation_url = "https://docs.voidlinux.org/xbps/index.html"
    repository_url = "https://github.com/void-linux/xbps"
    wikipedia_url = "https://en.wikipedia.org/wiki/XBPS"
    logo = "voidlinux"

    keywords = ("void linux",)

    platforms = LINUX_LIKE

    fixed_package_folders = DISTRIBUTION_FOLDERS
    """The packages of Void install into the folders of the distribution."""

    default_sudo = True
    privileged_operations = frozenset(
        {"cleanup", "install", "remove", "sync", "upgrade", "upgrade_all"},
    )

    requirement = ">=0.59"
    """Version 0.59 is the first to ship the long-form options
    (`--list-pkgs`, `--repository`, `--search`, `--update`,
    `--dry-run`, `--sync`, `--yes`, `--clean-cache`,
    `--remove-orphans`) that the methods below depend on.
    """

    cli_names = ("xbps-install",)
    """Use `xbps-install` as the canonical entry point.

    The other XBPS binaries (`xbps-query`, `xbps-remove`) are looked up
    in the same directory as `xbps-install` via
    {attr}`cli_path
    <meta_package_manager.execution.CLIExecutor.cli_path>`.
    """

    version_regexes = (r"XBPS:\s+(?P<version>\S+)",)
    """The banner names the suite before its version, so the pattern skips that
    `XBPS:` prefix: the default regex captures it as the version instead, and
    the `requirement` above is then unsatisfiable. Every `xbps-*` binary prints
    this same `XBPS_RELVER` string.

    ```{code-block} shell-session

    $ xbps-install --version
    XBPS: 0.60.7 API: 20250629 GIT: UNSET
    ```
    """

    _INSTALLED_REGEXP = re.compile(
        r"^ii\s+(?P<pkgver>\S+)\s+(?P<description>.+)$",
        re.MULTILINE,
    )
    """Match installed entries from `xbps-query --list-pkgs` output.

    The first column is a two-character state code: `ii` (installed),
    `uu` (unpacked, awaiting configuration), `hr` (half-removed) or
    `??` (unknown). Only `ii` packages are reported as installed.
    """

    _OUTDATED_REGEXP = re.compile(
        r"^(?P<pkgver>\S+)\s+update\s+\S+\s+\S+\s+\S+\s+\S+\s*$",
        re.MULTILINE,
    )
    """Match update entries from `xbps-install --update --dry-run` output.

    Each line has the format
    `<pkgver> <action> <arch> <repository> <installedsize> <downloadsize>`.
    Only `update` actions are kept, skipping `install`, `configure` and
    `remove` entries that may also appear in a transaction.
    """

    _SEARCH_REGEXP = re.compile(
        r"^\[[\*\-]\]\s+(?P<pkgver>\S+)\s+(?P<description>.+)$",
        re.MULTILINE,
    )
    """Match search entries from `xbps-query --repository --search` output.

    Each line is prefixed with `[*]` (already installed) or `[-]`
    (available in the repository).
    """

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ xbps-query --list-pkgs
        ii acl-2.4.0_1                        Access Control List filesystem support
        ii acpid-2.0.34_4                     ACPI Daemon (acpid) With Netlink Support
        ii alsa-firmware-1.2.4_1              Advanced Linux Sound Architecture (ALSA) firmware
        ```
        """
        output = self.run_cli(
            "--list-pkgs",
            override_cli_path=self.sibling_cli("xbps-query", same_dir=True),
        )

        for match in self._INSTALLED_REGEXP.finditer(output):
            if split := self.split_name_version(match.group("pkgver")):
                package_id, version = split
                yield self.package(
                    id=package_id,
                    description=match.group("description").strip(),
                    installed_version=version,
                )

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        ```{caution}
        Reads from the local repository cache. Run
        {meth}`~meta_package_manager.manager.PackageManager.sync` first to refresh the
        index.
        ```

        ```{code-block} shell-session

        $ xbps-install --update --dry-run
        sl-5.05_1 update x86_64 https://repo-default.voidlinux.org/current 36429 9469
        ```
        """
        installed_versions = self.installed_version_map

        output = self.run_cli("--update", "--dry-run")

        for match in self._OUTDATED_REGEXP.finditer(output):
            if split := self.split_name_version(match.group("pkgver")):
                package_id, version = split
                yield self.package(
                    id=package_id,
                    installed_version=installed_versions.get(package_id),
                    latest_version=version,
                )

    @property
    def orphans(self) -> Iterator[Package]:
        """Fetch packages installed as dependencies that nothing requires anymore.

        ```{code-block} shell-session

        $ xbps-query --list-orphans
        figlet-2.2.5_6
        ```
        """
        output = self.run_cli(
            "--list-orphans",
            override_cli_path=self.sibling_cli("xbps-query", same_dir=True),
        )

        for token in output.splitlines():
            if split := self.split_name_version(token.strip()):
                package_id, version = split
                yield self.package(id=package_id, installed_version=version)

    @search_capabilities(extended_support=False, exact_support=False)
    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        ```{caution}
        `xbps-query --search` matches against `pkgver` and
        `short_desc` properties at the same time. Extended and exact
        matching are not supported, so the best subset of results is
        returned and refined later by
        {meth}`meta_package_manager.manager.PackageManager.refiltered_search`.
        ```

        ```{code-block} shell-session

        $ xbps-query -R --search firefox
        [-] Gokapi-2.2.4_1                          Lightweight, self-hosted Firefox Send alternative
        [-] ffsend-0.2.77_2                         Fully featured Firefox Send client
        [-] firefox-155.0_1                         Mozilla Firefox web browser
        [-] firefox-esr-140.14.0_1                  Mozilla Firefox web browser - Extended Support Release
        ```
        """
        output = self.run_cli(
            # `-R` has no long form of its own: `--repository` is a different
            # option taking a URL, so it consumes the `--search` that follows
            # and the query is then read as a package to show properties for.
            "-R",
            "--search",
            query,
            override_cli_path=self.sibling_cli("xbps-query", same_dir=True),
        )

        for match in self._SEARCH_REGEXP.finditer(output):
            if split := self.split_name_version(match.group("pkgver")):
                package_id, version = split
                yield self.package(
                    id=package_id,
                    description=match.group("description").strip(),
                    latest_version=version,
                )

    @version_not_implemented
    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        ```{code-block} shell-session

        $ sudo xbps-install --yes firefox
        ```
        """
        return self.run_cli("--yes", package_id, sudo=True)

    def mark_explicit(self, package_id: str) -> str:
        """Mark an installed package as manually installed.

        `xbps-install` returns early for a package that is already installed,
        and an update copies the old `automatic-install` flag to the new
        version:
        [`transaction_ops.c`](https://github.com/void-linux/xbps/blob/0.60.7/lib/transaction_ops.c#L137-L175).

        ```{code-block} shell-session

        $ sudo xbps-pkgdb --mode manual firefox
        ```
        """
        return self.run_cli(
            "--mode",
            "manual",
            package_id,
            override_cli_path=self.sibling_cli("xbps-pkgdb", same_dir=True),
            sudo=True,
        )

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all packages.

        ```{code-block} shell-session

        $ sudo xbps-install --sync --update --yes
        ```
        """
        return self.build_cli("--sync", "--update", "--yes", sudo=True)

    @version_not_implemented
    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade one package.

        ```{code-block} shell-session

        $ sudo xbps-install --update --yes firefox
        ```
        """
        return self.build_cli("--update", "--yes", package_id, sudo=True)

    def remove(self, package_id: str) -> str:
        """Remove one package and one only.

        ```{code-block} shell-session

        $ sudo xbps-remove --yes firefox
        ```
        """
        return self.run_cli(
            "--yes",
            package_id,
            override_cli_path=self.sibling_cli("xbps-remove", same_dir=True),
            sudo=True,
        )

    def remove_orphan(self, package_id: str) -> str:
        """Remove one package, recursively dropping orphaned dependencies.

        ```{code-block} shell-session

        $ sudo xbps-remove --recursive --yes firefox
        ```
        """
        return self.run_cli(
            "--recursive",
            "--yes",
            package_id,
            override_cli_path=self.sibling_cli("xbps-remove", same_dir=True),
            sudo=True,
        )

    def sync(self) -> None:
        """Synchronize remote repository indexes.

        ```{code-block} shell-session

        $ sudo xbps-install --sync --yes
        ```
        """
        self.run_cli("--sync", "--yes", sudo=True)

    def cleanup_orphan(self) -> None:
        """Remove installed packages no longer required by any other, sparing the cache.

        ```{code-block} shell-session

        $ sudo xbps-remove --remove-orphans --yes
        ```
        """
        self.run_cli(
            "--remove-orphans",
            "--yes",
            override_cli_path=self.sibling_cli("xbps-remove", same_dir=True),
            sudo=True,
        )

    def cleanup_cache(self) -> None:
        """Clean the binary package cache, sparing the orphans.

        ```{code-block} shell-session

        $ sudo xbps-remove --clean-cache --yes
        ```
        """
        self.run_cli(
            "--clean-cache",
            "--yes",
            override_cli_path=self.sibling_cli("xbps-remove", same_dir=True),
            sudo=True,
        )

    def doctor_cli(self) -> tuple[str, ...]:
        """Generates the CLI running the native self-diagnosis.

        `xbps-pkgdb --all` checks the integrity of the package database and of
        every installed package, exiting non-zero on errors.

        ```{code-block} shell-session

        $ xbps-pkgdb --all
        ```
        """
        return self.build_cli(
            "--all",
            override_cli_path=self.sibling_cli("xbps-pkgdb", same_dir=True),
        )
