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
"""`npm`-specific behaviors: the global folder that sets the lane of `npm`, and the
JSON of a call that fails.

`run_cli` is stubbed, so these tests never invoke `npm`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from meta_package_manager.execution import CLIError, CLIExecutor
from meta_package_manager.managers.npm import NPM

from .test_dispatch import StubManager, _lane_ids

LISTING = '{"dependencies": {"papaya": {"version": "1.2.3"}}}'
"""What `npm --json list` prints for one global package."""


@pytest.fixture
def full_disk(monkeypatch) -> NPM:
    """An `npm` that lists one package, and fails to upgrade it or to compare it.

    A failed `npm --json` call prints its error twice: on stderr, and as JSON.
    """

    def run_cli(manager, *args, **kwargs):
        if "list" in args:
            return LISTING
        manager.cli_errors.append(CLIError(228, "", "npm error code ENOSPC"))
        return '{"error": {"code": "ENOSPC"}}' if "--json" in args else ""

    monkeypatch.setattr(CLIExecutor, "run_cli", run_cli)
    return NPM()


def test_a_failed_call_loses_its_json(full_disk):
    """No package comes from the JSON that describes an error."""
    assert full_disk.run_cli("--json", "outdated") == ""
    assert list(full_disk.outdated) == []


def test_a_listing_after_a_failed_call_keeps_its_json(full_disk):
    """The packages stay listed after an upgrade that failed.

    The change report compares the listings before and after an upgrade, so an
    empty second one reports each package as removed.
    """
    before = list(full_disk.installed)
    full_disk.run_cli("upgrade", "papaya")
    assert [package.id for package in before] == ["papaya"]
    assert list(full_disk.installed) == before


@pytest.mark.parametrize(
    ("cli_path", "root", "folders", "lanes"),
    (
        pytest.param(
            Path("/usr/bin/npm"),
            "/usr/lib/node_modules\n",
            (Path("/usr/lib/node_modules"),),
            [("pacman", "npm")],
            id="arch",
        ),
        pytest.param(
            Path("/usr/local/bin/npm"),
            "/usr/local/lib/node_modules\n",
            (Path("/usr/local/lib/node_modules"),),
            [("pacman",), ("npm",)],
            id="usr-local",
        ),
        pytest.param(
            Path("/usr/bin/npm"), "", (), [("pacman",), ("npm",)], id="no-answer"
        ),
        pytest.param(None, "", (), [("pacman",), ("npm",)], id="not-installed"),
    ),
)
def test_package_folders_is_the_global_root(
    monkeypatch, cli_path, root, folders, lanes
):
    """The global `node_modules` folder decides whether `npm` waits for `pacman`.

    On Arch Linux, the global prefix of `npm` is `/usr`, and `pacman` installs
    packages like `semver` into the global folder. The probe runs under
    `--dry-run` and `--plan` too.
    """
    manager = NPM()
    manager.__dict__["cli_path"] = cli_path
    calls: list[tuple[tuple, dict]] = []

    def run_cli(*args, **kwargs):
        calls.append((args, kwargs))
        return root

    monkeypatch.setattr(manager, "run_cli", run_cli)

    assert manager.package_folders == folders
    assert [args for args, _ in calls] == ([("root",)] if cli_path else [])
    assert all(kwargs["force_exec"] for _, kwargs in calls)
    assert _lane_ids((StubManager("pacman"), manager)) == lanes
