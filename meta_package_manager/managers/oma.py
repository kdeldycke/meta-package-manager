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

import json
from typing import ClassVar

from extra_platforms import LINUX_LIKE

from ..capabilities import search_capabilities
from ..manager import PackageManager

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package


class Oma(PackageManager):
    """The default package manager of AOSC OS, a front end to APT.

    oma drives `libapt-pkg` and reaches the same archives as `apt`. It is also
    packaged for Debian, Ubuntu, deepin and openKylin. It shares dpkg's lock
    with the rest of that family, so mpm runs it serially against them.

    oma refreshes the repository metadata before each `install` and `upgrade`,
    so these operations take longer than their `apt` counterparts.
    """

    # The listings come from `--json`. `list` prints one JSON object per
    # package and per line, and `search` prints one JSON array. Neither shape
    # is a single JSON array under a path, which is all a declarative
    # definition parses, so this is a class.
    operation_notes: ClassVar = {
        "upgrade": (
            "The tool's `upgrade` upgrades every package even when given one, "
            "so a single upgrade runs through `install`, which moves an "
            "installed package to its candidate."
        ),
    }

    name = "oma"

    repository_url = "https://github.com/AOSC-Dev/oma"

    keywords = ("aosc",)

    platforms = LINUX_LIKE

    default_sudo = True
    """oma re-runs itself as root through `systemd-run`, `pkexec`, `sudo` or
    `doas` when a normal user starts a mutating command, in that order of
    preference
    ([`root.rs`](https://github.com/AOSC-Dev/oma/blob/78e4f3fb4306e6275b52da539a4c30b8f696b759/src/root.rs#L17-L56)).
    The `systemd-run` route waits on an interactive polkit prompt, which an
    unattended run cannot answer. mpm runs the mutating operations as root
    itself, so oma never reaches its own escalation.
    """
    privileged_operations = frozenset(
        {"cleanup", "install", "remove", "sync", "upgrade", "upgrade_all"},
    )

    requirement = ">=1.12.0"
    """The first release whose `list` and `search` take `--json`, and whose
    `list` takes `--autoremovable`.
    """

    pre_args = ("--no-progress",)
    """Drops the progress bars oma draws during mutating operations. The JSON
    listings already omit them.
    """

    version_regexes = (r"oma\s+(?P<version>\S+)",)
    """
    ```{code-block} shell-session

    $ oma --version
    oma 1.28.3
    ```
    """

    def _records(self, output: str) -> Iterator[dict]:
        """Yield the JSON object of each line of a `list --json` output."""
        for line in output.splitlines():
            if line.startswith("{"):
                yield json.loads(line)

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ oma --no-progress list --installed --json
        {"architecture":"arm64","branches":["stable","now"],"current_version":"1.23.5-3","name":"dpkg","new_version":null,"status":["installed","automatic"]}
        {"architecture":"arm64","branches":["stable","now"],"current_version":"1:2.17.1-1","name":"fontconfig","new_version":null,"status":["installed","automatic"]}
        {"architecture":"arm64","branches":["stable","now"],"current_version":"1.8.3","name":"libunwind","new_version":null,"status":["installed","automatic"]}
        {"architecture":"all","branches":["stable","now"],"current_version":"1.4-3","name":"lsb-release","new_version":null,"status":["installed","automatic"]}
        ```
        """
        output = self.run_cli("list", "--installed", "--json", must_succeed=True)
        for record in self._records(output):
            yield self.package(
                id=record["name"],
                installed_version=record["current_version"],
            )

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        ```{code-block} shell-session

        $ oma --no-progress list --upgradable --json
        {"architecture":"arm64","branches":["now"],"current_version":"1:6.6-3","name":"ncurses","new_version":"1:6.6-4","status":["installed","upgradable","automatic"]}
        {"architecture":"arm64","branches":["now"],"current_version":"0.4.1","name":"xcb-util","new_version":"0.4.1-1","status":["installed","upgradable","automatic"]}
        {"architecture":"arm64","branches":["now"],"current_version":"2.14.0","name":"lttng-ust","new_version":"2.15.2","status":["installed","upgradable","automatic"]}
        ```
        """
        output = self.run_cli("list", "--upgradable", "--json", must_succeed=True)
        for record in self._records(output):
            if not record.get("new_version"):
                continue
            yield self.package(
                id=record["name"],
                installed_version=record["current_version"],
                latest_version=record["new_version"],
            )

    @property
    def orphans(self) -> Iterator[Package]:
        """Fetch packages installed as dependencies that nothing requires anymore.

        ```{code-block} shell-session

        $ oma --no-progress list --autoremovable --json
        {"architecture":"arm64","branches":["stable","now"],"current_version":"5.02-4","name":"sl","new_version":null,"status":["installed","automatic"]}
        ```
        """
        output = self.run_cli("list", "--autoremovable", "--json", must_succeed=True)
        for record in self._records(output):
            yield self.package(
                id=record["name"],
                installed_version=record["current_version"],
            )

    @search_capabilities(extended_support=False, exact_support=False)
    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        oma matches the query fuzzily and returns its nearest names even when
        none matches, so mpm's own refiltering narrows what comes back.

        ```{caution}
        Search does not support extended or exact matching.
        ```

        ```{code-block} shell-session

        $ oma --no-progress search --json nmap
        [{"name":"nmap","desc":"Utility for network discovery and security auditing","old_version":null,"new_version":"7.991","full_match":true,"dbg_package":true,"status":"Avail","is_base":false},{"name":"knmap-trinity","desc":"NMAP frontend for the Trinity Desktop Environment","old_version":null,"new_version":"14.1.6","full_match":false,"dbg_package":true,"status":"Avail","is_base":false}]
        ```
        """  # noqa: E501
        output = self.run_cli("search", "--json", query, must_succeed=True)
        if not output.strip():
            return
        for record in json.loads(output):
            yield self.package(
                id=record["name"],
                latest_version=record["new_version"],
                description=record["desc"],
            )

    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        A version pins the package through oma's `name=version` syntax.

        ```{code-block} shell-session

        $ sudo oma --no-progress install --yes sl
        ```
        """
        target = f"{package_id}={version}" if version else package_id
        return self.run_cli("install", "--yes", target, sudo=True)

    def mark_explicit(self, package_id: str) -> str:
        """Mark an installed package as manually installed.

        oma succeeds on a package already marked that way.

        ```{code-block} shell-session

        $ sudo oma --no-progress mark manual sl
        ```
        """
        return self.run_cli("mark", "manual", package_id, sudo=True)

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all outdated packages.

        ```{code-block} shell-session

        $ sudo oma --no-progress upgrade --yes
        ```
        """
        return self.build_cli("upgrade", "--yes", sudo=True)

    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade the provided package.

        Routed through `install`, which moves an installed package to its
        candidate version, or to the version pinned through the `name=version`
        syntax. oma's own `upgrade` installs the packages it names, then
        upgrades every other package too
        ([`upgrade.rs`](https://github.com/AOSC-Dev/oma/blob/78e4f3fb4306e6275b52da539a4c30b8f696b759/src/subcommand/upgrade.rs#L142-L164)).

        ```{code-block} shell-session

        $ sudo oma --no-progress install --yes ncurses
        ```
        """
        target = f"{package_id}={version}" if version else package_id
        return self.build_cli("install", "--yes", target, sudo=True)

    def remove(self, package_id: str) -> str:
        """Remove one package.

        `oma remove` also removes the dependencies that nothing requires
        anymore, unless `--no-autoremove` limits it to the package.

        ```{code-block} shell-session

        $ sudo oma --no-progress remove --yes --no-autoremove sl
        ```
        """
        return self.run_cli("remove", "--yes", "--no-autoremove", package_id, sudo=True)

    def remove_orphan(self, package_id: str) -> str:
        """Remove one package, then drop dependencies it alone pulled in.

        ```{code-block} shell-session

        $ sudo oma --no-progress remove --yes sl
        ```
        """
        return self.run_cli("remove", "--yes", package_id, sudo=True)

    def sync(self) -> None:
        """Sync package metadata.

        ```{code-block} shell-session

        $ sudo oma --no-progress refresh
        ```
        """
        self.run_cli("refresh", sudo=True)

    def cleanup_orphan(self) -> None:
        """Remove every package installed as a dependency and no longer required.

        With no package named, `oma remove` removes only those.

        ```{code-block} shell-session

        $ sudo oma --no-progress remove --yes
        ```
        """
        self.run_cli("remove", "--yes", sudo=True)

    def cleanup_cache(self) -> None:
        """Clear the local cache of downloaded packages.

        ```{code-block} shell-session

        $ sudo oma --no-progress clean
        ```
        """
        self.run_cli("clean", sudo=True)
