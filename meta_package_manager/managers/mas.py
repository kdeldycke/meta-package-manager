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
from datetime import datetime
from typing import ClassVar

from extra_platforms import MACOS

from ..capabilities import search_capabilities, version_not_implemented
from ..execution import CLIError
from ..manager import PackageManager, UnlistedPackageError

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package


class MAS(PackageManager):
    """`mas` drives the Mac App Store from the command line.

    Packages are Mac App Store applications, keyed by the numeric adamID Apple
    assigns each title (the `id` in an App Store link). mpm reads and writes
    that ID; the display name rides along only as a label.

    Every query reads `--json` output, the supported programmatic interface
    since the `>=7.0.0` floor added `--json` to `list`, `outdated` and
    `search`.

    ```{note}

    `mas` self-escalates: it asks for root itself when a store mutation
    needs it, so mpm never wraps `install`, `upgrade` or `uninstall` in
    its own `sudo`.
    ```

    ```{todo}
    Retire the one-object-at-a-time, `strict=False` decoding of the `--json`
    output once the `requirement` floor rises to `>=7.1.0`, whose `mas` escapes
    the control characters of names and descriptions
    ([mas-cli/mas#1248](https://github.com/mas-cli/mas/issues/1248)).
    ```
    """

    # Reading `--json` sidesteps the column-alignment ambiguities of the
    # tabular listing, where an app name carrying parentheses or padding
    # whitespace would derail a positional parser.
    #
    # `mas` prints one JSON object per app, concatenated rather than wrapped
    # in an array, and leaves control characters (embedded newlines,
    # `U+2028`) unescaped inside name and description strings
    # (https://github.com/mas-cli/mas/issues/1248). mpm decodes the buffer
    # one object at a time with `strict=False` so each object ends at its
    # own closing brace instead of splitting on those bytes.

    operation_notes: ClassVar = {
        "search": (
            "App IDs are resolved with `mas lookup`, since `mas search` does not "
            "find them."
        ),
    }

    name = "Mac App Store"

    repository_url = "https://github.com/mas-cli/mas"
    logo = "appstore"

    keywords = ("app store", "app-store")

    brewfile_entry_type = "mas"

    platforms = MACOS

    requirement = ">=7.0.0"
    """[7.0.0](https://github.com/mas-cli/mas/releases/tag/v7.0.0) introduces
    the `--json` flag on `config`, `list`, `lookup`/`info`,
    `outdated` & `search`. Parsing structured JSON output is the supported
    programmatic interface: it sidesteps the column-alignment ambiguities of
    the tabular output (app names containing parentheses or extra whitespace
    would break the previous regex-based parser).
    """

    version_cli_options = ("version",)
    """
    ```{code-block} shell-session

    $ mas version
    7.0.0
    ```
    """

    _UNLISTED_ERROR = "No apps found in the App Store for"
    """What `mas lookup` prints for an ID the store does not list.

    A lookup that fails to reach the store reads `Failed to lookup app for`
    instead. See [`MASError`](https://github.com/mas-cli/mas/blob/v7.0.0/Sources/mas/Models/MASError.swift#L41-L42).
    """

    def brewfile_entry(self, package):
        """Emit the display name of the app, with its adamID as the `id:` keyword.

        `brew bundle` installs from the numeric `id:`.

        Returns `None` (silently skip) for any package whose ID is not such a
        number: without it the entry cannot round-trip, and a half-broken
        `mas "Name"` line would error at install time. See {doc}`/dump`,
        section "`mas` entries".
        """
        try:
            adam_id = int(package.id)
        except (TypeError, ValueError):
            return None
        return package.name or package.id, {"id": adam_id}

    @staticmethod
    def _parse_json_stream(output: str) -> Iterator[dict]:
        """Parse mas `--json` output as a stream of concatenated JSON objects.

        Each object describes one app.

        ```{note}
        `mas` emits one JSON object per record but does not escape control
        characters (`U+0000`-`U+001F`, `U+2028`) inside string fields
        like app names and descriptions, so splitting by lines breaks any
        record whose fields contain a real `\\n` or `U+2028`. Walking
        the buffer with {meth}`json.JSONDecoder.raw_decode` instead lets
        each object terminate at its own closing brace, and `strict=False`
        permits the embedded control characters that the upstream output
        actually contains. See
        [mas-cli/mas#1248](https://github.com/mas-cli/mas/issues/1248).
        ```
        """
        decoder = json.JSONDecoder(strict=False)
        idx = 0
        end = len(output)
        while idx < end:
            while idx < end and output[idx].isspace():
                idx += 1
            if idx >= end:
                break
            obj, idx = decoder.raw_decode(output, idx)
            yield obj

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ mas list --json
        {"adamID":1569813296,"bundleID":"com.1password.1password-safari","name":"1Password for Safari","version":"2.3.5"}
        {"adamID":1295203466,"bundleID":"com.microsoft.rdc.macos","name":"Microsoft Remote Desktop","version":"10.7.6"}
        {"adamID":409183694,"bundleID":"com.apple.iWork.Keynote","name":"Keynote","version":"12.0"}
        ```
        """  # noqa: E501
        output = self.run_cli("list", "--json")

        for app in self._parse_json_stream(output):
            yield self.package(
                id=str(app["adamID"]),
                name=app["name"],
                installed_version=app["version"],
            )

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        ```{code-block} shell-session

        $ mas outdated --json
        {"adamID":409183694,"name":"Keynote","newVersion":"12.0","version":"11.0"}
        {"adamID":1176895641,"name":"Spark","newVersion":"2.11.21","version":"2.11.20"}
        ```
        """
        output = self.run_cli("outdated", "--json")

        for app in self._parse_json_stream(output):
            yield self.package(
                id=str(app["adamID"]),
                name=app["name"],
                installed_version=app["version"],
                latest_version=app["newVersion"],
            )

    def _lookup(self, adam_id: str) -> Iterator[dict]:
        """Read the App Store record of an app from `mas lookup --json`.

        :raises UnlistedPackageError: if the store does not list the ID.
        :raises CLIError: if the lookup fails for any other reason.
        """
        try:
            output = self.run_cli(
                "lookup",
                adam_id,
                "--json",
                auto_extra_args=False,
                must_succeed=True,
            )
        except CLIError as ex:
            if self._UNLISTED_ERROR in ex.error:
                raise UnlistedPackageError from ex
            raise
        return self._parse_json_stream(output)

    def release_date(self, package_id: str) -> datetime | None:
        """Publication timestamp of the latest release of an app, from the App Store.

        `mas lookup --json` relays the App Store's own catalog record, whose
        `currentVersionReleaseDate` is stamped by the store when the version
        goes live after review, not by the app's author, which is what makes
        it a sound cooldown clock. App Review already delays every release on
        its own, so the window mostly buys time between a version going live
        and a takedown.

        ```{code-block} console

        $ mas lookup 409183694 --json
        {"adamID":409183694,"bundleID":"com.apple.iWork.Keynote","currentVersionReleaseDate":"2024-04-02T17:19:42Z","name":"Keynote","version":"14.0"}
        ```

        A lookup of an ID the store does not list fails, and the probe raises
        `UnlistedPackageError`.
        """
        for record in self._lookup(package_id):
            raw_date = record.get("currentVersionReleaseDate")
            if raw_date:
                try:
                    return datetime.fromisoformat(str(raw_date))
                except ValueError:
                    return None
        return None

    @search_capabilities(extended_support=False, exact_support=False)
    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        `mas search` does not find an app by its adamID. So a query made of
        digits is first looked up as an adamID, and searched as a name when the
        store lists no app under it.

        ```{caution}
        Search does not support extended or exact matching. So we return the best
        subset of results and let
        {meth}`meta_package_manager.manager.PackageManager.refiltered_search` refine
        them.
        ```

        ```{code-block} shell-session

        $ mas search python --json
        {"adamID":689176796,"name":"Python Runner","version":"1.3"}
        {"adamID":630736088,"name":"Learning Python","version":"1.0"}
        {"adamID":945397020,"name":"Run Python","version":"1.0"}
        {"adamID":1164498373,"name":"PythonGames","version":"1.0"}
        {"adamID":1400050251,"name":"Pythonic","version":"1.0.0"}
        ```
        """
        apps: tuple[dict, ...] = ()
        if query.isascii() and query.isdigit():
            before = len(self.cli_errors)
            try:
                apps = tuple(self._lookup(query))
            except UnlistedPackageError:
                # The digits may still name an app, so this miss is no failure.
                del self.cli_errors[before:]
        if not apps:
            output = self.run_cli("search", query, "--json")
            apps = tuple(self._parse_json_stream(output))

        for app in apps:
            yield self.package(
                id=str(app["adamID"]),
                name=app["name"],
                latest_version=app["version"],
            )

    @version_not_implemented
    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        ```{code-block} shell-session

        $ mas install 945397020
        ```
        """
        return self.run_cli("install", package_id)

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all outdated packages.

        ```{code-block} shell-session

        $ mas upgrade
        ```
        """
        return self.build_cli("upgrade")

    @version_not_implemented
    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade the provided package.

        ```{code-block} shell-session

        $ mas upgrade 945397020
        ```
        """
        return self.build_cli("upgrade", package_id)

    def remove(self, package_id: str) -> str:
        """Removes a package.

        `mas` 4.1.0+ requests root privileges itself when not already
        running as root, so we don't pre-wrap the call in `sudo`. This
        matches how `install` and `upgrade` are already invoked.

        ```{code-block} shell-session

        $ mas uninstall 1494051017
        Password:
        Uninstalled '/Applications/SimpleLogin.app' to '/Users/kde/.Trash/SimpleLogin.app'
        ```
        """  # noqa: E501
        return self.run_cli("uninstall", package_id)
