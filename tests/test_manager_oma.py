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

"""oma command and output tests.

These tests stub `run_cli` or the CLI path. They never call `oma`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from meta_package_manager.managers.oma import Oma

INSTALLED_WITHOUT_CANDIDATE = (
    '{"architecture":"arm64","branches":["stable","now"],"current_version":"1.23.5-3",'
    '"name":"dpkg","new_version":null,"status":["installed","automatic"]}'
)
"""A `list --json` record of a package with no newer version to move to."""


@pytest.fixture
def oma(monkeypatch):
    """An {class}`~meta_package_manager.managers.oma.Oma` with a CLI path."""
    manager = Oma()
    monkeypatch.setattr(manager, "cli_path", Path("/usr/bin/oma"), raising=False)
    return manager


def test_outdated_skips_a_record_without_candidate(stub_run_cli):
    manager = Oma()
    stub_run_cli(manager, INSTALLED_WITHOUT_CANDIDATE)
    assert list(manager.outdated) == []


def test_search_on_empty_output(stub_run_cli):
    manager = Oma()
    stub_run_cli(manager, "")
    assert list(manager.search("nmap", extended=False, exact=False)) == []


@pytest.mark.parametrize(
    ("version", "target"),
    ((None, "ncurses"), ("1:6.6-4", "ncurses=1:6.6-4")),
)
def test_single_upgrade_runs_through_install(oma, version, target):
    """`oma upgrade` upgrades every package even when given one, `install` does not."""
    cli = oma.upgrade_one_cli("ncurses", version=version)
    assert cli[-3:] == ("install", "--yes", target)
    assert "upgrade" not in cli


@pytest.mark.parametrize(
    ("version", "target"),
    ((None, "sl"), ("5.02-4", "sl=5.02-4")),
)
def test_install_pins_a_version(capture_run_cli, version, target):
    manager = Oma()
    calls = capture_run_cli(manager)
    manager.install("sl", version=version)
    assert calls == [("install", "--yes", target)]
