# {octicon}`sliders` Configuration

All `mpm` options can be set with a configuration file.

## Location

Configuration is auto-discovered from two places, and **both** apply:

1. **`pyproject.toml`**: searched from the current working directory upward to the nearest VCS root (`.git`, `.hg`, etc.), using a `[tool.mpm]` section. This follows the same discovery pattern as `uv`, `ruff`, and `mypy`.
2. **Dedicated config file**: searched in the platform-specific application directory.

The two are layered key by key, with the project's `pyproject.toml` winning where both set the same key. So a machine-wide preference keeps applying inside a project that only overrides one setting. An explicit `--config` never layers: it pins that one file and nothing else is read.

| Platform | Folder                                 |
| :------- | :------------------------------------- |
| macOS    | `~/Library/Application Support/mpm/`   |
| Unix     | `~/.config/mpm/`                       |
| Windows  | `C:\Users\<user>\AppData\Roaming\mpm\` |

The dedicated config file can be TOML, or any other [format click-extra reads](https://kdeldycke.github.io/click-extra/config-formats.html). JSON, JSONC, XML, INI, property lists, SQLite databases and [argfiles](https://kdeldycke.github.io/click-extra/config-formats.html#argfile) need no extra dependency, the Python standard library parsing them all. YAML, HJSON and JSON5 each ask for one, listed in the [extra dependencies](install.md#extra-dependencies) table. An explicit `--config` flag always takes precedence over auto-discovery.

## File format

### Standalone TOML

A typical `~/.config/mpm/config.toml`:

```toml
[mpm]
verbosity = "WARNING"
timeout = 300
flatpak = true
pipx = true

[mpm.search]
exact = true
```

### `pyproject.toml`

The same configuration embedded in a project's `pyproject.toml`:

```toml
[tool.mpm]
timeout = 300
pip = false

[tool.mpm.search]
exact = true
```

The `[tool.mpm]` section maps directly to `[mpm]` in a standalone config file. The `[tool]` prefix is stripped automatically.

## Available options

Every CLI option on the root `mpm` group and its subcommands can be set in the configuration file. The TOML key is the option name without its leading dashes, in either spelling: `--table-format` is read as `table-format` or `table_format`, and a manager selector like `--apt-mint` as `apt-mint` or `apt_mint`. `--export-config` writes the dashed form.

### Global options

These go under `[mpm]` (or `[tool.mpm]` in `pyproject.toml`). The reference below is rendered live from {py:class}`meta_package_manager.config.MpmConfig`, the typed schema that also backs `--validate-config`, so it cannot drift from the code:

```{click:config} mpm
from meta_package_manager.cli import mpm
```

See the [release-age cooldown](#release-age-cooldown) section below for the safeguard behind the `[mpm.cooldown]` table, and [privilege escalation](sudo.md) for the model behind `sudo`.

Click-extra's built-in options ride the same configuration pipeline. The most useful ones:

| Key            | Type    | Default             | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| :------------- | :------ | :------------------ | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `verbosity`    | string  | `"WARNING"`         | Logging level: `CRITICAL`, `ERROR`, `WARNING`, `INFO`, or `DEBUG`.                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `progress`     | boolean | `true`              | Show progress on stderr: a spinner during a long manager CLI call, a progress bar over a batch of managers running concurrently, and the per-manager ✓/✘/⊘ trail. The spinner and the bar self-disable off a terminal (pipes, `TERM=dumb`, CI); the trail appends, so it prints on any stream. `--accessible` turns all three off, and mpm also suppresses them for serialized output and at DEBUG verbosity. `--progress-format json` prints [events](output-formats.md#progress-events) in place of all three. |
| `table_format` | string  | `"rounded-outline"` | Table rendering style (see `mpm --help` for all choices).                                                                                                                                                                                                                                                                                                                                                                                                                                                        |

### Release-age cooldown

`cooldown` is a supply-chain safeguard: it refuses to install or upgrade any package version published more recently than the given age, giving a freshly-published (and possibly compromised) release time to be caught and pulled before it reaches the system.

`mpm` enforces the cooldown through each manager's own release-age mechanism where one exists: [`uv`](managers/uv.md) and [`uvx`](managers/uvx.md) (via `exclude-newer`), [`npm`](managers/npm.md) (via `min-release-age`), [`pnpm`](managers/pnpm.md) (via `minimumReleaseAge`), [`pip`](managers/pip.md) (via `--uploaded-prior-to`), [`pipx`](managers/pipx.md) (which inherits the pip setting), and [`yay`](managers/yay.md) (through a generated Lua-hook overlay, since yay ships no release-age option of its own). Three more are gated by `mpm`'s own per-package release-date probe, which holds back each too-fresh package individually: [`flatpak`](managers/flatpak.md), [`mas`](managers/mas.md) and the AUR half of [`paru`](managers/paru.md). Every other manager cannot honor the gate. By default `install`, `upgrade` and `restore` skip those (fail-closed), so nothing slips in unguarded. Re-run with `--cooldown best-effort` (or set `policy = "best-effort"` in the `[mpm.cooldown]` table) to run them anyway, without the safeguard. Read-only operations (`outdated`, `installed`, `search`) are never blocked.

See {doc}`cooldown` for the full support matrix and the rationale.

The table carries the two axes of the gate: `period` is the window, a duration like `7 days`, `1 week`, `12h` or `30m` (a bare number is read as a count of days, and `0` disables the gate); `policy` is the posture for managers that cannot enforce it, `enforce` (skip them, the default) or `best-effort` (run them without the safeguard). A `policy` without a `period` is rejected: a posture without a window is a no-op gate. The one-run spellings of both axes are the `--cooldown` keywords, which merge over this table axis by axis. A `[mpm.overrides.<id>]` section pins either axis for one manager, with a `cooldown` or a `cooldown_policy` key (see {doc}`overrides`).

```toml
[mpm.cooldown]
# Only let releases that are at least a week old into the system.
period = "1 week"
# Also run the managers that cannot enforce the window; the default
# ("enforce") skips them instead.
policy = "best-effort"
```

```{note}
The previous `[mpm] cooldown = "<duration>"` top-level spelling stays accepted as the `period`, with a deprecation warning on every run until it is migrated.
```

```{todo}
Name the release that drops the deprecated `[mpm] cooldown = "<duration>"` top-level spelling. It is accepted as a migration aid with no removal scheduled, so the warning above has no deadline for a reader to act on.
```

### Accessibility

The `--accessible` flag (or the `ACCESSIBLE=1` environment variable) is a shortcut for `--no-color --table-format plain --no-progress`: it strips ANSI codes, renders tables without borders, and stops the progress output, so what reaches a screen reader or a braille display is the result alone.

```{code-block} shell-session
$ mpm --accessible managers
```

An explicit `--color` / `--no-color`, `--table-format` or `--progress` setting (on the command line, in an environment variable, or in this configuration file) keeps precedence over `--accessible`, so you can toggle a single dimension back on:

```{code-block} shell-session
$ mpm --accessible --table-format rounded-outline managers
```

### Subcommand options

These go under `[mpm.<subcommand>]` (or `[tool.mpm.<subcommand>]`):

**`[mpm.search]`**

| Key        | Type    | Default | Description                                                       |
| :--------- | :------ | :------ | :---------------------------------------------------------------- |
| `exact`    | boolean | `false` | Only return exact matches instead of fuzzy search.                |
| `extended` | boolean | `false` | Extend search to description and other package attributes.        |
| `refilter` | boolean | `true`  | Re-filter results locally when the manager's search is too loose. |

**`[mpm.installed]`**

| Key          | Type    | Default | Description                                                                          |
| :----------- | :------ | :------ | :----------------------------------------------------------------------------------- |
| `duplicates` | boolean | `false` | Only list packages installed by more than one manager.                               |
| `exact`      | boolean | `false` | With a `QUERY`, require a verbatim match on the package ID or name instead of fuzzy. |

**`[mpm.outdated]`**

| Key             | Type    | Default | Description                                                                          |
| :-------------- | :------ | :------ | :----------------------------------------------------------------------------------- |
| `exact`         | boolean | `false` | With a `QUERY`, require a verbatim match on the package ID or name instead of fuzzy. |
| `plugin_output` | boolean | `false` | Deprecated. Print the notice that the SwiftBar and Xbar plugin moved.                |

**`[mpm.upgrade]`**

| Key   | Type    | Default | Description                                               |
| :---- | :------ | :------ | :-------------------------------------------------------- |
| `all` | boolean | `false` | Upgrade all outdated packages (not just those specified). |

**`[mpm.dump]`** (also reachable as `[mpm.backup]`, `[mpm.lock]`, `[mpm.freeze]`, `[mpm.snapshot]`)

| Key              | Type    | Default | Description                                                                               |
| :--------------- | :------ | :------ | :---------------------------------------------------------------------------------------- |
| `toml`           | boolean | `true`  | Emit a TOML manifest with one section per manager.                                        |
| `brewfile`       | boolean | `false` | Emit a [Brewfile](dump.md#brewfile) instead of a TOML manifest.                           |
| `header`         | boolean | `true`  | Include a metadata + warning comment block at the top of the output.                      |
| `overwrite`      | boolean | `false` | Allow overwriting an existing output file.                                                |
| `merge`          | boolean | `false` | TOML only. Add each new entry to an existing file.                                        |
| `update_version` | boolean | `false` | TOML only. Update each existing entry with the version currently installed on the system. |
| `query`          | string  | `""`    | Only snapshot installed packages whose ID or name matches this query.                     |
| `exact`          | boolean | `false` | With a `query`, require a verbatim match on the package ID or name instead of fuzzy.      |

**`[mpm.sbom]`**

| Key         | Type    | Default | Description                                                                                                                                                                        |
| :---------- | :------ | :------ | :--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `spdx`      | boolean | `true`  | Use SPDX format (`false` for CycloneDX).                                                                                                                                           |
| `bundled`   | boolean | `true`  | Bundled mode: query each manager for richer metadata and merge per-package upstream SBOMs into the aggregate. Set `false` for fast inventory snapshots (name, version, purl only). |
| `overwrite` | boolean | `false` | Allow overwriting an existing SBOM file.                                                                                                                                           |
| `query`     | string  | `""`    | Only export installed packages whose ID or name matches this query.                                                                                                                |
| `exact`     | boolean | `false` | With a `query`, require a verbatim match on the package ID or name instead of fuzzy.                                                                                               |

## Full example

```toml
# ~/.config/mpm/config.toml

[mpm]
# Only consider Homebrew and Pip by default.
brew = true
pip = true

# Increase timeout for slow connections.
timeout = 600

# Always show package descriptions.
description = true

# Sort by package name, then manager ID as a tie-breaker (repeat for priority order).
sort_by = ["package_name", "manager_id"]

# Output as JSON for scripting.
table_format = "json"

[mpm.search]
# Use exact matching.
exact = true

[mpm.dump]
# Merge into existing snapshot files by default.
merge = true
```

## Selecting managers

### Default managers

You can select which package managers `mpm` considers by default. Setting a manager to `true` restricts `mpm` to that manager:

```toml
[mpm]
flatpak = true
pipx = true
```

This is equivalent to always passing `--flatpak --pipx` on the command line.

```shell-session
$ mpm managers
╭────────────┬─────────────┬────────────────────┬──────────────────────────┬────────────┬─────────╮
│ Manager ID │ Name        │ Supported          │ CLI                      │ Executable │ Version │
├────────────┼─────────────┼────────────────────┼──────────────────────────┼────────────┼─────────┤
│ flatpak    │ Flatpak     │ ✘ BSD, Linux, Unix │ ✘ flatpak not found      │            │         │
│ pipx       │ Python pipx │ ✓                  │ ✓ /opt/homebrew/bin/pipx │ ✓          │ ✓ 1.7.1 │
╰────────────┴─────────────┴────────────────────┴──────────────────────────┴────────────┴─────────╯
```

````{hint}
There is an alternative syntax to specify default managers, which is to use the `manager` key:
```toml
[mpm]
manager = ["flatpak", "pipx"]
```

It calls `mpm` with the `--manager flatpak` and `--manager pipx` parameters instead of `--flatpak` and `--pipx`.

It is equivalent to the previous example, but call the hidden `--manager` parameter. This parameter is not shown in the help message as it is less user-friendly.

You can still mix both syntax in the same configuration file, as well as on the command line.
````

### Ignore a manager

Setting a manager to `false` excludes it. [This user](https://github.com/matryer/xbar/issues/777) wanted `mpm` to always ignore [`pip`](managers/pip.md) to speed up execution:

```toml
[mpm]
pip = false
```

````{hint}
There is an alternative syntax to ignore managers:
```toml
[mpm]
exclude = ["pip", "pipx"]
```

It calls `mpm` with the `--exclude pip` and `--exclude pipx` parameters, which is the equivalent of `--no-pip` and `--no-pipx` options.

The `--exclude` parameter is not shown in the help message, as it is less user-friendly than the single `--no-<manager>` flags.

You can still mix both syntax in the same configuration file, as well as on the command line.
````

### Overlapping managers

`mpm` supports some overlapping package managers. Take for instance [`pacman`](managers/pacman.md) and its collection of AUR helpers like [`paru`](managers/paru.md) and [`yay`](managers/yay.md). All of these alternatives have the same source of packages as `pacman`. So updates to a single package may show up multiple times, because AUR helpers depends on `pacman` (which is always installed on the system).

You can fine-tune this behaviour by simply excluding redundant managers depending on your preferences.

For instance, if [`yay`](managers/yay.md) is your preferred helper and [`pacman`](managers/pacman.md) and [`paru`](managers/paru.md) are polluting your entries, you can setup a configuration file in `~/.config/mpm/config.toml` to exclude the other AUR helpers by default:

```toml
[mpm]
pacman = false
paru = false
```

`mpm` handles one overlap by itself. On current Fedora and RHEL, [`yum`](managers/yum.md) is a link to the binary of [`dnf5`](managers/dnf5.md) or [`dnf`](managers/dnf.md). `mpm` then skips `yum` by default, so each package shows up once. Use `mpm --yum` to select it, or exclude the other manager.

## Per-manager overrides

Each built-in manager exposes a small set of attributes (CLI names, search paths, timeouts, ...) that can be tuned from the configuration file using a `[mpm.overrides.<id>]` section. A section keyed by an ID that is not a built-in instead **defines a brand-new manager** from configuration. See {doc}`overrides` for both the override schema and the definition schema, plus the `mpm config-template` helper that prints a ready-to-paste block. Because a definition makes `mpm` run the commands you declare, read {doc}`security` first.

## Precedence

Options are resolved in this order, from highest to lowest priority:

1. Command-line flags (`--timeout 300`).
2. Environment variables (`MPM_TIMEOUT=300`).
3. Configuration file values.
4. Built-in defaults.

## Validation

Use `--validate-config` to check a configuration file for errors without running a command:

```shell-session
$ mpm --validate-config ~/.config/mpm/config.toml
Configuration file /home/user/.config/mpm/config.toml is valid.
```

This validates option names against the CLI parameters and reports unknown keys.

## Exporting the resolved configuration

`--export-config FORMAT` prints the fully-resolved configuration: every option's effective value once the config file, environment variables, and built-in defaults have been merged. It then exits without running any command. Where `--params` below is a debug table of *where* each value came from, this emits a clean document you can save straight back as a config file.

`FORMAT` is one of `toml`, `yaml`, `json`, `json5`, `jsonc`, `hjson`, `xml`, or `plist`:

```{click:run}
from meta_package_manager.cli import mpm
result = invoke(mpm, args=["--export-config", "toml"])
assert result.exit_code == 0
```

For instance, `mpm --export-config toml > ~/.config/mpm/config.toml` seeds a config file from your live setup.

## Troubleshooting

You can easily debug the way `mpm` sources its configuration with `--params`. The `Source` column says whether a value came from a configuration file, the command line, an environment variable or the built-in default:

```{click:run}
from meta_package_manager.cli import mpm
result = invoke(mpm, args=["--table-format", "vertical", "--params"])
assert result.exit_code == 0
```
