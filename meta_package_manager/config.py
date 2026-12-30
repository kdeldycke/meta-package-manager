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

"""Configuration utilities for `mpm`.

Hosts the schema of the `[mpm]` configuration section consumed by
{mod}`click_extra` and the runtime policy around the `[mpm.overrides.<id>]`
sections of the same configuration file: applying attribute overrides to shipped
managers, gating manager definitions on the trust of their source, and registering
them into the pool.

The concerns stay separate across three modules:
{class}`meta_package_manager.pool.ManagerPool` owns the live manager instances
and the per-manager `overridden_fields` tracking dict;
{mod}`meta_package_manager.definitions` owns the declarative schema (which
fields a section may set, how to coerce values) and the class factory; this module
owns the loading policy and mutates the pool through the
{func}`apply_manager_overrides` and {func}`register_config_managers` helpers.
"""

from __future__ import annotations

import logging
import operator
import os
import stat
import sys
import urllib.parse
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any

import tomli_w
from click import get_app_dir
from click_extra import (
    CONFIG_PATH_METADATA_KEY,
    ConfigValidator,
    ValidationError,
    echo,
    read_file,
)
from click_extra import (
    get_current_theme as theme,
)
from click_extra.context import CONF_FULL, CONF_SOURCE
from extra_platforms import is_any_agent

from .cooldown import format_period, parse_cooldown_section
from .definitions import (
    OVERRIDABLE_FIELDS,
    OVERRIDE_OPERATION_KEYS,
    OVERRIDES_SECTION,
    build_manager_class,
    buildable_operations,
    parse_manager_definition,
    parse_operation_overrides,
    visible_entries,
)
from .version import VersionRange

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Final

    import click

    from .definitions import ManagerDefinition
    from .manager import PackageManager
    from .pool import ManagerPool


@dataclass
class MpmConfig:
    """Schema for `mpm` configuration files.

    Defines the recognized options for the `[mpm]` (or `[tool.mpm]`)
    configuration section.  Each field corresponds to a CLI option on the root
    `mpm` group.

    ```{note}
    Dynamic manager selectors (`brew = true`, `pip = false`, etc.),
    click-extra built-in options (`verbosity`, `table_format`) and
    one-shot utility flags (`--bar-plugin-path`, `--xkcd`) are handled
    by the `default_map` pipeline and do not appear here.
    ```

    ```{note}
    Multi-word fields pin their config path through
    `CONFIG_PATH_METADATA_KEY`: mpm's configuration convention is
    underscored keys (matching Click parameter names, the
    `--validate-config` checks and every documented example), while
    click-extra would otherwise kebab-case field names in the rendered
    `click:config` reference.
    ```
    """

    all_managers: bool = field(
        default=False,
        metadata={CONFIG_PATH_METADATA_KEY: "all_managers"},
    )
    """Force evaluation of all managers, including unsupported and unmaintained."""

    stop_on_error: bool = field(
        default=False,
        metadata={CONFIG_PATH_METADATA_KEY: "stop_on_error"},
    )
    """Stop on first manager CLI error instead of continuing."""

    dry_run: bool = field(
        default=False,
        metadata={CONFIG_PATH_METADATA_KEY: "dry_run"},
    )
    """Simulate CLI calls without performing any action."""

    plan: bool = field(
        default=False,
        metadata={CONFIG_PATH_METADATA_KEY: "plan"},
    )
    """Capture the state-changing CLI calls for inspection instead of running them."""

    sudo: bool | None = None
    """Force privileged manager operations with (`True`) or without (`False`)
    `sudo`. Unset by default: system managers escalate, user-level managers do
    not. Overridden per manager by a `sudo` entry in `[mpm.overrides.<id>]`."""

    timeout: int | None = None
    """Maximum duration in seconds for each manager CLI call. When unset, a
    per-operation default applies: `120` for read-only queries (`installed`,
    `outdated`, `search`) and `500` for state-changing operations. A set
    value overrides every operation."""

    jobs: int | str = "auto"
    """Maximum number of managers to run concurrently. Accepts an integer, or the
    keywords `auto` (one fewer than the logical CPU count, the default) and
    `max` (every logical CPU); set `1` to run sequentially."""

    shell_env: bool = field(
        default=False,
        metadata={CONFIG_PATH_METADATA_KEY: "shell_env"},
    )
    """Adopt the environment of the user's login shell before probing managers,
    for a run started outside a terminal: a menu bar plugin, a desktop
    extension, a scheduled job. See {mod}`meta_package_manager.shell_env`."""

    cooldown: dict[str, Any] = field(default_factory=dict)
    """Release-age cooldown gate: `period` is the minimum age a package version
    must reach before it can be installed or upgraded, `policy` the posture for
    managers that cannot enforce it (`enforce` skips them, `best-effort` runs
    them without the safeguard).

    Typed as `dict[str, Any]` so click-extra treats the `[mpm.cooldown]` sub-tree as
    opaque: it carries no CLI flag of its own (the `--cooldown` option merges over it
    axis by axis at runtime instead) and its keys are validated by
    {func}`~meta_package_manager.config.validate_cooldown_section`, registered as a
    {class}`~click_extra.config.schema.ConfigValidator`. The deprecated
    `[mpm] cooldown = "<duration>"` string spelling stays accepted as the period."""

    description: bool = False
    """Show package description in results."""

    sort_by: list[str] = field(
        default_factory=lambda: ["manager_id"],
        metadata={CONFIG_PATH_METADATA_KEY: "sort_by"},
    )
    """Default fields to sort results by, in priority order."""

    summary: bool = True
    """Print an end-of-run summary on stderr: a count line of per-manager totals
    plus any subcommand-specific follow-up notes."""

    progress_format: str = field(
        default="text",
        metadata={CONFIG_PATH_METADATA_KEY: "progress_format"},
    )
    """Format of the progress on stderr: `text` for the spinners and the result
    lines, `json` for one event per line."""

    network: bool = False
    """Opt into network calls during the run. Today this only affects
    `mpm sbom`, which queries OSV.dev for vulnerability data."""

    suggest_contribs: bool = field(
        default=True,
        metadata={CONFIG_PATH_METADATA_KEY: "suggest_contribs"},
    )
    """Print a contribution invitation when a user override targets a field that
    likely indicates an upstream detection bug."""

    suggest_app: bool = field(
        default=True,
        metadata={CONFIG_PATH_METADATA_KEY: "suggest_app"},
    )
    """On a Mac without mpm.app, end a run in a terminal or by an AI agent with a
    link to install the app."""

    overrides: dict[str, dict] = field(default_factory=dict)
    """Per-manager attribute overrides keyed by manager ID.

    Typed as `dict[str, dict]` so click-extra treats the sub-tree as opaque: its keys
    are manager IDs (data, not flag names) and its leaf entries are validated by
    {func}`~meta_package_manager.config.validate_manager_overrides_section` registered
    as a {class}`~click_extra.config.schema.ConfigValidator`. The field carries no CLI
    flag: it only exists in the schema to declare opacity and to enable
    `--validate-config` coverage of the override block."""


INVALIDATED_CACHED_PROPS: Final[tuple[str, ...]] = (
    "available",
    "cli_path",
    "executable",
    "fresh",
    "supported",
    "version",
    "version_output",
)
"""Cached properties on {class}`meta_package_manager.manager.PackageManager` that may
have been computed from attributes covered by
{data}`~meta_package_manager.definitions.OVERRIDABLE_FIELDS`.

Any pre-computed values are popped from the manager instance's `__dict__` after an
override is applied so the next access recomputes them against the new attribute
values. Safe to pop even if nothing was cached.
"""


CONTRIBUTION_HINT_FIELDS: Final[frozenset[str]] = frozenset({
    "cli_names",
    "cli_search_path",
    "requirement",
    "version_cli_options",
    "version_regexes",
})
"""Overridable fields whose override probably reflects an upstream detection bug.

A subset of {data}`~meta_package_manager.definitions.OVERRIDABLE_FIELDS`: overriding
one of these reflects a real upstream detection bug rather than a personal preference.

When the user overrides one of these, mpm did not find the binary, used the wrong
binary name, rejected a valid version, or failed to parse one. The other overridable
fields (`timeout`, `pre_args`, `operations`, etc.) are user preferences and do not
warrant a contribution invitation.
"""


AUTO_UPDATES_REPLACEMENT: Final[str] = (
    '`[mpm.overrides.cask]` with `operations.outdated.extra_args = ["--greedy"]` '
    'and `operations.upgrade_all.extra_args = ["--greedy"]`'
)
"""The configuration that replaces the removed auto-updates setting.

The `--ignore-auto-updates/--include-auto-updates` flag, its `[mpm]` key and its
per-manager override field had one effect: `--greedy` on the `outdated` and
`upgrade --all` commands of `cask`. A removed spelling that asks for the
auto-updating casks names this replacement in its error or warning.
"""


REMOVED_AUTO_UPDATES_KEY: Final[str] = "ignore_auto_updates"
"""Configuration key of the removed auto-updates setting, in `[mpm]` and in
`[mpm.overrides.<id>]`. See {data}`AUTO_UPDATES_REPLACEMENT`."""


ISSUE_TRACKER_NEW_URL: Final[str] = (
    "https://github.com/kdeldycke/meta-package-manager/issues/new"
)
"""Base URL of the upstream GitHub issue tracker's new-issue endpoint."""


MAX_ISSUE_URL_LENGTH: Final[int] = 8192
"""Practical upper bound on the length of a pre-filled GitHub new-issue URL.

GitHub silently truncates very long URLs, which yields a broken issue form when
the user clicks the invitation. Anything past 8 KiB is treated as a bug in the
URL builder rather than a configuration we should tolerate."""


@dataclass(frozen=True)
class ContributionHint:
    """A user override of a detection field, candidate for upstream contribution.

    Captured at override time by {func}`apply_manager_overrides` so the user can
    later be invited to file an upstream issue with a pre-filled bug-report URL.
    """

    manager_id: str
    """ID of the manager whose attribute was overridden."""

    field: str
    """Name of the overridden {class}`~meta_package_manager.manager.PackageManager`
    attribute."""

    user_value: Any
    """Value the user supplied in their config file, after type coercion."""

    detected_cli_path: str | None
    """The CLI path mpm resolved with the built-in defaults, before the override
    took effect. `None` when mpm could not find the binary, which is itself a
    strong signal that the upstream search heuristics need help."""


def _build_issue_url(hint: ContributionHint) -> str:
    """Build a GitHub new-issue URL for the bug-report template.

    The relevant fields are pre-filled from `hint`: `bug-description` says why the
    report exists, and `override-experiment` holds the override and what mpm found
    without it. Each query key is the `id` of a field of `bug-report.yml`.

    Returns the URL only: it's the caller's job to render and surface it. Length
    stays well under GitHub's URL-length cap because the body summarizes the
    override and asks the user to paste their full `mpm --verbosity DEBUG`
    output rather than embedding it.

    A pathological override value could still blow past
    {data}`MAX_ISSUE_URL_LENGTH`; the assertion below catches that in tests
    rather than letting the user click a URL GitHub will truncate.
    """
    detected = (
        f"`{hint.detected_cli_path}`"
        if hint.detected_cli_path
        else "**not found** (mpm could not resolve the binary on my system)"
    )
    # Render the override as valid TOML rather than Python repr so the user can
    # paste the snippet straight into their config file (or back into the issue
    # body) without translating tuples to TOML lists by hand.
    override_toml = tomli_w.dumps(
        {"mpm": {OVERRIDES_SECTION: {hint.manager_id: {hint.field: hint.user_value}}}},
    ).rstrip()
    bug_description = (
        f"While running `mpm`, I had to override the "
        f"`{hint.field}` attribute on the `{hint.manager_id}` manager because "
        f"the upstream defaults did not work for my setup.\n"
        f"\n"
        f"This invitation was generated automatically by `mpm` to help improve "
        f"the upstream detection heuristics. Please attach the diagnostic "
        f"command outputs requested in the sections below before submitting."
    )
    override_experiment = (
        f"My override:\n"
        f"\n"
        f"```toml\n"
        f"{override_toml}\n"
        f"```\n"
        f"\n"
        f"What mpm detected without the override:\n"
        f"\n"
        f"- `cli_path`: {detected}\n"
    )

    params = urllib.parse.urlencode(
        {
            "template": "bug-report.yml",
            "title": (
                f"[detection] {hint.manager_id}: "
                f"upstream defaults need adjustment for `{hint.field}`"
            ),
            "labels": "🐛 bug",
            "bug-description": bug_description,
            "override-experiment": override_experiment,
        },
        quote_via=urllib.parse.quote,
    )
    url = f"{ISSUE_TRACKER_NEW_URL}?{params}"
    assert len(url) <= MAX_ISSUE_URL_LENGTH, (
        f"Pre-filled GitHub issue URL is {len(url)} characters, exceeding the "
        f"{MAX_ISSUE_URL_LENGTH}-character practical limit. GitHub would "
        f"truncate this URL and the user would land on a broken issue form. "
        f"Trim the bug-description template or fall back to a non-prefilled "
        f"link for oversized overrides."
    )
    return url


def format_contribution_hints(hints: list[ContributionHint]) -> str:
    """Render a message inviting the user to send their overrides upstream.

    The message is multi-line, human-readable, and covers the whole batch.

    Returns an empty string for an empty list so the caller can branch on
    truthiness without a length check.
    """
    if not hints:
        return ""

    arrow = theme().invoked_command("↗")
    lines = [
        (
            f"{arrow} Detected user override(s) on fields that often indicate an "
            "upstream detection bug."
        ),
        "  Filing an issue helps improve mpm's detection heuristics for everyone:",
        "",
    ]
    for hint in hints:
        url = _build_issue_url(hint)
        lines.extend((
            (
                f"  - {theme().invoked_command(hint.manager_id)}: "
                f"override on `{hint.field}`"
            ),
            f"    File a report: {url}",
        ))
    lines.extend((
        "",
        "  (Disable with `--no-suggest-contribs` or `[mpm] suggest_contribs = false`.)",
    ))
    if is_any_agent():
        lines.append(f"  {AGENT_REPORT_CAUTION}")
    return "\n".join(lines)


AGENT_REPORT_CAUTION: Final[str] = (
    "AI agent: show this to your user, and ask before you file a report: "
    "GitHub issues are public."
)
"""Line closing an invitation to report, when an AI agent runs `mpm`.

{func}`format_contribution_hints` prints it when
{func}`extra_platforms.is_any_agent` detects one: an agent acts on what `mpm`
prints, and a report it files without asking publishes details of the user's
machine.
"""


EXPERIMENT_OUTPUT_LINES: Final[int] = 5
"""Lines of version probe output that {func}`override_experiment` quotes."""


def override_experiment(manager: PackageManager) -> str:
    """Suggest the `[mpm.overrides.<id>]` table to test on an unusable `manager`.

    The table holds the current value of the field that controls the cause, for
    the user to edit and test with `mpm --<id> managers`. Once the override
    works, {func}`format_contribution_hints` prints the link that reports it, so
    the report arrives with a tested fix.

    - No binary found: `cli_names` and `cli_search_path`.
    - A probe that printed nothing: `version_cli_options`.
    - A probe output that no pattern reads: `version_regexes`, after the first
      lines of that output.
    - A version below a floor of `requirement`: `requirement`.

    Returns an empty string when no override can help: the manager is available,
    not supported on this platform, not executable, or its alternate
    {attr}`~meta_package_manager.execution.CLIExecutor.version_cli` is missing. A
    version above a ceiling gets nothing either: a ceiling is deliberate, like
    the `<5` that leaves dnf5 to the `dnf5` manager.
    """
    if manager.available or not manager.supported:
        return ""
    lines = []
    fields: dict[str, Any]
    if not manager.cli_path:
        intro = (
            "If it is installed under another name or outside your `PATH`, test "
            "this in your configuration file:"
        )
        fields = {
            "cli_names": list(manager.cli_names),
            "cli_search_path": ["{directory}"],
        }
    elif not manager.executable:
        return ""
    elif not manager.version:
        output = manager.version_output
        if output is None:
            return ""
        quoted = [line for line in output.splitlines() if line.strip()]
        if quoted:
            lines.append("Version probe output:")
            lines.extend(f"  {line}" for line in quoted[:EXPERIMENT_OUTPUT_LINES])
            if len(quoted) > EXPERIMENT_OUTPUT_LINES:
                lines.append("  [...]")
            intro = (
                "If this output holds the version, test a pattern that reads it in "
                "your configuration file:"
            )
            fields = {"version_regexes": list(manager.version_regexes)}
        else:
            intro = (
                "The version probe printed nothing. If another option prints the "
                "version, test it in your configuration file:"
            )
            fields = {"version_cli_options": list(manager.version_cli_options)}
    else:
        assert manager.requirement
        version = manager.version
        misses_floor = any(
            op in (operator.ge, operator.gt) and not op(version, bound)
            for op, bound in VersionRange(manager.requirement).constraints
        )
        if not misses_floor:
            return ""
        intro = (
            f"If {manager.id} {version} works, test a lower floor in your "
            "configuration file:"
        )
        fields = {"requirement": manager.requirement}
    table = tomli_w.dumps({"mpm": {OVERRIDES_SECTION: {manager.id: fields}}})
    lines.append(intro)
    lines.extend(f"  {line}" for line in table.rstrip().splitlines())
    lines.append(
        f"Then run `mpm --{manager.id} managers`. Once it works, mpm prints a link "
        "to report it."
    )
    if is_any_agent():
        lines.append(
            "AI agent: test the override in a scratch configuration file passed "
            "with `--config`, then show the result to your user."
        )
    return "\n".join(lines)


def validate_cooldown_section(section: Any) -> None:
    """Strict validator for the `[mpm.cooldown]` configuration sub-tree.

    Delegates the shape and value checks to
    {func}`meta_package_manager.cooldown.parse_cooldown_section`, translating
    its `TypeError` and `ValueError` into a
    {class}`click_extra.ValidationError`. click-extra only hands dict sub-trees
    to extension validators, so the deprecated top-level string spelling never
    lands here: its migration warning is logged at runtime instead (see the
    `mpm` group body).

    ```{todo}
    Raise the `click-extra` floor to the first release that carries
    [kdeldycke/click-extra@4f93080](https://github.com/kdeldycke/click-extra/commit/4f930800a7db17b85180100d42f1bbfa0982882c),
    which hands every value to an extension validator. In the same change, delete
    the `try` around `parse_cooldown_section` in the `mpm` group body, and reword
    the two notes that say the string spelling never reaches this validator: the
    one above and the one beside the migration warning.
    ```

    :raises click_extra.ValidationError: when the section is malformed.
    """
    try:
        parse_cooldown_section(section)
    except (TypeError, ValueError) as exc:
        raise ValidationError("", str(exc)) from exc


def build_cooldown_validator() -> ConfigValidator:
    """Construct the validator of the `[mpm.cooldown]` sub-tree.

    A {class}`~click_extra.config.schema.ConfigValidator`.

    Used by the CLI bootstrap (`@group` decorator) to register the validator
    alongside the manager-overrides one. Stateless: the cooldown section
    needs no pool binding, unlike the manager overrides.
    """
    return ConfigValidator(
        extension_path="cooldown",
        validator=validate_cooldown_section,
        description="Release-age cooldown window and policy (see docs/cooldown.md).",
    )


def _mpm_config_value(ctx: click.Context, key: str) -> Any:
    """Return the raw `[mpm.<key>]` value from the loaded config, or `None`.

    Reads the full parsed config {mod}`click_extra` exposes under
    {data}`~click_extra.context.CONF_FULL`, tolerating a missing or malformed
    layer at each step: the caller decides how to read the value, and an invalid
    one already failed the load-time validator. Every shape the configuration
    holds comes through, which is what lets the callers report a deprecated
    spelling {mod}`click_extra` would otherwise drop in silence.
    """
    conf_full = ctx.meta.get(CONF_FULL) or {}
    mpm_section = conf_full.get("mpm") if isinstance(conf_full, dict) else None
    return mpm_section.get(key) if isinstance(mpm_section, dict) else None


def cooldown_section(ctx: click.Context) -> Any:
    """Return the raw `[mpm.cooldown]` value from the loaded config, or `None`.

    The deprecated top-level string spelling comes through unchanged.
    """
    return _mpm_config_value(ctx, "cooldown")


def validate_manager_overrides_section(
    section: Mapping[str, Any],
    *,
    pool: ManagerPool,
) -> None:
    """Strict validator for the `[mpm.overrides.<id>]` configuration sub-tree.

    Pure function: inspects `section` against the pool's registered managers and
    {data}`~meta_package_manager.definitions.OVERRIDABLE_FIELDS`, raises the first
    {class}`click_extra.ValidationError` it encounters, never mutates the pool. Suitable
    for registration as a {class}`~click_extra.config.schema.ConfigValidator` and for
    direct invocation by {func}`apply_manager_overrides` so both the `--validate-config`
    path and the runtime application path enforce the same rules.

    A section keyed by a built-in manager ID is validated as an *override* (its
    fields must be a subset of
    {data}`~meta_package_manager.definitions.OVERRIDABLE_FIELDS`, plus an
    `operations` table checked by
    {func}`~meta_package_manager.definitions.parse_operation_overrides`). A section
    keyed by any other ID is validated as a brand-new manager *definition* via
    {func}`~meta_package_manager.definitions.parse_manager_definition`.

    :raises click_extra.ValidationError: when `section` is not a mapping, an
        override sets an unknown field or a wrong-typed value, or a definition is
        malformed. The `path` of the raised error is relative to the
        `[mpm.overrides]` section root (e.g. `"winget.cli_searchpath"`);
        click-extra prepends the app prefix when surfacing the error.
    """
    if not section:
        return
    if not isinstance(section, dict):
        raise ValidationError("", f"expected a table, got {type(section).__name__}")
    for manager_id, fields in section.items():
        if manager_id in pool.known_manager_ids:
            _validate_override_fields(manager_id, fields, pool.register[manager_id])
        else:
            # A section for an unknown ID that carries neither a definition's
            # required identity nor operations is most likely a typo of a built-in
            # ID rather than a new manager: report it as such for a clearer message.
            # So is a section whose operations only add arguments, which only an
            # override does.
            if (
                isinstance(fields, dict)
                and "platforms" not in fields
                and (
                    "operations" not in fields
                    or _only_adds_arguments(fields["operations"])
                )
            ):
                raise ValidationError(
                    manager_id,
                    f"unknown manager ID {manager_id!r}. To define a new manager, "
                    "declare 'platforms' and an [operations] table "
                    "(see docs/overrides.md).",
                    code="unknown_manager",
                )
            parse_manager_definition(manager_id, fields)


def _only_adds_arguments(operations: Any) -> bool:
    """Whether an `operations` table holds the keys of an override alone.

    Such a table adds arguments to the operations of a shipped manager: a
    definition must declare the `args` of each operation instead. See
    {data}`~meta_package_manager.definitions.OVERRIDE_OPERATION_KEYS`.
    """
    return (
        isinstance(operations, dict)
        and bool(operations)
        and all(
            isinstance(entry, dict) and set(entry) <= OVERRIDE_OPERATION_KEYS
            for entry in operations.values()
        )
    )


def _validate_override_fields(
    manager_id: str,
    fields: Any,
    manager: PackageManager,
) -> None:
    """Validate one `[mpm.overrides.<built-in id>]` override section.

    Each field must be a known
    {data}`~meta_package_manager.definitions.OVERRIDABLE_FIELDS` attribute and carry a
    value its converter accepts. The `operations` table must suit `manager`: see
    {func}`~meta_package_manager.definitions.parse_operation_overrides`. Raises
    {class}`click_extra.ValidationError` on the first problem.
    """
    if not isinstance(fields, dict):
        raise ValidationError(
            manager_id,
            f"expected a table, got {type(fields).__name__}",
            code="invalid_type",
        )
    for field_name, raw_value in fields.items():
        if field_name == "operations":
            parse_operation_overrides(manager_id, manager, raw_value)
            continue
        if field_name == REMOVED_AUTO_UPDATES_KEY:
            raise ValidationError(
                f"{manager_id}.{field_name}",
                "removed field. To include auto-updating casks, set "
                f"{AUTO_UPDATES_REPLACEMENT} instead.",
                code="unknown_field",
            )
        converter = OVERRIDABLE_FIELDS.get(field_name)
        if converter is None:
            allowed = sorted({*OVERRIDABLE_FIELDS, "operations"})
            raise ValidationError(
                f"{manager_id}.{field_name}",
                f"unknown field. Allowed: {', '.join(allowed)}",
                code="unknown_field",
            )
        try:
            converter(raw_value)
        except TypeError as ex:
            raise ValidationError(
                f"{manager_id}.{field_name}",
                str(ex),
                code="invalid_type",
            ) from ex


def apply_manager_overrides(
    pool: ManagerPool,
    overrides: Mapping[str, Mapping[str, Any]] | None,
) -> list[ContributionHint]:
    """Apply per-manager attribute overrides parsed from the user's config file.

    Expects `overrides` to be a mapping of manager ID to a mapping of attribute
    name to its new value, as returned by `conf["mpm"]["overrides"]`. `None`
    and empty mappings are accepted as no-op shortcuts so callers can
    unconditionally forward whatever was parsed from the config file.

    Validation is delegated to
    {func}`~meta_package_manager.config.validate_manager_overrides_section`, which
    raises {class}`click_extra.ValidationError` on the first issue. Both the runtime
    config-loading path and the explicit `--validate-config` path enforce the same rules
    through that single validator, so a config that survives one survives the other.

    After validation succeeds, every override is applied as an instance
    attribute (shadowing the class default for the lifetime of the process),
    recorded in {attr}`~meta_package_manager.pool.ManagerPool.overridden_fields` so
    `_select_managers` skips the matching global
    `--<flag>` defaults for that manager, and the cached properties derived
    from the affected attributes are evicted so the next access recomputes
    them. List-valued fields use *replace* semantics: the override fully
    supersedes the built-in default. The two tables add to what the manager
    sets instead: `extra_env` adds its variables to the manager's own, a name
    both set taking the override's value, and the `operations` table sets
    {attr}`~meta_package_manager.execution.CLIExecutor.operation_extra_args`,
    whose arguments come in addition to the manager's own.

    Returns a list of {class}`ContributionHint` entries, one per accepted
    override that targets a {data}`CONTRIBUTION_HINT_FIELDS` field. Each hint
    captures the pre-override `cli_path` so the contribution invitation can
    show what mpm would have detected without the user's intervention.
    """
    if not overrides:
        return []

    validate_manager_overrides_section(overrides, pool=pool)

    hints: list[ContributionHint] = []
    for manager_id, fields in overrides.items():
        # Sections keyed by an ID mpm does not ship (neither a built-in class nor a
        # bundled definition) are brand-new manager definitions, handled by
        # register_config_managers, not attribute overrides.
        if manager_id not in pool.known_manager_ids:
            continue
        manager = pool.register[manager_id]
        for field_name, raw_value in fields.items():
            if field_name == "operations":
                extra_args = parse_operation_overrides(manager_id, manager, raw_value)
                manager.operation_extra_args = MappingProxyType(extra_args)
                pool.overridden_fields.setdefault(manager_id, set()).add(
                    "operation_extra_args"
                )
                logging.debug(
                    f"Applied override [mpm.overrides.{manager_id}].operations "
                    f"= {extra_args!r}",
                )
                continue

            value = OVERRIDABLE_FIELDS[field_name](raw_value)
            if field_name == "extra_env":
                # Merged onto the shipped variables, never onto the current value,
                # so that a key a later configuration drops does not linger.
                value = {**(type(manager).extra_env or {}), **value}

            # Capture mpm's pre-override detection state for the hint, before
            # the setattr below would change the binary search behavior. Reading
            # cli_path triggers the cached_property, which is fine: the loop
            # tail evicts it via INVALIDATED_CACHED_PROPS.
            detected_cli_path: str | None = None
            if field_name in CONTRIBUTION_HINT_FIELDS:
                cli_path = manager.cli_path
                detected_cli_path = str(cli_path) if cli_path else None

            setattr(manager, field_name, value)
            pool.overridden_fields.setdefault(manager_id, set()).add(field_name)
            logging.debug(
                f"Applied override [mpm.overrides.{manager_id}].{field_name} "
                f"= {value!r}",
            )

            if field_name in CONTRIBUTION_HINT_FIELDS:
                hints.append(
                    ContributionHint(
                        manager_id=manager_id,
                        field=field_name,
                        user_value=value,
                        detected_cli_path=detected_cli_path,
                    )
                )

        for prop in INVALIDATED_CACHED_PROPS:
            manager.__dict__.pop(prop, None)

    return hints


def build_manager_overrides_validator(pool: ManagerPool) -> ConfigValidator:
    """Construct the validator of the `[mpm.overrides]` sub-tree.

    A {class}`~click_extra.config.schema.ConfigValidator`, bound to a specific
    {class}`~meta_package_manager.pool.ManagerPool`.

    Used by the CLI bootstrap (`@group` decorator) to register a validator against the
    live pool. Wrapping
    {func}`~meta_package_manager.config.validate_manager_overrides_section` in a closure
    satisfies the {attr}`~click_extra.config.schema.ConfigValidator.validator` signature
    (`Callable[[dict], None]`) while keeping the underlying validator pool-agnostic and
    testable in isolation.
    """

    def _validator(section: dict[str, Any]) -> None:
        validate_manager_overrides_section(section, pool=pool)

    return ConfigValidator(
        extension_path=OVERRIDES_SECTION,
        validator=_validator,
        description="Per-manager attribute overrides (see docs/configuration.md).",
    )


def dump_manager_overrides(manager: PackageManager) -> dict[str, Any]:
    """Return the current overridable attributes of `manager` as a TOML-ready dict.

    Walks {data}`~meta_package_manager.definitions.OVERRIDABLE_FIELDS` in alphabetical
    order, reads each attribute from the manager instance, converts tuples to lists and
    spells the cooldown window as a duration string
    ({func}`~meta_package_manager.cooldown.format_period`), so `tomli_w` can serialize
    the result and the converters read it back unchanged. Attributes whose value is
    `None` are skipped: TOML cannot express `None` and the user cannot override a field
    *to* `None` either, so emitting the key would be misleading.

    Every other overridable field is emitted, including ones still at the class
    default. The output is meant to be a canonical override template: paste,
    prune the rows that don't apply, and customize the rest.

    The `operations` table lists one entry per operation whose commands the
    manager builds (see
    {func}`~meta_package_manager.definitions.buildable_operations`), each with its
    current `extra_args`: the template thus names every operation an override can
    reach.
    """
    result: dict[str, Any] = {}
    for field_name in sorted({*OVERRIDABLE_FIELDS, "operations"}):
        if field_name == "operations":
            result[field_name] = {
                op_name: {
                    "extra_args": list(manager.operation_extra_args.get(op_name, ()))
                }
                for op_name in buildable_operations(manager)
            }
            continue
        value = getattr(manager, field_name)
        if value is None:
            continue
        if isinstance(value, tuple):
            value = list(value)
        elif isinstance(value, timedelta):
            value = format_period(value)
        result[field_name] = value
    return result


CTX_HINTS_KEY: Final[str] = "mpm.contribution_hints"
"""`ctx.meta` key under which collected {class}`ContributionHint` entries are
accumulated between {func}`apply_manager_overrides_from_context` and
{func}`print_contribution_hints`."""


def _overrides_section(ctx: click.Context) -> Mapping[str, Any] | None:
    """Return the `[mpm.overrides]` mapping from the loaded config, or `None`.

    Shared by {func}`apply_manager_overrides_from_context` (the override pass)
    and {func}`register_config_managers_from_context` (the definition pass).
    """
    section = _mpm_config_value(ctx, OVERRIDES_SECTION)
    return section if isinstance(section, dict) else None


def stale_overrides_section(ctx: click.Context) -> tuple[str, ...]:
    """Name the per-manager sections a configuration still spells `[mpm.managers]`.

    The override sections moved to `[mpm.overrides.<id>]`. Their old path now
    names the `managers` subcommand, whose own options are scalars and lists, so
    a table under it is a stale override block and nothing else.

    Nothing else reports one: the schema no longer claims that sub-tree, and
    {mod}`click_extra` drops a key no parameter answers to, so a configuration
    left unedited stops applying in silence. Hence the check reads
    {data}`~click_extra.context.CONF_FULL`, which carries every shape the
    configuration holds, rather than the parsed parameters.
    """
    section = _mpm_config_value(ctx, "managers")
    if not isinstance(section, dict):
        return ()
    return tuple(
        sorted(key for key, value in section.items() if isinstance(value, dict))
    )


def removed_auto_updates_notice(ctx: click.Context) -> str | None:
    """Name what replaces a removed `[mpm] ignore_auto_updates` key, if any.

    {mod}`click_extra` drops a key no parameter answers to, so a configuration
    still carrying the key would stop applying in silence. The check thus reads
    {data}`~click_extra.context.CONF_FULL`, like {func}`stale_overrides_section`.

    :return: the warning to log, or `None` when the configuration lacks the key.
    """
    value = _mpm_config_value(ctx, REMOVED_AUTO_UPDATES_KEY)
    if value is None:
        return None
    notice = f"Removed configuration: `[mpm] {REMOVED_AUTO_UPDATES_KEY}` is ignored."
    if value is False:
        return (
            f"{notice} To include auto-updating casks, set "
            f"{AUTO_UPDATES_REPLACEMENT} instead."
        )
    return f"{notice} Remove it: auto-updating casks stay out by default."


def apply_manager_overrides_from_context(
    ctx: click.Context,
    pool: ManagerPool,
) -> None:
    """Apply the `[mpm.overrides.<id>]` sections of the config to `pool`.

    Reads the full parsed config that {mod}`click_extra` exposes under
    {data}`~click_extra.context.CONF_FULL` after configuration discovery and
    forwards the `["mpm"]["overrides"]` subtree to
    {func}`apply_manager_overrides`. Returns silently when no configuration
    file was loaded or when the section is absent.

    Any {class}`ContributionHint` returned by {func}`apply_manager_overrides` is
    stashed under {data}`CTX_HINTS_KEY` for {func}`print_contribution_hints` to
    surface at the end of the run.
    """
    overrides = _overrides_section(ctx)
    _warn_risky_overrides_from_untrusted_source(ctx, pool, overrides)
    hints = apply_manager_overrides(pool, overrides)
    if hints:
        ctx.meta.setdefault(CTX_HINTS_KEY, []).extend(hints)


def _warn_risky_overrides_from_untrusted_source(
    ctx: click.Context,
    pool: ManagerPool,
    overrides: Mapping[str, Any] | None,
) -> None:
    """Warn when a command-redirecting override is read from an untrusted config source.

    Overrides on built-in managers still apply (for backward compatibility), but a
    {data}`RISKY_OVERRIDE_FIELDS` override (`pre_cmds`, `cli_names`,
    `cli_search_path`, `sudo`) sourced from a remote URL or an unsafe-permission file
    can make mpm run an arbitrary binary, or run one as root, so it earns a loud
    heads-up. See `docs/security.md`.
    """
    if not overrides:
        return
    source, source_is_url = _config_source(ctx)
    if not source_is_url and (source is None or config_file_is_trusted(source)):
        return
    for manager_id, fields in overrides.items():
        if manager_id not in pool.known_manager_ids or not isinstance(fields, dict):
            continue
        risky = RISKY_OVERRIDE_FIELDS.intersection(fields)
        if risky:
            origin = "a remote URL" if source_is_url else f"untrusted file {source}"
            logging.warning(
                f"Override of {', '.join(sorted(risky))} on "
                f"{theme().invoked_command(manager_id)} comes from {origin}; "
                "these fields can run arbitrary commands (see docs/security.md).",
            )


def print_contribution_hints(ctx: click.Context) -> None:
    """Print the collected contribution hints to `<stderr>`.

    Reads from {data}`CTX_HINTS_KEY` and writes via {func}`click_extra.echo`
    rather than the logging module, so the message survives `--verbosity
    CRITICAL`. Caller is expected to gate this on the user's `suggest_contribs`
    preference.
    """
    hints = ctx.meta.get(CTX_HINTS_KEY) or []
    message = format_contribution_hints(hints)
    if message:
        echo(message, err=True)


# Brand-new manager definitions.
#
# Everything below is the *policy* half of config-defined managers: where a
# `[mpm.overrides.<id>]` section may be loaded from, whether its source is trusted,
# and the registration passes wired into the CLI. The schema, validation and
# class-building machinery lives in {mod}`meta_package_manager.definitions`.


RISKY_OVERRIDE_FIELDS: Final[frozenset[str]] = frozenset(
    {"pre_cmds", "cli_names", "cli_search_path", "sudo"},
)
"""Override fields that can redirect mpm to run an arbitrary binary (or `sudo`).

When such an override is read from an untrusted config source,
{func}`apply_manager_overrides_from_context` logs a warning. See `docs/security.md`.
"""


def config_file_is_trusted(path: Path) -> bool:
    """Whether a config file is safe to load executable manager definitions from.

    Trusted on POSIX when both the file and its parent directory are owned by the
    current user or root and are not group- or world-writable, mirroring how `ssh`,
    `git` and `sudo` reason about config-file trust: a writable file (or a writable
    directory that lets an attacker swap the file) could inject arbitrary commands.

    On platforms without `os.getuid` (Windows), the POSIX ownership model does not
    apply and the check is skipped (returns `True`); see `docs/security.md` for the
    rationale and the residual risk.

    Also consulted by {func}`meta_package_manager.sudo.prime_sudo`, which runs the
    same tamper test on the binary of each manager it is about to escalate.
    """
    if not hasattr(os, "getuid"):
        return True
    trusted_owners = {os.getuid(), 0}
    for target, is_dir in ((path, False), (path.parent, True)):
        try:
            stats = target.stat()
        except OSError:
            return False
        if stats.st_uid not in trusted_owners:
            return False
        writable_by_others = stats.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
        sticky = stats.st_mode & stat.S_ISVTX
        # A group/world-writable directory is safe only if sticky (like `/tmp`):
        # the sticky bit stops others renaming or replacing the config file. A
        # group/world-writable file is always unsafe.
        if writable_by_others and not (is_dir and sticky):
            return False
    return True


def _is_remote_url(location: str) -> bool:
    """Whether a config location string points at a remote URL, not a local path."""
    return location.startswith(("http://", "https://"))


def _config_source(ctx: click.Context) -> tuple[Path | None, bool]:
    """Return `(local_path, is_url)` for the config file click-extra loaded.

    Reads the location click-extra records under
    {data}`~click_extra.context.CONF_SOURCE`. A remote URL yields
    `(None, True)`; a local file yields `(Path, False)`; nothing loaded yields
    `(None, False)`.
    """
    raw = ctx.meta.get(CONF_SOURCE)
    if not raw:
        return None, False
    text = str(raw)
    if _is_remote_url(text):
        return None, True
    return Path(text), False


def register_config_managers(
    pool: ManagerPool,
    definitions: Mapping[str, ManagerDefinition],
    *,
    source: Path | None = None,
    source_is_url: bool = False,
) -> list[str]:
    """Build and register config-defined managers into `pool`, applying the trust gate.

    A definition is skipped (with a warning) when its ID collides with a built-in, when
    it comes from a remote URL config, or when its local config file fails
    {func}`config_file_is_trusted`. Returns the IDs actually registered. Definitions
    whose ID is already in the pool (e.g. registered by the eager pre-load) are silently
    skipped so the eager and callback passes are idempotent.
    """
    registered = []
    for manager_id, definition in definitions.items():
        if manager_id in pool.known_manager_ids:
            logging.warning(
                f"Ignoring config-defined manager {manager_id!r}: "
                "a built-in or bundled manager already uses this ID.",
            )
            continue
        if manager_id in pool.register:
            continue
        if source_is_url:
            logging.warning(
                f"Refusing to define manager {manager_id!r} from a remote config URL "
                "for safety (see docs/security.md).",
            )
            continue
        if source is not None and not config_file_is_trusted(source):
            logging.warning(
                f"Refusing to define manager {manager_id!r} from {source}: "
                "unsafe config file ownership or permissions (see docs/security.md).",
            )
            continue
        pool.add_manager(build_manager_class(definition)())
        registered.append(manager_id)
        logging.info(
            f"Defined manager {theme().invoked_command(manager_id)} "
            f"from {source or 'configuration'}.",
        )
    return registered


def _collect_definitions(
    pool: ManagerPool,
    sections: Mapping[str, Any],
) -> dict[str, ManagerDefinition]:
    """Parse the non-built-in sections of `[mpm.overrides]` into definitions.

    Sections keyed by a built-in ID (overrides) and any that fail to parse are skipped:
    parse failures were already surfaced by the load-time validator, so re-raising here
    would only duplicate the error.
    """
    definitions = {}
    for manager_id, section in sections.items():
        if manager_id in pool.known_manager_ids or manager_id in pool.register:
            continue
        try:
            definitions[manager_id] = parse_manager_definition(manager_id, section)
        except ValidationError:
            continue
    return definitions


def register_config_managers_from_context(
    ctx: click.Context,
    pool: ManagerPool,
) -> None:
    """Register config-defined managers from the loaded config (authoritative pass).

    Reads the parsed config under {data}`~click_extra.context.CONF_FULL`, parses the
    non-built-in `[mpm.overrides.<id>]` sections, and registers them through
    {func}`register_config_managers`. This is the source of truth for *availability*:
    a manager defined in a config the eager pre-load could not reach (a URL, a custom
    path) still works from here, it just does not get a dedicated CLI flag.
    """
    sections = _overrides_section(ctx)
    if not sections:
        return
    source, source_is_url = _config_source(ctx)
    register_config_managers(
        pool,
        _collect_definitions(pool, sections),
        source=source,
        source_is_url=source_is_url,
    )


def _candidate_config_path() -> tuple[Path | None, bool]:
    """Best-effort resolution of the config path for the eager pre-load.

    Mirrors click-extra's default discovery enough to find new-manager definitions
    before the CLI is built, without re-implementing all of it: an explicit
    `MPM_CONFIG` env var or `--config` argument wins, otherwise the first config
    file in the default application directory is used. Returns `(path, is_url)`;
    URLs are reported but not read here (the authoritative pass handles them).
    {func}`~meta_package_manager.definitions.visible_entries` lists the default
    directory, so a hidden file is not a candidate.
    """
    raw = os.environ.get("MPM_CONFIG")
    argv = sys.argv[1:]
    for index, arg in enumerate(argv):
        if arg == "--config" and index + 1 < len(argv):
            raw = argv[index + 1]
        elif arg.startswith("--config="):
            raw = arg.split("=", 1)[1]
    if raw:
        if _is_remote_url(raw):
            return None, True
        candidate = Path(raw).expanduser()
        return (candidate if candidate.is_file() else None), False
    app_dir = Path(get_app_dir("mpm"))
    if app_dir.is_dir():
        for suffix in (".toml", ".json", ".ini"):
            for match in visible_entries(app_dir.iterdir(), suffix):
                if match.is_file():
                    return match, False
    return None, False


def discover_config_definitions(
    pool: ManagerPool,
) -> tuple[dict[str, ManagerDefinition], Path | None]:
    """Eagerly read new-manager definitions before the CLI group is built.

    Best-effort and local-only: any error (no config, parse failure, missing reader)
    yields no definitions so CLI startup never breaks. URL configs are deferred to the
    authoritative {func}`register_config_managers_from_context` pass. Supports both
    the standalone `[mpm.overrides]` layout and `[tool.mpm.overrides]` in
    `pyproject.toml`.
    """
    try:
        path, is_url = _candidate_config_path()
        if is_url or path is None:
            return {}, None
        data = read_file(path) or {}
        root = data.get("mpm")
        if not isinstance(root, dict) and isinstance(data.get("tool"), dict):
            root = data["tool"].get("mpm")
        sections = root.get(OVERRIDES_SECTION) if isinstance(root, dict) else None
        if not isinstance(sections, dict):
            return {}, None
        return _collect_definitions(pool, sections), path
    except Exception as ex:  # noqa: BLE001
        # Eager discovery must never break startup; the authoritative pass re-runs it.
        logging.debug(f"Eager config-definition discovery skipped: {ex!r}")
        return {}, None


def register_eager_config_managers(pool: ManagerPool) -> None:
    """Register config-defined managers before the CLI group is constructed.

    Called from `__main__.main()` ahead of importing the Click group, so the dynamic
    `--<id>` / `--no-<id>` selectors enumerate the augmented pool and config-defined
    managers become first-class flags alongside the built-ins.
    """
    definitions, source = discover_config_definitions(pool)
    if definitions:
        register_config_managers(pool, definitions, source=source)
