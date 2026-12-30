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

from extra_platforms import UNIX_WITHOUT_DARWIN

from ..capabilities import search_capabilities, version_not_implemented
from ..manager import PackageManager
from ..version import VersionRange
from .rpm_ostree import OSTREE_BOOTED

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterator

    from ..package import Package


class DNF(PackageManager):
    """Fedora's RPM package manager.

    The `DNF5` and `YUM` subclasses reuse everything here, differing only in
    the binary and forced arguments.

    On a host that booted from ostree, like Fedora IoT or Silverblue, `mpm`
    considers `dnf`, `dnf5` and `yum` unavailable: `rpm-ostree` manages the
    packages there.

    Command equivalences with other managers are listed in
    [Pacman/Rosetta](https://wiki.archlinux.org/title/Pacman/Rosetta).
    """

    # mpm reads the inventory through `repoquery` rather than the
    # human-facing listing: `--userinstalled` for packages installed on
    # request (dependencies pulled in automatically are skipped),
    # `--upgrades` for pending updates and `--unneeded` for the orphans,
    # each with a `--queryformat` that joins the fields on a private
    # `___MPM___` delimiter so summaries containing spaces stay splittable.
    # Every call is forced `--color=never` and `--quiet` for parseable
    # output.
    #
    # `outdated` is the one operation that runs two of those queries.
    # `--upgrades` answers for *available* packages, so it describes the
    # upgrade candidate and never the package installed, and `repoquery`
    # offers no tag for the latter. The installed set is therefore read
    # separately, with `--installed`, and joined on name and architecture.
    # Both queries keep the newest build of each pair, with `--latest-limit=1`.
    # They report versions as `%{evr}`, epoch and release included, since an
    # upgrade may move only the release. The change report diffs the same
    # `--installed` query without the limit, so it reads every build (see
    # `inventory_listing`).

    maintenance_note: str | None = (
        "DNF 4 is superseded by "
        "[dnf5](https://github.com/rpm-software-management/dnf5) (Fedora's default "
        "since Fedora 41) but stays maintained for the RHEL 8/9 family; mpm wraps "
        "`dnf5` as a separate manager."
    )

    operation_notes: ClassVar = {
        "remove": (
            "Removing a package also drops the dependencies it leaves "
            "orphaned, since `remove` runs `autoremove`."
        ),
        "search": "Matches names only, with no exact or extended mode.",
    }

    name = "Fedora DNF"

    documentation_url = "https://dnf.readthedocs.io/en/latest/command_ref.html"
    repository_url = "https://github.com/rpm-software-management/dnf"
    wikipedia_url = "https://en.wikipedia.org/wiki/DNF_(software)"
    logo = "fedora"

    keywords = ("fedora", "redhat", "rhel", "rpm")

    platforms = UNIX_WITHOUT_DARWIN

    default_sudo = True
    privileged_operations = frozenset(
        {"cleanup", "install", "remove", "upgrade", "upgrade_all"},
    )

    requirement = ">=4.0.0,<5"
    """Ceiling because `dnf` is no longer dnf4 everywhere.

    Fedora 41 and later ship `/usr/bin/dnf` as a symlink to `dnf5`, and
    {attr}`~meta_package_manager.execution.CLIExecutor.cli_path` returns the
    first name it finds without consulting the version. So this class is handed
    a dnf5 binary on a current Fedora, and the ceiling is what makes it decline
    one, leaving `dnf5` to the `DNF5` subclass that drives it properly. Without
    it the two managers would report the same RPM database twice.
    """

    cli_names: tuple[str, ...] = ("dnf", "dnf4")
    """`dnf4` is the fallback for a host that renamed the dnf4 binary.

    It stays *after* `dnf` deliberately. On RHEL 8 and 9 the only name is `dnf`,
    which is dnf4; on Fedora both exist, and reaching the vestigial
    `/usr/bin/dnf4` there would report a second view of the database `dnf5`
    already covers.
    """

    pre_args: tuple[str, ...] = ("--color=never", "--quiet")

    version_regexes: tuple[str, ...] = (
        r"dnf5\s+version\s+(?P<version>\S+)",
        r"(?P<version>\S+)",
    )
    """dnf4 prints a bare version, so the first pattern is for the *other* binary.

    A `dnf` that is really dnf5 opens `dnf5 version 5.4.3.0`, whose first token
    is the word `dnf5`. Matching that first is what lets the `requirement`
    ceiling above refuse it by version rather than by a parse accident: the bare
    fallback alone would read `dnf5` as the version and report that back to the
    user.

    ```{code-block} shell-session

    $ dnf --version
    4.24.0
      Installed: rpm-0:6.0.2-1.fc44.aarch64 at Fri 04 Sep 2026 08:23:20 AM GMT
      Built    : Fedora Project at Thu 16 Jul 2026 04:13:23 PM GMT
    ```
    """

    _ORPHANS_REGEXP = re.compile(
        r"^(?P<package_id>\S+)-(?:\d+:)?(?P<installed_version>[^-\s]+-[^-\s]+)"
        r"\.(?P<arch>[^.\s]+)$",
        re.MULTILINE,
    )
    """Split `repoquery`'s NEVRA lines (`name-[epoch:]version-release.arch`).

    RPM forbids dashes in the version and release fields, so the last two
    dash-separated fields before the `.arch` suffix are unambiguously
    `version-release`, dashes in the package name notwithstanding.
    """

    _SEARCH_REGEXP = re.compile(
        r"^[ \t]*(?P<package_id>\S+)\.[^.\s]+"
        r"(?:[ \t]+:[ \t]+|\t)"
        r"(?P<description>.+)$"
    )
    """Split a `search` hit into its package id and its summary.

    One pattern for two output shapes, because `yum` fronts either binary. dnf4
    writes `usd.aarch64 : 3D VFX pipeline interchange file format`, while dnf5
    indents the line and separates the two fields with a tab. Matching both is
    what keeps the parser working across the Fedora 41 cutover.

    The trailing `.+` captures a summary whole, where a `\\S+` would stop at
    its first space and keep only the first word of each description.

    Nothing else is needed to reject the section headers both binaries print
    (dnf4's `===` rules, dnf5's `Matched fields:` lines) or dnf4's metadata
    banner: an anchored match needs a dotted `name.arch` token, and none of them
    carry one.
    """

    DELIMITER = "___MPM___"

    _EVR_QUERY_FORMAT = DELIMITER.join((
        # An RPM tag, which ruff mistakes for a field of the `name` attribute.
        "%{name}",  # noqa: RUF027
        "%{evr}",
        "%{summary}",
        "%{arch}\n",
    ))
    """The `--qf` of the `repoquery` calls that read `--installed` and `--upgrades`."""

    @property
    def unavailable_reason(self) -> str | None:
        """Add a refusal of hosts booted from ostree to the base conditions.

        Such a host keeps `/usr` read-only. On Fedora IoT 44, each dnf5 query
        failed there on its lock file. On Fedora IoT 45, dnf5 `5.4.8.0` lists the
        whole base image and reports updates from the repositories, which only a
        new deployment of the image brings, and it refuses every change.
        {class}`~meta_package_manager.managers.rpm_ostree.RPM_OSTree` manages the
        packages of such a host.

        A container, like a Toolbx one, has no
        {data}`~meta_package_manager.managers.rpm_ostree.OSTREE_BOOTED` marker,
        so the manager stays available inside it.
        """
        reason = super().unavailable_reason
        if reason is None and OSTREE_BOOTED.exists():
            return (
                f"{OSTREE_BOOTED} exists: the host booted from ostree, where "
                "rpm-ostree manages packages"
            )
        return reason

    @property
    def installed(self) -> Iterator[Package]:
        """Fetch installed packages.

        ```{code-block} shell-session

        $ dnf --color=never --quiet repoquery --userinstalled --qf {format}
        NetworkManager-bluetooth___MPM___1.56.1___MPM___Bluetooth device plugin for NetworkManager___MPM___aarch64
        NetworkManager-team___MPM___1.56.1___MPM___Team device plugin for NetworkManager___MPM___aarch64
        NetworkManager-wifi___MPM___1.56.1___MPM___Wifi plugin for NetworkManager___MPM___aarch64
        ```

        ``%{version}`` is the upstream version alone: the first of those three is
        installed as `1:1.56.1-2.fc44`, and neither its epoch nor its release
        reaches this listing. `outdated` below reports ``%{evr}`` instead, which
        carries both.
        """
        qf = ["%{name}", "%{version}", "%{summary}", "%{arch}\n"]
        output = self.run_cli(
            "repoquery", "--userinstalled", "--qf", self.DELIMITER.join(qf)
        )

        for line_package in output.splitlines():
            # remove empty new line
            if not line_package:
                continue
            package_id, installed_version, summary, arch = line_package.split(
                self.DELIMITER
            )
            yield self.package(
                id=package_id,
                description=summary,
                installed_version=installed_version,
                arch=arch,
            )

    @property
    def inventory_listing(self) -> Iterator[Package]:
        """Every installed build at its ``%{evr}``, for the change report.

        `installed` above lists only the packages installed on request, at
        their ``%{version}``. Diffed before and after an upgrade, it gives no
        row to a dependency that the upgrade moved, and shows a release-only
        upgrade, like `1.0-1` to `1.0-2`, as still outdated. This reads the
        `--installed` query that `outdated` joins on instead, at the version
        `outdated` reports, but without its `--latest-limit=1`. So it lists each
        build of an install-only package like the kernel, which DNF keeps
        installed side by side, and the report shows each build that an upgrade
        adds or removes.
        """
        for package_id, evr, summary, arch in self._installed_builds():
            yield self.package(
                id=package_id, description=summary, installed_version=evr, arch=arch
            )

    def _installed_builds(self, *options: str) -> Iterator[tuple[str, str, str, str]]:
        """Read the installed packages as `(name, evr, summary, arch)` tuples.

        The `repoquery --installed` query, documented in `outdated`, which joins
        its upgrade candidates on it with the `--latest-limit=1` of `options`.
        {attr}`inventory_listing` reads every build, with no option. It takes
        none of the extra arguments of the user: those configure the listings
        that `mpm` shows.
        """
        output = self.run_cli(
            "repoquery",
            "--installed",
            *options,
            "--qf",
            self._EVR_QUERY_FORMAT,
            auto_extra_args=False,
        )
        for line_package in output.splitlines():
            if not line_package:
                continue
            name, evr, summary, arch = line_package.split(self.DELIMITER)
            yield name, evr, summary, arch

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        Two queries, because one cannot answer both halves. `--upgrades`
        restricts the query to *available* packages, so every field it returns
        describes the upgrade candidate and none of them the installed package.
        `repoquery` exposes no tag for the latter either, `--querytags` listing
        `epoch`, `evr`, `release` and `version` for whichever package matched.
        So the installed side is read once, up front, and joined on name and
        architecture: the pair is what identifies a package on a multilib host,
        where the same name is installed for two of them.

        `--upgrades` lists every build newer than the installed one, and a
        repository can keep several: the RHEL family keeps each build of a
        minor release. `--latest-limit=1` keeps the newest build of each name
        and architecture, the same pair as the join, so each package comes out
        once.

        `--installed` takes the same limit. DNF keeps several builds of an
        install-only package installed side by side, like three builds of the
        kernel, and `repoquery` sorts its output as text, so `7.3.10-1` comes
        before `7.3.8-1` and `7.3.9-1`. Without the limit, the join takes the
        last build listed as the installed one.

        Both sides are reported as ``%{evr}``, the epoch-version-release triplet
        RPM actually orders packages by. A bare ``%{version}`` would hide the
        release, and a release-only rebuild (`1.21.0-1.fc44` to
        `1.21.0-2.fc44`) is a real upgrade that would then read as an identical
        version on both sides. `installed` above still reports ``%{version}``:
        changing it would rewrite the version string every snapshot carries.
        The change report reads the installed side through
        {attr}`inventory_listing` instead.

        One format serves both. That keeps the two outputs the same shape, which
        is what lets either block stand in for the other when a documented
        `FORMAT` placeholder leaves the two calls indistinguishable.

        ```{code-block} shell-session

        $ dnf --color=never --quiet repoquery --installed --latest-limit=1 --qf {format}
        librepo___MPM___1.21.0-1.fc44___MPM___Repodata downloading library___MPM___aarch64
        openldap___MPM___2.6.13-1.fc44___MPM___LDAP support libraries___MPM___aarch64
        wireless-regdb___MPM___2026.05.30-1.fc44___MPM___Regulatory database for 802.11 wireless networking___MPM___noarch
        ```

        ```{code-block} shell-session

        $ dnf --color=never --quiet repoquery --upgrades --latest-limit=1 --qf {format}
        librepo___MPM___1.21.0-2.fc44___MPM___Repodata downloading library___MPM___aarch64
        openldap___MPM___2.6.14-1.fc44___MPM___LDAP support libraries___MPM___aarch64
        wireless-regdb___MPM___2026.09.03-1.fc44___MPM___Regulatory database for 802.11 wireless networking___MPM___noarch
        ```
        """
        installed_evr = {
            (name, arch): evr
            for name, evr, _summary, arch in self._installed_builds("--latest-limit=1")
        }

        output = self.run_cli(
            "repoquery",
            "--upgrades",
            "--latest-limit=1",
            "--qf",
            self._EVR_QUERY_FORMAT,
            auto_extra_args=True,
        )

        for line_package in output.splitlines():
            # remove empty new line
            if not line_package:
                continue
            package_id, last_version, summary, arch = line_package.split(self.DELIMITER)
            yield self.package(
                id=package_id,
                description=summary,
                # A candidate whose package is somehow not installed keeps a
                # `None` version rather than being dropped: the upgrade is
                # pending either way, and hiding it would be the worse answer.
                installed_version=installed_evr.get((package_id, arch)),
                arch=arch,
                latest_version=last_version,
            )

    @property
    def orphans(self) -> Iterator[Package]:
        """Fetch packages installed as dependencies that nothing requires anymore.

        ```{code-block} shell-session

        $ dnf --color=never --quiet repoquery --unneeded
        bc-0:1.08.2-4.fc44.aarch64
        dos2unix-0:7.5.6-1.fc44.aarch64
        tree-0:2.2.1-4.fc44.aarch64
        ```

        A host reaches this state on its own, but rarely: a fresh install has
        nothing installed-as-a-dependency and then abandoned, which is why the
        rows above were made by marking three leaf packages as dependencies.
        That needs no network. The `mark` verb follows the dnf generation:
        `dnf mark remove` on dnf4, `dnf5 mark dependency` on dnf5. Undo it with
        `dnf mark install` on dnf4, `dnf5 mark user` on dnf5.
        """
        output = self.run_cli("repoquery", "--unneeded")
        yield from self.parse_regex_lines(self._ORPHANS_REGEXP, output)

    @search_capabilities(extended_support=False, exact_support=False)
    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        ```{caution}
        Search does not support extended or exact matching. So we return the best
        subset of results and let
        {meth}`meta_package_manager.manager.PackageManager.refiltered_search` refine
        them.
        ```

        ```{code-block} shell-session

        $ dnf4 --color=never --quiet search usd
        ========================== Name Exactly Matched: usd ===========================
        usd.aarch64 : 3D VFX pipeline interchange file format
        ========================= Name & Summary Matched: usd ==========================
        libbpf-usdt-devel.noarch : The header for defining USDTs
        python3-usd.aarch64 : Development files for USD
        usd-devel.aarch64 : Development files for USD
        ============================== Name Matched: usd ===============================
        busd.aarch64 : D-Bus bus (broker) implementation
        lvm2-dbusd.noarch : LVM2 D-Bus daemon
        rust-busd+default-devel.noarch : D-Bus bus (broker) implementation
        rust-busd+tracing-subscriber-devel.noarch : D-Bus bus (broker) implementation
        rust-busd-devel.noarch : D-Bus bus (broker) implementation
        usd-libs.aarch64 : Universal Scene Description library
        ```

        dnf5 answers in its own shape, which `yum` also produces wherever that
        name points at dnf5:

        ```{code-block} shell-session

        $ dnf --color=never --quiet search bash
        Matched fields: name (exact)
         bash.aarch64	The GNU Bourne Again shell
        Matched fields: name, summary
         argbash.noarch	Bash argument parsing code generator
         bash-argsparse.noarch	An high level argument parsing library for bash
        ```
        """
        output = self.run_cli("search", query)
        yield from self.parse_regex_lines(self._SEARCH_REGEXP, output)

    @version_not_implemented
    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        ```{code-block} shell-session

        $ sudo dnf --color=never --quiet --assumeyes install pip
        ```
        """
        return self.run_cli("--assumeyes", "install", package_id, sudo=True)

    def mark_explicit(self, package_id: str) -> str:
        """Mark an installed package as installed by the user.

        `dnf install` only logs a package that is already installed, and keeps
        its `dependency` reason:
        [`base.py`](https://github.com/rpm-software-management/dnf/blob/e47634fbe3565d0580e89ec21adb7c1b308642ce/dnf/base.py#L2854-L2857).

        ```{code-block} shell-session

        $ sudo dnf --color=never --quiet mark install pip
        ```
        """
        return self.run_cli("mark", "install", package_id, sudo=True)

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all outdated packages.

        ```{code-block} shell-session

        $ sudo dnf --color=never --quiet --assumeyes upgrade
        ```
        """
        return self.build_cli("--assumeyes", "upgrade", sudo=True)

    @version_not_implemented
    def upgrade_one_cli(
        self,
        package_id: str,
        version: str | None = None,
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade the provided package.

        ```{code-block} shell-session

        $ sudo dnf --color=never --quiet --assumeyes upgrade pip
        ```
        """
        return self.build_cli("--assumeyes", "upgrade", package_id, sudo=True)

    def remove(self, package_id: str) -> str:
        """Remove one package and one only.

        ```{code-block} shell-session

        $ sudo dnf --color=never --quiet --assumeyes remove pip
        ```
        """
        return self.run_cli("--assumeyes", "remove", package_id, sudo=True)

    def remove_orphan(self, package_id: str) -> str:
        """Remove one package, dropping dependencies it alone pulled in.

        `autoremove` targets the package plus the dependencies that were
        installed to satisfy it and are no longer required by anything else.

        ```{code-block} shell-session

        $ sudo dnf --color=never --quiet --assumeyes autoremove pip
        ```
        """
        return self.run_cli("--assumeyes", "autoremove", package_id, sudo=True)

    def sync(self) -> None:
        """Sync package metadata.

        ```{code-block} shell-session

        $ dnf --color=never --quiet check-update
        ```
        """
        self.run_cli("check-update")

    def cleanup_orphan(self) -> None:
        """Remove every package installed as a dependency and no longer required.

        ```{code-block} shell-session

        $ sudo dnf --color=never --quiet --assumeyes autoremove
        ```
        """
        self.run_cli("--assumeyes", "autoremove", sudo=True)

    def cleanup_cache(self) -> None:
        """Clear the cached packages and repository metadata.

        ```{code-block} shell-session

        $ sudo dnf --color=never --quiet clean all
        ```
        """
        self.run_cli("clean", "all", sudo=True)

    def doctor_cli(self) -> tuple[str, ...]:
        """Generates the CLI running the native self-diagnosis.

        `check` examines the rpm database for problems (duplicates, obsoleted
        packages, unsatisfied dependencies) and exits non-zero when any is found.

        ```{code-block} shell-session

        $ dnf --color=never --quiet check
        ```
        """
        return self.build_cli("check")


class DNF5(DNF):
    """The `dnf5` rewrite of DNF, Fedora's reference package manager since Fedora 41.

    Inherits every operation and parser from `DNF`. Its forced arguments drop
    `--color=never` (`dnf5` rejects that option), keeping only `--quiet`.
    """

    # dnf5 is actively developed: clear the maintenance note inherited from DNF.
    maintenance_note = None

    name = "Fedora DNF5"

    documentation_url = "https://dnf5.readthedocs.io/en/latest/"
    repository_url = "https://github.com/rpm-software-management/dnf5"
    wikipedia_url = "https://en.wikipedia.org/wiki/DNF_(software)"
    logo = "fedora"

    requirement = ">=5.1.9"
    """`5.1.9` is the first release with the `check` command
    ([rpm-software-management/dnf5@f6e9c3d](https://github.com/rpm-software-management/dnf5/commit/f6e9c3ddc1e766ce1c3b4bf97f7b45dcee887863)),
    which `doctor` runs. Below it, `dnf5` has no such command, so `mpm doctor`
    fails for `dnf5`.
    """

    cli_names = ("dnf5",)

    pre_args = ("--quiet",)
    """Reset global options inherited from the `DNF` above.

    Kept for the dnf5 releases that rejected `--color=never`. Current ones
    accept it: `5.4.3.0` exits `0` on the option, where an unknown one exits
    `2`.
    """

    version_regexes = (r"dnf5\s+version\s+(?P<version>\S+)",)
    """`dnf5` opens its own name, where dnf4 answers with a bare version.

    The bare `(?P<version>\\S+)` default would read that first token as the
    version itself, and the manager would then refuse its own `requirement`,
    taking Fedora's reference package manager out of the pool entirely.

    dnf5 translates the banner (`dnf5 Version 5.4.3.0` in German), which
    {data}`~meta_package_manager.shell_env.FORCED_LOCALE_ENV` keeps in English.

    ```{code-block} shell-session

    $ dnf5 --version
    dnf5 version 5.4.3.0
    dnf5 plugin API version 2.0
    libdnf5 version 5.4.3.0
    libdnf5 plugin API version 2.2
    ```
    """

    def mark_explicit(self, package_id: str) -> str:
        """Mark an installed package as installed by the user.

        dnf5 renamed the verb: its `mark` takes `user` where dnf4 takes
        `install`. `dnf5 install` changes the reason of an installed package
        only when rpm installed it outside dnf:
        [`goal.cpp`](https://github.com/rpm-software-management/dnf5/blob/eced3531fd92f20e9a4fb93ab88e2b24e99a294b/libdnf5/base/goal.cpp#L1539-L1544).

        ```{code-block} shell-session

        $ sudo dnf5 --quiet mark user pip
        ```
        """
        return self.run_cli("mark", "user", package_id, sudo=True)


class YUM(DNF):
    """YUM, the package manager DNF superseded.

    On current Fedora and RHEL, `yum` is a link to the binary of
    {doc}`dnf5 </managers/dnf5>` or {doc}`dnf </managers/dnf>`. Where both names run
    the same file, `mpm` skips `yum` by default, as it lists the same packages.
    `mpm --yum` still selects it.
    """

    maintenance_note = (
        "The standalone [yum project is archived]"
        "(https://github.com/rpm-software-management/yum); on modern RHEL and Fedora "
        "the `yum` command is a maintained compatibility alias for "
        "[dnf](https://github.com/rpm-software-management/dnf)."
    )

    alias_of = ("dnf", "dnf5")

    name = "Fedora YUM"

    homepage_url = "http://yum.baseurl.org"
    documentation_url = "https://man7.org/linux/man-pages/man8/yum.8.html"
    repository_url = "https://github.com/rpm-software-management/yum"
    wikipedia_url = "https://en.wikipedia.org/wiki/Yum_(software)"
    logo = "fedora"

    requirement = ">=4.0.0"
    """No ceiling, unlike the `DNF` parent.

    `yum` is a compatibility name rather than a generation: it fronts dnf4 on
    RHEL 8 and 9, and dnf5 on Fedora 41 and later. Both are the manager this
    class is for, so it accepts either, and the inherited `version_regexes`
    already read both shapes.
    """

    cli_names = ("yum",)

    def mark_explicit(self, package_id: str) -> str:
        """Mark an installed package as installed by the user.

        The `mark` verb follows the dnf generation behind `yum`: `install` on
        dnf4, `user` on dnf5 (see {meth}`DNF5.mark_explicit`).

        ```{code-block} console

        $ sudo yum --color=never --quiet mark install pip
        $ sudo yum --color=never --quiet mark user pip
        ```
        """
        # The major version picks the verb. `DNF5.requirement` follows the
        # features mpm uses, so a dnf5 below it still takes `user`.
        on_dnf5 = self.version is not None and self.version in VersionRange(">=5")
        verb = "user" if on_dnf5 else "install"
        return self.run_cli("mark", verb, package_id, sudo=True)
