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

import os
import re
from functools import cached_property
from pathlib import Path
from typing import ClassVar

from extra_platforms import ALL_PLATFORMS

from ..capabilities import search_capabilities, version_not_implemented
from ..manager import PackageManager
from ..version import parse_version

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package


USER_INSTALL_FALLBACK_VERSION = parse_version("3.5.0")
"""The first RubyGems release whose installs fall back to the user directory.

From this release, an install with neither `--user-install` nor
`--no-user-install` writes to the user directory when `GEM_HOME` is unset and
the default directory exists but is not writable.
"""


class Gem(PackageManager):
    """The RubyGems package manager.

    ```{note}

    All operations target the default gem scope (controlled by `GEM_HOME`).
    On system Ruby this means system-level gems, which may require elevated
    privileges for write operations: those carry dormant privileged markers,
    so `mpm --sudo` or a `[mpm.overrides.gem] sudo = true` override
    escalates them, while nothing escalates by default. On recent macOS that
    default scope lives on the sealed, read-only system volume, so the gems
    Ruby bundles there surface as outdated yet cannot be upgraded in place,
    not even with `sudo`: point mpm at a writable, user-controlled Ruby
    earlier on your `PATH` instead.

    Where RubyGems installs to the user directory by default, `mpm outdated`
    and `mpm upgrade --all` skip the gems outside that directory: `gem update`
    would install a newer copy of each of them there. Arch Linux sets this
    default, and so can a `gemrc` file with `--user-install`. RubyGems `3.5.0`
    and later also take the user directory when the default one is not
    writable and `GEM_HOME` is unset. On Debian 13, root owns the default
    directory, so this applies to every other user. `mpm upgrade` still
    updates a gem it names, and `mpm --sudo`, which runs `gem update` as root,
    turns the rule off.
    ```

    ```{todo}
    Replace the user directory rule with per-scope targeting of system and user
    gems once [#1725](https://github.com/kdeldycke/meta-package-manager/issues/1725)
    ships.
    ```

    ````{tip}

    Installs require `sudo` on system ruby. I (@tresni) recommend doing something
    like:

    ```{code-block} shell-session

    $ sudo dseditgroup -o edit -a -t user wheel
    ```

    And then do `visudo` to make it so the `wheel` group does not require
    a password. There is a line already there for it, you just need to
    uncomment it and save.
    ````
    """

    # gem emits no machine-readable format, so installed, outdated and
    # search listings are parsed from its text output.
    #
    # A gem can keep several versions installed side by side
    # (`molinillo (0.5.4, 0.4.5, 0.2.3)`); mpm reports the highest as the
    # installed version.
    operation_notes: ClassVar = {
        "installed": (
            "A gem can keep several versions installed side by side; the "
            "highest is reported as the installed version."
        ),
        "outdated": (
            "Lists only the gems of the user directory when RubyGems installs "
            "there by default."
        ),
        "upgrade_all": (
            "Upgrades only the gems of the user directory when RubyGems installs "
            "there by default."
        ),
    }

    name = "RubyGems"

    homepage_url = "https://rubygems.org"
    documentation_url = "https://guides.rubygems.org/command-reference/"
    repository_url = "https://github.com/ruby/rubygems"
    wikipedia_url = "https://en.wikipedia.org/wiki/RubyGems"
    logo = "rubygems"

    keywords = ("ruby",)

    platforms = ALL_PLATFORMS

    privileged_operations = frozenset(
        {"cleanup", "install", "remove", "upgrade", "upgrade_all"},
    )

    # Default to the version shipped with the latest maintained macOS version:
    # macOS 10.13 High Sierra, which is bundled with gem 2.5.2.
    requirement = ">=2.5.0"
    """
    ```{code-block} shell-session

    $ gem --version
    3.0.3
    ```
    """

    post_args = ("--quiet",)  # Silence command progress meter

    _VERSION_SPLITTER = re.compile(r",|default:| ")
    _INSTALLED_REGEXP = re.compile(r"(\S+) \((.+)\)")
    _OUTDATED_REGEXP = re.compile(r"(\S+) \((\S+) < (\S+)\)")
    _SEARCH_REGEXP = re.compile(
        r"""
        (?P<package_id>\S+)     # Any string.
        \                       # A space.
        \(                      # Start of content in parenthesis.
            (?P<version>\S+)    # Version string.
            (?:\ \S+)?          # Optional platform value after space.
        \)
        """,
        re.VERBOSE,
    )
    _GEM_DIR_REGEXP = re.compile(
        r"^\s*- INSTALLATION DIRECTORY: (.+?)\s*$", re.MULTILINE
    )
    _USER_DIR_REGEXP = re.compile(
        r"^\s*- USER INSTALLATION DIRECTORY: (.+?)\s*$", re.MULTILINE
    )
    _CONFIG_ARGS_REGEXP = re.compile(
        r'^\s*- (:gem|"gem"|"update") => (.+?)\s*$', re.MULTILINE
    )
    _USER_INSTALL_FLAG_REGEXP = re.compile(r"--(no-)?user-install\b")

    @cached_property
    def install_root(self) -> Path | None:
        """The gem directory system-scope installs write into.

        `auto_post_args` is off so the probe stays the canonical verb, without
        the `--quiet` every other operation appends:

        ```{code-block} console

        $ gem environment gemdir
        /Library/Ruby/Gems/2.6.0
        ```
        """
        output = self.run_cli(
            "environment",
            "gemdir",
            auto_post_args=False,
            force_exec=True,
            auto_extra_args=False,
        ).strip()
        return Path(output) if output else None

    @cached_property
    def package_folders(self) -> tuple[Path, ...]:
        """The gem folders of `GEM_PATH`, all of which `gem list` reads.

        On Fedora 44, with RubyGems `4.0.22`:

        ```{code-block} console

        $ gem environment gempath
        /root/.local/share/gem/ruby:/usr/share/gems:/usr/local/share/gems
        ```

        RPM packages like `rubygem-bigdecimal` install into `/usr/share/gems`,
        inside {data}`~meta_package_manager.platforms.DISTRIBUTION_FOLDERS`, so
        `gem` there shares the lane of `dnf5`. A Ruby of Homebrew or of a version
        manager lists folders of its own, and keeps a lane of its own.
        """
        if not self.cli_path:
            return ()
        output = self.run_cli(
            "environment",
            "gempath",
            auto_post_args=False,
            force_exec=True,
            auto_extra_args=False,
        ).strip()
        return tuple(Path(folder) for folder in output.split(os.pathsep) if folder)

    def _probe_user_install_dir(self) -> Path | None:
        """The user directory, if `gem update` installs there by default, else `None`.

        The hook behind
        {attr}`~meta_package_manager.manager.PackageManager.user_install_dir`.
        RubyGems decides in this order:

        1. The last `--user-install` or `--no-user-install` flag wins. The flags
           of the `gem` configuration key come first, then those of the `update`
           key. Arch Linux sets the `gem` key in its `operating_system.rb`, and a
           `gemrc` file can set both keys.
        2. With neither flag, RubyGems `3.5.0` and later install to the user
           directory when `GEM_HOME` is unset and the default directory exists
           but is not writable. Debian 13 sets no flag, and its `ruby3.3`
           package ships the default directory, `/var/lib/gems/3.3.0`, owned
           by root.

        `gem environment` prints the merged configuration and both directories.
        On Omarchy `4.5.0`, with RubyGems `3.6.9`:

        ```{code-block} console

        $ gem environment
        RubyGems Environment:
          - RUBYGEMS VERSION: 3.6.9
          - RUBY VERSION: 3.4.10 (2026-06-30 patchlevel 104) [aarch64-linux]
          - INSTALLATION DIRECTORY: /usr/lib/ruby/gems/3.4.0
          - USER INSTALLATION DIRECTORY: /home/user/.local/share/gem/ruby/3.4.0
          (...)
          - GEM CONFIGURATION:
             - :update_sources => true
             - :verbose => true
             - :backtrace => true
             - :bulk_threshold => 1000
             - "gem" => "--user-install"
          (...)
        ```

        The probe reads the defaults of the current user.
        """
        output = self.run_cli(
            "environment",
            auto_post_args=False,
            force_exec=True,
            auto_extra_args=False,
        )
        user_dir = self._USER_DIR_REGEXP.search(output)
        if not user_dir:
            return None
        config = dict(self._CONFIG_ARGS_REGEXP.findall(output))
        # RubyGems reads the `:gem` symbol key before the `"gem"` string key.
        arguments = (
            config.get(":gem") or config.get('"gem"', ""),
            config.get('"update"', ""),
        )
        flags = self._USER_INSTALL_FLAG_REGEXP.findall(" ".join(arguments))
        if flags:
            user_install = flags[-1] != "no-"
        else:
            gem_dir = self._GEM_DIR_REGEXP.search(output)
            user_install = bool(
                gem_dir
                and self.version is not None
                and self.version >= USER_INSTALL_FALLBACK_VERSION
                and "GEM_HOME" not in os.environ
                and "GEM_HOME" not in (self.extra_env or {})
                and Path(gem_dir[1]).exists()
                and not os.access(gem_dir[1], os.W_OK)
            )
        return Path(user_dir[1]) if user_install else None

    def _packages_in(self, directory: Path) -> frozenset[str]:
        """IDs of the gems with at least one version in `directory`.

        `GEM_HOME` and `GEM_PATH` restrict `gem list` to `directory`, but RubyGems
        lists the default gems of the Ruby in all cases. A gem whose versions all
        read `default:` has no version in `directory`. On Omarchy `4.5.0`, the user
        directory does not exist yet:

        ```{code-block} console

        $ GEM_HOME=/home/user/.local/share/gem/ruby/3.4.0 GEM_PATH=/home/user/.local/share/gem/ruby/3.4.0 gem list --quiet
        benchmark (default: 0.4.0)
        cgi (default: 0.4.2)
        (...)
        zlib (default: 3.2.3)
        ```
        """
        output = self.run_cli(
            "list",
            override_extra_env={
                **(self.extra_env or {}),
                "GEM_HOME": str(directory),
                "GEM_PATH": str(directory),
            },
            force_exec=True,
            auto_extra_args=False,
        )
        gems = set()
        for line in output.splitlines():
            match = self._INSTALLED_REGEXP.match(line)
            if match:
                package_id, versions = match.groups()
                if not all(
                    version.strip().startswith("default:")
                    for version in versions.split(",")
                ):
                    gems.add(package_id)
        return frozenset(gems)

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ gem list --quiet
        bigdecimal (default: 1.4.1)
        bundler (default: 1.17.2)
        CFPropertyList (2.3.6)
        cmath (default: 1.0.0)
        csv (default: 3.0.9)
        date (default: 2.0.0)
        fileutils (1.4.1, default: 1.1.0)
        io-console (0.5.6, default: 0.4.7)
        ipaddr (default: 1.2.2)
        molinillo (0.5.4, 0.4.5, 0.2.3)
        nokogiri (1.5.6)
        psych (2.0.0)
        rake (0.9.6)
        rdoc (4.0.0)
        sqlite3 (1.3.7)
        test-unit (2.0.0.0)
        ```
        """
        output = self.run_cli("list")

        for package in output.splitlines():
            match = self._INSTALLED_REGEXP.match(package)
            if match:
                package_id, versions = match.groups()
                # Guess latest installed version.
                version = max(
                    parse_version(v)
                    for v in self._VERSION_SPLITTER.split(versions)
                    if v
                )
                yield self.package(id=package_id, installed_version=version)

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        ```{code-block} shell-session

        $ gem outdated --quiet
        did_you_mean (1.0.0 < 1.0.2)
        io-console (0.4.5 < 0.4.6)
        json (1.8.3 < 2.0.1)
        minitest (5.8.3 < 5.9.0)
        power_assert (0.2.6 < 0.3.0)
        psych (2.0.17 < 2.1.0)
        ```
        """
        output = self.run_cli("outdated")

        for package in output.splitlines():
            match = self._OUTDATED_REGEXP.match(package)
            if match:
                package_id, current_version, latest_version = match.groups()
                yield self.package(
                    id=package_id,
                    installed_version=current_version,
                    latest_version=latest_version,
                )

    @search_capabilities(extended_support=False)
    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        ```{caution}
        Search does not supports extended mode.
        ```

        ```{code-block} shell-session

        $ gem search python --versions --quiet
        at_coder_friends-generator-python_ref (0.2.0)
        bee_python (0.2.3)
        dependabot-python (0.117.5)
        logstash-filter-python (0.0.1 java)
        python (0.0.1)
        python-generator (1.1.0)
        python_with_git_test (2.499.8)
        rabbit-slide-niku-erlangvm-for-pythonista (2015.09.12)
        RubyToPython (0.0)
        ```

        ```{code-block} shell-session

        $ gem search python --versions --exact --quiet
        python (0.0.1)
        ```
        """
        search_arg = []
        if exact:
            search_arg.append("--exact")

        output = self.run_cli("search", query, "--versions", search_arg)

        for package_id, version in self._SEARCH_REGEXP.findall(output):
            yield self.package(id=package_id, latest_version=version)

    @version_not_implemented
    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        ```{code-block} shell-session

        $ gem install --quiet markdown
        Fetching kramdown-2.3.1.gem
        Fetching concurrent-ruby-1.1.9.gem
        (...)
        Fetching rubyzip-2.3.2.gem
        Fetching logutils-0.6.1.gem
        Fetching markdown-1.2.0.gem
        Successfully installed kramdown-2.3.1
        Successfully installed rubyzip-2.3.2
        (...)
        Successfully installed markdown-1.2.0
        (...)
        Parsing documentation for markdown-1.2.0
        Installing ri documentation for markdown-1.2.0
        Done installing documentation for (...) markdown after 19 seconds
        12 gems installed
        ```
        """
        # Marked privileged so --sudo / `[mpm.overrides.gem] sudo = true` can escalate
        # system-Ruby installs; dormant by default (gem's default_sudo is False).
        return self.run_cli(
            "install",
            *self.post_args,
            package_id,
            auto_post_args=False,
            sudo=True,
        )

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all outdated packages.

        ```{code-block} shell-session

        $ gem update --quiet
        ```
        """
        return self.build_cli(
            "update",
            *self.post_args,
            auto_post_args=False,
            sudo=True,
        )

    @version_not_implemented
    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade the provided package.

        ```{code-block} shell-session

        $ gem update --quiet markdown
        ```
        """
        return self.build_cli(
            "update",
            *self.post_args,
            package_id,
            auto_post_args=False,
            sudo=True,
        )

    def remove(self, package_id: str) -> str:
        """Remove one package.

        ```{code-block} shell-session

        $ gem uninstall left-pad --quiet
        Successfully uninstalled left-pad-1.1.0
        ```
        """
        return self.run_cli("uninstall", package_id, sudo=True)

    def sync(self) -> None:
        """Sync package metadata.

        ```{code-block} shell-session

        $ gem sources --update --quiet
        ```
        """
        self.run_cli("sources", "--update")

    def cleanup_cache(self) -> None:
        """Removes things we don't need anymore.

        ```{code-block} shell-session

        $ gem cleanup --quiet
        Cleaning up installed gems...
        Attempting to uninstall test-unit-3.2.9
        Unable to uninstall test-unit-3.2.9:
            Gem::FilePermissionError: You don't have write permissions \
            for the /Library/Ruby/Gems/2.6.0 directory.
        Attempting to uninstall did_you_mean-1.3.0
        Unable to uninstall did_you_mean-1.3.0:
            Gem::FilePermissionError: You don't have write permissions \
            for the /Library/Ruby/Gems/2.6.0 directory.
        Clean up complete
        ```
        """
        # The sample above shows the system-Ruby permission failure the dormant
        # privileged marker addresses: --sudo / a config override escalates it.
        self.run_cli("cleanup", sudo=True)

    def doctor_cli(self) -> tuple[str, ...]:
        """Generates the CLI running the native self-diagnosis.

        `check` verifies the integrity of every installed gem, exiting non-zero
        on problems.

        ```{code-block} shell-session

        $ gem check --quiet
        ```
        """
        return self.build_cli("check")
