# {octicon}`key` Privilege escalation and `sudo`

Most Linux package managers need `sudo` to perform system-wide operations, and on other OSes you may be prompted for your password to install privileged payloads (a macOS cask shipping a kernel extension or a `.pkg` installer, for example):

```shell-session
$ brew install --cask macfuse
==> Caveats
macfuse requires a kernel extension to work.
If the installation fails, retry after you enable it in:
  System Preferences → Security & Privacy → General

For more information, refer to vendor documentation or this Apple Technical Note:
  https://developer.apple.com/library/content/technotes/tn2459/_index.html

==> Downloading https://github.com/osxfuse/osxfuse/releases/download/macfuse-4.2.5/macfuse-4.2.5.dmg
Already downloaded: /Users/kde/Library/Caches/Homebrew/downloads/d7961d772f16bad95962f1a780b545a5dbb4788ec6e1ec757994bb5296397b1c--macfuse-4.2.5.dmg
==> Installing Cask macfuse
==> Running installer for macfuse; your password may be necessary.
Package installers may write to any location; options such as `--appdir` are ignored.
Password:
```

## Escalation policy

Which managers escalate is decided per manager. System package managers ([`apt`](managers/apt.md), [`dnf`](managers/dnf.md), [`pacman`](managers/pacman.md), [`zypper`](managers/zypper.md), [`xbps`](managers/xbps.md), [`macports`](managers/macports.md), [`snap`](managers/snap.md), and the like) run their state-changing operations through `sudo` by default; user-level managers ([`brew`](managers/brew.md), [`npm`](managers/npm.md), [`pip`](managers/pip.md), ...) do not, and daemon-backed managers authorizing through polkit ([`flatpak`](managers/flatpak.md), [`fwupd`](managers/fwupd.md), [`pamac`](managers/pamac.md), [`pkcon`](managers/pkcon.md)) need no wrap at all. A password prompt raised by those last ones comes from polkit, not `sudo`, so a `NOPASSWD` rule does not silence it: grant a polkit rule instead.

## Choosing the escalator

`mpm` drives `sudo`, [`doas`](https://man.openbsd.org/doas) or [`run0`](https://www.freedesktop.org/software/systemd/man/latest/run0.html), picking whichever the host carries and preferring them in that order. That matters on the systems that ship no `sudo` at all: OpenBSD replaced it with `doas` in its base system, and neither Alpine nor NetBSD carries one by default, while `mpm` wraps escalating managers on all three ([`apk`](managers/apk.md), [`pkg-tools`](managers/pkg-tools.md) and [`pkgin`](managers/pkgin.md) among them). `run0` comes last of the auto-detected three because it authorizes through polkit and needs one running, so a host with a working `sudo` or `doas` keeps it. [`pkexec`](https://www.freedesktop.org/software/polkit/docs/latest/pkexec.1.html) comes after them and is rarely auto-detected: it needs a polkit rule granting `org.freedesktop.policykit.exec`, and it ships wherever polkit does, which is nearly every host that carries `sudo` anyway. SliTaz is the exception, as its `sudo` is not sudo at all, so `mpm` lands on `pkexec` there. Windows has two of its own, tried in turn: [`gsudo`](https://gerardog.github.io/gsudo/) first, because one answered `gsudo cache on` covers every later escalation of a run, then Microsoft's own `sudo`, inbox from Windows 11 `24H2` and named `win-sudo` to `--sudo-command`, which caches nothing and so raises a UAC dialog per escalation.

A `sudo` on `PATH` is checked before it is preferred, because the name does not always belong to sudo. Alpine packages [`doas-sudo-shim`](https://github.com/jirutka/doas-sudo-shim), which installs a `/usr/bin/sudo` script forwarding to `doas` and accepting `--non-interactive` out of everything `mpm` sends: escalation through it works while every credential probe fails on an unknown option, which reads as a cold cache on a host that never asks for a password. So `mpm` runs `sudo --version` first and drives `doas` directly where that does not answer as sudo. SliTaz's `/usr/bin/sudo` is a BusyBox `su -c` wrapper instead, which asks for the root password on any argument: `mpm` runs its check with no terminal attached, so the wrapper fails at once instead of waiting on a prompt nobody sees. Naming a stand-in with `--sudo-command` still drives it, with a warning: the SliTaz wrapper exits `0` whatever happened, so a failed command reads as a success.

Where no installed escalator identifies as itself, `mpm` still drives the first one it finds, since a stand-in usually escalates all the same. Windows is the exception. Microsoft's `sudo.exe` is disabled by default, and `sudo --help` then prints only how to enable it, so the binary identifies as neither POSIX `sudo` nor Sudo for Windows. A disabled `sudo.exe` escalates nothing, and it rejects the `--non-interactive` option of POSIX `sudo` as unknown. So `mpm` drives no escalator there and runs every command unescalated. A command still runs in an elevated shell, and fails in another one on the manager's own permission error.

Name one explicitly with `--sudo-command`, or with its `[mpm] sudo_command` config key:

```toml
[mpm]
sudo_command = "doas"
```

This selects the binary only. Whether a manager escalates at all stays the separate decision of `--sudo` / `--no-sudo` and each manager's own policy, described next.

```{caution}
A command escalated through `run0` outlives `mpm`. run0 hands the payload to a systemd transient service, which runs outside `mpm`'s process tree, so a run that times out or is interrupted kills the run0 client and leaves the command running as root. Measured on Arch: a `pacman --sync --refresh` that `mpm` escalated through `run0`, cut short at its timeout, left its unit active minutes later, still holding `/var/lib/pacman/db.lck` and blocking every later `pacman`. `mpm` names each such unit after itself and the manager, `mpm-<pid>-<manager>-<serial>.service`, so `systemctl list-units 'mpm-*'` finds a survivor and `systemctl stop` retires it. Neither `sudo` nor `doas` behaves this way: their children sit in `mpm`'s own process group and go with it.
```

They are not interchangeable underneath. `doas` takes short options only, so `mpm` escalates through `doas -n` where it would write `sudo --non-interactive`. It also has no way to authenticate without running a command, so the credential probe runs `doas -n true`. A rule scoped to the managers' own commands, like `permit nopass tester as root cmd /sbin/apk`, denies that probe while it runs the managers unprompted, so `mpm` then warns that they run only where a rule permits them, not that they fail. Its persistence is opt-in per rule in `doas.conf`: `mpm` therefore never refreshes a `doas` credential on a schedule, where it keeps a `sudo` one alive for the whole run. A host with none of the escalators gets one warning, and its managers run unprivileged rather than failing on a missing `sudo`.

## Escalator support

`sudo`, `doas`, `run0`, `pkexec`, `gsudo` and Microsoft's own Windows `sudo` are the backends mpm drives today. What decides whether another one can join is not escalation itself, which they all do, but the *credential probe*: mpm reads the cache before a run so no password prompt lands inside the concurrent fan-out. A backend that cannot answer "am I already authorized?" without prompting cannot be primed, and every one of its calls risks a prompt nobody is watching.

That splits the candidates in two. `sudo`, `sudo-rs` and `doas` keep a timestamp mpm can read. mpm also refreshes the `sudo` and `sudo-rs` ones, but not the `doas` one, which exists only under a `persist` rule. `run0` and `pkexec` broker authorization through polkit, where the grant is a property of the session and there is no cache to inspect, extend or keep warm. Windows is a third case again, where UAC is a consent dialog by design.

| Escalator  | Non-interactive               | Probe, no prompt                   | Per-command query  | Brands prompt | Refreshable               |
| :--------- | :---------------------------- | :--------------------------------- | :----------------- | :------------ | :------------------------ |
| `sudo`     | ✅ `--non-interactive`        | ✅ `--validate`                    | ✅ `--list --list` | ✅ `--prompt` | ✅                        |
| `sudo-rs`  | ✅                            | ✅                                 | ✅                 | ✅            | ✅                        |
| `doas`     | ✅ `-n`                       | ✅ runs `true`                     | ❌                 | ❌            | ❌                        |
| `run0`     | ✅ `--no-ask-password`        | ✅ runs `true`                     | ❌                 | ✅ `--unit`   | ❌                        |
| `pkexec`   | ✅ `--disable-internal-agent` | ✅ via `pkcheck`                   | ➖                 | ❌            | ❌                        |
| `gsudo`    | ❌                            | ✅ `status --json`, read as output | ➖                 | ❌            | ❌ cache, not a timestamp |
| `win-sudo` | ❌                            | ✅ via `reg query`, its mode only  | ➖                 | ❌            | ❌ no cache at all        |

- **`sudo-rs`** is the Rust rewrite Ubuntu ships as its default `sudo` since `25.10`, so it arrives under the same name and needs no entry of its own. It answers every argv mpm sends. Two wordings differ and mpm now covers both: `sudo --version` prints `sudo-rs <version>` rather than `Sudo version <version>`, and a `--validate` denial quotes HAL 9000 where `--list` says `may not run sudo`.

- **`run0`** ships with systemd since `256`, and `mpm` needs `257`, which added the `--pipe` and `--pty` options it passes. It fits mpm's capture model: `--pipe` keeps stdout and stderr separate and propagates the exit code. It has no `--prompt`, but since systemd `257` its polkit prompt names the transient unit, so `mpm` names that unit after itself: `Authentication is required to start transient unit 'mpm-1198.service'.` A prompt naming the command waits on [systemd/systemd#33902](https://github.com/systemd/systemd/issues/33902). The prompt itself runs under `--pty`: under `--pipe`, systemd gives the user's terminal to root, and polkit then keeps nothing of the password for the commands after it. systemd stops doing that from `262`, and from `259.9`, `260.5` and `261.3` on the stable branches ([systemd/systemd#43336](https://github.com/systemd/systemd/issues/43336)). It has no caller-side keepalive, polkit owning retention. Its refusal names neither `run0` nor a wording mpm recognizes, and a setup failure can print nothing at all ([systemd/systemd#35930](https://github.com/systemd/systemd/issues/35930)), so the exit code has to be the primary signal. It resets `HOME` to `/root` and `TERM` to `dumb`, so anything a manager needs travels through `--setenv`. systemd's polkit policy keeps the authorization a prompt buys for an active local session, and nothing for an SSH one, which `mpm` reads through `pkcheck` before it asks for a password. Before polkit `127`, that authorization serves the one `run0` call that asked, so `mpm` asks for no password there either: polkit `127` shares it with the later calls on the same terminal ([polkit-org/polkit#533](https://github.com/polkit-org/polkit/pull/533)). systemd `262` adds `-n` and `--validate` as sudo-compatible spellings ([systemd/systemd#42465](https://github.com/systemd/systemd/pull/42465)). It also inherits nothing from the caller, so `mpm` carries a forced environment across itself, splicing a `--setenv=` for each variable: without one, every escalated call would lose the `LC_ALL` that keeps its output in English, and [`ports`](managers/ports.md) the `BATCH=yes` that keeps it out of a dialog.

- **`pkexec`** is reachable through `--sudo-command pkexec`, and auto-detection rarely lands on it: it ships wherever polkit does, and those hosts carry `sudo` too. SliTaz is the exception: its `sudo` is a `su -c` wrapper that `mpm` does not drive. `pkexec` **only works where a polkit rule already grants `org.freedesktop.policykit.exec`**, because polkit's default for that action keeps no authorization: a password typed up front would cover that one call, and every later call would ask again. That is what `pkcheck` is for: polkit's own query tool answers whether the action is authorized without running or prompting, so `mpm` probes with it and declines the run on an unauthorized host instead of stopping on a prompt inside the fan-out. Grant it with a rule returning `polkit.Result.YES`:

  ```js
  // /etc/polkit-1/rules.d/49-mpm.rules
  polkit.addRule(function(action, subject) {
      if (
          action.id == "org.freedesktop.policykit.exec" &&
          subject.isInGroup("wheel")
      ) {
          return polkit.Result.YES;
      }
  });
  ```

  polkit before `0.106` reads no JavaScript rules. There, grant the action with a `.pkla` file instead, which is what SliTaz 5.0 and its polkit `0.104` take. `Identity` also accepts `unix-user:<name>`, and SliTaz needs it, its `wheel` group holding root alone:

  ```ini
  # /etc/polkit-1/localauthority/50-local.d/49-mpm.pkla
  [Run package managers as root through mpm]
  Identity=unix-group:wheel
  Action=org.freedesktop.policykit.exec
  ResultAny=yes
  ResultInactive=yes
  ResultActive=yes
  ```

  `mpm` passes `--disable-internal-agent`, so a call polkit does not authorize fails instead of prompting on the terminal inside the fan-out. A desktop session's own polkit agent still shows its dialog. From polkit `121` on, `mpm` also passes `--keep-cwd`, since pkexec otherwise runs the command in the target user's home. An older `pkexec` reads `--keep-cwd` as the program to run, so `mpm` leaves it out there and the command runs in root's home. `pkexec` clears the environment down to a list holding `LANG` and every `LC_*` variable: the forced `LC_ALL` survives it, and only [`ports`](managers/ports.md) loses its `BATCH=yes`. It takes no `--` separator: nothing needs one, because the first argument after it is already the manager's absolute path.

- **`gsudo`** and **Windows `sudo`** both gate on UAC, which is interactive by design; neither can fail instead of prompting ([microsoft/sudo#7](https://github.com/microsoft/sudo/issues/7) asks for it on the Windows one, [gerardog/gsudo#378](https://github.com/gerardog/gsudo/issues/378) on the other). `gsudo` caches credentials, but the cache is scoped to the calling process by default, so warming it from one subprocess does not carry into the next. Its `-n` means *new window*, not non-interactive, and installing it through Scoop also shims a `sudo` name that can collide with the one Windows 11 `24H2` ships. Windows `sudo` caches nothing and defaults to opening a new window, which breaks output capture, so `mpm` pins `--inline` and probes its mode instead of a cache: `--inline` errors against any other mode rather than falling back, and the mode is read from the registry rather than from `sudo config`, which words its answer in the display language. Driven on build `26100.1742` from a medium-integrity shell, the one path that really brokers an elevation, the command line reaches the child unchanged, `--preserve-env` carries a forced environment across and the exit code comes back, so [microsoft/sudo#117](https://github.com/microsoft/sudo/issues/117) does not reach the argv `mpm` assembles. What it refuses outright is a token whose elevation type is `Default`, which is what a network logon carries: an SSH or scheduled run is turned away with `You are not allowed to run sudo` however privileged it already is, so unattended Windows escalation goes through `gsudo` or nowhere.

  Driving `gsudo 2.6.1` settled what it can answer. It passes stdout and exit codes through faithfully, and `gsudo status --json` reports `IsElevated`, `IntegrityLevel` and `CacheAvailable` without ever prompting, which is the shape of a probe. What rules it out today is that `status` exits `0` whatever it finds, so the answer is only in its output, where {attr}`~meta_package_manager.sudo.Escalator.probe_args` reads an exit code alone. Failing to elevate is the reverse: it exits `999`, seen as `231` once truncated to a byte, and says `Error: Unable to connect to the elevated service.`, naming neither itself nor `sudo`.

Verified by driving each backend: `run0` and `pkexec` on Arch Linux with systemd `261` and polkit `127`, the `run0` prompt and the authorization it keeps on Fedora 44 with systemd `259` and polkit `127`, `pkexec` on SliTaz 5.0 with polkit `0.104`, `sudo-rs` on Ubuntu `26.04`, `gsudo 2.6.1` on Windows 11 `21H2`, and Windows `sudo 1.0.0` on Windows 11 `24H2`, build `26100.1742`. Note what an SSH session on Windows cannot show, and it differs per backend: OpenSSH hands a local administrator a token that is already elevated but of type `Default`, which `gsudo` reads as needing no escalation and Windows `sudo` refuses outright. Either way the UAC path appears only in the filtered token an interactive desktop session carries, so reaching it means a medium-integrity shell, launched from the Start menu or through `gsudo --integrity`. [`please`](https://github.com/edneville/please) and [`wsudo`](https://github.com/parkovski/wsudo) are further candidates nobody has assessed yet, so they have no row rather than an empty one. `wsudo` elevates on Windows through a system service of its own, with no UAC dialog.

## Controlling escalation

Override the default globally with `--sudo` / `--no-sudo`, or per manager with the `sudo` key of a [`[mpm.overrides.<id>]`](overrides.md) section:

```toml
[mpm]
sudo = false # Same as passing --no-sudo on every run.

[mpm.overrides.npm]
sudo = true # Run global npm installs through sudo.

[mpm.overrides.pacman]
sudo = false # Rootless setup: never escalate pacman.
```

The global flag has its own `[mpm] sudo` key, which sets a standing policy.

A per-manager `sudo` value wins over the global flag, so you can escalate everything with `--sudo` while keeping a single manager rootless, or the reverse.

## One prompt, up front

`mpm` [runs managers concurrently](concurrency.md) with their output muted behind a progress bar, so a `sudo` password prompt raised mid-run is easy to miss and can stall the whole command. Before a state-changing command (`install`, `upgrade`, `remove`, `sync`, `cleanup`, `restore`) that involves escalation, `mpm` therefore probes the credential cache without prompting. A manager counts only when the command reaches one of its privileged operations, which its page lists: with `sudo = true` forced on [`gem`](managers/gem.md), `mpm sync` asks for no password, because `gem` syncs without root. When each package names its manager, no other manager counts: `mpm install pkg:uv/papaya` asks for no password, because it runs [`uv`](managers/uv.md) alone. `upgrade` and `remove` look for each package before they ask, so only the managers that have it count. In the same way, `restore` counts only the managers that have a package in its file. A manager that the [cooldown](cooldown.md) skips does not count either. A manager that runs `sudo` itself counts on its policy alone. [`cask`](managers/cask.md) is the exception: Homebrew drops the cached credentials before its own `sudo`, so a password typed up front cannot serve it, and it never counts. A cache found warm (a prior `sudo --validate`, a `NOPASSWD` rule, a recent privileged command) is silently kept fresh for the rest of the run, and every escalated call spends it: no prompt at all. While that keepalive runs, the terminal holds live `sudo` credentials, so anyone at the keyboard can interrupt `mpm` and reuse them until they expire: the same exposure as any pre-authenticated `sudo` session, worth knowing before walking away from a long run.

The decision path, from the up-front probe to the end of the run:

```mermaid
flowchart TD
    begin(["Mutating subcommand: install, upgrade,<br/>remove, sync, cleanup, restore"]) --> skip{"Running as root,<br/>dry run or plan,<br/>or nothing escalates?"}
    skip -->|"yes"| bare["No sudo machinery:<br/>managers run as themselves"]
    skip -->|"no"| audit["Tamper audit: warn on an escalated<br/>binary that others can modify"]
    audit --> pick{"Which escalator does<br/>the host carry?"}
    pick -->|"none"| noesc["One warning:<br/>escalations run unprivileged"]
    pick -->|"sudo, doas, run0, pkexec,<br/>gsudo or Windows sudo"| probe["Probe its credential cache,<br/>without prompting"]
    probe -->|"warm"| keepalive["Silent keepalive: every escalated call<br/>spends the cache, refreshed<br/>until the run ends"]
    probe -->|"cold: sudoers<br/>denies the user"| denied["One warning, no prompt:<br/>escalations fail fast"]
    probe -->|"cold:<br/>no terminal"| notty["One warning:<br/>escalations fail fast"]
    probe -->|"cold:<br/>on a terminal"| who{"Does mpm itself<br/>escalate a manager?"}
    who -->|"yes"| kept{"Would polkit keep the<br/>authorization past a prompt?"}
    who -->|"no: internal<br/>escalators only"| stall["No prompt: the 30 s stall notice<br/>flags a hidden mid-run prompt"]
    kept -->|"no: auth_admin, or run0<br/>under polkit before 127"| nokeep["One warning naming the fix:<br/>escalations fail fast"]
    kept -->|"yes, or not a<br/>polkit escalator"| prompt["One branded password prompt<br/>for the whole run"]
    prompt -->|"authenticated"| reprobe{"Probe again: does the<br/>authorization hold?"}
    reprobe -->|"yes"| keepalive
    reprobe -->|"no: doas without persist,<br/>polkit under auth_admin"| nokeep
    prompt -->|"refused"| failed["One warning:<br/>escalations may fail"]
    keepalive -->|"credentials dropped mid-run:<br/>Homebrew resets them on purpose"| dropped["One warning:<br/>stall notices re-arm"]
    dropped -->|"a new sudo authentication<br/>in the same terminal"| keepalive
```

Only a cold cache, on an interactive terminal, leads to a prompt: a notice names the managers about to escalate and the subcommand, then a single branded `sudo` prompt authenticates once for the whole run, so nothing blocks in the fan-out:

```shell-session
$ mpm upgrade
apt, deb-get need administrator rights to upgrade.
[mpm] password for kevin (running apt, deb-get):
```

The prompt names the account whose password `sudo` accepts, which is not always the caller. A `targetpw`, `rootpw` or `runaspw` policy asks for a different one, and openSUSE ships `Defaults targetpw`, so the same prompt reads `password for root` there.

The prompt authorizes its own command, and the escalator's policy decides whether that authorization carries over to the commands after it. `doas` keeps nothing without `persist`, and polkit keeps nothing under `auth_admin`, which is what `pkexec` gets by default and `run0` gets over SSH. So `mpm` probes again after the prompt. When the authorization did not hold, one warning names what the host needs, and the escalated commands fail fast instead of asking again inside the run. For `pkexec` and `run0`, polkit says ahead of the prompt whether it would keep the authorization, so under `auth_admin`, and for `run0` under a polkit older than `127`, `mpm` asks for no password at all.

With `--progress-format json`, a program that runs `mpm` in a pseudo-terminal gets a [`waiting-for-password` event](output-formats.md#progress-events) for that prompt, and for the one of a [manager that escalates internally](#managers-escalating-internally).

Off a terminal (a pipe, CI, the [bar plugin](https://mpm.run/app/bar-plugin/) or the [GNOME Shell extension](https://mpm.run/app/gnome-shell/)), `mpm` cannot prompt: a warning names the managers needing root, and they fail fast with a clear error instead of hanging. That warning, and the error of each failed call, close on what the escalator's policy needs: a `NOPASSWD` rule for `sudo`, `persist` or `nopass` in `doas.conf`, a polkit grant for `run0` and `pkexec`. To escalate unattended, configure a `NOPASSWD` rule for the managers' commands: `mpm` then asks `sudo --list --list` which rule runs each escalated command, and proceeds silently when each of these rules carries `NOPASSWD`. That second question is needed because `sudo --validate` answers a different one: it refuses whenever *any* matching `sudoers` entry wants a password, so a `NOPASSWD` rule reads as a cold cache as soon as a distribution's stock `ALL ALL=(ALL) ALL` sits beside it, which is what openSUSE ships. The exit code of `sudo --list` cannot answer it either: `sudo` lists without a password as soon as one rule of the user carries `NOPASSWD`, like the rules Omarchy installs for its own helpers. `sudo` before `1.9.15` and `sudo-rs` print no rule, so `mpm` reads their exit code. A prior `sudo --validate` also works, but only from the same terminal session `mpm` runs in: under sudo's default terminal-keyed timestamps, credentials cached in one terminal do not carry to a `mpm` launched without one (a desktop frontend, a CI step), so `NOPASSWD` is the robust choice there.

Write that rule through `visudo`, which validates the file before installing it: a syntax error saved straight into `sudoers` locks the account out of `sudo` entirely. `visudo` runs whatever `EDITOR` names, so an append needs no interactive editor:

```shell-session
$ echo '%wheel ALL=(ALL:ALL) NOPASSWD: ALL' | sudo EDITOR='tee -a' visudo
%wheel ALL=(ALL:ALL) NOPASSWD: ALL
```

Append it to `/etc/sudoers` rather than dropping it into `/etc/sudoers.d`, or check afterwards that it took effect. Order decides which rule wins, and `sudoers(5)` states it plainly: "*Where there are multiple matches, the last match is used (which is not necessarily the most specific match)*". An `@includedir /etc/sudoers.d` splices each drop-in in at the position of that directive, so a stock `%wheel ALL=(ALL:ALL) ALL` sitting after it silently restores the password prompt and the drop-in reads as if it were never written. `sudo --list --list`, followed by the path of a manager, prints the rule that applies to it, which is the rule `mpm` reads.

One tool undoes the priming from inside the run. Homebrew resets the `sudo` timestamp on purpose: [at the start of every command](https://github.com/Homebrew/brew/blob/6bf9a47106220bc907579a9aa7c47faac070ea40/Library/Homebrew/brew.sh#L651-L655) before `7.0.8`, and [when a command first needs `sudo`](https://github.com/Homebrew/brew/blob/357e0b1b4e2b30a8e67fcee28058ef2b9057384d/Library/Homebrew/system_command.rb#L145-L155) since. So a run mixing [`brew`](managers/brew.md) or [`cask`](managers/cask.md) with escalating managers can lose its credentials mid-flight. `mpm` warns when its background refresh finds them gone, and the managers escalating internally regain their hidden-prompt notice. A `NOPASSWD` rule is immune to the reset.

The probe also reads `sudo`'s answer: a user the `sudoers` policy does not authorize at all gets one warning and no password prompt, since a password could not change the answer.

## Checking escalation

`mpm doctor` opens on a report of how escalation stands: the escalator `mpm` drives and the ones it passed over, the installed release where an option depends on it, whether the credentials are ready, whether a password prompt would hold for the whole run, and the fix when they are not. The report never prompts, and never changes the exit code. It also runs where no selected manager has a diagnostic verb, and is then the whole diagnosis. That is the case on SliTaz 5.0, here for a user polkit grants nothing:

```shell-session
$ mpm doctor
Privilege escalation:
Escalator: pkexec at /usr/bin/pkexec, detected.
Skipped: the sudo on PATH does not identify as sudo.
Release: 0.104, too old for --keep-cwd.
Credentials: a password is needed (Authorization requires authentication and -u wasn't passed.).
Prompt: the authorization would not hold past it, so mpm asks for no password.
Fix: Grant `org.freedesktop.policykit.exec` with a polkit rule, or with a `.pkla` file before polkit `0.106`.
Escalated by mpm: tazpkg.
```

For a script, `mpm --table-format json doctor` prints this report as [the `escalation` entry of a JSON document](output-formats.md#json).

## Managers escalating internally

Some managers run `sudo` from inside their own commands: on macOS, [`brew`](managers/brew.md) escalates while installing a cask with a privileged payload (the `macfuse` example above) and [`fink`](managers/fink.md) re-execs its root commands through `sudo`, while on Linux [`am`](managers/am.md) calls `sudo` or `doas` itself for the steps that need it, the AUR helpers call `sudo pacman` for their privileged phases, [`pacstall`](managers/pacstall.md) re-execs itself through `sudo pacstall`, [`shelly`](managers/shelly.md) calls `sudo` from inside every mutating verb, and [`topgrade`](managers/topgrade.md) drives each privileged step through its own per-step `sudo`. `mpm` never wraps these managers in `sudo` (`brew` even refuses to run as root, and `topgrade` warns and prompts when launched as root), and most of their runs never escalate, so a stock `mpm upgrade` does not pre-authenticate for them: prompting on every run would be worse than the rare mid-run prompt it avoids.

Three mechanisms cover that rare prompt instead. When the up-front probe finds the credential cache already warm, the keepalive is armed for internal escalators too, and their command stays in the session of the terminal, so their mid-run `sudo` spends the cache silently. [`cask`](managers/cask.md) is the exception: Homebrew drops the cache before its own `sudo`, so `mpm` handles it as on a cold cache, whatever the cache holds. On a cold cache, such a manager is held back from the concurrent batch and run last, on its own ([why](concurrency.md#managers-that-escalate-on-their-own)), and its call runs without a spinner, naming itself once on a static line instead, which says it may ask for your password. That covers every state-changing operation of such a manager, `sync` and `cleanup` included. `cask` alone keeps both concurrent, because `brew update` and `brew cleanup` never escalate. The prompt the tool prints therefore lands on a fresh line of a still terminal, to be answered:

```shell-session
$ mpm install macfuse
(...)
· cask.install: brew install --quiet macfuse (may ask for your password)
Password:
```

`mpm` writes nothing below that prompt while it waits, so the cursor stays right after it. `sudo` turns the terminal's echo off for as long as it reads a password, and that is how `mpm` knows the prompt is on screen. A call that stays silent for 30 seconds with no such prompt draws a warning. The password may then be asked where the terminal does not show it, like the dialog of a `SUDO_ASKPASS` helper:

```shell-session
$ mpm install macfuse
(...)
· cask.install: brew install --quiet macfuse (may ask for your password)

warning:cask.install: No output for 30s: may be waiting on a hidden password prompt. Last output: "==> Running installer for macfuse; your password may be necessary."
```

A prompt nobody answers ends the call at its timeout. The warning says so, and the `✘` line of the call names the cause:

```shell-session
warning:cask.install: Timed out after 500s on an unanswered password prompt. Run the command again and answer the prompt.
✘ cask.install: macfuse (no password) (8:20)
```

`mpm` then gives the terminal its echo back, which the killed prompt had turned off.

On macOS, whose `sudo` has no prompt timeout, an unanswered prompt ends this way. A `sudo` built with the upstream default gives up after 5 minutes. The manager then fails with its own message, and `mpm` adds the same advice and the same `no password` detail.

Either way, the [report of what an upgrade changed](augmentations.md#a-report-of-what-each-command-changed) lists each package the call left outdated as `no password`.

To authenticate up front instead, opt the manager in with a scoped `sudo = true` override:

```toml
[mpm.overrides.fink]
sudo = true # Authenticate up front, before any privileged command.
```

or scope the global flag to the manager: `mpm --fink --sudo upgrade`. Prefer these to a bare `mpm --sudo upgrade`, which is broader than it looks: the global flag covers every selected manager, and also activates dormant privileged markers like those of [`pip`](managers/pip.md), [`npm`](managers/npm.md), [`gem`](managers/gem.md) and [`cpan`](managers/cpan.md), wrapping their system-scope installs in `sudo`. Left dormant, those markers still pay off on failure: an operation carrying one that dies on a permission error (a root-owned npm prefix, a system Ruby) draws a warning naming this scoped opt-in, right after the tool's own account of the refusal.

A password typed up front does not hold for [`brew`](managers/brew.md) and [`cask`](managers/cask.md): Homebrew drops the cached credentials before its own `sudo`, so its prompt still comes, at the end of the run. Only a `NOPASSWD` rule spares that prompt. A forced `sudo` therefore asks no password for `cask`, and a warning says the policy does nothing for it.

## Running `mpm` itself as root

On Linux you may instead install and run `mpm` under `sudo`, so every manager it drives is already privileged, and `mpm` wraps none of their commands in an escalator:

```shell-session
$ sudo uv tool install meta-package-manager
(...)
$ sudo mpm upgrade
(...)
```

## Security

Escalating a manager runs its binary, and every install script of the packages it touches, as root. `mpm` only escalates the managers that require it or that you have opted in, and it warns when a `sudo` override is read from an untrusted config source. See [the security model](security.md) for the trust rules behind this.
