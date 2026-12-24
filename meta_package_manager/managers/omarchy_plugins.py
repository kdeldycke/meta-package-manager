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
import logging
import os
from pathlib import Path
from typing import ClassVar

from extra_platforms import OMARCHY

from ..capabilities import version_not_implemented
from ..manager import PackageManager

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package

MANIFEST = "manifest.json"
"""The manifest at the root of each plugin folder.

`omarchy-plugin-validate` requires its `id`, `name`, `version`, `kinds` and
`entryPoints` fields, so each plugin that Omarchy accepts declares a version.
"""

SHORT_COMMIT = 7
"""The length of the commit that a version carries, like the default abbreviation
of `git`."""


def _plugins_dir() -> Path:
    """The folder that holds the plugins of the user.

    The `omarchy-plugin-*` commands hardcode `$HOME/.config/omarchy/plugins` and
    ignore `XDG_CONFIG_HOME`, so this does too.
    """
    return Path.home() / ".config" / "omarchy" / "plugins"


def _text_field(manifest: dict[str, object], key: str) -> str | None:
    """Return a field of a manifest when it holds a non-empty string."""
    value = manifest.get(key)
    return value if isinstance(value, str) and value else None


class Omarchy_Plugins(PackageManager):
    """Manager of the third-party plugins of the Omarchy shell.

    A package is a plugin folder in `~/.config/omarchy/plugins`, identified by the
    folder name: `omarchy plugin update` and `omarchy plugin remove` take that
    name. `omarchy plugin add` names the folder after the `id` of the plugin
    manifest, but a folder can carry another name. The `superwhisper-panel` link
    into `/opt/superwhisper` holds the plugin whose manifest `id` is
    `superwhisper.panel`.

    The version of a plugin is the `version` of its `manifest.json`, followed by
    the commit of its git checkout, like `1.6.0+cf2f9df`. Omarchy updates a plugin
    to the newest commit of its remote branch, and that commit can keep the
    `version` of the manifest.

    The first-party `omarchy.*` plugins come with the `omarchy` package of
    {doc}`pacman </managers/pacman>`, which `omarchy update` upgrades, so this
    manager does not list them.

    ```{caution}
    `upgrade` and `remove` pass `--yes`, because Omarchy refuses to continue
    without it when no terminal is attached. `--yes` skips the diff that
    `omarchy plugin update` shows before it fast-forwards a plugin, and each
    confirmation. The update still merges by fast-forward only, and still rolls
    back a plugin whose new commit fails validation.
    ```

    ```{important}
    `upgrade` and `remove` call the running Omarchy shell, and need the
    `OMARCHY_PATH` variable to reach it. The login shell and the desktop session
    of Omarchy set that variable, but a plain `ssh` command or a timer runs
    without it. There, `upgrade` updates the plugins and then fails to reload
    them in the shell, and `remove` fails before it removes anything.
    ```

    `outdated` fetches the remote of each git checkout, as
    `omarchy plugin update` does. It moves no working tree.
    """

    # `search`: the plugin marketplace of Omarchy is a registry of git URLs that
    # no `omarchy` command reads.
    #
    # `install`: `omarchy plugin add` takes a git URL, which `mpm` cannot derive
    # from the folder name it reports as the package ID.
    operation_notes: ClassVar = {
        "install": (
            "Omarchy adds a plugin from a git URL, and no catalog maps a plugin ID "
            "to one."
        ),
        "search": "No Omarchy command reads a plugin catalog.",
        "sync": "Each `outdated` call fetches the remote of each plugin itself.",
    }

    name = "Omarchy shell plugins"

    homepage_url = "https://omarchy.org"
    documentation_url = "https://omarchy.org/manual/shell-plugins/"
    repository_url = "https://github.com/omacom/omarchy"
    wikipedia_url = "https://en.wikipedia.org/wiki/Omarchy"
    logo = "omarchy"

    platforms = OMARCHY

    requirement = ">=4.0.0"
    """The first release that keeps plugins as plain git checkouts and updates
    them with `omarchy plugin update --yes`."""

    cli_names = ("omarchy",)

    version_cli_options = ("version",)

    version_regexes = (r"^(?P<version>\d+(?:\.\d+)+)",)
    """The upstream release, without the package release that pacman adds.

    A development checkout, which `OMARCHY_PATH` points to instead of
    `/usr/share/omarchy`, prints `dev` and its commit: the manager is then not
    available.

    ```{code-block} shell-session
    $ omarchy version
    4.6.2-1
    ```
    """

    @staticmethod
    def _folders() -> Iterator[Path]:
        """Yield each plugin folder, and each link to one, in name order.

        These are the folders that `omarchy plugin remove` offers. The dot
        entries hold the backups that `remove` keeps, and stay out.
        """
        plugins_dir = _plugins_dir()
        if not plugins_dir.is_dir():
            return
        for entry in sorted(plugins_dir.iterdir()):
            if entry.name.startswith("."):
                continue
            if entry.is_dir() or entry.is_symlink():
                yield entry

    @staticmethod
    def _parse_manifest(text: str, origin: object) -> dict[str, object]:
        """Parse a manifest, or return an empty one when it is not a JSON object."""
        try:
            manifest = json.loads(text)
        except ValueError as ex:
            logging.debug(f"Skip unreadable manifest {origin}: {ex}")
            return {}
        if not isinstance(manifest, dict):
            logging.debug(f"Skip manifest {origin}: it holds no JSON object.")
            return {}
        return manifest

    def _manifest(self, folder: Path) -> dict[str, object]:
        """Read the manifest in the working tree of a plugin folder."""
        path = folder / MANIFEST
        try:
            text = path.read_text(encoding="UTF-8")
        except OSError as ex:
            logging.debug(f"Skip unreadable manifest {path}: {ex}")
            return {}
        return self._parse_manifest(text, path)

    def _git(self, git: Path, folder: Path, *args: str) -> str | None:
        """Run `git` in a plugin folder, and return its output.

        Returns `None` when `git` fails. The environment is the one that
        `omarchy-plugin-update` exports before its own fetch: `git` asks for no
        credential, and an SSH remote fails rather than asks for a passphrase. A
        `GIT_SSH_COMMAND` that the user set stays, as Omarchy keeps it.
        """
        env = {"GIT_TERMINAL_PROMPT": "0", **(self.extra_env or {})}
        env.setdefault(
            "GIT_SSH_COMMAND",
            os.environ.get("GIT_SSH_COMMAND", "ssh -oBatchMode=yes"),
        )
        output = self.run_cli(
            "-C",
            folder,
            *args,
            auto_pre_cmds=False,
            auto_pre_args=False,
            auto_post_args=False,
            auto_extra_args=False,
            override_cli_path=git,
            override_extra_env=env,
        )
        if self._last_run is None or self._last_run[0] != 0:
            return None
        return output

    @staticmethod
    def _version(manifest_version: str | None, commit: str | None) -> str | None:
        """Join the version of a manifest and the commit it was read at."""
        if not commit:
            return manifest_version
        short = commit[:SHORT_COMMIT]
        return f"{manifest_version}+{short}" if manifest_version else short

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        Each plugin carries a manifest, like this one of the
        `ericvrp.bar-autohide` plugin, in
        `~/.config/omarchy/plugins/ericvrp.bar-autohide/manifest.json`:

        ```{code-block} json
        {
          "schemaVersion": 1,
          "id": "ericvrp.bar-autohide",
          "name": "Bar Autohide",
          "version": "1.6.0",
          "author": "Eric van Riet Paap",
          "description": "Event-driven auto-hide for the Omarchy bar",
          "license": "MIT",
          "kinds": ["service"],
          "entryPoints": {
            "service": "Service.qml"
          }
        }
        ```

        The commit of a git checkout joins that version. The block below
        illustrates rather than captures: the corpus cannot rebuild a command
        that runs in a plugin folder.

        ```{code-block} console
        $ git -C ~/.config/omarchy/plugins/ericvrp.bar-autohide rev-parse HEAD
        cf2f9dfc577ad421fdabeb0a76245386f0ace3f6
        ```

        A folder with no readable manifest is listed with no manifest version.
        """
        git = self.which("git")
        for folder in self._folders():
            manifest = self._manifest(folder)
            commit = None
            if git is not None and (folder / ".git").is_dir():
                commit = self._git(git, folder, "rev-parse", "HEAD")
            name = _text_field(manifest, "name")
            yield self.package(
                id=folder.name,
                name=name if name != folder.name else None,
                installed_version=self._version(
                    _text_field(manifest, "version"), commit
                ),
            )

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        Each git checkout fetches the head of its `origin` remote, which is the
        fetch `omarchy plugin update` runs before it fast-forwards. A checkout
        whose commit differs from that head is outdated, and the manifest of the
        fetched commit gives the latest version. A folder that is not a git
        checkout, like a link, is never outdated: Omarchy does not update it.

        The block below illustrates rather than captures: the corpus cannot
        rebuild a command that runs in a plugin folder.

        ```{code-block} console
        $ git -C ~/.config/omarchy/plugins/ericvrp.bar-autohide fetch --quiet origin HEAD
        $ git -C ~/.config/omarchy/plugins/ericvrp.bar-autohide rev-parse HEAD FETCH_HEAD
        966685d66ac97fb4dcc90ea92f8653032984c20e
        cf2f9dfc577ad421fdabeb0a76245386f0ace3f6
        $ git -C ~/.config/omarchy/plugins/ericvrp.bar-autohide show FETCH_HEAD:manifest.json
        {
          "schemaVersion": 1,
          "id": "ericvrp.bar-autohide",
          "name": "Bar Autohide",
          "version": "1.6.0",
          "author": "Eric van Riet Paap",
          "description": "Event-driven auto-hide for the Omarchy bar",
          "license": "MIT",
          "kinds": ["service"],
          "entryPoints": {
            "service": "Service.qml"
          }
        }
        ```
        """
        git = self.which("git")
        if git is None:
            logging.warning(
                "Skip the outdated check: no git binary found.",
                extra={"label": self.subject},
            )
            return
        for folder in self._folders():
            if not (folder / ".git").is_dir():
                continue
            if self._git(git, folder, "fetch", "--quiet", "origin", "HEAD") is None:
                continue
            commits = (
                self._git(git, folder, "rev-parse", "HEAD", "FETCH_HEAD") or ""
            ).split()
            if len(commits) != 2:
                continue
            head, fetched = commits
            if head == fetched:
                continue
            latest = self._git(git, folder, "show", f"FETCH_HEAD:{MANIFEST}")
            manifest = self._manifest(folder)
            name = _text_field(manifest, "name")
            yield self.package(
                id=folder.name,
                name=name if name != folder.name else None,
                installed_version=self._version(_text_field(manifest, "version"), head),
                latest_version=self._version(
                    _text_field(
                        self._parse_manifest(latest or "", f"{folder}@FETCH_HEAD"),
                        "version",
                    ),
                    fetched,
                ),
            )

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all packages.

        Omarchy skips each folder that is not a git checkout. Since `4.6.0`, the
        update also reloads the code of the updated plugins in the running shell.

        ```{code-block} shell-session
        $ omarchy plugin update --yes
        ```
        """
        return self.build_cli("plugin", "update", "--yes")

    @version_not_implemented
    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade the package provided as parameter.

        Omarchy updates a plugin to the head of its remote, so there is no
        version to pin.

        ```{code-block} shell-session
        $ omarchy plugin update ericvrp.bar-autohide --yes
        ```
        """
        return self.build_cli("plugin", "update", package_id, "--yes")

    def remove(self, package_id: str) -> str:
        """Removes a package.

        Omarchy deletes a git checkout and removes a link, which leaves the
        folder the link points to. It moves any other folder to a backup, named
        like `.{id}.bak.{date}`, in the same plugin folder.

        ```{code-block} shell-session
        $ omarchy plugin remove ericvrp.bar-autohide --yes
        ```
        """
        return self.run_cli("plugin", "remove", package_id, "--yes")
