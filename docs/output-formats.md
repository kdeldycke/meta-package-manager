# {octicon}`table` JSON & CSV exports

The `installed`, `outdated`, `orphans`, and `search` subcommands render their results as a configurable table. The default is a Unicode-bordered box (`rounded-outline`), but the `--table-format` global option lets you swap in any [serialization format supported by click-extra](https://kdeldycke.github.io/click-extra/table.html#table-formats), including JSON and CSV for downstream piping. The report that `install`, `remove`, `upgrade`, `restore` and `cleanup --orphans` close on takes the same option: see [the report of what each command changed](augmentations.md#a-report-of-what-each-command-changed).

`--table-format` is the ad-hoc piping corner of `mpm`'s data exports. For snapshotting the installed inventory in a re-installable shape, see {doc}`dump`; for a supply-chain inventory in SPDX or CycloneDX, see {doc}`sbom`.

`installed`, `outdated`, and `orphans` also accept an optional `QUERY` argument to restrict the listing to packages whose ID or name matches it (`mpm installed rich`). The match is fuzzy by default (case-insensitive, tokenized), reusing `mpm search`'s semantics; pass `--exact` for a verbatim match.

## JSON

```shell-session
$ mpm --table-format json installed > installed_package.json
```

```shell-session
$ jq . installed_package.json
```

```json
{
  "pip": {
    "id": "pip",
    "name": "Python pip",
    "packages": [
      {
        "id": "arrow",
        "name": null,
        "installed_version": "1.2.3"
      },
      {
        "id": "boltons",
        "name": null,
        "installed_version": "21.0.0"
      }
    ],
    "errors": []
  },
  "vscode": {
    "id": "vscode",
    "name": "Visual Studio Code",
    "packages": [
      {
        "id": "charliermarsh.ruff",
        "name": null,
        "installed_version": "2023.6.0"
      },
      {
        "id": "ExecutableBookProject.myst-highlight",
        "name": null,
        "installed_version": "0.11.0"
      },
      {
        "id": "GitHub.copilot",
        "name": null,
        "installed_version": "1.73.8685"
      }
    ],
    "errors": []
  }
}
```

The JSON output is grouped by manager. Each manager block carries an `errors` array so callers can detect partial failures without scraping stderr.

`mpm doctor` prints text, not a table. With a serialization format like JSON, its whole report is one document instead:

```shell-session
$ mpm --pip --table-format json doctor
```

```json
{
  "escalation": {
    "escalator": null,
    "ready": true,
    "report": "Running as root: no command needs an escalator."
  },
  "pip": {
    "id": "pip",
    "name": "Python pip",
    "result": "ok",
    "output": "No broken requirements found.",
    "install_root": {
      "path": "/usr/local/lib/python3.14/site-packages",
      "owner": "root"
    },
    "errors": []
  }
}
```

- `escalation` describes the host. `ready` is `true` when an escalated command runs with no password prompt, and `report` holds the lines of [the text report](sudo.md#checking-escalation).
- `result` is `ok`, `failed`, or `none` for a manager with no diagnostic command.
- `output` is what that command printed.
- `install_root` is the folder that the manager installs into, with its owner. It is `null` for a manager that `mpm` cannot ask.

The exit code is the one of the text report: `1` when a manager reports problems, unless `-0`/`--zero-exit` is set.

## CSV

```shell-session
$ mpm --table-format csv installed > installed_package.csv
```

```shell-session
$ cat installed_package.csv
```

```text
Package ID,Name,Manager,Installed version
arrow,,pip,1.2.3
boltons,,pip,21.0.0
charliermarsh.ruff,,vscode,2023.6.0
ExecutableBookProject.myst-highlight,,vscode,0.11.0
GitHub.copilot,,vscode,1.73.8685
```

CSV flattens the per-manager grouping into one row per package, with `Manager` as a column.

## Progress events

The formats above print the result at the end of a run. A program that shows the run while it works, like a graphical front end, adds `--progress-format json`:

```shell-session
$ mpm --apt --table-format json --progress-format json upgrade --all > report.json
```

`mpm` then prints one JSON object per line on stderr, in place of its spinners and its result lines. These are some of the events of that run:

```json
{"event": "waiting-for-password", "manager": "apt"}
{"event": "started", "manager": "apt", "operation": "upgrade_all", "command": "sudo --non-interactive /usr/bin/apt --quiet --yes upgrade"}
{"event": "output", "manager": "apt", "line": "Reading package lists..."}
{"event": "output", "manager": "apt", "line": "Building dependency tree..."}
{"event": "finished", "manager": "apt", "operation": "upgrade_all", "exit": 0, "seconds": 3.914}
{"event": "outcome", "manager": "apt", "operation": "upgrade_all", "package": null, "status": "ok", "detail": "2 upgraded, 483 still outdated", "seconds": 4.514, "done": 1, "total": 1}
```

| Event                  | Prints when                                                   | Keys, after `event` and `manager`                                      |
| :--------------------- | :------------------------------------------------------------ | :--------------------------------------------------------------------- |
| `started`              | A command of the manager starts.                              | `operation`, `command`                                                 |
| `output`               | A command that changes the system prints a line.              | `line`                                                                 |
| `waiting-for-password` | A password prompt waits for an answer.                        |                                                                        |
| `finished`             | A command of the manager ends.                                | `operation`, `exit`, `seconds`                                         |
| `outcome`              | The operation ends, for the whole manager or for one package. | `operation`, `package`, `status`, `detail`, `seconds`, `done`, `total` |

- `status` is `ok`, `failed` or `skipped`. To find a failure, read `status` and not `exit`: `npm outdated` exits `1` when it finds an update.
- `done` out of `total` gives a progress bar. `install` can try a package on several managers: each try has its own outcome, and `done` counts the package once.
- A key with no value is `null`, like the `exit` of a command that `mpm` stopped at its timeout.
- An operation can run more than one command. The run above also read the installed versions, before and after the upgrade, for its report.
- The version checks at the start of a run have no event. Neither has a command that `--dry-run` or `--plan` does not run.
- Log messages and password prompts share stderr with the events, so skip each line that is not a JSON object.
- `mpm` can ask for a password only on a terminal, so run it in a pseudo-terminal to get that prompt and its event. Without one, [the escalated commands fail fast](sudo.md#one-prompt-up-front).

The events print with every `--table-format`. `--no-progress` and `--accessible` do not stop them.

## Accessibility

For screen readers, pass `--accessible` (or set `ACCESSIBLE=1` in the environment) to strip ANSI colors, render tables without borders, and stop the progress output (see [the accessibility section](configuration.md#accessibility)). This switch is independent of `--table-format`: `mpm --accessible --table-format json installed` still emits JSON, just without color codes interleaved in log messages.

## See also

- {doc}`dump` — richer TOML and Brewfile snapshots that preserve manager structure for replay.
- {doc}`sbom` — SPDX/CycloneDX exports targeted at supply-chain inventory work rather than ad-hoc piping.
