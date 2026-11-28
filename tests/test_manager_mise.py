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
"""mise output-parsing and CLI-construction tests.

These tests stub `run_cli` and exercise the pure-Python branches of the
`Mise` manager. They do not invoke the real `mise` binary.
"""

from __future__ import annotations

import os

import pytest
from extra_platforms import is_any_windows

from meta_package_manager import execution
from meta_package_manager.execution import CLIExecutor
from meta_package_manager.managers.mise import Mise

from .fake_manager import FakeManager


@pytest.fixture
def manager():
    return Mise()


def test_installed_yields_packages(manager, stub_run_cli):
    output = (
        '{"node": [{"version": "20.10.0", '
        '"install_path": "/home/me/.local/share/mise/installs/node/20.10.0"}]}'
    )
    stub_run_cli(manager, output)
    packages = list(manager.installed)
    assert len(packages) == 1
    assert packages[0].id == "node"
    assert str(packages[0].installed_version) == "20.10.0"


@pytest.mark.parametrize("output", ("", "{}"))
def test_installed_handles_empty(manager, stub_run_cli, output):
    stub_run_cli(manager, output)
    assert list(manager.installed) == []


def test_installed_yields_one_package_per_version(manager, stub_run_cli):
    output = (
        '{"node": ['
        '{"version": "18.20.0", "install_path": "/x/node/18.20.0"},'
        '{"version": "20.10.0", "install_path": "/x/node/20.10.0"}'
        "]}"
    )
    stub_run_cli(manager, output)
    packages = list(manager.installed)
    assert len(packages) == 2
    assert {p.id for p in packages} == {"node"}
    assert {str(p.installed_version) for p in packages} == {"18.20.0", "20.10.0"}


def test_installed_preserves_backend_prefix(manager, stub_run_cli):
    """Backend-prefixed IDs like `pipx:ruff` round-trip without rewriting."""
    output = (
        '{"pipx:ruff": [{"version": "0.6.9", "install_path": "/x/pipx-ruff/0.6.9"}]}'
    )
    stub_run_cli(manager, output)
    packages = list(manager.installed)
    assert len(packages) == 1
    assert packages[0].id == "pipx:ruff"


def test_outdated_yields_upgrades(manager, stub_run_cli):
    output = '{"node": {"requested": "20", "current": "20.0.0", "latest": "20.10.0"}}'
    stub_run_cli(manager, output)
    packages = list(manager.outdated)
    assert len(packages) == 1
    assert packages[0].id == "node"
    assert str(packages[0].installed_version) == "20.0.0"
    assert str(packages[0].latest_version) == "20.10.0"


@pytest.mark.parametrize("output", ("", "{}"))
def test_outdated_handles_empty(manager, stub_run_cli, output):
    stub_run_cli(manager, output)
    assert list(manager.outdated) == []


def test_outdated_skips_a_lazy_tool_that_is_not_installed(manager, stub_run_cli):
    """A `null` current version marks a tool mise has not installed.

    The `amp` entry is verbatim from the `mise outdated --json` of mise
    `2026.11.0` on Omarchy `4.5.0`, where `amp` is a lazy tool nobody ran yet.
    The `node` entry is the installed tool of `test_outdated_yields_upgrades`.
    """
    output = """
        {
          "amp": {
            "name": "amp",
            "requested": "latest",
            "current": null,
            "bump": null,
            "latest": "0.0.1795536036-g7f1841",
            "source": {
              "type": "mise.toml",
              "path": "/etc/mise/conf.d/omarchy-tools.toml"
            }
          },
          "node": {"requested": "20", "current": "20.0.0", "latest": "20.10.0"}
        }
    """
    stub_run_cli(manager, output)
    packages = list(manager.outdated)
    assert [package.id for package in packages] == ["node"]
    assert str(packages[0].installed_version) == "20.0.0"
    assert str(packages[0].latest_version) == "20.10.0"


def test_search_parses_table(manager, stub_run_cli):
    output = (
        "node                Node.js JavaScript runtime\n"
        "node-build          Compile and install Node.js\n"
        "nodejs              alias for node\n"
    )
    stub_run_cli(manager, output)
    packages = list(manager.search("node", extended=False, exact=False))
    assert [p.id for p in packages] == ["node", "node-build", "nodejs"]
    assert packages[0].description == "Node.js JavaScript runtime"
    assert packages[1].description == "Compile and install Node.js"


def test_search_keeps_descriptions_with_inner_spaces(manager, stub_run_cli):
    """A description with single-space-separated words is preserved intact.

    The regex only treats the run of 2+ spaces between columns as a delimiter.
    """
    output = "ripgrep            line-oriented search tool\n"
    stub_run_cli(manager, output)
    packages = list(manager.search("rg", extended=False, exact=False))
    assert len(packages) == 1
    assert packages[0].description == "line-oriented search tool"


@pytest.mark.parametrize(
    ("version", "expected_spec"),
    (
        (None, "node"),
        ("20", "node@20"),
        ("20.10.0", "node@20.10.0"),
    ),
)
def test_install_builds_spec(manager, capture_run_cli, version, expected_spec):
    captured = capture_run_cli(manager)
    manager.install("node", version=version)
    assert captured == [("install", expected_spec)]


def test_upgrade_all_cli_omits_target(manager):
    cli = manager.upgrade_all_cli()
    assert "upgrade" in cli
    # No tool argument tacked on the end.
    assert cli[-1] == "upgrade"


@pytest.mark.parametrize(
    ("version", "expected_spec"),
    (
        (None, "node"),
        ("20", "node@20"),
    ),
)
def test_upgrade_one_cli_builds_spec(manager, version, expected_spec):
    cli = manager.upgrade_one_cli("node", version=version)
    assert "upgrade" in cli
    assert cli[-1] == expected_spec


@pytest.mark.parametrize(
    ("operation", "args", "expected"),
    (
        # `--all` matches the "remove the package, full stop" contract of mpm,
        # even when `mise` holds several versions of the same tool.
        pytest.param("remove", ("node",), ("uninstall", "--all", "node"), id="remove"),
        pytest.param("sync", (), ("plugins", "update"), id="sync"),
        pytest.param("cleanup", (), ("cache", "clear"), id="cleanup"),
    ),
)
def test_operation_command(manager, capture_run_cli, operation, args, expected):
    captured = capture_run_cli(manager)
    getattr(manager, operation)(*args)
    assert captured == [expected]


@pytest.fixture
def mise_shims(tmp_path):
    """A stand-in `mise` binary and a directory of shims that point at it.

    The stand-in answers `mise which mango` alone, as mise does for an installed
    tool. Returns the shims directory, which holds `mango`, `papaya` and a
    symlink named `mise`.
    """
    binary = tmp_path / "bin" / "mise"
    binary.parent.mkdir()
    binary.write_text(
        '#!/bin/sh\n[ "$1" = which ] && [ "$2" = mango ] && exit 0\nexit 1\n',
        encoding="UTF-8",
    )
    binary.chmod(0o755)
    shims = tmp_path / "shims"
    shims.mkdir()
    for name in ("mango", "papaya", "mise"):
        (shims / name).symlink_to(binary)
    return shims


@pytest.mark.skipif(is_any_windows(), reason="A symlink needs privileges on Windows.")
def test_search_all_cli_skips_mise_shim_of_missing_tool(tmp_path, mise_shims):
    """Running such a shim installs its tool, so a later real binary wins."""
    usable = tmp_path / "usable"
    usable.mkdir()
    cli = usable / "papaya"
    cli.write_text("discovery fixture", encoding="UTF-8")
    found = list(
        CLIExecutor().search_all_cli(
            (cli.name,),
            env={"PATH": os.pathsep.join((str(mise_shims), str(usable)))},
        )
    )
    assert found == [cli]


@pytest.mark.skipif(is_any_windows(), reason="A symlink needs privileges on Windows.")
@pytest.mark.parametrize("name", ("mango", "mise"))
def test_search_all_cli_keeps_usable_mise_symlink(mise_shims, name):
    """The shim of an installed tool stays, and so does `mise` under another path.

    The stand-in exits `1` for `mise which mise`, so the second case passes only
    while no probe runs for a symlink named after the binary.
    """
    found = list(CLIExecutor().search_all_cli((name,), env={"PATH": str(mise_shims)}))
    assert found == [mise_shims / name]


@pytest.mark.skipif(is_any_windows(), reason="A symlink needs privileges on Windows.")
def test_search_all_cli_keeps_mise_shim_when_probe_cannot_run(tmp_path):
    """A `mise` that cannot be spawned leaves the shim as usable as before."""
    binary = tmp_path / "bin" / "mise"
    binary.parent.mkdir()
    binary.write_text("discovery fixture", encoding="UTF-8")
    binary.chmod(0o644)
    shim = tmp_path / "shims" / "papaya"
    shim.parent.mkdir()
    shim.symlink_to(binary)
    found = list(
        CLIExecutor().search_all_cli((shim.name,), env={"PATH": str(shim.parent)})
    )
    assert found == [shim]


def test_mise_owns_its_shims():
    """`search_all_cli` asks mise about each candidate, as mise defines the hook."""
    assert Mise in execution._SHIM_OWNERS


MISE_ERROR_TRAILER = (
    "mise ERROR Version: 2026.11.14 linux-arm64 (2026-11-24)\n"
    "mise ERROR Run with --verbose or MISE_VERBOSE=1 for more information\n"
)
"""The two lines mise `2026.11.14` closes each error with."""


@pytest.mark.parametrize(
    ("stderr", "error"),
    (
        pytest.param(
            "mise ERROR tool nyancat not found in registry or installed backend "
            "catalogs\n" + MISE_ERROR_TRAILER,
            None,
            id="no-match",
        ),
        pytest.param(
            "mise ERROR tool nyancat not found in registry\n" + MISE_ERROR_TRAILER,
            None,
            id="no-match-before-2026.10.0",
        ),
        pytest.param(
            "mise ERROR Failed to install nyancat-git@latest: nyancat-git not found "
            "in mise tool registry\n\nDid you mean?\n  aqua:toshimaru/nyan\n"
            + MISE_ERROR_TRAILER,
            "mise ERROR Failed to install nyancat-git@latest: nyancat-git not found "
            "in mise tool registry\n\nDid you mean?\n  aqua:toshimaru/nyan",
            id="failure",
        ),
    ),
)
def test_stderr_noise_tells_no_match_from_failure(monkeypatch, stderr, error):
    """`mise search` exits `1` when no tool matches, which is no failure.

    The runs are captures of mise `2026.11.14` on Omarchy `4.5.0`, sent through
    the failure gate of the executor by a stand-in command that exits `1`.
    """
    manager = FakeManager()
    monkeypatch.setattr(manager, "stderr_noise", Mise.stderr_noise)
    script = f"import sys; sys.stderr.write({stderr!r}); sys.exit(1)"

    assert manager.run_cli("-c", script) == ""
    assert [failure.error for failure in manager.cli_errors] == (
        [] if error is None else [error]
    )
