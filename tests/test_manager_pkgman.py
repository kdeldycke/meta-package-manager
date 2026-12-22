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

"""pkgman command and output tests.

These tests stub `run_cli`. They never call `pkgman`.
"""

from __future__ import annotations

from meta_package_manager.managers.pkgman import Pkgman

DETAILS = """\
Repository  Name        Version                   Arch
------------------------------------------------------------
<system>    curl        8.21.0-1                  x86_64
HaikuPorts  curl        8.24.0-1                  x86_64
<system>    haiku       r1~beta6_hrev59866_79-1   x86_64
Haiku       haiku       r1~beta6_hrev59866_101-1  x86_64
<home>      less        668-1                     x86_64
HaikuPorts  less        710-1                     x86_64
<system>    nano        9.1-1                     x86_64
HaikuPorts  nano        9.1-1                     x86_64
<system>    mandoc      1.14.6-4                  x86_64
HaikuPorts  mandoc      1.14.6-1                  x86_64
"""
"""A `search --details --all` table, in the columns `command_search.cpp` of
Haiku prints: an installation location, or the repository of the package."""


def test_installed_reads_the_system_location_alone(stub_run_cli):
    manager = Pkgman()
    stub_run_cli(manager, DETAILS)
    assert [p.id for p in manager.installed] == ["curl", "haiku", "nano", "mandoc"]


def test_outdated_reports_a_newer_repository_version(stub_run_cli):
    """A home package, an up-to-date package and a repository downgrade stay out."""
    manager = Pkgman()
    stub_run_cli(manager, DETAILS)
    assert [
        (p.id, str(p.installed_version), str(p.latest_version))
        for p in manager.outdated
    ] == [
        ("curl", "8.21.0-1", "8.24.0-1"),
        ("haiku", "r1~beta6_hrev59866_79-1", "r1~beta6_hrev59866_101-1"),
    ]


def test_search_keeps_one_row_per_package(stub_run_cli):
    manager = Pkgman()
    stub_run_cli(manager, DETAILS)
    found = {p.id: str(p.latest_version) for p in manager.search("a", False, False)}
    assert found == {
        "curl": "8.24.0-1",
        "haiku": "r1~beta6_hrev59866_101-1",
        "less": "710-1",
        "nano": "9.1-1",
        "mandoc": "1.14.6-1",
    }


def test_search_on_no_match(stub_run_cli):
    manager = Pkgman()
    stub_run_cli(manager, "No matching packages found.\n")
    assert list(manager.search("zzz", extended=False, exact=False)) == []
