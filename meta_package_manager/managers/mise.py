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
from pathlib import Path
from typing import ClassVar, Final

from extra_platforms import ALL_PLATFORMS

from ..capabilities import search_capabilities
from ..manager import PackageManager

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package


SHIM_PROBE_TIMEOUT: Final = 10
"""Seconds granted to the `mise which` call of {meth}`Mise.owns_missing_shim`.

The call reads local state alone: it answered within 20 ms on mise `2026.11.0`.
"""


class Mise(PackageManager):
    """mise (formerly rtx) installs and switches versions of developer tools.

    The tools include Node, Python, Ruby and any tool its plugin backends reach.

    ```{note}
    `mpm` is system-scoped, so this wrapper reports every tool version
    present on disk regardless of which `mise.toml` (global or project)
    requested it. Project-pinned versions are not surfaced as a separate
    scope.
    ```

    ```{note}
    Backend-prefixed tool IDs (`pipx:ruff`, `cargo:ubi-cli`,
    `asdf:mise-plugins/mise-poetry`) round-trip as-is. The colon is part
    of the package ID; `mpm install pipx:ruff` resolves the backend
    through `mise` itself.
    ```
    """

    # `outdated`: `mise outdated --json` only reports tools tracked in a
    # `mise.toml` (global or project). A tool installed bare with
    # `mise install <tool>` and never pinned with `mise use` will not
    # appear in the outdated list, so `mpm outdated --mise` understates
    # the upgrade surface for those entries.
    operation_notes: ClassVar = {
        "outdated": (
            "Only tools tracked in a `mise.toml` are reported, so a bare "
            "`mise install` the user never pinned understates the upgrade "
            "surface."
        ),
    }

    name = "mise"

    homepage_url = "https://mise.jdx.dev"
    documentation_url = "https://mise.jdx.dev/cli/"
    repository_url = "https://github.com/jdx/mise"

    # No `logo`: Simple Icons carries no mise mark yet. Their request sits in the
    # `permissions in review` stage, where they check with the trademark owner
    # before drawing anything:
    # https://github.com/simple-icons/simple-icons/issues/14747

    keywords = ("mise-en-place",)

    platforms = ALL_PLATFORMS

    requirement = ">=2025.5.10"
    """`mise search` shipped in `2025.5.10`, the binding floor for the
    feature set this wrapper depends on. Earlier releases also miss the
    `outdated --json` fix from `2025.2.8` that emits valid JSON when no
    tool is outdated.
    """

    version_regexes = (r"^(?P<version>\d+\.\d+\.\d+)",)
    """`mise` uses CalVer (`YYYY.M.P`), not SemVer.

    ```{code-block} shell-session

    $ mise --version
    2026.6.3 macos-arm64 (2026-06-13)
    ```
    """

    stderr_noise = re.compile(
        r"^mise ERROR (?:"
        r"tool \S+ not found in registry(?: or installed backend catalogs)?"
        r"|Version: .+"
        r"|Run with --verbose or MISE_VERBOSE=1 for more information"
        r")$",
    )
    """The lines `mise search` prints when no tool matches, before it exits `1`.

    An empty result is no failure. The line naming the query reads `not found in
    registry` alone before mise `2026.10.0`. The last two lines close every mise
    error, so a real failure keeps only the lines that explain it. With mise
    `2026.11.14`:

    ```{code-block} console

    $ mise search --no-header --match-type contains nyancat
    mise ERROR tool nyancat not found in registry or installed backend catalogs
    mise ERROR Version: 2026.11.14 linux-arm64 (2026-11-24)
    mise ERROR Run with --verbose or MISE_VERBOSE=1 for more information
    ```
    """

    _SEARCH_REGEXP = re.compile(
        r"^(?P<package_id>\S+)\s{2,}(?P<description>.+)$",
        re.MULTILINE,
    )

    @classmethod
    def owns_missing_shim(cls, file: Path) -> bool:
        """Tell a mise shim whose tool is not installed from a usable binary.

        mise serves each tool through a shim: a symlink named after the command,
        which points at the `mise` binary. The shim of a
        [lazy tool](https://mise.jdx.dev/dev-tools/shims.html#lazy-tools) exists
        before the tool does, and running it installs the tool. A version probe
        is such a run: on Omarchy `4.5.0`, which declares about 30 lazy tools, the
        probe of `gh` downloaded and installed it.

        `mise which` answers without that side effect. It prints the real path of
        an installed tool, and exits non-zero for a tool that is not installed,
        which it leaves that way (mise `2026.11.0`).

        A symlink named `mise` is the binary under another path, not a shim. A
        shim that mise writes as a copy or as a hard link, as it can on Windows,
        is not recognized here. A probe that cannot run counts as a usable binary,
        which is how every shim counted before this check.
        """
        if not os.path.islink(file):
            return False
        target = Path(os.path.realpath(file))
        if target.name != "mise" or file.name == "mise":
            return False
        try:
            probe = subprocess.run(
                (str(target), "which", file.name),
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=SHIM_PROBE_TIMEOUT,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            logging.debug(f"Cannot ask mise about {file}: {error}")
            return False
        return probe.returncode != 0

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        Emits one {class}`meta_package_manager.package.Package` per
        `(tool, installed_version)` pair, so a tool installed at multiple
        versions yields multiple entries sharing the same ID.

        ```{code-block} shell-session

        $ mise ls --installed --json
        {
          "node": [
            {
              "version": "20.10.0",
              "install_path": "~/.local/share/mise/installs/node/20.10.0",
              "source": {"type": "mise.toml",
                         "path": "~/.config/mise/config.toml"}
            }
          ],
          "pipx:ruff": [
            {
              "version": "0.6.9",
              "install_path": "~/.local/share/mise/installs/pipx-ruff/0.6.9"
            }
          ]
        }
        ```
        """
        output = self.run_cli("ls", "--installed", "--json", must_succeed=True)
        data = self.parse_json(output)
        if not data:
            return
        for tool_id, entries in data.items():
            for entry in entries:
                yield self.package(
                    id=tool_id,
                    installed_version=entry["version"],
                )

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        ```{code-block} shell-session

        $ mise outdated --json
        {
          "node": {
            "requested": "20",
            "current": "20.0.0",
            "latest": "20.10.0"
          }
        }
        ```

        ```{note}
        mise also lists each
        [lazy tool](https://mise.jdx.dev/dev-tools/shims.html#lazy-tools) that
        is not installed yet, with a `null` in place of its `current` version:
        the plain listing marks it `[MISSING] (lazy)`. Such a tool is not
        installed, so it is not outdated, and `mise upgrade` leaves it alone
        (mise `2026.11.0`). Omarchy `4.5.0` declares about 30 of them.
        ```
        """
        output = self.run_cli("outdated", "--json", must_succeed=True)
        data = self.parse_json(output)
        if not data:
            return
        for tool_id, info in data.items():
            # A tool with no current version is not installed: see the note above.
            if info["current"] is None:
                continue
            yield self.package(
                id=tool_id,
                installed_version=info["current"],
                latest_version=info["latest"],
            )

    @search_capabilities(extended_support=True, exact_support=False)
    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        `mise search` returns a two-column `Tool  Description` table.
        `--match-type contains` keeps the candidate set wide; the framework's
        {meth}`meta_package_manager.manager.PackageManager.refiltered_search`
        narrows it down to honor `extended` and `exact` flags. A query that no
        tool matches makes mise exit `1`, which {attr}`stderr_noise` reads as no
        result.

        ```{code-block} shell-session

        $ mise search --no-header --match-type contains node
        node                Node.js
        node-build          Compile and install Node.js
        nodejs              alias for node
        ```
        """
        output = self.run_cli(
            "search",
            "--no-header",
            "--match-type",
            "contains",
            query,
        )
        for match in self._SEARCH_REGEXP.finditer(output):
            yield self.package(
                id=match.group("package_id"),
                description=match.group("description").strip(),
            )

    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        `mise install <tool>` resolves to the latest version compatible with
        the active config; `mise install <tool>@<version>` pins it
        explicitly. Neither variant writes to `mise.toml`: the dedicated
        `mise use` command is the config-mutating verb and is deliberately
        avoided here.

        ```{code-block} shell-session

        $ mise install node@20
        ```
        """
        spec = f"{package_id}@{version}" if version else package_id
        return self.run_cli("install", spec)

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all packages.

        ```{code-block} shell-session

        $ mise upgrade
        ```
        """
        return self.build_cli("upgrade")

    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade one package.

        ```{code-block} shell-session

        $ mise upgrade node
        ```
        """
        spec = f"{package_id}@{version}" if version else package_id
        return self.build_cli("upgrade", spec)

    def remove(self, package_id: str) -> str:
        """Remove one package.

        `mise uninstall <tool>` errors when more than one version of the
        tool is installed. `--all` removes every installed version
        unconditionally, which matches `mpm`'s "remove this package"
        contract.

        ```{code-block} shell-session

        $ mise uninstall --all node
        ```
        """
        return self.run_cli("uninstall", "--all", package_id)

    def sync(self) -> None:
        """Refresh plugin metadata.

        `mise` resolves tool listings and version catalogues through its
        plugins, so updating the plugins is the closest equivalent to the
        package-list refresh other managers perform during sync.

        ```{code-block} shell-session

        $ mise plugins update
        ```
        """
        self.run_cli("plugins", "update")

    def cleanup_cache(self) -> None:
        """Clear `mise`'s download and metadata caches.

        ```{code-block} shell-session

        $ mise cache clear
        ```
        """
        self.run_cli("cache", "clear")

    def doctor_cli(self) -> tuple[str, ...]:
        """Generates the CLI running the native self-diagnosis.

        ```{code-block} shell-session

        $ mise doctor
        ```
        """
        return self.build_cli("doctor")
