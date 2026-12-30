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
"""Utilities to manage and resolve constraints from a set of package specifiers."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import cached_property
from itertools import groupby
from operator import attrgetter

from click_extra import UsageError

from .package import (
    PURL_QUALIFYING_NAMESPACES,
    PurlRuleError,
    manager_purl,
    parse_purl,
)
from .pool import pool
from .version import is_version, parse_version

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence
    from typing import Final

    from .version import TokenizedString


VERSION_SEP: Final = "@"
"""Separator used by `mpm` to split package's ID from its version:

This has been chosen as a separator because it is shared by popular package managers
(like `npm`) and pURLs.

..code-block::

    package_id@version
"""

PURL_MAP: dict[str, set[str] | None] = {
    "alpine": None,
    "alpm": {
        "aura",
        "dkp-pacman",
        "pacaur",
        "pacman",
        "pamac",
        "paru",
        "pikaur",
        "shelly",
        "trizen",
        "yay",
    },
    "android": None,
    "apache": None,
    "apk": {"apk"},
    "bitbucket": None,
    "bitnami": None,
    "bower": None,
    "brew": {"brew", "cask"},
    "buildroot": None,
    "cargo": {"cargo"},
    "carthage": None,
    "chef": None,
    "chocolatey": {"choco"},
    "clojars": None,
    "cocoapods": None,
    "composer": {"composer"},
    "conan": None,
    "conda": {"conda", "mamba", "micromamba", "pixi"},
    "coreos": None,
    "cpan": {"cpan"},
    "cran": {"cran"},
    "crystal": None,
    "ctan": None,
    "deb": {"apt", "apt-mint", "aptitude", "nala", "oma"},
    "docker": None,
    "drupal": None,
    "dtype": None,
    "dub": None,
    "ebuild": {"emerge", "pmerge"},
    "eclipse": None,
    "elm": None,
    "gem": {"gem"},
    "generic": None,
    "gitea": None,
    "github": None,
    "gitlab": None,
    "golang": {"go"},
    "gradle": None,
    "guix": {"guix"},
    "hackage": None,
    "haxe": {"haxelib"},
    "helm": None,
    "hex": None,
    "huggingface": None,
    "julia": None,
    "luarocks": {"luarocks"},
    "maven": None,
    "melpa": {"emacs"},
    "meteor": None,
    "mlflow": None,
    "nim": {"nimble"},
    "nix": {"nix"},
    "npm": {"bun", "npm", "pnpm", "volta", "yarn", "yarn-berry"},
    "nuget": {"dotnet"},
    "oci": None,
    "opam": None,
    "openwrt": {"opkg"},
    "osgi": None,
    "p2": None,
    "pear": {"pear"},
    "pecl": None,
    "perl6": {"zef"},
    "platformio": None,
    "pub": None,
    "puppet": None,
    "pypi": {"pip", "pipx", "pipxu", "uv", "uvx"},
    "qpkg": None,
    "rpm": {"dnf", "dnf5", "microdnf", "rpm-ostree", "urpmi", "yum", "zypper"},
    "rubygems": {"gem"},
    "sourceforge": None,
    "sublime": None,
    "swid": None,
    "terraform": None,
    "vagrant": None,
    "vim": None,
    "vscode-extension": {"vscode", "vscodium"},
    "wordpress": None,
    "yocto": None,
}
"""Map pURL types to the IDs of the managers handling them.

The keys hold most registered types of {data}`~meta_package_manager.package.PURL_TYPES`,
and the candidate types of the
[older list](https://github.com/package-url/purl-spec/blob/master/PURL-TYPES.rst) of the
purl-spec repository, like `alpine` or `nix`, which a pURL can still carry. A key
mapping to `None` names a type no manager handles.
"""

BREW_DEFAULT_TAPS: dict[str, str] = {"homebrew/cask": "cask", "homebrew/core": "brew"}
"""The default taps of Homebrew, by the ID of the manager installing from each.

Their formulae and casks go by a bare name: `pkg:brew/homebrew/cask/firefox` names
the `firefox` cask. The `brew` type of purl-spec covers both, and reads a pURL
without a namespace as a formula of `homebrew/core`.
"""


@dataclass(frozen=True)
class Specifier:
    """Lightweight representation of a package specification.

    Contains all parsed metadata to be used as constraints.
    """

    raw_spec: str
    """Original, un-parsed specifier string provided by the user."""

    package_id: str
    """ID is required and is the primary key used for specification."""

    manager_id: str | None = None

    version: str | None = None
    """Version string, a 1:1 copy of the one provided by the user."""

    @classmethod
    def parse_purl(cls, spec_str: str) -> tuple[Specifier, ...] | None:
        """Resolve a pURL into its corresponding manager candidates.

        Yields `Specifier` objects or returns `None`.

        The package ID joins the namespace back to the name, as
        {func}`~meta_package_manager.package.purl_parts` split them:
        `pkg:npm/%40angular/animation` resolves to `@angular/animation`, not to the
        unrelated `animation` package. The types of
        {data}`~meta_package_manager.package.PURL_QUALIFYING_NAMESPACES` keep the
        name alone, so `pkg:deb/debian/curl` resolves to `curl`.

        {func}`~meta_package_manager.package.parse_purl` decodes the parts, and
        normalizes them by the rules of a registered type alone: `pkg:npm/JSONStream`
        keeps its case. A pURL breaking the rules of its type is read anyway, with a
        warning. A type that is also a manager ID gets no warning: the pURLs `mpm`
        writes take the manager ID as the type, and some managers name a package in a
        way the registered type forbids, like a Perl module in a `pkg:cpan/` pURL.

        :raises click.UsageError: when no manager handles the type of the pURL, on
            any host. The command stops before it changes a package.
        """
        # Try to parse specifier as a pURL.
        try:
            purl = parse_purl(spec_str, strict=False)
        except ValueError as ex:
            logging.debug(f"{spec_str} is not a pURL: {ex}")
            return None

        purl_type = purl.type
        # A recognized pURL type points to the managers handling it, and a manager ID
        # to that manager, even when the map claims the type for no manager.
        manager_ids = PURL_MAP.get(purl_type)
        if not manager_ids and purl_type in pool.all_manager_ids:
            manager_ids = {purl_type}
        if not manager_ids:
            msg = f"No manager handles the '{purl_type}' type of '{spec_str}'."
            raise UsageError(msg)

        if purl_type not in pool.all_manager_ids:
            try:
                parse_purl(spec_str)
            except PurlRuleError as ex:
                logging.warning(f"{ex} Reading it anyway.")

        namespace, package_id = purl.namespace, purl.name
        if purl_type == "brew":
            # A `pkg:brew/` pURL names a cask under the `homebrew/cask` tap alone, and
            # a formula otherwise.
            manager_ids = {BREW_DEFAULT_TAPS.get(namespace or "", "brew")}
            if namespace in BREW_DEFAULT_TAPS:
                namespace = None
        if purl_type == "vscode-extension" and namespace:
            # An extension ID joins its publisher and its name with a dot.
            package_id = f"{namespace}.{package_id}"
        elif namespace and purl_type not in PURL_QUALIFYING_NAMESPACES:
            package_id = f"{namespace}/{package_id}"

        # The pURL can be handled by one manager or more.
        return tuple(
            Specifier(
                raw_spec=spec_str,
                package_id=package_id,
                manager_id=manager_id,
                version=purl.version,
            )
            for manager_id in manager_ids
        )

    @classmethod
    def from_string(cls, spec_str: str) -> tuple[Specifier, ...]:
        """Parse a string into a package specifier.

        Supports various formats:
        - plain `package_id`
        - simple package ID with version: `package_id@version`
        - package with multiple version separators: `@eslint/json@0.9.0`
        - pURL: `pkg:npm/left-pad@3.7`

        If a specifier resolves to multiple constraints (as it might be the case for
        pURL), we produce and returns all variations. That way the `Solver` below has
        all necessary details to resolve the constraints.

        Returns a tuple of `Specifier`.
        """
        specs = cls.parse_purl(spec_str)
        if specs:
            return specs

        # Specifier contains a version separator.
        if VERSION_SEP in spec_str:
            # Extract the string after the last version separator and check it really
            # is a version string. This accounts for special cases like
            # @eslint/json@0.9.0.
            parts = spec_str.split(VERSION_SEP)
            package_id = VERSION_SEP.join(parts[:-1])
            version = parts[-1]
            if package_id and is_version(version):
                return (
                    cls(
                        raw_spec=spec_str,
                        package_id=package_id,
                        version=version,
                    ),
                )

        # The spec is the plain package ID.
        return (
            cls(
                raw_spec=spec_str,
                package_id=spec_str,
            ),
        )

    @cached_property
    def parsed_version(self) -> TokenizedString:
        return parse_version(self.version)  # ty: ignore[invalid-argument-type]

    def __str__(self) -> str:
        """Human readable string of the spec.

        A spec tied to a manager renders as the pURL
        {func}`~meta_package_manager.package.manager_purl` builds, which parses back to
        the same spec. An untied one renders as its package ID, followed by its version
        when it has one.
        """
        if self.manager_id:
            return manager_purl(self.manager_id, self.package_id, self.version)
        if self.version:
            return f"{self.package_id}{VERSION_SEP}{self.version}"
        return self.package_id


class EmptyReduction(Exception):
    """Raised by the solver when no selected manager can meet the constraints."""


class Solver:
    """Combine a set of `Specifier` and solve the constraints they represent."""

    manager_priority: Sequence[str] = ()

    unserved_specs: list[str]
    """The pURLs that the last run of {meth}`resolve_package_specs` dropped.

    Several managers handle the type of each one, and none of them is in
    {attr}`manager_priority`. The commands report them as failures.
    """

    def __init__(
        self,
        spec_strings: Iterable[str] | None = None,
        manager_priority=None,
    ) -> None:
        self.spec_pool: set[Specifier] = set()
        self.unserved_specs = []
        if spec_strings:
            self.populate_from_strings(spec_strings)
        if manager_priority:
            self.manager_priority = manager_priority

    def populate_from_strings(self, spec_strings: Iterable[str]):
        """Populate the solver with package specifiers parsed from provided strings."""
        # Deduplicate entries.
        for spec_str in set(spec_strings):
            new_specs = Specifier.from_string(spec_str)
            self.spec_pool = self.spec_pool.union(new_specs)

    def top_priority_manager(
        self,
        keep_managers: Iterable[str | None] | None = None,
    ) -> str | None:
        """Returns the top priority manager configured on the solver.

        `keep_managers` allows for filtering by discarding managers not in that list.
        """
        for manager_id in self.manager_priority:
            # Returns the first manager in the priority list if no filtering needs to
            # be performed.
            if not keep_managers or manager_id in keep_managers:
                return manager_id
        # No single top-priority manager can selected.
        return None

    def reduce_specs(self, specs: Iterable[Specifier]) -> Specifier:
        """Reduce a collection of `Specifier` to its essential, minimal and unique form.

        This method assumes that all provided `specs` are of the same package (like
        `resolve_package_specs()` does).

        The reduction process consist of several steps. At each step, as soon as we
        managed to reduce the constraints to one `Specifier`, we returns it.

        Filtering steps:

        1. We remove all constraints tied to all by the top priority manager if
           provided.
        2. If no manager priority is provided, we discard constraints not tied to a
           manager.
        3. We discard constraints not tied to a version.
        4. We only keep constraints tied to the highest version.

        If we ends up with more than one set of constraints after all this filtering, an
        error is raised to invite the developer to troubleshoot the situation and refine
        this process.
        """
        # Deduplicate specifiers.
        collection = set(specs)

        if len(collection) == 1:
            return collection.pop()

        # If constraints allows for multiple managers, only keep specs matching
        # the highest priority.
        target_manager_ids = {s.manager_id for s in collection}
        if len(target_manager_ids) > 1:
            if self.manager_priority:
                if target_manager_ids.isdisjoint(self.manager_priority):
                    raise EmptyReduction
                top_priority_manager = self.top_priority_manager(target_manager_ids)
                collection = {
                    s for s in collection if s.manager_id == top_priority_manager
                }

            # If no manager priority has been set, discards specs not tied to any
            # manager.
            else:
                collection = {s for s in collection if s.manager_id}

        if len(collection) == 1:
            return collection.pop()

        # Only keep the subset with the higher version.
        max_version = max(s.parsed_version for s in collection)
        collection = {s for s in collection if s.parsed_version == max_version}

        if len(collection) == 1:
            return collection.pop()

        # Multiple specs with equivalent parsed versions but different raw strings
        # (e.g. "99.00" vs "99"). Keep the most precise version: the one with the
        # most tokens (segments). This distinguishes "99.00" (2 tokens) from "99"
        # (1 token) while still rejecting ambiguous pairs like "99.00" vs "0099.00"
        # (both 2 tokens).
        max_tokens = max(len(s.parsed_version.tokens) for s in collection)
        collection = {
            s for s in collection if len(s.parsed_version.tokens) == max_tokens
        }

        if len(collection) == 1:
            return collection.pop()

        # Still too much constraints.
        msg = (
            f"Cannot reduce {collection} any further. More heuristics must be "
            "implemented."
        )
        raise ValueError(msg)

    def resolve_package_specs(self) -> Iterator[tuple[str, Specifier]]:
        """Regroup specs of the pool by package IDs, and solve their constraints.

        Each package ID yields one reduced spec *per distinct target manager*. A
        package therefore produces several specs when the user explicitly names several
        managers for it (`pkg:uv/rich pkg:brew/rich` → one spec each). In contrast, a
        single alias pURL that expands to several managers (`pkg:rpm/ping` →
        `dnf`/`yum`/`zypper`) is a set of *alternatives*, reduced to the
        top-priority one. An alias pURL whose managers are all outside of
        {attr}`manager_priority` yields nothing: {attr}`unserved_specs` collects it.
        """
        self.unserved_specs = []

        def manager_key(spec: Specifier) -> str:
            """Group key tolerating the `None` manager (sorts it first)."""
            return spec.manager_id or ""

        # Collapse alias expansions first: specs sharing a single `raw_spec` that
        # resolved to several managers are alternatives, reduced to the top-priority
        # one. Distinct `raw_spec` strings stay distinct, so each explicitly-listed
        # manager survives as its own target.
        raw_key = attrgetter("raw_spec")
        collapsed: list[Specifier] = []
        for raw_spec, raw_group in groupby(
            sorted(self.spec_pool, key=raw_key),
            key=raw_key,
        ):
            alternatives = tuple(raw_group)
            candidates = sorted({str(s.manager_id) for s in alternatives})
            if len(candidates) > 1:
                try:
                    collapsed.append(self.reduce_specs(alternatives))
                except EmptyReduction:
                    logging.error(
                        f"None of the selected managers handles {raw_spec}, which "
                        f"needs one of: {', '.join(candidates)}. Skip it.",
                    )
                    self.unserved_specs.append(raw_spec)
            else:
                collapsed.extend(alternatives)

        # Regroup by package ID, then by target manager. An explicit manager takes
        # precedence over a manager-less spec for the same package (the latter is
        # dropped), and version constraints are reduced within each target.
        pkg_key = attrgetter("package_id")
        for package_id, package_group in groupby(
            sorted(collapsed, key=pkg_key),
            key=pkg_key,
        ):
            specs = tuple(package_group)
            targets = tuple(s for s in specs if s.manager_id) or specs
            reduced = [
                self.reduce_specs(tuple(manager_group))
                for _manager_id, manager_group in groupby(
                    sorted(targets, key=manager_key),
                    key=manager_key,
                )
            ]

            # Warn when specifiers were dropped or merged, but not for a clean fan-out
            # to several explicit managers, where nothing is lost.
            if len(specs) > len(reduced):
                logging.info(
                    f"{package_id} specifiers reduced from "
                    f"{', '.join(sorted(s.raw_spec for s in specs))} to "
                    f"{', '.join(sorted(str(s) for s in reduced))}",
                )

            for spec in reduced:
                yield package_id, spec

    def resolve_specs_group_by_managers(self) -> dict[str | None, set[Specifier]]:
        """Resolves package specs, and returns them grouped by managers."""
        packages_per_managers: dict[str | None, set[Specifier]] = {}
        for _package_id, spec in self.resolve_package_specs():
            packages_per_managers.setdefault(spec.manager_id, set()).add(spec)
        return packages_per_managers
