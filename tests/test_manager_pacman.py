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
"""Host checks of the `pacman` family that need no `pacman` binary."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from extra_platforms.pytest import skip_windows

from meta_package_manager.capabilities import Operations, implements
from meta_package_manager.managers import pacman
from meta_package_manager.managers.pacman import (
    Aura,
    DkpPacman,
    Pacaur,
    Pacman,
    Paru,
    Pikaur,
    Trizen,
    Yay,
)

from .fake_manager import FakeManager

GUARDED_MANAGERS = (Aura, Pacaur, Pacman, Paru, Pikaur, Trizen, Yay)
"""The system `pacman` and the AUR helpers that hand their upgrades to it."""

SKIPPED_MANAGERS = tuple(m for m in GUARDED_MANAGERS if m is not Yay)
"""The guarded managers that skip `upgrade --all`: `Yay` upgrades the AUR alone."""


@pytest.fixture
def guard(monkeypatch, tmp_path):
    """Move the Omarchy update guard and its override into `tmp_path`.

    Returns both paths, neither of which exists yet.
    """
    hook = tmp_path / "share" / "00-omarchy-update-guard.hook"
    override = tmp_path / "etc" / "00-omarchy-update-guard.hook"
    hook.parent.mkdir()
    override.parent.mkdir()
    monkeypatch.setattr(pacman, "OMARCHY_UPDATE_GUARD", hook)
    monkeypatch.setattr(pacman, "OMARCHY_UPDATE_GUARD_OVERRIDE", override)
    return hook, override


@pytest.mark.parametrize("manager_class", SKIPPED_MANAGERS)
def test_omarchy_guard_skips_upgrade_all(manager_class, guard):
    """The hook file alone decides."""
    hook, _ = guard
    manager = manager_class()

    assert manager.upgrade_all_skip_reason is None

    hook.touch()
    assert manager.upgrade_all_skip_reason == (
        f"Omarchy's update guard ({hook}) aborts each full upgrade that "
        "`omarchy update` did not start. Run `omarchy update` instead."
    )


@pytest.mark.parametrize("manager_class", GUARDED_MANAGERS)
def test_overridden_guard_leaves_upgrade_all_to_pacman(manager_class, guard):
    """A file of the same name in the override directory replaces the hook."""
    hook, override = guard
    hook.touch()
    override.write_text("[Trigger]\n", encoding="UTF-8")

    assert manager_class().upgrade_all_skip_reason is None


@skip_windows
@pytest.mark.parametrize("manager_class", GUARDED_MANAGERS)
def test_disabled_guard_leaves_upgrade_all_to_pacman(manager_class, guard):
    """A symlink to the null device disables the hook."""
    hook, override = guard
    hook.touch()
    override.symlink_to(os.devnull)

    assert manager_class().upgrade_all_skip_reason is None


def test_dkp_pacman_ignores_omarchy_guard(guard):
    """devkitPro's `pacman` never runs the hooks of the system `pacman`."""
    hook, _ = guard
    hook.touch()

    assert DkpPacman().upgrade_all_skip_reason is None


@pytest.fixture
def yay(monkeypatch):
    """A `Yay` whose binary resolves on any host."""
    manager = Yay()
    monkeypatch.setattr(manager, "cli_path", Path("/usr/bin/yay"), raising=False)
    return manager


def test_yay_upgrades_the_aur_alone_under_the_guard(yay, guard):
    """The guard narrows the full upgrade and never skips it."""
    hook, override = guard
    full_upgrade = ("--sync", "--refresh", "--sysupgrade")
    aur_upgrade = ("--sync", "--sysupgrade", "--aur")

    assert yay.upgrade_all_cli()[-3:] == full_upgrade

    hook.touch()
    assert yay.upgrade_all_skip_reason is None
    assert yay.upgrade_all_cli()[-3:] == aur_upgrade

    override.write_text("[Trigger]\n", encoding="UTF-8")
    assert yay.upgrade_all_cli()[-3:] == full_upgrade


def test_yay_lists_the_aur_alone_under_the_guard(yay, guard, capture_run_cli):
    """The listing follows the upgrade, and reads the release age yay appends.

    The output is a capture of yay `13.0.1` on Omarchy `4.5.0`.
    """
    hook, _ = guard
    calls = capture_run_cli(yay, "pfetch 1.10.0-1 -> 1.11.0-1 [167d18h]\n")

    list(yay.outdated)
    assert calls == [("--query", "--upgrades")]

    calls.clear()
    hook.touch()
    packages = list(yay.outdated)
    assert calls == [("--query", "--upgrades", "--aur")]
    assert [package.id for package in packages] == ["pfetch"]
    assert str(packages[0].installed_version) == "1.10.0-1"
    assert str(packages[0].latest_version) == "1.11.0-1"


PACMAN_SUBCLASSES = (Aura, DkpPacman, Pacaur, Paru, Pikaur, Trizen, Yay)
"""The managers that inherit the upgrade listing of `Pacman`."""

BIN_DIR = Path("/usr/bin")
"""The folder that holds each binary the fixtures resolve.

Windows writes this path with backslashes, so each expected command takes its
binary from here, never from a string literal.
"""


@pytest.fixture
def system_pacman(monkeypatch):
    """A `Pacman` whose binary and `checkupdates` resolve on any host."""
    manager = Pacman()
    monkeypatch.setattr(manager, "cli_path", BIN_DIR / "pacman", raising=False)
    monkeypatch.setattr(manager, "which", lambda name: BIN_DIR / name)
    return manager


def _record_commands(monkeypatch, manager, output: str = "") -> list[tuple[str, ...]]:
    """Replace `run_cli` with a recorder of the whole commands it would run."""
    commands: list[tuple[str, ...]] = []

    def fake_run_cli(*args, **kwargs):
        commands.append(manager.build_cli(*args, **kwargs))
        return output

    monkeypatch.setattr(manager, "run_cli", fake_run_cli)
    return commands


def test_pacman_lists_upgrades_with_checkupdates(system_pacman, monkeypatch):
    """The script gets no argument of `pacman`.

    The output is a capture of `pacman-contrib` `1.13.1` on Omarchy `4.6.2`.
    """
    commands = _record_commands(
        monkeypatch,
        system_pacman,
        "linux-omarchy-xpadneo 7.3.8-27 -> 7.3.8-28\nomarchy 4.6.2-1 -> 4.6.3-1\n",
    )

    packages = list(system_pacman.outdated)

    assert commands == [(str(BIN_DIR / "checkupdates"), "--nocolor")]
    assert [
        (package.id, str(package.installed_version), str(package.latest_version))
        for package in packages
    ] == [
        ("linux-omarchy-xpadneo", "7.3.8-27", "7.3.8-28"),
        ("omarchy", "4.6.2-1", "4.6.3-1"),
    ]


def test_pacman_without_checkupdates_reads_its_databases(system_pacman, monkeypatch):
    """Without `pacman-contrib`, `pacman` compares against its own databases."""
    monkeypatch.setattr(system_pacman, "which", lambda name: None)
    commands = _record_commands(monkeypatch, system_pacman)

    list(system_pacman.outdated)

    assert commands == [
        (
            str(BIN_DIR / "pacman"),
            "--noconfirm",
            "--color",
            "never",
            "--query",
            "--upgrades",
        )
    ]


def test_extra_args_keep_the_pacman_query(system_pacman, monkeypatch):
    """The arguments a user sets for `outdated` go to `pacman`, never to the script."""
    monkeypatch.setattr(
        system_pacman,
        "operation_extra_args",
        {"outdated": ("--dbpath", "/var/lib/pacman-alt")},
    )
    commands = _record_commands(monkeypatch, system_pacman)

    list(system_pacman.outdated)

    assert commands == [
        (
            str(BIN_DIR / "pacman"),
            "--noconfirm",
            "--color",
            "never",
            "--query",
            "--upgrades",
            "--dbpath",
            "/var/lib/pacman-alt",
        )
    ]


LISTINGS = {
    Aura: [("--query", "--upgrades"), ("--aursync", "--sysupgrade", "--dryrun")],
    DkpPacman: [("--query", "--upgrades")],
    Pacaur: [("--query", "--upgrades")],
    Paru: [("--query", "--upgrades")],
    Pikaur: [("--query", "--upgrades")],
    Trizen: [("--query", "--upgrades"), ("--query", "--upgrades", "--aur")],
    Yay: [("--query", "--upgrades")],
}
"""The commands of `mpm outdated`, which read the AUR too for each AUR helper."""


@pytest.mark.parametrize("manager_class", PACMAN_SUBCLASSES)
def test_subclasses_never_run_checkupdates(
    manager_class, guard, monkeypatch, capture_run_cli
):
    """Each subclass asks its own binary, even with `checkupdates` installed."""
    manager = manager_class()
    monkeypatch.setattr(manager, "which", lambda name: BIN_DIR / name)
    calls = capture_run_cli(manager)

    list(manager.outdated)

    assert calls == LISTINGS[manager_class]


@pytest.mark.parametrize(
    ("manager_class", "row"),
    (
        pytest.param(
            Pacaur,
            ":: aur   gnome-cowsay      1.8.0-1   ->  1.9.1-1      ",
            id="pacaur",
        ),
        pytest.param(
            Pacaur,
            ":: aur   gnome-cowsay      1.8.0-1   ->  1.9.1-1      [ ignored ]",
            id="pacaur-ignored",
        ),
        pytest.param(Pacaur, "gnome-cowsay 1.8.0-1 -> 1.9.1-1", id="pacaur-unreleased"),
        pytest.param(
            Pikaur,
            " gnome-cowsay                     1.8.0-1         -> 1.9.1-1",
            id="pikaur",
        ),
        pytest.param(
            Pikaur,
            " gnome-cowsay [orphaned]          1.8.0-1         -> 1.9.1-1"
            " [outofdate: 2023/12/26]",
            id="pikaur-orphaned",
        ),
        pytest.param(
            Pikaur,
            " aur/gnome-cowsay [orphaned]      1.8.0-1         -> 1.9.1-1"
            " [outofdate: 2023/12/26]",
            id="pikaur-origin",
        ),
        pytest.param(Trizen, "gnome-cowsay 1.8.0-1 -> 1.9.1-1", id="trizen"),
    ),
)
def test_outdated_row_of_an_aur_helper(manager_class, row, monkeypatch):
    """Each helper has a layout of its own, and one row is one package.

    The rows are captures of pacaur `4.8.6`, pikaur `1.34` and trizen `1.68`. The
    unreleased pacaur prints the rows of `pacman`.
    """
    manager = manager_class()
    aur_listing = LISTINGS[manager_class][-1]
    monkeypatch.setattr(
        manager, "run_cli", lambda *args, **kwargs: row if args == aur_listing else ""
    )

    assert [
        (package.id, str(package.installed_version), str(package.latest_version))
        for package in manager.outdated
    ] == [("gnome-cowsay", "1.8.0-1", "1.9.1-1")]


@pytest.mark.parametrize(
    ("operation", "expected"),
    (
        pytest.param(lambda m: list(m.installed), ("-Q",), id="installed"),
        pytest.param(lambda m: list(m.outdated), ("-Q", "-u"), id="outdated"),
        pytest.param(
            lambda m: list(m.orphans), ("-Q", "--deps", "--unrequired"), id="orphans"
        ),
        pytest.param(
            lambda m: list(m.search("cowsay", extended=False, exact=True)),
            ("-S", "--search", "^cowsay$"),
            id="search",
        ),
        pytest.param(lambda m: m.install("cowsay"), ("-S", "cowsay"), id="install"),
        pytest.param(
            lambda m: m.mark_explicit("cowsay"),
            ("-D", "--asexplicit", "cowsay"),
            id="mark_explicit",
        ),
        pytest.param(
            lambda m: m.run(*m.upgrade_all_cli()), ("-S", "-y", "-u"), id="upgrade_all"
        ),
        pytest.param(
            lambda m: m.run(*m.upgrade_one_cli("cowsay")),
            ("-S", "cowsay"),
            id="upgrade",
        ),
        pytest.param(lambda m: m.remove("cowsay"), ("-R", "cowsay"), id="remove"),
        pytest.param(
            lambda m: m.remove_orphan("cowsay"),
            ("-R", "--recursive", "cowsay"),
            id="remove_orphan",
        ),
        pytest.param(lambda m: m.run(*m.doctor_cli()), ("-D", "--check"), id="doctor"),
    ),
)
def test_pacaur_operation_is_a_short_option(operation, expected, monkeypatch):
    """pacaur gives `--sync` and the other long operations another meaning."""
    manager = Pacaur()
    binary = BIN_DIR / "pacaur"
    monkeypatch.setattr(manager, "cli_path", binary, raising=False)
    commands = []
    monkeypatch.setattr(manager, "run", lambda *args, **_: commands.append(args) or "")

    operation(manager)

    assert commands == [(str(binary), "--noconfirm", "--color", "never", *expected)]


TRIZEN_NOTES = (
    ":: gnome-cowsay has been flagged out-of-date!",
    ":: gnome-cowsay is unmaintained!",
    ":: gnome-cowsay -- ignoring package upgrade (1.8.0-1 => 1.9.1-1)",
    ":: yay-bin-debug was not found in AUR -- skipping",
    ":: Package yay-bin-debug was not found in AUR -- skipping",
)
"""The notes of trizen `1.68` about a package, and one of trizen `1.43` at the end."""

TRIZEN_ERRORS = (
    (
        ":: Unable to GET https://aur.archlinux.org/rpc?v=5&type=multiinfo"
        "&arg[]=yay-bin ==> 500 Can't connect to aur.archlinux.org:443 "
        "(Connection refused)"
    ),
    ":: Unable to get info for AUR packages...",
)
"""What trizen says when it cannot reach the AUR."""


@pytest.mark.parametrize(
    "errors",
    (
        pytest.param((), id="notes"),
        pytest.param(TRIZEN_ERRORS, id="offline"),
    ),
)
def test_trizen_fails_on_an_unreachable_aur_alone(errors, monkeypatch):
    """A note about a package is no failure, but an AUR out of reach is one.

    trizen exits `1` in both cases, as it lists no AUR update. A stand-in command
    sends the lines through the failure gate of the executor.
    """
    stderr = "\n".join((*TRIZEN_NOTES, *errors)) + "\n"
    manager = FakeManager()
    monkeypatch.setattr(manager, "stderr_noise", Trizen.stderr_noise)

    manager.run_cli("-c", f"import sys; sys.stderr.write({stderr!r}); sys.exit(1)")

    assert [failure.error for failure in manager.cli_errors] == (
        ["\n".join(errors)] if errors else []
    )


@skip_windows
@pytest.mark.parametrize(
    ("exit_code", "stderr", "errors"),
    (
        pytest.param(2, "", 0, id="up-to-date"),
        pytest.param(1, "==> ERROR: Cannot fetch updates", 1, id="offline"),
    ),
)
def test_checkupdates_reports_through_its_exit_code(
    exit_code, stderr, errors, tmp_path, monkeypatch
):
    """Exit `2` is an empty list, and only a message on `<stderr>` is an error.

    The message is the one `pacman-contrib` `1.13.1` prints when it cannot reach a
    mirror.
    """
    script = tmp_path / "checkupdates"
    script.write_text(
        f"#!/bin/sh\nprintf '%s' '{stderr}' >&2\nexit {exit_code}\n", encoding="UTF-8"
    )
    script.chmod(0o755)
    manager = Pacman()
    monkeypatch.setattr(manager, "which", lambda name: script)

    assert list(manager.outdated) == []
    assert len(manager.cli_errors) == errors


@pytest.mark.parametrize("manager_class", (Pacman, *PACMAN_SUBCLASSES))
def test_no_refresh_without_an_upgrade(manager_class):
    """No manager of the family refreshes its sync databases alone.

    A refresh with no full upgrade after it starts a partial upgrade.
    """
    assert not implements(manager_class, Operations.sync)
    assert "sync" not in manager_class.privileged_operations
    assert "sync" in manager_class.operation_notes


CLEANUPS = {
    Aura: ["yes | aura --sync --clean --clean"],
    DkpPacman: ["yes | dkp-pacman --color never --sync --clean --clean"],
    Pacaur: [
        "yes | pacaur --color never --repo -S -c -c",
        "pacaur --noconfirm --color never --aur -S -c -c",
    ],
    Pacman: ["yes | pacman --color never --sync --clean --clean"],
    Paru: [
        "yes | paru --color never --repo --sync --clean --clean",
        "paru --noconfirm --color never --aur --sync --clean --clean",
    ],
    Pikaur: ["pikaur --noconfirm --color never --sync --clean --clean"],
    Trizen: [
        "yes | trizen --color=never --regular --ask_for_retry=0 --sync --clean --clean",
        "trizen --noconfirm --color=never --aur --sync --clean --clean",
    ],
    Yay: [
        "yes | yay --color never --repo --sync --clean --clean",
        "yay --noconfirm --color never --aur --sync --clean --clean",
    ],
}
"""The commands of `mpm cleanup`, with `yes |` where `mpm` answers the questions."""


@pytest.mark.parametrize("manager_class", (Pacman, *PACMAN_SUBCLASSES))
def test_cleanup_answers_the_questions_of_pacman_alone(manager_class, monkeypatch):
    """Without an answer, `pacman` keeps its whole cache and exits `0`.

    The folders of an AUR helper can hold work of the user, so `mpm` never answers
    yes for them. `Pikaur` answers the questions of `pacman` itself.
    """
    manager = manager_class()
    binary = BIN_DIR / manager.cli_names[0]
    monkeypatch.setattr(manager, "cli_path", binary, raising=False)
    commands = []

    def fake_run(*args, answer_yes=False, **kwargs):
        # The escalation in front of the binary depends on the host.
        arguments = args[args.index(str(binary)) + 1 :]
        answers = "yes | " if answer_yes else ""
        commands.append(answers + " ".join((binary.name, *arguments)))
        return ""

    monkeypatch.setattr(manager, "run", fake_run)
    manager.cleanup()

    assert commands == CLEANUPS[manager_class]


LEFTOVER_DIRECTORY = (
    "error: could not remove /var/cache/pacman/pkg/download-31KwcK: Is a directory"
)
"""`pacman` cannot remove an empty directory that an installation left there."""

LOCKED_FILE = (
    "error: could not remove /var/cache/pacman/pkg/nyancat-1.5.2-3-x86_64.pkg.tar.zst: "
    "Operation not permitted"
)
"""`pacman` cannot remove a package file, here under `chattr +i`."""


@pytest.mark.parametrize(
    ("errors", "diagnosis"),
    (
        pytest.param((LEFTOVER_DIRECTORY,), [], id="directory"),
        pytest.param((LOCKED_FILE, LEFTOVER_DIRECTORY), [LOCKED_FILE], id="file"),
    ),
)
@pytest.mark.parametrize("manager_class", (Aura, Pacman, Paru, Trizen, Yay))
def test_cleanup_fails_on_a_kept_file_alone(
    manager_class, errors, diagnosis, monkeypatch
):
    """A directory left in the cache is no failure, but a file is one.

    The lines are captures of pacman `7.1.0` and yay `13.1.1`, sent through the
    failure gate of the executor by a stand-in command. `pacman` exits `255` for one
    error and `254` for two.
    """
    code = 256 - len(errors)
    lines = [
        ":: Do you want to remove ALL files from cache? [y/N] y",
        *errors,
        ":: Do you want to remove unused repositories? [Y/n] y",
    ]
    if manager_class is Yay:
        lines.append(f" -> exit status {code}")
    stderr = "\n".join(lines) + "\n"
    manager = FakeManager()
    monkeypatch.setattr(manager, "stderr_noise", manager_class.stderr_noise)

    manager.run_cli("-c", f"import sys; sys.stderr.write({stderr!r}); sys.exit({code})")

    assert [failure.error for failure in manager.cli_errors] == diagnosis


def test_trizen_receives_no_stray_package_name():
    """trizen reads each argument without a dash as a package to install.

    With `--color never`, trizen `1.68` looks up `never` in the AUR after a
    `--sync --clean`, and answers `:: never not found.`
    """
    assert all(arg.startswith("--") for arg in Trizen().pre_args)


PLAIN_TEXT_AUR_SEARCHES = (Paru, Pikaur, Trizen, Yay)
"""The AUR helpers that match the AUR as plain text when they search."""

REGEX_SEARCHES = (Aura, DkpPacman, Pacaur, Pacman)
"""The managers of the family whose search reads the query as a regular expression.

`Aura` and `DkpPacman` search their repositories alone, through `pacman`.
`Pacaur` searches the AUR through auracle, which reads regular expressions too.
"""


def test_every_pacman_manager_reads_its_query_one_way():
    """Each manager of the family is in one of the two search groups."""
    family = {Pacman, *Pacman.__subclasses__()}
    assert family == {*PLAIN_TEXT_AUR_SEARCHES, *REGEX_SEARCHES}
    assert not set(PLAIN_TEXT_AUR_SEARCHES) & set(REGEX_SEARCHES)


@pytest.mark.parametrize("manager_class", PLAIN_TEXT_AUR_SEARCHES)
def test_exact_search_finds_an_aur_package(manager_class, capture_run_cli):
    """The query goes unchanged, and `mpm` keeps the exact match itself.

    The output is a capture of yay `13.0.1`, which answers nothing to the
    `^nyancat-git$` pattern of `Pacman.search`.
    """
    manager = manager_class()
    calls = capture_run_cli(
        manager,
        "aur/nyancat-git 1.5.2.r5.g5ffb6c5-2 (+31 0.00) [1084d5h]\n"
        "    Nyancat rendered in your terminal\n",
    )

    packages = list(
        manager.refiltered_search("nyancat-git", extended=False, exact=True)
    )

    assert calls == [("--sync", "--search", "nyancat-git")]
    assert [package.id for package in packages] == ["nyancat-git"]


@pytest.mark.parametrize("manager_class", REGEX_SEARCHES)
def test_exact_search_anchors_the_regular_expression(manager_class, capture_run_cli):
    """An exact search asks for the whole name."""
    manager = manager_class()
    calls = capture_run_cli(manager)

    list(manager.refiltered_search("nyancat", extended=False, exact=True))

    assert calls == [("--sync", "--search", "^nyancat$")]
