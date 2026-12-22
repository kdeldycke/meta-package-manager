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

"""cards command and output tests.

These tests stub `run_cli`. They never call `cards`.
"""

from __future__ import annotations

import pytest

from meta_package_manager.managers.cards import Cards

REBUILDS_ONLY = """
Number of Packages:                       709
Unchanged Packages:                       707
Added packages (new dependencies):        0

Out of Date Packages (different version): 0
Name: Installed: Available:

Rebuild Packages (newer build date):      2
dbus
gzip
"""
"""A `cards diff` with no version change, in the layout of `diff::showInfo()`
of cards' `diff.cxx`: the column headers stay, and a blank line ends the empty
table."""


@pytest.mark.parametrize(
    "output",
    ("Your system is up to date.\n", REBUILDS_ONLY, ""),
)
def test_outdated_without_version_change(stub_run_cli, output):
    manager = Cards()
    stub_run_cli(manager, output)
    assert list(manager.outdated) == []


@pytest.mark.parametrize(
    ("extended", "expected"),
    ((False, ("search", "--name", "tree")), (True, ("search", None, "tree"))),
)
def test_search_scope(capture_run_cli, extended, expected):
    """`--name` restricts the search to names, unless descriptions are wanted."""
    manager = Cards()
    calls = capture_run_cli(manager)
    list(manager.search("tree", extended=extended, exact=False))
    assert calls == [expected]
