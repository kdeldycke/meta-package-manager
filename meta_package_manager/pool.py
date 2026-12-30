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
"""Registration, indexing and caching of package manager supported by `mpm`."""

from __future__ import annotations

import logging
from functools import cached_property

from click_extra import get_current_context

from . import definitions
from .capabilities import implements
from .config import override_experiment
from .dispatch import warm_availability
from .managers.am import AM
from .managers.antidote import Antidote
from .managers.antigen import Antigen
from .managers.antigravity import Antigravity_CLI_Plugins
from .managers.apk import APK
from .managers.apm import APM
from .managers.apt import APT, APT_Mint
from .managers.aptitude import Aptitude
from .managers.asdf import ASDF
from .managers.bin import Bin
from .managers.cards import Cards
from .managers.composer import Composer
from .managers.conda import Conda
from .managers.cpan import CPAN
from .managers.deb_get import Deb_Get
from .managers.dnf import DNF, DNF5, YUM
from .managers.dotnet import DotNet
from .managers.emerge import Emerge
from .managers.eopkg import EOPKG
from .managers.fisher import Fisher
from .managers.flatpak import Flatpak
from .managers.fwupd import FWUPD
from .managers.gem import Gem
from .managers.gext import Gext
from .managers.ghcup import GHCup
from .managers.go import Go
from .managers.guix import Guix
from .managers.homebrew import Brew, Cask
from .managers.ips import IPS
from .managers.luarocks import LuaRocks
from .managers.lure import Lure
from .managers.mamba import Mamba, Micromamba
from .managers.mas import MAS
from .managers.microdnf import MicroDNF
from .managers.miktex import MiKTeX
from .managers.mise import Mise
from .managers.nala import Nala
from .managers.neovim import Lazy, Mason, Vim_Pack
from .managers.nimble import Nimble
from .managers.nix import Nix
from .managers.npm import NPM
from .managers.oh_my_fish import OhMyFish
from .managers.oma import Oma
from .managers.omarchy_plugins import Omarchy_Plugins
from .managers.pacman import (
    Aura,
    DkpPacman,
    Pacaur,
    Pacman,
    Paru,
    Pikaur,
    Trizen,
    Yay,
)
from .managers.pacstall import Pacstall
from .managers.pear import PEAR
from .managers.pip import Pip
from .managers.pipx import Pipx
from .managers.pixi import Pixi
from .managers.pkcon import Pkcon
from .managers.pkg import PKG, Ports
from .managers.pkgit import Pkgit
from .managers.pkgman import Pkgman
from .managers.pmerge import Pmerge
from .managers.pnpm import PNPM
from .managers.protonplus import ProtonPlus
from .managers.prt_get import PrtGet
from .managers.pwsh_gallery import PWSH_Gallery
from .managers.roswell import Roswell
from .managers.rpm_ostree import RPM_OSTree
from .managers.scoop import Scoop
from .managers.sdkman import SDKMAN
from .managers.sfsu import SFSU
from .managers.sheldon import Sheldon
from .managers.slackpkg import Slackpkg
from .managers.snap import Snap
from .managers.spack import Spack
from .managers.sun_tools import Sun_Tools
from .managers.tazpkg import Tazpkg
from .managers.upkg import Upkg
from .managers.uv import UV, UVX
from .managers.vagrant import Vagrant
from .managers.vcpkg import VCPKG
from .managers.volta import Volta
from .managers.whalebrew import Whalebrew
from .managers.winget import WinGet
from .managers.xbps import XBPS
from .managers.yarn import YarnBerry, YarnClassic
from .managers.zef import Zef
from .managers.zero_install import ZeroInstall
from .managers.zim import Zim
from .managers.zinit import Zinit
from .managers.zplug import Zplug
from .managers.zypper import Zypper

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from datetime import timedelta
    from typing import Final

    from .capabilities import Operations
    from .cooldown import CooldownPolicy
    from .manager import PackageManager


manager_classes = (
    AM,
    Antidote,
    Antigen,
    Antigravity_CLI_Plugins,
    APK,
    APM,
    APT,
    APT_Mint,
    Aptitude,
    ASDF,
    Aura,
    Bin,
    Brew,
    Cards,
    Cask,
    Composer,
    Conda,
    CPAN,
    Deb_Get,
    DkpPacman,
    DNF,
    DNF5,
    DotNet,
    Emerge,
    EOPKG,
    Fisher,
    Flatpak,
    FWUPD,
    Gem,
    Gext,
    GHCup,
    Go,
    Guix,
    IPS,
    Lazy,
    LuaRocks,
    Lure,
    Mamba,
    MAS,
    Mason,
    MicroDNF,
    Micromamba,
    MiKTeX,
    Mise,
    Nala,
    Nimble,
    Nix,
    NPM,
    OhMyFish,
    Oma,
    Omarchy_Plugins,
    Pacaur,
    Pacman,
    Pacstall,
    Paru,
    PEAR,
    Pikaur,
    Pip,
    Pipx,
    Pixi,
    Pkcon,
    PKG,
    Pkgit,
    Pkgman,
    Pmerge,
    PNPM,
    Ports,
    ProtonPlus,
    PrtGet,
    PWSH_Gallery,
    Roswell,
    RPM_OSTree,
    Scoop,
    SDKMAN,
    SFSU,
    Sheldon,
    Slackpkg,
    Snap,
    Spack,
    Sun_Tools,
    Tazpkg,
    Trizen,
    Upkg,
    UV,
    UVX,
    Vagrant,
    VCPKG,
    Vim_Pack,
    Volta,
    Whalebrew,
    WinGet,
    XBPS,
    YarnBerry,
    YarnClassic,
    Yay,
    YUM,
    Zef,
    ZeroInstall,
    Zim,
    Zinit,
    Zplug,
    Zypper,
)
"""The list of all classes implementing the specific package managers.

Is considered valid package manager, definitions classes which:

#. are located in the {mod}`meta_package_manager.managers` subpackage, and
#. are sub-classes of {class}`meta_package_manager.manager.PackageManager`, and
#. are not {attr}`meta_package_manager.manager.PackageManager.virtual`, meaning they
    have a non-null {attr}`meta_package_manager.manager.PackageManager.cli_names`
    property.

These properties are checked and enforced in unittests.
"""


def aliased_manager(
    manager: PackageManager, peers: Iterable[PackageManager]
) -> PackageManager | None:
    """Return the manager of `peers` that `manager` is another name of on this host.

    `manager` declares the possible ones in
    {attr}`~meta_package_manager.manager.PackageManager.alias_of`. The two commands
    must also run the same file here. `yum` links to the binary of `dnf5` on
    Fedora 41 and later
    ([`dnf5.spec`](https://github.com/rpm-software-management/dnf5/blob/cfdbb345396b2cfed7afe69cf70b3aba95ce7ee4/dnf5.spec#L1125)),
    and to the one of `dnf` on RHEL 8 to 10
    ([`dnf.spec`](https://github.com/rpm-software-management/dnf/blob/e47634fbe3565d0580e89ec21adb7c1b308642ce/dnf.spec#L232)).
    """
    if not manager.alias_of or not manager.available:
        return None
    for peer in peers:
        if (
            peer.id in manager.alias_of
            and peer.available
            and manager.cli_path
            and peer.cli_path
            and manager.cli_path.samefile(peer.cli_path)
        ):
            return peer
    return None


class ManagerPool:
    """A dict-like register, instantiating all supported package managers."""

    ALLOWED_EXTRA_OPTION: Final = frozenset(
        {
            "cooldown",
            "cooldown_policy",
            "dry_run",
            "plan",
            "progress",
            "stop_on_error",
            "sudo",
            "timeout",
        },
    )
    """List of extra options that are allowed to be set on managers during the use of
    the {func}`meta_package_manager.pool.ManagerPool.select_managers` helper
    below."""

    @cached_property
    def register(self) -> dict[str, PackageManager]:
        """Instantiate all supported package managers.

        Built-in classes first, then mpm's bundled configuration-defined managers
        (built from shipped `*.toml` package data). Both land here at construction
        time, so the augmented pool is complete before the CLI enumerates it to build
        the dynamic `--<id>` flags, in every context including the test runner.
        """
        register: dict[str, PackageManager] = {}
        for klass in manager_classes:
            manager = klass()
            register[manager.id] = manager
        for bundled in definitions.build_bundled_managers():
            register[bundled.id] = bundled
        return register

    @cached_property
    def builtin_manager_ids(self) -> frozenset[str]:
        """IDs of the managers shipped with mpm, taken from {data}`manager_classes`.

        Computed from the classes (their `id` is set by the metaclass at class
        creation, no instantiation needed). Lets the configuration layer tell a
        built-in *override* apart from a brand-new manager *definition*: a
        `[mpm.overrides.<id>]` section whose ID is in this set tunes a built-in,
        any other ID defines a new manager. See
        {func}`meta_package_manager.config.validate_manager_overrides_section`.
        """
        return frozenset(klass.id for klass in manager_classes)

    @cached_property
    def config_defined_ids(self) -> set[str]:
        """IDs of managers added at runtime from configuration definitions.

        Populated by {meth}`add_manager`. Disjoint from
        {attr}`builtin_manager_ids`.
        """
        return set()

    @cached_property
    def bundled_manager_ids(self) -> frozenset[str]:
        """IDs of the managers mpm ships as bundled configuration definitions.

        Config-defined (built from shipped `*.toml` package data, not a Python
        class) yet always present in {attr}`register` like the built-ins. Disjoint
        from {attr}`builtin_manager_ids` and {attr}`config_defined_ids`.
        """
        return definitions.bundled_manager_ids()

    @cached_property
    def known_manager_ids(self) -> frozenset[str]:
        """Every manager ID mpm ships: built-in classes plus bundled definitions.

        A `[mpm.overrides.<id>]` section keyed by one of these tunes a shipped
        manager (an override); any other ID defines a brand-new one. The configuration
        layer routes override-versus-definition on this set. See
        {func}`meta_package_manager.config.validate_manager_overrides_section`.
        """
        return self.builtin_manager_ids | self.bundled_manager_ids

    @cached_property
    def overridden_fields(self) -> dict[str, set[str]]:
        """Per-manager attribute names the user overrode in `[mpm.overrides.<id>]`.

        Populated by {func}`meta_package_manager.config.apply_manager_overrides`.
        Read by `_select_managers` to skip the global `--<flag>` defaults
        for fields the user has explicitly set per manager. Tracked separately from
        instance `__dict__` membership so the global defaults can still refresh
        fields that were previously set by an earlier `_select_managers` call but
        were never user-overridden.
        """
        return {}

    # Emulates some dict methods.

    def __len__(self) -> int:
        return len(self.register)

    def __getitem__(self, key):
        return self.register[key]

    get = __getitem__

    def __iter__(self):
        yield from self.register

    def __contains__(self, key) -> bool:
        return key in self.register

    def values(self):
        return self.register.values()

    def items(self):
        return self.register.items()

    def _evict_id_caches(self) -> None:
        """Drop the cached ID lists so the next access recomputes them.

        {meth}`add_manager` and {meth}`remove_manager` call it whenever the pool's
        membership changes, so selection, default-set computation and the dynamic
        CLI flags observe the new member set.
        """
        for cached_list in (
            "all_manager_ids",
            "default_manager_ids",
            "maintained_manager_ids",
            "unsupported_manager_ids",
        ):
            self.__dict__.pop(cached_list, None)

    def add_manager(self, manager: PackageManager) -> None:
        """Register a runtime-built manager (from a config definition) into the pool.

        Inserts the instance and evicts the cached ID lists so the new manager is
        picked up by selection, default-set computation and the dynamic CLI flags.
        Built into the pool (rather than mutating `register` from outside) so the
        cache invalidation stays in one place. Applied by
        {func}`meta_package_manager.config.register_config_managers`.
        """
        self.register[manager.id] = manager
        self.config_defined_ids.add(manager.id)
        self._evict_id_caches()

    def remove_manager(self, manager_id: str) -> None:
        """Drop a manager from the pool, the reverse of {meth}`add_manager`.

        Removes the instance and evicts the cached ID lists, so selection,
        default-set computation and the dynamic CLI flags stop observing it. A
        manager stays registered for the life of a run: the test suite is the one
        caller, de-registering the managers it injects through the pool, so an ID
        list cached during a test never outlives its member.
        """
        self.register.pop(manager_id, None)
        self.config_defined_ids.discard(manager_id)
        self._evict_id_caches()

    # Pre-compute all sorts of constants.

    @cached_property
    def all_manager_ids(self) -> tuple[str, ...]:
        """All recognized manager IDs.

        Returns a list of sorted items to provide consistency across all UI, and
        reproducibility in the order package managers are evaluated.
        """
        return tuple(sorted(self.register))

    @cached_property
    def maintained_manager_ids(self) -> tuple[str, ...]:
        """All manager IDs which are not unmaintained."""
        return tuple(
            mid for mid in self.all_manager_ids if not self.register[mid].unmaintained
        )

    @cached_property
    def default_manager_ids(self) -> tuple[str, ...]:
        """All manager IDs supported on the current platform and not unmaintained.

        Must keep the same order defined by
        {attr}`meta_package_manager.pool.ManagerPool.all_manager_ids`.
        """
        return tuple(
            mid for mid in self.maintained_manager_ids if self.register[mid].supported
        )

    @cached_property
    def unsupported_manager_ids(self) -> tuple[str, ...]:
        """All manager IDs unsupported on the current platform but still maintained.

        Order is not important here as this list will be used to discard managers from
        selection sets.
        """
        return tuple(
            mid
            for mid in self.maintained_manager_ids
            if mid not in self.default_manager_ids
        )

    def _select_managers(
        self,
        keep: Iterable[str] | None = None,
        drop: Iterable[str] | None = None,
        keep_unmaintained: bool = False,
        keep_unsupported: bool = False,
        drop_not_found: bool = True,
        drop_aliases: bool = True,
        drop_unimplemented: bool = True,
        implements_operation: Operations | None = None,
        **extra_options: bool | int | timedelta | CooldownPolicy | None,
    ) -> Iterator[PackageManager]:
        """Extract a subset of the manager pool.

        The `keep` parameter is the selection list, and the `drop` parameter the
        exclusion list.

        By default, only the managers supported by the current platform are selected.
        Unless `keep_unsupported` is set to `True`, in which case all managers
        implemented by `mpm` are selected, regardless of their supported platform.

        Unmaintained managers are also excluded by default, unless `keep_unmaintained`
        is `True`.

        `drop_not_found` filters out managers whose CLI was not found on the system.

        `drop_aliases` filters out of the default managers the ones that are another
        name of a selected manager (see {func}`aliased_manager`). It never applies to
        the managers of a `keep` list.

        `implements_operation` filters out managers which do not implement the
        provided operation, unless `drop_unimplemented` is `False`. Each selected
        manager is also tagged with that operation, as the one it is about to run.

        Finally, `extra_options` parameters are fed to manager objects to set some
        additional options.

        Returns a generator producing a manager instance one after the other.
        """
        # Track whether the caller passed an explicit keep list so we can pick
        # informative log levels for downstream skip messages: explicit picks
        # the user made (`--<id>` flags) get loud levels; implicit defaults
        # (`mpm outdated` with no flags) get demoted to DEBUG to avoid
        # flooding the output with one line per platform-default manager.
        explicit_selection = keep is not None

        # Produce the default set of managers to consider if none have been
        # provided by the `keep` parameter.
        if keep is None:
            if keep_unmaintained:
                keep = self.all_manager_ids
            elif keep_unsupported:
                keep = self.maintained_manager_ids
            else:
                keep = self.default_manager_ids
        if drop is None:
            drop = set()
        assert set(self.all_manager_ids).issuperset(keep)
        assert set(self.all_manager_ids).issuperset(drop)

        assert self.ALLOWED_EXTRA_OPTION.issuperset(extra_options)

        # Reduce the set to the user's constraints.
        selected_ids = [mid for mid in dict.fromkeys(keep) if mid not in drop]

        # Bind the version-detection probes to the user's --timeout before any can
        # fire, so a wedged binary cannot outlast the cap during detection the way
        # it could when the timeout was applied only to the operation loop below.
        # Probes fire in the parallel warm-up round right after, so the binding must
        # precede it. Only timeout is pre-applied: the rest of extra_options (notably
        # dry_run, which would turn detection into a no-op simulation) must wait for
        # the loop. A per-manager [mpm.overrides.<id>] timeout override keeps
        # precedence, just as it does in the loop.
        if "timeout" in extra_options:
            timeout = extra_options["timeout"]
            assert timeout is None or isinstance(timeout, int)
            for manager_id in selected_ids:
                if "timeout" not in self.overridden_fields.get(manager_id, set()):
                    self.register[manager_id].timeout = timeout

        # Check if operation is not implemented before calling `.available`. It
        # saves one call to the package manager CLI, and the skipped managers
        # stay out of the probing round below.
        candidates = []
        for manager_id in selected_ids:
            manager = self.register[manager_id]
            if (
                drop_unimplemented
                and implements_operation
                and not implements(manager, implements_operation)
            ):
                # An unsupported operation is narration, not a problem: keep it at
                # INFO (matching the not-available skip below), hidden by the WARNING
                # default.
                logging.log(
                    logging.INFO if explicit_selection else logging.DEBUG,
                    f"Does not implement {implements_operation}.",
                    extra={"label": manager_id},
                )
                continue
            candidates.append(manager)

        # Probe every candidate's availability (its --version detection) up front
        # and in parallel, so the sequential string of probes below becomes a single
        # round capped at the slowest manager. This shaves startup latency off any
        # command that touches many managers; the filter loop stays sequential, so
        # its skip logging keeps its order.
        #
        # Warming is not conditioned on `drop_not_found`: a caller keeping
        # unavailable managers still reads the very same probes, just later. `mpm
        # managers` is the one such caller, and it reads them one row at a time
        # while rendering its table, which is the slowest way to get them.
        warm_availability(candidates)

        for manager in candidates:
            manager_id = manager.id

            # Filters out managers whose CLI was not found. Read `available` even for
            # a manager to keep: its version probe tags the manager with an operation
            # of its own, which the tag set below must replace.
            if not manager.available and drop_not_found:
                reason = manager.unavailable_reason or "unavailable"
                level = logging.INFO if explicit_selection else logging.DEBUG
                logging.log(level, f"Skipped: {reason}.", extra={"label": manager_id})
                # A manager the user named gets the override to test, in a record
                # of its own: the `Skipped:` line keeps its one-line shape.
                if explicit_selection and (experiment := override_experiment(manager)):
                    logging.log(level, experiment, extra={"label": manager_id})
                continue

            if drop_aliases and not explicit_selection:
                original = aliased_manager(manager, candidates)
                if original:
                    logging.info(
                        f"Skipped: same executable as {original.id}.",
                        extra={"label": manager_id},
                    )
                    continue

            # Apply manager-level options. Skip a field that the user explicitly
            # overrode via [mpm.overrides.<id>] so the per-manager value keeps
            # precedence over the global default.
            user_overrides = self.overridden_fields.get(manager_id, set())
            for param, value in extra_options.items():
                assert hasattr(manager, param)
                if param in user_overrides:
                    continue
                setattr(manager, param, value)

            # Tag the operation this manager is about to perform so its CLI calls
            # can resolve a per-operation timeout when the user set no explicit one
            # (see CLIExecutor._resolve_timeout). The matching subcommand runs right
            # after the manager is yielded.
            manager._active_operation = (
                implements_operation.name if implements_operation else None
            )

            yield manager

    def select_managers(
        self,
        *args,
        allow_empty: bool = False,
        **kwargs,
    ) -> Iterator[PackageManager]:
        """Wraps `_select_managers()` to stop CLI execution if no manager are selected.

        `allow_empty` lets an empty selection through instead, for a subcommand
        that has something to report whatever the managers: `mpm doctor`
        reports on privilege escalation, which belongs to the host.
        """
        managers = self._select_managers(*args, **kwargs)
        first = next(managers, None)
        if first is None:
            if allow_empty:
                return
            logging.critical("No manager selected.")
            get_current_context().exit(2)
        yield first
        yield from managers


pool = ManagerPool()
