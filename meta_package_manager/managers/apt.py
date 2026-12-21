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

from extra_platforms import UNIX_WITHOUT_DARWIN

from ..capabilities import search_capabilities, version_not_implemented
from ..manager import PackageManager

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package


class APT(PackageManager):
    """Base class for Debian's `apt` front-end and its variants.

    Command equivalences with other managers are listed in
    [Pacman/Rosetta](https://wiki.archlinux.org/title/Pacman/Rosetta).

    mpm drives the high-level `apt` binary, not `apt-get` or `apt-cache`,
    over system-wide packages. Mutations escalate through `sudo` and force
    `--yes` to stay non-interactive. {class}`APT_Mint` retargets Linux
    Mint's same-named but differently-behaved `apt`.
    """

    # apt's listing and search commands emit `Listing...`, `Sorting...`
    # and `Full Text Search...` preambles plus progress indicators.
    # `--quiet` drops the progress bars, and each parser anchors on the
    # `name/suite version arch` row shape, so the preamble lines fall
    # through.
    #
    # `search` matches names only by default. An exact query is wrapped as
    # the `^query$` regex apt supports natively; an extended query switches
    # to `--full` to pull descriptions into the output for mpm to
    # post-filter.

    name = "Debian apt"

    homepage_url = "https://wiki.debian.org/AptCLI"
    documentation_url = "https://manpages.debian.org/unstable/apt/apt.8.en.html"
    repository_url = "https://salsa.debian.org/apt-team/apt"
    wikipedia_url = "https://en.wikipedia.org/wiki/APT_(software)"
    logo = "debian"

    keywords = ("debian", "dpkg", "ubuntu")

    platforms = UNIX_WITHOUT_DARWIN

    default_sudo = True
    privileged_operations = frozenset(
        {"cleanup", "install", "remove", "sync", "upgrade", "upgrade_all"},
    )

    requirement = ">=1.0.0"

    pre_args = ("--quiet",)

    _INSTALLED_REGEXP = re.compile(
        r"(?P<package_id>\S+)\/\S+ (?P<installed_version>\S+) (?P<arch>\S+) .*"
    )
    _ORPHANS_REGEXP = re.compile(
        r"^Remv (?P<package_id>\S+) \[(?P<installed_version>[^\]]+)\]",
        re.MULTILINE,
    )
    _OUTDATED_REGEXP = re.compile(
        r"(?P<package_id>\S+)\/\S+ (?P<latest_version>\S+)"
        r".*\[upgradable from: (?P<installed_version>\S+)\]"
    )
    _SEARCH_REGEXP = re.compile(
        r"""
        ^(?P<package_id>\S+)  # A string with a char at least.
        /\S+\                 # A slash, any non-spaced string, then a space.
        (?P<version>\S+)      # Any non-spaced string.
        \                     # A space.
        (?:.+)\n              # Any content ending the line.
        (?P<description>      # Start of the multi-line desc group.
            (?:\ \ .+\n?)+    # Line(s) of content prefixed by 2 spaces.
        )
        """,
        re.MULTILINE | re.VERBOSE,
    )
    """
    `--quiet`: produces output suitable for logging, omitting progress indicators.

    Source: [`apt-get(8)` options](https://manpages.org/apt-get/8#options).
    """

    version_regexes = (r"apt\s+(?P<version>\S+)",)
    """
    ```{code-block} shell-session

    $ apt --version
    apt 2.0.6 (amd64)
    ```
    """

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ apt --quiet list --installed
        Listing...
        adduser/xenial,now 3.113+nmu3ubuntu4 all [installed]
        bc/xenial,now 1.06.95-9build1 amd64 [installed]
        bsdmainutils/xenial,now 9.0.6ubuntu3 amd64 [installed,automatic]
        ca-certificates/xenial,now 20160104ubuntu1 all [installed]
        cron/xenial,now 3.0pl1-128ubuntu2 amd64 [installed]
        debconf/xenial,now 1.5.58ubuntu1 all [installed]
        debianutils/xenial,now 4.7 amd64 [installed]
        diffutils/xenial,now 1:3.3-3 amd64 [installed]
        e2fsprogs/xenial,now 1.42.13-1ubuntu1 amd64 [installed]
        ethstatus/xenial,now 0.4.3ubuntu2 amd64 [installed]
        file/xenial,now 1:5.25-2ubuntu1 amd64 [installed]
        findutils/xenial,now 4.6.0+git+20160126-2 amd64 [installed]
        libidn2-0/jammy,now 2.3.2-2build1 amd64 [installed,automatic]
        libidn2-0/jammy,now 2.3.2-2build1 i386 [installed,automatic]
        ```
        """
        output = self.run_cli("list", "--installed")
        yield from self.parse_regex_lines(self._INSTALLED_REGEXP, output)

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        ```{code-block} shell-session

        $ apt --quiet list --upgradable
        Listing...
        apt/xenial-updates 1.2.19 amd64 [upgradable from: 1.2.15ubuntu0.2]
        nano/xenial-updates 2.5.3-2ubuntu2 amd64 [upgradable from: 2.5.3-2]
        ```
        """
        output = self.run_cli("list", "--upgradable")
        yield from self.parse_regex_lines(self._OUTDATED_REGEXP, output)

    @property
    def orphans(self) -> Iterator[Package]:
        """Fetch packages installed as dependencies that nothing requires anymore.

        `--simulate` turns `autoremove` into a read-only report of the
        would-be-removed packages, printed as `Remv <name> [<version>]` lines.
        It needs no root: apt only prints a notice that the run is a simulation.

        ```{code-block} shell-session

        $ apt --quiet autoremove --simulate
        NOTE: This is only a simulation!
              apt needs root privileges for real execution.
              Keep also in mind that locking is deactivated,
              so don't depend on the relevance to the real current situation!
        Reading package lists...
        Building dependency tree...
        Reading state information...
        The following packages will be REMOVED:
          libx11-dev libxcb1-dev
        0 upgraded, 0 newly installed, 2 to remove and 0 not upgraded.
        Remv libx11-dev [2:1.8.7-1]
        Remv libxcb1-dev [1.15-1]
        ```
        """
        output = self.run_cli("autoremove", "--simulate")
        yield from self.parse_regex_lines(self._ORPHANS_REGEXP, output)

    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        ```{code-block} shell-session

        $ apt --quiet search abc --names-only
        Sorting...
        Full Text Search...
        abcde/xenial 2.7.1-1 all
          A Better CD Encoder

        abcmidi/xenial 20160103-1 amd64
          converter from ABC to MIDI format and back

        berkeley-abc/xenial 1.01+20150706hgc3698e0+dfsg-2 amd64
          ABC - A System for Sequential Synthesis and Verification

        fuse-overlayfs/jammy,now 1.7.1-1 amd64 [installed]
          implementation of overlay+shiftfs in FUSE for rootless containers

        grabcd-rip/xenial 0009-1 all
          rip and encode audio CDs - ripper

        libakonadi-kabc4/xenial 4:4.14.10-1ubuntu2 amd64
          Akonadi address book access library
        ```

        ```{code-block} shell-session

        $ apt --quiet search ^sed$ --names-only
        Sorting...
        Full Text Search...
        sed/xenial 2.1.9-3 all
          Blah blah blah
        ```

        ```{code-block} console

        $ apt --quiet search abc --full
        Sorting...
        Full Text Search...
        abcde/xenial 2.7.1-1 all
          This package contains the essential basic system utilities.
          .
          Specifically, this package includes:
          basename cat chgrp chmod chown chroot cksum comm cp csplit cut
          dircolors dirname du echo env expand expr factor false fmt
          hostid id install join link ln logname ls md5sum mkdir mkfifo
          nohup od paste pathchk pinky pr printenv printf ptx pwd
          sha1sum seq shred sleep sort split stat stty sum sync tac tail
          tr true tsort tty uname unexpand uniq unlink users vdir wc who

        (...)

        midi/xenial 20160103-1 amd64
          converter from ABC to MIDI format and back
        ```
        """
        search_arg = "--names-only"
        if exact:
            # Rely on apt regexp support to speed-up exact match.
            query = f"^{query}$"
        # Extended search are always non-exact.
        elif extended:
            # Include full description in extended search to check up the match
            # in the CLI output after its execution.
            search_arg = "--full"

        output = self.run_cli("search", query, search_arg)

        for package_id, version, description in self._SEARCH_REGEXP.findall(output):
            yield self.package(
                id=package_id,
                description=description,
                latest_version=version,
            )

    @version_not_implemented
    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        ```{code-block} shell-session

        $ sudo apt --quiet --yes install git
        ```
        """
        return self.run_cli("--yes", "install", package_id, sudo=True)

    def mark_explicit(self, package_id: str) -> str:
        """Mark an installed package as manually installed.

        `apt install` already does this for a package at its candidate version.
        When the install upgrades a package that another one still requires, a
        reading of
        [`depcache.cc`](https://salsa.debian.org/apt-team/apt/-/blob/981706948a59a239c0616c83d81d9661fc6a6f3b/apt-pkg/depcache.cc#L1209-1229)
        shows that apt keeps it automatic. The command goes through the
        `apt-mark` sibling, as `apt` has no such verb.

        ```{code-block} shell-session

        $ sudo apt-mark --quiet manual git
        ```
        """
        return self.run_cli(
            "manual",
            package_id,
            override_cli_path=self.sibling_cli("apt-mark"),
            sudo=True,
        )

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all outdated packages.

        ```{code-block} shell-session

        $ sudo apt --quiet --yes upgrade
        ```
        """
        return self.build_cli("--yes", "upgrade", sudo=True)

    @version_not_implemented
    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade the provided package.

        ```{code-block} shell-session

        $ sudo apt --quiet --yes install --only-upgrade git
        ```
        """
        return self.build_cli(
            "--yes",
            "install",
            "--only-upgrade",
            package_id,
            sudo=True,
        )

    def remove(self, package_id: str) -> str:
        """Remove one package.

        ```{code-block} shell-session

        $ sudo apt --quiet --yes remove git
        ```
        """
        return self.run_cli("--yes", "remove", package_id, sudo=True)

    def remove_orphan(self, package_id: str) -> str:
        """Remove one package, then drop dependencies it alone pulled in.

        `--auto-remove` clears the packages that were installed as
        dependencies and are no longer needed after the removal.

        ```{code-block} shell-session

        $ sudo apt --quiet --yes remove --auto-remove git
        ```
        """
        return self.run_cli("--yes", "remove", "--auto-remove", package_id, sudo=True)

    def sync(self) -> None:
        """Sync package metadata.

        ```{code-block} shell-session

        $ sudo apt --quiet --yes update
        Hit:1 http://archive.ubuntu.com xenial InRelease
        Get:2 http://archive.ubuntu.com xenial-updates InRelease [102 kB]
        Get:3 http://archive.ubuntu.com xenial-security InRelease [102 kB]
        Get:4 http://archive.ubuntu.com xenial/main Translation-en [568 kB]
        Fetched 6,868 kB in 2s (2,680 kB/s)
        Reading package lists...
        Building dependency tree...
        Reading state information...
        ```
        """
        self.run_cli("--yes", "update", sudo=True)

    def cleanup_orphan(self) -> None:
        """Remove every package installed as a dependency and no longer required.

        ```{code-block} shell-session

        $ sudo apt --quiet --yes autoremove
        ```
        """
        self.run_cli("--yes", "autoremove", sudo=True)

    def cleanup_cache(self) -> None:
        """Clear out the local repository of retrieved package files.

        ```{code-block} shell-session

        $ sudo apt --quiet --yes clean
        ```
        """
        self.run_cli("--yes", "clean", sudo=True)

    def doctor_cli(self) -> tuple[str, ...]:
        """Generates the CLI running the native self-diagnosis.

        `apt` itself has no stable check verb, so the diagnosis goes through the
        `apt-get` sibling: `check` verifies the package cache and dependency
        integrity, prints the broken state and exits non-zero on problems. Runs
        unprivileged.

        ```{code-block} shell-session

        $ apt-get --quiet check
        ```
        """
        return self.build_cli(
            "check",
            override_cli_path=self.sibling_cli("apt-get"),
        )


class APT_Mint(APT):
    """Linux Mint's `apt`, a wrapper script that shadows Debian's `apt`.

    Mint ships its own `apt` command reusing the name but not the behavior of
    {class}`APT`, so only version probing and search parsing are overridden
    here; every other operation is inherited.

    ```{note}
    Mint's `apt --version` prints no `apt <version>` line, so the
    version is read from `apt version apt`: the version of the apt package
    itself.
    ```

    ```{caution}
    Search rows are `<status> <name> - <description>` with no version
    column and no `--full` mode, so extended matching is unsupported and
    results carry no version.
    ```
    """

    name = "Linux Mint apt"

    homepage_url = "https://github.com/kdeldycke/meta-package-manager/issues/52"
    documentation_url = "https://manpages.debian.org/unstable/apt/apt.8.en.html"
    logo = "linuxmint"

    _MINT_SEARCH_REGEXP = re.compile(
        r"""
        \S                       # One non-space character.
        \s+                      # One space or more.
        (?P<package_id>[^\s:]+)  # Any non-space until whitespace or semi-colon.
        (?:\:\S+)?               # Optional arch suffix after package and semi-colon
        \s+                      # One space or more.
        -                        # A dash.
        \ ?                      # An optional space.
        (?P<description>.+)?     # Optional content string.
        """,
        re.VERBOSE,
    )

    cli_names = ("apt",)

    version_cli_options = ("version", "apt")
    """
    ```{code-block} shell-session

    $ apt version apt
    1.6.11
    ```
    """

    @search_capabilities(extended_support=False)
    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        ```{caution}
        Search does not supports extended matching.
        ```

        ```{code-block} shell-session

        $ /usr/local/bin/apt --quiet search sed
        v   librust-slog-2.5+erased-serde-dev  -
        p   python3-blessed                    - Practical wrapper
        i   sed                                - GNU stream editor
        p   sed:i386                           - GNU stream editor
        ```

        ```{code-block} shell-session

        $ /usr/local/bin/apt --quiet search ^sed$
        i   sed              - GNU stream editor
        p   sed:i386         - GNU stream editor
        ```
        """
        if exact:
            # Rely on apt regexp support to speed-up exact match.
            query = f"^{query}$"

        output = self.run_cli("search", query)

        for package_id, description in self._MINT_SEARCH_REGEXP.findall(output):
            yield self.package(id=package_id, description=description)
