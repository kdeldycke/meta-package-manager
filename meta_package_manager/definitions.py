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
"""Declarative package managers: the TOML schema and its class factory.

A `[mpm.overrides.<id>]` configuration section describes a manager as data. This
module owns everything that turns such a description into a live
{class}`~meta_package_manager.manager.PackageManager` subclass:

- the **schema vocabulary**: which manager attributes a section may set, both on a
  shipped manager ({data}`OVERRIDABLE_FIELDS`, {data}`OVERRIDE_OPERATION_KEYS`)
  and on a brand-new definition ({data}`DEFINITION_CLI_FIELDS`, the operations DSL
  constants);
- the **validation and parsing** layer ({func}`parse_manager_definition`), shared
  by `--validate-config` and the runtime registration path so a config that
  survives one survives the other;
- the **class factory** ({func}`build_manager_class`), which synthesizes a
  {class}`ConfigDrivenManager` subclass implementing exactly the operations the
  definition declares;
- the **bundled-definition loader** ({func}`load_bundled_definitions`,
  {func}`build_bundled_managers`, {func}`visible_entries`): mpm ships some
  managers as `*.toml` package data under `meta_package_manager/managers/`, each
  a single `[mpm.overrides.<id>]` section in the exact schema a user would write.

The runtime *policy* around definitions stays in
{mod}`meta_package_manager.config`: where sections may be loaded from, the
trust gate on local files, the override-application pass and the registration
passes wired into the CLI. The split keeps this module dependent on
{mod}`meta_package_manager.manager` and the leaf
{mod}`meta_package_manager.cooldown` and {mod}`meta_package_manager.platforms`
modules only, so the configuration layer can build on it without a circular
import.
"""

from __future__ import annotations

import importlib.resources
import logging
import re
import tomllib
from dataclasses import dataclass
from fnmatch import fnmatch
from functools import cache
from typing import cast

from click_extra import ValidationError
from extra_platforms import ALL_GROUP_IDS, ALL_PLATFORMS, traits_from_ids

from .capabilities import METHOD_OPERATIONS, Operations, implements_method
from .cooldown import CooldownPolicy, parse_period, parse_policy_token
from .manager import JSON_FIELD_SELECTOR_REGEX, MetaPackageManager, PackageManager
from .platforms import DISTRIBUTION_FOLDERS

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping
    from datetime import timedelta
    from importlib.resources.abc import Traversable
    from pathlib import Path
    from typing import Any, Final, TypeVar

    from .package import Package

    EntryT = TypeVar("EntryT", bound=Traversable)


OVERRIDES_SECTION: Final[str] = "overrides"
"""Key of the `[mpm]` sub-table holding the per-manager sections.

A `[mpm.overrides.<id>]` block a user writes and a bundled definition file open on
the same key, the two being one schema. It is named here because four readers have
to agree on it: the configuration loader, its validator, the `config-template`
writer and the documentation generators.

It must not name a subcommand. {class}`~meta_package_manager.config.MpmConfig`
declares the sub-tree opaque, so {mod}`click_extra` hands the whole of it to mpm's
own validator, and a subcommand sharing the key loses its configuration surface.
"""


def _to_str(value: Any) -> str:
    """Validate that the value is a string."""
    if not isinstance(value, str):
        raise TypeError(f"expected a string, got {type(value).__name__}: {value!r}")
    return value


def _to_bool(value: Any) -> bool:
    """Validate that the value is a boolean."""
    if not isinstance(value, bool):
        raise TypeError(f"expected a boolean, got {type(value).__name__}: {value!r}")
    return value


def _to_cooldown_policy(value: Any) -> CooldownPolicy:
    """Coerce a `cooldown_policy` override to its enum member.

    Accepts the same keywords as the `--cooldown` option, case-insensitively.
    """
    policy = parse_policy_token(value) if isinstance(value, str) else None
    if policy is None:
        accepted = ", ".join(p.value for p in CooldownPolicy)
        raise TypeError(
            f"expected one of {accepted}; got {type(value).__name__}: {value!r}"
        )
    return policy


def _to_cooldown_window(value: Any) -> timedelta:
    """Coerce a `cooldown` override to the window it spells.

    Accepts the duration grammar of the `period` key of the `[mpm.cooldown]`
    table. Rejects a value that sets no window, like `0`: the
    `cooldown_policy = "off"` override is the one that exempts a manager from
    the gate.
    """
    if not isinstance(value, str):
        raise TypeError(
            f"expected a duration string, got {type(value).__name__}: {value!r}"
        )
    try:
        window = parse_period(value)
    except ValueError as ex:
        raise TypeError(str(ex)) from ex
    if window is None:
        raise TypeError(
            f"{value!r} sets no window. To exempt this manager from the cooldown, "
            'set cooldown_policy = "off" instead.'
        )
    return window


def _to_int(value: Any) -> int:
    """Validate that the value is an integer.

    Rejects `bool` because {class}`bool` is a subclass of {class}`int`
    in Python, but configuration intent is unambiguous: a boolean is never an
    acceptable integer.
    """
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError(f"expected an integer, got {type(value).__name__}: {value!r}")
    return value


def _to_str_tuple(value: Any) -> tuple[str, ...]:
    """Validate that the value is a list/tuple of strings, return a tuple."""
    if not isinstance(value, (list, tuple)):
        raise TypeError(
            f"expected a list of strings, got {type(value).__name__}: {value!r}"
        )
    items: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise TypeError(
                f"expected all entries to be strings, "
                f"got {type(item).__name__}: {item!r}"
            )
        items.append(item)
    return tuple(items)


DISTRIBUTION_PLACEHOLDER: Final[str] = "{distribution}"
"""Entry of `fixed_package_folders` that stands for the folders of a distribution.

It expands to the
{data}`~meta_package_manager.platforms.DISTRIBUTION_FOLDERS`, which a definition
then never repeats.
"""


def _to_package_folders(value: Any) -> tuple[str, ...]:
    """Validate the value as a list of absolute folders, and expand the placeholder.

    Each entry is an absolute POSIX path, or the {data}`DISTRIBUTION_PLACEHOLDER`.
    A relative path would nest with no folder, so it would schedule nothing: reject
    it here, at parse time, where the error can name it.
    """
    folders: list[str] = []
    for entry in _to_str_tuple(value):
        if entry == DISTRIBUTION_PLACEHOLDER:
            folders.extend(DISTRIBUTION_FOLDERS)
        elif entry.startswith("/"):
            folders.append(entry)
        else:
            raise TypeError(
                f"expected an absolute folder or {DISTRIBUTION_PLACEHOLDER}, "
                f"got {entry!r}"
            )
    return tuple(folders)


def _to_str_dict(value: Any) -> dict[str, str]:
    """Validate that the value is a mapping of strings to strings."""
    if not isinstance(value, dict):
        raise TypeError(
            f"expected a table of string-to-string, "
            f"got {type(value).__name__}: {value!r}"
        )
    for k, v in value.items():
        if not isinstance(k, str) or not isinstance(v, str):
            raise TypeError(
                f"expected a table of string-to-string entries, got {k!r} = {v!r}"
            )
    return dict(value)


def _to_operation_notes(value: Any) -> dict[str, str]:
    """Validate the value as a table of operation names to one-line hints.

    The renderer of the manager pages' *Operations* table looks each key up by
    {class}`~meta_package_manager.capabilities.Operations` member name, so a
    key outside that vocabulary would never reach a page: reject it here, at
    parse time, where the error can name the offending key.
    """
    notes = _to_str_dict(value)
    valid = {op.name for op in Operations}
    for key in notes:
        if key not in valid:
            raise TypeError(
                f"unknown operation {key!r} in operation_notes. "
                f"Allowed: {', '.join(sorted(valid))}."
            )
    return notes


def _to_operation_set(value: Any) -> frozenset[str]:
    """Validate the value as a list of operation names, and freeze it.

    A name outside the
    {class}`~meta_package_manager.capabilities.Operations` vocabulary would
    never match an operation in flight: reject it here, at parse time, where
    the error can name it.
    """
    names = _to_str_tuple(value)
    valid = {op.name for op in Operations}
    for name in names:
        if name not in valid:
            raise TypeError(
                f"unknown operation {name!r}. Allowed: {', '.join(sorted(valid))}."
            )
    return frozenset(names)


def _convert(path: str, converter: Callable[[Any], Any], value: Any) -> Any:
    """Run a converter on a section value, reporting a type error at `path`.

    The converters above raise {exc}`TypeError`; the configuration layer wants a
    {class}`click_extra.ValidationError` naming the key that failed, so every
    parse site goes through here.
    """
    try:
        return converter(value)
    except TypeError as ex:
        raise ValidationError(path, str(ex), code="invalid_type") from ex


OVERRIDABLE_FIELDS: Final[Mapping[str, Callable[[Any], Any]]] = {
    "cli_names": _to_str_tuple,
    "cli_search_path": _to_str_tuple,
    "cooldown": _to_cooldown_window,
    "cooldown_policy": _to_cooldown_policy,
    "dry_run": _to_bool,
    "extra_env": _to_str_dict,
    "plan": _to_bool,
    "post_args": _to_str_tuple,
    "pre_args": _to_str_tuple,
    "pre_cmds": _to_str_tuple,
    "requirement": _to_str,
    "stop_on_error": _to_bool,
    "sudo": _to_bool,
    "timeout": _to_int,
    "unmaintained": _to_bool,
    "version_cli_options": _to_str_tuple,
    "version_regexes": _to_str_tuple,
}
"""Per-manager attributes a user is allowed to override from the `[mpm.overrides.<id>]`
configuration section.

Each entry maps a {class}`meta_package_manager.manager.PackageManager` attribute name
to a converter that validates the raw TOML value and returns the value as the
attribute's expected runtime type. Lists are coerced into tuples to match the
attributes' tuple types.

```{note}
`id`, `name`, `platforms`, `homepage_url` and `virtual` are
intentionally excluded: they are identity, lookup or platform-classification
attributes that the pool's registration relies on. Phase 1 of TOML-driven
configuration only exposes attributes whose runtime override is safe.
```
"""


VALID_PLATFORM_TOKENS: Final[frozenset[str]] = frozenset(
    {platform.id for platform in ALL_PLATFORMS} | set(ALL_GROUP_IDS),
)
"""Platform and group IDs accepted in a definition's `platforms` list.

Union of every {class}`extra_platforms.Platform` ID and every group ID, so both a
specific platform (`ubuntu`) and a group (`linux`, `all_platforms`) resolve.
"""


DEFINITION_CLI_FIELDS: Final[Mapping[str, Callable[[Any], Any]]] = {
    **{
        name: OVERRIDABLE_FIELDS[name]
        for name in (
            "cli_names",
            "cli_search_path",
            "extra_env",
            "post_args",
            "pre_args",
            "pre_cmds",
            "requirement",
            "timeout",
            "unmaintained",
            "version_cli_options",
            "version_regexes",
        )
    },
    # Definition-only fields, with no OVERRIDABLE_FIELDS counterpart: a built-in
    # manager's escalation policies, version probe and Brewfile mapping are reviewed
    # code, while a definition declares them as data.
    "brewfile_entry_type": _to_str,
    "brewfile_skip_warning": _to_str,
    "default_sudo": _to_bool,
    "fixed_package_folders": _to_package_folders,
    "internal_sudo": _to_bool,
    "internal_sudo_operations": _to_operation_set,
    "keywords": _to_str_tuple,
    "maintenance_note": _to_str,
    "operation_notes": _to_operation_notes,
    "resets_sudo_timestamp": _to_bool,
    "unmaintained_message": _to_str,
    "version_cli": _to_str,
    "version_from_stderr": _to_bool,
}
"""CLI-execution attributes a definition may set, mostly reusing the override
converters.

The runtime-preference fields (`dry_run`, `plan`, `stop_on_error`) are
excluded: they are command-line/global concerns, not part of a
manager's identity, and resolve through the usual option precedence. `unmaintained`
is reused from the override converters so a TOML-defined manager can flag its own
upstream as abandoned (see `docs/cooldown.md` for the affected managers).

Thirteen fields are definition-only:

- `brewfile_entry_type` maps the manager onto a Homebrew Bundle DSL entry so its
  installed packages join `mpm dump --brewfile` exports (see
  {attr}`~meta_package_manager.manager.PackageManager.brewfile_entry_type`).
- `brewfile_skip_warning` is the message emitted when the manager's packages are
  deliberately left out of such an export (see
  {attr}`~meta_package_manager.manager.PackageManager.brewfile_skip_warning`).
- `default_sudo` is the manager's built-in escalation policy (see
  {attr}`~meta_package_manager.execution.CLIExecutor.default_sudo`). Operations
  marked `sudo = true` escalate by default. The global `--sudo`/`--no-sudo` flag
  wins over it, and so does a `sudo` override of a bundled definition. A
  definition from the user's configuration rejects a `sudo` key.
- `fixed_package_folders` names the folders that hold the manager's packages,
  where they are the same on every host (see
  {attr}`~meta_package_manager.manager.PackageManager.fixed_package_folders`).
  Each entry is an absolute folder, or {data}`DISTRIBUTION_PLACEHOLDER` for the
  folders of a distribution.
- `internal_sudo` marks a manager whose CLI invokes `sudo` itself mid-run (see
  {attr}`~meta_package_manager.execution.CLIExecutor.internal_sudo`). mpm never
  wraps its commands in `sudo`; priming instead reuses a warm credential cache
  for these internal escalations. See `docs/sudo.md`.
- `internal_sudo_operations` lists the operations in which such a manager may
  run its own `sudo` (see
  {attr}`~meta_package_manager.execution.CLIExecutor.internal_sudo_operations`):
  every mutating one by default.
- `keywords` lists the well-known names of the manager that its ID does not
  already carry (see
  {attr}`~meta_package_manager.manager.PackageManager.keywords`). They join the
  PyPI keywords of the project and the content rules of the issue labeller.
- `maintenance_note` renders a ``{note}`` admonition atop the manager's page for a
  still-maintained upstream under watch (see
  {attr}`~meta_package_manager.manager.PackageManager.maintenance_note`).
- `operation_notes` fills the *Notes* column of the manager page's *Operations*
  table with one-sentence hints (see
  {attr}`~meta_package_manager.manager.PackageManager.operation_notes`): why an
  operation is missing, or what makes a declared one partial.
- `resets_sudo_timestamp` marks an internal escalator whose CLI drops the cached
  `sudo` credentials itself (see
  {attr}`~meta_package_manager.execution.CLIExecutor.resets_sudo_timestamp`), so
  a warm cache never spares its prompt.
- `unmaintained_message` documents an abandoned upstream, rendering a ``{warning}``
  admonition and the `⚠️` table markers (see
  {attr}`~meta_package_manager.manager.PackageManager.unmaintained_message`).
- `version_cli` names an alternate binary for the version probe (see
  {attr}`~meta_package_manager.execution.CLIExecutor.version_cli`), for suites
  whose own binaries expose no version flag (OpenBSD's `pkg_add`).
- `version_from_stderr` makes the version probe search `<stderr>` too (see
  {attr}`~meta_package_manager.execution.CLIExecutor.version_from_stderr`), for
  tools printing their version there and nothing on `<stdout>`.
"""


DEFINITION_LINK_FIELDS: Final[tuple[str, ...]] = (
    "homepage_url",
    "documentation_url",
    "repository_url",
    "wikipedia_url",
    "logo",
)
"""Optional documentation-only strings of a definition, `None` when absent.

Each names the {class}`~meta_package_manager.manager.PackageManager` attribute it
lands on, and the {class}`ManagerDefinition` field of the same name.
"""


DEFINITION_IDENTITY_FIELDS: Final[frozenset[str]] = frozenset(
    {"name", "platforms", "operations", *DEFINITION_LINK_FIELDS},
)
"""Top-level keys of a definition section that are not CLI-execution fields."""


QUERY_OPERATIONS: Final[frozenset[str]] = frozenset(
    {"installed", "outdated", "orphans", "search"},
)
"""Operations that parse the command's stdout into packages."""


COMMAND_OPERATIONS: Final[frozenset[str]] = frozenset(
    {
        "install",
        "mark_explicit",
        "remove",
        "remove_orphan",
        "sync",
        "cleanup_orphan",
        "cleanup_cache",
        "cleanup_repair",
        "doctor",
        "upgrade_one",
        "upgrade_all",
    },
)
"""Operations that only run a command and produce no inventory to parse.

`cleanup` itself is deliberately absent: it is not an operation a manager
defines anymore, but the fixed composition of the declared cleanup categories
(see {meth}`meta_package_manager.manager.PackageManager.cleanup`). A
definition declaring it is rejected with a targeted error.
"""


ALL_DEFINITION_OPERATIONS: Final[frozenset[str]] = QUERY_OPERATIONS | COMMAND_OPERATIONS
"""Every operation name a definition may declare."""


RECOGNIZED_PARSE_FIELDS: Final[frozenset[str]] = frozenset(
    {"package_id", "installed_version", "latest_version", "name"},
)
"""Named regex groups / JSON field keys a query parser may map to a package.

`name` is the bare name of a package whose ID carries a namespace, like the
`gzip` of `app-arch/gzip`: an exact query matches either one.
"""


REQUIRED_PARSE_FIELDS: Final[Mapping[str, frozenset[str]]] = {
    "installed": frozenset({"package_id"}),
    "outdated": frozenset({"package_id", "latest_version"}),
    "orphans": frozenset({"package_id"}),
    "search": frozenset({"package_id"}),
}
"""Parse fields each query operation must extract to be useful.

`installed` needs only the package ID: some tools genuinely track no per-package
version (Clear Linux bundles under `swupd`, Cygwin listings under `apt-cyg`), and
mpm's package model treats the installed version as optional everywhere. `outdated`
without a `latest_version` would report nothing actionable, so there the version
capture stays mandatory.
"""


OPERATION_ARG_PLACEHOLDER: Final[Mapping[str, str]] = {
    "install": "package_id",
    "mark_explicit": "package_id",
    "remove": "package_id",
    "remove_orphan": "package_id",
    "upgrade_one": "package_id",
}
"""Placeholder each operation's `args` must reference, so a value is actually passed
to the CLI (a `remove` with no ``{package_id}`` would target nothing).

`search` is deliberately absent: its ``{query}`` placeholder is optional. A tool
with no real search command can still declare the operation by listing its whole
catalog (`opkg list`, `swupd bundle-list --all`) and letting
{meth}`meta_package_manager.manager.PackageManager.refiltered_search` narrow the
results, mirroring the search-from-scratch augmentation some built-in managers use.
"""


SEARCH_REFINEMENT_KEYS: Final[frozenset[str]] = frozenset(
    {"exact_args", "extended_args", "id_name_only_args"},
)
"""Optional per-refinement argument templates of the `search` operation.

Each key holds the CLI arguments spliced into the `args` template — at the
position of the matching ``{exact_args}``-style marker — when the refinement is
active: `exact_args` for an `--exact` search, `extended_args` for an
`--extended` one, and `id_name_only_args` for the default ID/name-restricted
mode (mpm's `--id-name-only`, for tools like Chocolatey whose *unrestricted*
search is the default and take a flag to narrow it). An inactive refinement
expands its marker to nothing.

Declaring a key advertises native support for the matching mpm flag
(`exact_args` sets the `search` method's `exact_support` introspection
attribute, either of the other two sets `extended_support`), which feeds the
augmentations documentation.
{meth}`meta_package_manager.manager.PackageManager.refiltered_search` still
refines the results client-side either way, exactly as for the built-in managers.
"""


ALLOWED_ARG_PLACEHOLDERS: Final[Mapping[str, frozenset[str]]] = {
    "install": frozenset({"package_id"}),
    "mark_explicit": frozenset({"package_id"}),
    "remove": frozenset({"package_id"}),
    "remove_orphan": frozenset({"package_id"}),
    "search": frozenset({"query"}) | SEARCH_REFINEMENT_KEYS,
    "upgrade_one": frozenset({"package_id"}),
}
"""Placeholders each operation's `args` may reference.

Operations absent from this mapping take no placeholder at all. Any ``{token}``
outside the operation's set is rejected at parse time: a typoed ``{qeury}`` would
otherwise reach the CLI as a literal argument and fail in silent, tool-specific ways.
"""


ARG_PLACEHOLDER_REGEX: Final = re.compile(r"\{([a-z_]+)\}")
"""Match ``{placeholder}`` tokens in an operation's args, for validation."""


# The JSON selector syntax is owned by the shared parse engine (see
# JSON_FIELD_SELECTOR_REGEX in meta_package_manager.manager): the validation
# below and the synthesized queries both lean on it.


QUERY_OPERATION_KEYS: Final[frozenset[str]] = frozenset(
    {"args", "cli", "regex", "format", "fields", "list_path", "sudo"},
)
"""Keys allowed in a query operation's table.

`cli` is the same alternate-binary hook as on command operations. `sudo = true`
marks the query as privileged, for the rare tool that gates even its read-only
listings behind root (`deb-get`'s upgradable check); escalation then follows the
usual per-manager policy.
"""


SEARCH_OPERATION_KEYS: Final[frozenset[str]] = (
    QUERY_OPERATION_KEYS | SEARCH_REFINEMENT_KEYS
)
"""Keys allowed in the `search` operation's table: a query operation plus the
per-refinement argument templates of {data}`SEARCH_REFINEMENT_KEYS`."""


COMMAND_OPERATION_KEYS: Final[frozenset[str]] = frozenset({"args", "cli", "sudo"})
"""Keys allowed in a command operation's table.

`cli` names an alternate binary for this operation, resolved on the search path
at call time: it lets one definition span sibling binaries (`urpmq` querying
while `urpmi` installs). `sudo = true` marks the operation as privileged,
mirroring the `sudo=True` flag built-in managers pass to `run_cli`: escalation
then follows the per-manager policy (the definition's `default_sudo`, overridden
by the user's `--sudo`/`--no-sudo`).
"""


OVERRIDE_OPERATION_KEYS: Final[frozenset[str]] = frozenset({"extra_args"})
"""Keys allowed in an operation's table of an override, on a shipped manager.

The operations of a shipped manager are code or a bundled definition, so an
override cannot redefine one: no `args`, no parser. `extra_args` adds arguments
to the commands of the operation (see
{attr}`~meta_package_manager.execution.CLIExecutor.operation_extra_args`).
"""


@dataclass(frozen=True)
class OperationSpec:
    """Declarative specification of one operation of a config-defined manager."""

    args: tuple[str, ...]
    """CLI arguments appended after the resolved binary, before
    {attr}`~meta_package_manager.execution.CLIExecutor.post_args`.

    May embed the ``{package_id}`` and ``{query}`` placeholders, substituted at call
    time. ``{version}`` is intentionally unsupported: config-defined managers do not
    pin versions (see `_make_install`).
    """

    cli: str | None = None
    """Alternate binary name for this operation, or `None` for the manager's main
    {attr}`~meta_package_manager.execution.CLIExecutor.cli_path`.

    Resolved with {meth}`~meta_package_manager.execution.CLIExecutor.which` at
    call time, so one definition can span sibling binaries (`urpmi`/`urpme`/
    `urpmq`, `cast`/`dispel`/`gaze`). The operation fails with
    {exc}`FileNotFoundError` when the binary is missing rather than silently
    falling back to the main CLI.
    """

    sudo: bool = False
    """Mark the operation as privileged, mirroring the `sudo=True` flag built-in
    managers pass to {meth}`~meta_package_manager.execution.CLIExecutor.run_cli`.

    Escalation still follows the per-manager policy: the definition's
    `default_sudo`, overridden by the user's `--sudo`/`--no-sudo`. Command
    operations are the usual bearers; a query may also set it, for the rare tool
    that gates its read-only listings behind root (`deb-get`).
    """

    exact_args: tuple[str, ...] | None = None
    """Arguments spliced at the ``{exact_args}`` marker of a `search`'s `args`
    when an exact match is requested, or `None` when the tool has no native
    exact mode. See {data}`SEARCH_REFINEMENT_KEYS`."""

    extended_args: tuple[str, ...] | None = None
    """Arguments spliced at the ``{extended_args}`` marker of a `search`'s
    `args` when the extended (description-reaching) mode is requested, or
    `None` when the tool has no native switch for it. See
    {data}`SEARCH_REFINEMENT_KEYS`."""

    id_name_only_args: tuple[str, ...] | None = None
    """Arguments spliced at the ``{id_name_only_args}`` marker of a `search`'s
    `args` when the default ID/name-restricted mode is requested, for tools
    whose unrestricted search is the default (Chocolatey's `--by-id-only`), or
    `None`. See {data}`SEARCH_REFINEMENT_KEYS`."""

    parse_mode: str = "none"
    """How to turn the command's stdout into packages: `"regex"` (per-line named
    groups), `"json"` (structured extraction), or `"none"` for command-only
    operations that produce no inventory (install, remove, sync, ...)."""

    regex: str | None = None
    """Regular expression matched against each stdout line in `"regex"` mode.

    Its named groups are those of {data}`RECOGNIZED_PARSE_FIELDS`, and
    {data}`REQUIRED_PARSE_FIELDS` names the ones each query needs. Compiled with
    {data}`re.MULTILINE`.
    """

    list_path: str | None = None
    """Dotted path to the package array inside the JSON document in `"json"` mode.

    `None` or empty means the document is itself the array.
    """

    fields: dict[str, str] | None = None
    """Mapping of package fields to their JSON selectors, in `"json"` mode.

    The fields are those of {data}`RECOGNIZED_PARSE_FIELDS`, and
    {data}`REQUIRED_PARSE_FIELDS` names the ones each query needs.

    A selector is a key name with an optional `[N]` list index (`versions[0]`); see
    {data}`~meta_package_manager.manager.JSON_FIELD_SELECTOR_REGEX`.
    """


@dataclass(frozen=True)
class ManagerDefinition:
    """A brand-new package manager declared from a `[mpm.overrides.<id>]` section.

    Produced by {func}`parse_manager_definition` after validation, consumed by
    {func}`build_manager_class`.
    """

    manager_id: str
    """Manager ID, taken from the configuration section name."""

    name: str
    """Human-readable manager name."""

    platforms: tuple[str, ...]
    """Platform and group ID strings, resolved to
    {class}`extra_platforms.Platform` members at build time."""

    homepage_url: str | None
    """Project home page, for documentation reference only."""

    documentation_url: str | None
    """Entry point of the project's own documentation, for documentation
    reference only."""

    repository_url: str | None
    """Repository holding the project's code, for documentation reference only."""

    wikipedia_url: str | None
    """English Wikipedia article about the project, for documentation reference
    only."""

    logo: str | None
    """Slug of the brand mark vendored under `docs/assets/managers/`, or `None`."""

    cli_fields: dict[str, object]
    """Overridable CLI-execution attributes (`cli_names`, `requirement`,
    `version_regexes`, ...), pre-coerced to their runtime types."""

    operations: dict[str, OperationSpec]
    """Declared operations keyed by name (`installed`, `install`, ...)."""


class ConfigDrivenManager(PackageManager):
    """Base class for managers synthesized from configuration.

    Carries no operation methods on purpose: only the dynamically-created subclass
    returned by {func}`build_manager_class` defines the operations the user actually
    declared, so {func}`meta_package_manager.capabilities.implements` reports an
    accurate capability set. Defining an operation here would make *every*
    config-defined manager falsely advertise it.

    Exists mainly as a marker (`isinstance(manager, ConfigDrivenManager)`
    distinguishes user-defined managers from built-ins) and as a shared home for any
    future config-driven behavior.
    """

    definition_source: str | None = None
    """Repo-relative path to the bundled TOML file this manager was defined in.

    Set by {func}`build_bundled_managers` for the managers mpm ships as package
    data; stays `None` for a manager defined in a user's own configuration file.
    The documentation generator links a bundled manager's benchmark entry to this
    file, a config-defined manager having no Python source line to point at.
    """


def parse_manager_definition(
    manager_id: str,
    section: Any,
) -> ManagerDefinition:
    """Validate and parse one `[mpm.overrides.<id>]` definition section.

    Returns a {class}`ManagerDefinition` ready for {func}`build_manager_class`.
    Raises {class}`click_extra.ValidationError` (path relative to the
    `[mpm.overrides]` root) on any problem, so the same function backs both
    `--validate-config` and the runtime registration path.
    """
    if not isinstance(section, dict):
        raise ValidationError(
            manager_id,
            f"expected a table, got {type(section).__name__}",
            code="invalid_type",
        )
    if not re.fullmatch(r"[a-z][a-z0-9-]*", manager_id):
        raise ValidationError(
            manager_id,
            f"invalid manager ID {manager_id!r}: use lowercase letters, digits and "
            "dashes (e.g. 'my-tool').",
            code="invalid_id",
        )
    for required in ("platforms", "operations"):
        if required not in section:
            raise ValidationError(
                f"{manager_id}.{required}",
                f"a config-defined manager must declare {required!r}.",
                code="missing_field",
            )

    platforms = _convert(f"{manager_id}.platforms", _to_str_tuple, section["platforms"])
    if not platforms:
        raise ValidationError(
            f"{manager_id}.platforms",
            "must list at least one platform or group.",
            code="invalid_value",
        )
    for token in platforms:
        if token.lower() not in VALID_PLATFORM_TOKENS:
            raise ValidationError(
                f"{manager_id}.platforms",
                f"unknown platform or group {token!r}.",
                code="unknown_platform",
            )

    name = manager_id
    if "name" in section:
        name = _convert(f"{manager_id}.name", _to_str, section["name"])
    links = {
        field: _convert(f"{manager_id}.{field}", _to_str, section[field])
        if field in section
        else None
        for field in DEFINITION_LINK_FIELDS
    }

    cli_fields: dict[str, Any] = {}
    for key, value in section.items():
        if key in DEFINITION_IDENTITY_FIELDS:
            continue
        converter = DEFINITION_CLI_FIELDS.get(key)
        if converter is None:
            allowed = sorted(set(DEFINITION_CLI_FIELDS) | DEFINITION_IDENTITY_FIELDS)
            raise ValidationError(
                f"{manager_id}.{key}",
                f"unknown field. Allowed: {', '.join(allowed)}.",
                code="unknown_field",
            )
        cli_fields[key] = _convert(f"{manager_id}.{key}", converter, value)

    return ManagerDefinition(
        manager_id=manager_id,
        name=name,
        platforms=platforms,
        cli_fields=cli_fields,
        operations=_parse_operations(manager_id, section["operations"]),
        **links,
    )


def _parse_operations(
    manager_id: str,
    raw: Any,
) -> dict[str, OperationSpec]:
    """Validate and parse the `[mpm.overrides.<id>.operations]` sub-table."""
    if not isinstance(raw, dict) or not raw:
        raise ValidationError(
            f"{manager_id}.operations",
            "must be a non-empty table of operations.",
            code="invalid_type",
        )
    operations: dict[str, OperationSpec] = {}
    for op_name, op_section in raw.items():
        if op_name == "cleanup":
            raise ValidationError(
                f"{manager_id}.operations.cleanup",
                "the cleanup operation was split into categories: declare "
                "cleanup_orphan, cleanup_cache and/or cleanup_repair instead.",
                code="unknown_operation",
            )
        if op_name not in ALL_DEFINITION_OPERATIONS:
            raise ValidationError(
                f"{manager_id}.operations.{op_name}",
                f"unknown operation. Allowed: "
                f"{', '.join(sorted(ALL_DEFINITION_OPERATIONS))}.",
                code="unknown_operation",
            )
        operations[op_name] = _parse_operation_spec(manager_id, op_name, op_section)
    return operations


def _parse_operation_spec(
    manager_id: str,
    op_name: str,
    raw: Any,
) -> OperationSpec:
    """Validate and parse one operation table into an {class}`OperationSpec`."""
    path = f"{manager_id}.operations.{op_name}"
    if not isinstance(raw, dict):
        raise ValidationError(
            path, f"expected a table, got {type(raw).__name__}", code="invalid_type"
        )

    is_query = op_name in QUERY_OPERATIONS
    if op_name == "search":
        allowed_keys = SEARCH_OPERATION_KEYS
    elif is_query:
        allowed_keys = QUERY_OPERATION_KEYS
    else:
        allowed_keys = COMMAND_OPERATION_KEYS
    for key in raw:
        if key not in allowed_keys:
            raise ValidationError(
                f"{path}.{key}",
                f"unknown key. Allowed: {', '.join(sorted(allowed_keys))}.",
                code="unknown_field",
            )

    if "args" not in raw:
        raise ValidationError(f"{path}.args", "required.", code="missing_field")
    args = _convert(f"{path}.args", _to_str_tuple, raw["args"])
    if not args:
        raise ValidationError(
            f"{path}.args", "must be a non-empty list.", code="invalid_value"
        )

    found_placeholders = {
        token for arg in args for token in ARG_PLACEHOLDER_REGEX.findall(arg)
    }
    allowed_placeholders = ALLOWED_ARG_PLACEHOLDERS.get(op_name, frozenset())
    unknown_placeholders = found_placeholders - allowed_placeholders
    if unknown_placeholders:
        listing = ", ".join("{" + p + "}" for p in sorted(unknown_placeholders))
        if allowed_placeholders:
            hint = "Allowed: " + ", ".join(
                "{" + p + "}" for p in sorted(allowed_placeholders)
            )
        else:
            hint = f"{op_name} args take no placeholder"
        raise ValidationError(
            f"{path}.args",
            f"unknown placeholder(s): {listing}. {hint}.",
            code="invalid_value",
        )
    placeholder = OPERATION_ARG_PLACEHOLDER.get(op_name)
    if placeholder and placeholder not in found_placeholders:
        raise ValidationError(
            f"{path}.args",
            f"{op_name} args must reference the {{{placeholder}}} placeholder.",
            code="invalid_value",
        )

    cli = None
    if "cli" in raw:
        cli = _convert(f"{path}.cli", _to_str, raw["cli"])
        if not cli:
            raise ValidationError(
                f"{path}.cli", "must be a non-empty string.", code="invalid_value"
            )

    sudo = False
    if "sudo" in raw:
        sudo = _convert(f"{path}.sudo", _to_bool, raw["sudo"])

    common = _parse_search_refinements(path, args, raw, found_placeholders)
    common.update(cli=cli, sudo=sudo)

    if is_query:
        return _parse_query_spec(path, op_name, args, raw, common)

    return OperationSpec(args=args, **common)


def _parse_search_refinements(
    path: str,
    args: tuple[str, ...],
    raw: dict[str, Any],
    found_placeholders: set[str],
) -> dict[str, Any]:
    """Validate and parse the per-refinement argument templates of a `search`.

    Returns the {data}`SEARCH_REFINEMENT_KEYS` entries of the
    {class}`OperationSpec` constructor. Only `search` can carry them (the
    key filter upstream rejects them elsewhere), so for every other operation
    this collapses to three `None` values. Each declared refinement must pair
    with its ``{marker}`` in `args` — a marker with no argument list would
    leak into the CLI as a literal token, a list with no marker would never
    render — and the marker must stand as a whole argument, since a list cannot
    expand inside a larger string.
    """
    refinements: dict[str, Any] = {}
    for refinement in sorted(SEARCH_REFINEMENT_KEYS):
        marker = "{" + refinement + "}"
        for arg in args:
            if marker in arg and arg != marker:
                raise ValidationError(
                    f"{path}.args",
                    f"{marker} must be a standalone argument, not embedded in {arg!r}.",
                    code="invalid_value",
                )
        if refinement not in raw:
            refinements[refinement] = None
            if refinement in found_placeholders:
                raise ValidationError(
                    f"{path}.args",
                    f"references {marker} but declares no {refinement!r} list.",
                    code="invalid_value",
                )
            continue
        values = _convert(f"{path}.{refinement}", _to_str_tuple, raw[refinement])
        for value in values:
            if ARG_PLACEHOLDER_REGEX.search(value):
                raise ValidationError(
                    f"{path}.{refinement}",
                    f"{value!r} may not carry a placeholder.",
                    code="invalid_value",
                )
        if refinement not in found_placeholders:
            raise ValidationError(
                f"{path}.args",
                f"declares {refinement!r} but the args have no {marker} marker.",
                code="invalid_value",
            )
        refinements[refinement] = values
    return refinements


def _parse_query_spec(
    path: str,
    op_name: str,
    args: tuple[str, ...],
    raw: dict[str, Any],
    common: dict[str, Any],
) -> OperationSpec:
    """Validate the parser half of a query operation (`regex` or JSON `fields`).

    `common` carries the constructor entries already validated upstream (the
    alternate `cli`, the `sudo` marker, the search refinements).
    """
    has_regex = "regex" in raw
    has_json = raw.get("format") == "json" or "fields" in raw
    if has_regex and has_json:
        raise ValidationError(
            path, "use either 'regex' or JSON 'fields', not both.", code="invalid_value"
        )
    if not has_regex and not has_json:
        raise ValidationError(
            path,
            "a query operation needs a 'regex' or a JSON 'fields' parser.",
            code="missing_field",
        )
    required = REQUIRED_PARSE_FIELDS[op_name]

    if has_regex:
        regex = _convert(f"{path}.regex", _to_str, raw["regex"])
        try:
            compiled = re.compile(regex)
        except re.error as ex:
            raise ValidationError(
                f"{path}.regex",
                f"invalid regular expression: {ex}.",
                code="invalid_value",
            ) from ex
        _check_parse_fields(f"{path}.regex", set(compiled.groupindex), required)
        return OperationSpec(args=args, parse_mode="regex", regex=regex, **common)

    if "fields" not in raw:
        raise ValidationError(
            f"{path}.fields",
            "JSON parsing requires a 'fields' mapping.",
            code="missing_field",
        )
    fields = _convert(f"{path}.fields", _to_str_dict, raw["fields"])
    _check_parse_fields(f"{path}.fields", set(fields), required)
    for role, selector in fields.items():
        if not JSON_FIELD_SELECTOR_REGEX.match(selector):
            raise ValidationError(
                f"{path}.fields",
                f"invalid selector {selector!r} for {role}: use a key name with "
                "an optional [N] list index, like 'version' or 'versions[0]'.",
                code="invalid_value",
            )
    list_path = None
    if "list_path" in raw:
        list_path = _convert(f"{path}.list_path", _to_str, raw["list_path"])
    return OperationSpec(
        args=args, parse_mode="json", list_path=list_path, fields=fields, **common
    )


def _check_parse_fields(path: str, present: set[str], required: frozenset[str]) -> None:
    """Reject unrecognized parse fields and require the mandatory ones."""
    unknown = present - RECOGNIZED_PARSE_FIELDS
    if unknown:
        raise ValidationError(
            path,
            f"unrecognized field(s): {', '.join(sorted(unknown))}. "
            f"Allowed: {', '.join(sorted(RECOGNIZED_PARSE_FIELDS))}.",
            code="invalid_value",
        )
    missing = required - present
    if missing:
        raise ValidationError(
            path,
            f"missing required field(s): {', '.join(sorted(missing))}.",
            code="invalid_value",
        )


def buildable_operations(
    manager: PackageManager | type[PackageManager],
) -> tuple[str, ...]:
    """Names of the operations whose commands `manager` builds, sorted.

    An operation qualifies when a class of the manager's own hierarchy defines its
    method (see {data}`OPERATION_FACTORIES`). These are the entries an override's
    `operations` table accepts, and the entries `mpm config-template` prints.
    """
    return tuple(
        sorted(
            op_name
            for op_name, (method_name, _) in OPERATION_FACTORIES.items()
            if implements_method(manager, method_name)
        )
    )


def parse_operation_overrides(
    manager_id: str,
    manager: PackageManager | type[PackageManager],
    raw: Any,
) -> dict[str, tuple[str, ...]]:
    """Validate the `operations` table of an override, and return its `extra_args`.

    Each entry must name an operation whose command `manager` builds: arguments for
    any other operation reach no command. That leaves out an `upgrade_all` that mpm
    runs one package at a time, whose commands are `upgrade_one` commands. An entry
    takes the keys of {data}`OVERRIDE_OPERATION_KEYS` alone.

    :param manager_id: the ID of the section, for the path of an error.
    :param manager: the shipped manager the section overrides.
    :param raw: the value of the `operations` key.
    :return: the `extra_args` of each entry, keyed by operation name.
    :raises click_extra.ValidationError: when an entry is malformed.
    """
    path = f"{manager_id}.operations"
    if not isinstance(raw, dict):
        raise ValidationError(
            path, f"expected a table, got {type(raw).__name__}", code="invalid_type"
        )
    commands = buildable_operations(manager)
    extra_args: dict[str, tuple[str, ...]] = {}
    for op_name, op_section in raw.items():
        op_path = f"{path}.{op_name}"
        if op_name not in commands:
            raise ValidationError(
                op_path,
                f"{manager_id} builds no {op_name} command to add arguments to. "
                f"Allowed: {', '.join(commands)}.",
                code="unknown_operation",
            )
        if not isinstance(op_section, dict):
            raise ValidationError(
                op_path,
                f"expected a table, got {type(op_section).__name__}",
                code="invalid_type",
            )
        for key in op_section:
            if key not in OVERRIDE_OPERATION_KEYS:
                raise ValidationError(
                    f"{op_path}.{key}",
                    "unknown key. Allowed: "
                    f"{', '.join(sorted(OVERRIDE_OPERATION_KEYS))}.",
                    code="unknown_field",
                )
        if "extra_args" in op_section:
            extra_args[op_name] = _convert(
                f"{op_path}.extra_args", _to_str_tuple, op_section["extra_args"]
            )
    return extra_args


def _render_args(args: tuple[str, ...], **substitutions: str) -> list[str]:
    """Substitute ``{token}`` placeholders in each CLI argument.

    Only the explicitly-passed tokens are replaced; an argument with no placeholder
    passes through untouched. Substitution is textual on already-split arguments, never
    a shell expansion, so an injected value stays a single argv element.
    """
    rendered = []
    for arg in args:
        for token, value in substitutions.items():
            arg = arg.replace("{" + token + "}", value)
        rendered.append(arg)
    return rendered


def _parse_spec_output(
    manager: PackageManager,
    output: str,
    spec: OperationSpec,
    compiled: re.Pattern[str] | None,
) -> Iterator[Package]:
    """Parse a query command's `output` through the shared base-class engines.

    Honors {attr}`OperationSpec.parse_mode`: per-line named-group matching
    through {meth}`~meta_package_manager.manager.PackageManager.parse_regex_lines`
    for `"regex"`, selector lookups under {attr}`OperationSpec.list_path`
    through {meth}`~meta_package_manager.manager.PackageManager.parse_json_items`
    for `"json"`. Both are the exact engines the built-in managers use, so a
    declarative query and a hand-written one parse identically.
    """
    if spec.parse_mode == "regex":
        assert compiled is not None
        return manager.parse_regex_lines(compiled, output)
    assert spec.parse_mode == "json" and spec.fields is not None
    return manager.parse_json_items(
        output, list_path=spec.list_path, fields=spec.fields
    )


def _op_cli_path(manager: PackageManager, spec: OperationSpec) -> Path | None:
    """Resolve the operation's alternate binary, or `None` for the main CLI.

    Thin adapter over
    {meth}`~meta_package_manager.execution.CLIExecutor.sibling_cli`, which
    raises on a declared-but-missing binary: falling back to the main CLI would
    run the operation's arguments against the wrong program.
    """
    if not spec.cli:
        return None
    return manager.sibling_cli(spec.cli)


def _make_query_property(
    spec: OperationSpec, compiled: re.Pattern[str] | None
) -> property:
    """Build an `installed`/`outdated` property that runs the CLI and parses it."""

    def query(self: PackageManager) -> Iterator[Package]:
        output = self.run_cli(
            *spec.args,
            override_cli_path=_op_cli_path(self, spec),
            sudo=spec.sudo,
        )
        yield from _parse_spec_output(self, output, spec, compiled)

    return property(query)


def _expand_search_args(
    spec: OperationSpec, query: str, extended: bool, exact: bool
) -> list[str]:
    """Render a `search`'s `args` template for one query.

    Each {data}`SEARCH_REFINEMENT_KEYS` marker expands, in place, to its
    argument list when the matching refinement is active and to nothing
    otherwise (`id_name_only_args` being active when `extended` is *not*
    requested). The ``{query}`` placeholder is substituted last.
    """
    active: dict[str, tuple[str, ...] | None] = {
        "exact_args": spec.exact_args if exact else (),
        "extended_args": spec.extended_args if extended else (),
        "id_name_only_args": spec.id_name_only_args if not extended else (),
    }
    expanded: list[str] = []
    for arg in spec.args:
        token = arg[1:-1] if arg.startswith("{") and arg.endswith("}") else None
        if token in active:
            expanded.extend(active[token] or ())
        else:
            expanded.append(arg)
    return _render_args(tuple(expanded), query=query)


def _make_search(
    spec: OperationSpec, compiled: re.Pattern[str] | None
) -> Callable[..., Iterator[Package]]:
    """Build a `search` method.

    The per-refinement argument templates (see {data}`SEARCH_REFINEMENT_KEYS`)
    render the tool's native exact/extended switches when declared;
    {meth}`~meta_package_manager.manager.PackageManager.refiltered_search`
    refilters the raw results either way, exactly as for the built-in managers.
    """

    def search(
        self: PackageManager, query: str, extended: bool, exact: bool
    ) -> Iterator[Package]:
        output = self.run_cli(
            *_expand_search_args(spec, query, extended, exact),
            override_cli_path=_op_cli_path(self, spec),
            sudo=spec.sudo,
        )
        yield from _parse_spec_output(self, output, spec, compiled)

    # Same introspection surface as the search_capabilities decorator on class
    # managers: a declared refinement template advertises native support, its
    # absence signals reliance on mpm's refiltering.
    search.extended_support = (  # ty: ignore[missing-attribute]
        spec.extended_args is not None or spec.id_name_only_args is not None
    )
    search.exact_support = spec.exact_args is not None  # ty: ignore[missing-attribute]
    return search


def _warn_version_unsupported(version: str | None) -> None:
    """Log the standard warning when a version pin reaches a config-defined manager."""
    if version:
        logging.warning(
            "Configuration-defined managers do not support version pinning. "
            "Letting the package manager choose the version.",
        )


def _make_install(spec: OperationSpec) -> Callable[..., str]:
    """Build an `install` method substituting ``{package_id}`` into the args."""

    def install(
        self: PackageManager, package_id: str, version: str | None = None
    ) -> str:
        _warn_version_unsupported(version)
        return self.run_cli(
            *_render_args(spec.args, package_id=package_id),
            override_cli_path=_op_cli_path(self, spec),
            sudo=spec.sudo,
        )

    return install


def _make_package_command(spec: OperationSpec) -> Callable[..., str]:
    """Build a per-package command method substituting ``{package_id}`` into the args.

    Serves `remove`, `remove_orphan` and `mark_explicit`, whose synthesized
    methods are identical: only the namespace key they land under differs.
    """

    def package_command(self: PackageManager, package_id: str) -> str:
        return self.run_cli(
            *_render_args(spec.args, package_id=package_id),
            override_cli_path=_op_cli_path(self, spec),
            sudo=spec.sudo,
        )

    return package_command


def _make_void(spec: OperationSpec) -> Callable[..., None]:
    """Build a `sync` or `cleanup_*` method that runs the CLI.

    The method discards the output of the CLI.
    """

    def operation(self: PackageManager) -> None:
        self.run_cli(
            *spec.args,
            override_cli_path=_op_cli_path(self, spec),
            sudo=spec.sudo,
        )

    return operation


def _make_upgrade_one_cli(spec: OperationSpec) -> Callable[..., tuple[str, ...]]:
    """Build an `upgrade_one_cli` returning the per-package upgrade command line."""

    def upgrade_one_cli(
        self: PackageManager, package_id: str, version: str | None = None
    ) -> tuple[str, ...]:
        _warn_version_unsupported(version)
        return self.build_cli(
            *_render_args(spec.args, package_id=package_id),
            override_cli_path=_op_cli_path(self, spec),
            sudo=spec.sudo,
        )

    return upgrade_one_cli


def _make_cli_builder(spec: OperationSpec) -> Callable[..., tuple[str, ...]]:
    """Build a no-argument `*_cli` method returning the operation's command line.

    Serves both `doctor_cli` (the read-only diagnostic invocation) and `upgrade_all_cli`
    (the upgrade-everything invocation), whose synthesized methods are identical: only
    the namespace key they land under differs. The base class then drives them through
    its own {meth}`~meta_package_manager.manager.PackageManager.doctor` and
    {meth}`~meta_package_manager.manager.PackageManager.upgrade` orchestrators.
    """

    def cli_builder(self: PackageManager) -> tuple[str, ...]:
        return self.build_cli(
            *spec.args,
            override_cli_path=_op_cli_path(self, spec),
            sudo=spec.sudo,
        )

    return cli_builder


OPERATION_FACTORIES: Final[Mapping[str, tuple[str, Callable[..., object]]]] = {
    "installed": ("installed", _make_query_property),
    "outdated": ("outdated", _make_query_property),
    "orphans": ("orphans", _make_query_property),
    "search": ("search", _make_search),
    "install": ("install", _make_install),
    "mark_explicit": ("mark_explicit", _make_package_command),
    "remove": ("remove", _make_package_command),
    "remove_orphan": ("remove_orphan", _make_package_command),
    "sync": ("sync", _make_void),
    "cleanup_orphan": ("cleanup_orphan", _make_void),
    "cleanup_cache": ("cleanup_cache", _make_void),
    "cleanup_repair": ("cleanup_repair", _make_void),
    "doctor": ("doctor_cli", _make_cli_builder),
    "upgrade_one": ("upgrade_one_cli", _make_upgrade_one_cli),
    "upgrade_all": ("upgrade_all_cli", _make_cli_builder),
}
"""Method each declared operation lands on, and the factory synthesizing it.

Keyed by the operation name of the definition schema
({data}`ALL_DEFINITION_OPERATIONS`), which differs from the method name for
the three that hand a command line to a base-class orchestrator: `doctor`
lands on `doctor_cli`, `upgrade_one` on `upgrade_one_cli` and `upgrade_all` on
`upgrade_all_cli`. The query factories take the compiled regex too, which
{func}`build_manager_class` passes to every factory of a
{data}`QUERY_OPERATIONS` member.
"""


def build_manager_class(definition: ManagerDefinition) -> type[ConfigDrivenManager]:
    """Synthesize a package manager subclass from a validated definition.

    The result is a {class}`~meta_package_manager.manager.PackageManager` subclass.

    Assembles a class namespace from the definition's identity and CLI fields, then
    adds one method (or property) per declared operation. The operations marked
    `sudo = true` make up its
    {attr}`~meta_package_manager.execution.CLIExecutor.privileged_operations`.
    Only the declared operations land in the namespace, so
    {func}`meta_package_manager.capabilities.implements` reflects exactly what the
    user configured. Single- and all-package upgrades map to
    {meth}`~meta_package_manager.manager.PackageManager.upgrade_one_cli` /
    {meth}`~meta_package_manager.manager.PackageManager.upgrade_all_cli` so the
    inherited {meth}`~meta_package_manager.manager.PackageManager.upgrade`
    orchestrator drives them, just like the built-in managers.
    """
    namespace: dict[str, object] = {
        "id": definition.manager_id,
        "name": definition.name,
        "homepage_url": definition.homepage_url,
        "documentation_url": definition.documentation_url,
        "repository_url": definition.repository_url,
        "wikipedia_url": definition.wikipedia_url,
        "logo": definition.logo,
        "platforms": traits_from_ids(*definition.platforms),
        "__module__": __name__,
        "__doc__": (
            f"Package manager {definition.manager_id!r} defined from configuration."
        ),
    }
    namespace.update(definition.cli_fields)

    privileged: set[str] = set()
    for op_name, spec in definition.operations.items():
        method_name, factory = OPERATION_FACTORIES[op_name]
        if op_name in QUERY_OPERATIONS:
            compiled = None
            if spec.parse_mode == "regex":
                assert spec.regex is not None
                compiled = re.compile(spec.regex, re.MULTILINE)
            namespace[method_name] = factory(spec, compiled)
        else:
            namespace[method_name] = factory(spec)
        if spec.sudo:
            privileged.add(METHOD_OPERATIONS[method_name].name)
    namespace["privileged_operations"] = frozenset(privileged)

    class_name = "Config_" + definition.manager_id.replace("-", "_")
    return cast(
        "type[ConfigDrivenManager]",
        MetaPackageManager(class_name, (ConfigDrivenManager,), namespace),
    )


# Bundled manager definitions.
#
# mpm ships many of its managers as data rather than Python classes: a TOML file per
# manager under meta_package_manager/managers/, each a single [mpm.overrides.<id>]
# section in the exact schema a user would write. They are parsed and built through
# the same parse_manager_definition / build_manager_class path as any user
# definition, then loaded into the pool at construction time (ManagerPool.register),
# so they are always available and earn first-class --<id> flags. The trust gate
# guarding user definitions (see meta_package_manager.config) does not apply:
# package data shipped in the wheel is read-only and as trusted as the Python
# modules beside it.
#
# Each bundled file also carries a top-level [samples] table: source-derived output
# fixtures locking the version probe and the declared parsers, the config-defined twin
# of the shell-session samples embedded in class docstrings. The loader below only
# consumes the "mpm" key, so samples never reach the runtime; they feed the hermetic
# test_bundled_version_regex and test_bundled_parsing suites, which list the shipped
# files and derive their parametrizes from them.


BUNDLED_DEFINITIONS_PACKAGE: Final[str] = "meta_package_manager.managers"
"""Import package whose `*.toml` resources hold mpm's bundled manager definitions."""


def visible_entries(entries: Iterable[EntryT], suffix: str) -> list[EntryT]:
    """Keep the `entries` whose name matches `*<suffix>` and is not hidden, by name.

    The match follows the case rule of the platform, as {meth}`pathlib.Path.glob`
    does.

    The bundled definitions and the configuration folder are both listed this
    way, because a hidden file is never one of their files. macOS writes an
    AppleDouble `._<name>` file next to each file that it copies to a volume or
    into an archive that cannot keep extended attributes, and that file holds
    binary metadata. click-extra `10.5.0` also loads no hidden configuration file,
    as its file patterns do not match a leading dot. So the eager configuration
    discovery of {mod}`meta_package_manager.config` picks the file that click-extra
    loads.

    ```{todo}
    Raise the `click-extra` floor to the first release that carries
    [kdeldycke/click-extra@a79022d](https://github.com/kdeldycke/click-extra/commit/a79022d83b01854501a043f52781ab99da5f077d),
    which makes the configuration search skip a file that no format matches or
    that is not UTF-8. Add this changelog bullet in the same change: "[mpm] Fix
    the start of `mpm`, which crashed on an AppleDouble `._*.toml` file next to
    its configuration file."
    ```
    """
    return sorted(
        (
            entry
            for entry in entries
            if not entry.name.startswith(".") and fnmatch(entry.name, f"*{suffix}")
        ),
        key=lambda entry: entry.name,
    )


@cache
def load_bundled_definitions() -> tuple[tuple[ManagerDefinition, str], ...]:
    """Parse every bundled `[mpm.overrides.<id>]` definition shipped as package data.

    Reads each `*.toml` resource of {data}`BUNDLED_DEFINITIONS_PACKAGE` via
    {mod}`importlib.resources` (so it works the same from an unpacked install, a zip
    or a Nuitka onefile), and validates every section with
    {func}`parse_manager_definition`. Returns `(definition, source)` pairs, where
    `source` is the repo-relative path used to link the manager's documentation. Cached
    because the shipped files never change at runtime. {func}`visible_entries` lists
    the files, so a hidden file is not read.

    A malformed bundled file is a packaging bug, but it is logged and skipped rather
    than raised so one bad resource cannot break `mpm` startup for everyone. A file
    is malformed when it cannot be read, is not UTF-8, is not TOML, or defines an
    invalid manager. The hermetic `test_bundled_inventory` and
    `test_bundled_registered` keep the shipped files valid.
    """
    definitions: list[tuple[ManagerDefinition, str]] = []
    resources = importlib.resources.files(BUNDLED_DEFINITIONS_PACKAGE)
    for resource in visible_entries(resources.iterdir(), ".toml"):
        source = f"meta_package_manager/managers/{resource.name}"
        try:
            data = tomllib.loads(resource.read_text(encoding="UTF-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as ex:
            logging.warning(f"Skipping unreadable bundled definition {source}: {ex}")
            continue
        sections = data.get("mpm", {}).get(OVERRIDES_SECTION, {})
        for manager_id, section in sections.items():
            try:
                definitions.append(
                    (parse_manager_definition(manager_id, section), source),
                )
            except ValidationError as ex:
                logging.warning(
                    f"Skipping invalid bundled manager {manager_id!r} in {source}: "
                    f"{ex}",
                )
    return tuple(definitions)


def bundled_manager_ids() -> frozenset[str]:
    """IDs of the managers mpm ships as bundled configuration definitions."""
    return frozenset(
        definition.manager_id for definition, _ in load_bundled_definitions()
    )


def build_bundled_managers() -> list[PackageManager]:
    """Instantiate every bundled definition into a live, pool-ready manager.

    Each {class}`ConfigDrivenManager` subclass records the TOML file it came from
    in {attr}`ConfigDrivenManager.definition_source`, so the documentation
    generator can link to it. Called once by
    {attr}`meta_package_manager.pool.ManagerPool.register`.
    """
    managers: list[PackageManager] = []
    for definition, source in load_bundled_definitions():
        klass = build_manager_class(definition)
        klass.definition_source = source
        managers.append(klass())
    return managers
