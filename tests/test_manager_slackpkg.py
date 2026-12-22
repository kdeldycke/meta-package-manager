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

"""slackpkg command and output tests.

These tests stub `run_cli`. They never call `slackpkg`.
"""

from __future__ import annotations

import re

import pytest

from meta_package_manager.execution import CLIError
from meta_package_manager.managers.slackpkg import Slackpkg

TWO_INSTALLED_VERSIONS = """
The list below shows all packages with name matching "-".

[  upgrade  ] - kernel-generic-6.18.33-aarch64-1 / kernel-generic-6.18.40-aarch64-1
            --> kernel-generic-6.18.41-aarch64-1
[ installed ] - ca-certificates-20261118-noarch-1
"""
"""A package installed in two versions, in the layout that the `searchlist`
function of slackpkg's `core-functions.sh` prints for it:
`"%s - %s / %s\\n            --> %s\\n"`."""

CONCURRENT_RUN_REFUSAL = """
Another instance of slackpkg is running. If this is not correct, you can
remove /var/lock/slackpkg.* files and run slackpkg again.

"""
"""What slackpkg prints, with exit code `0`, when it finds a lock file."""


@pytest.mark.parametrize(
    ("package_id", "row", "selected"),
    (
        ("glibc", "slackware glibc 2.44 aarch64 4 glibc-2.44-aarch64-4 ./x txz", True),
        (
            "glibc",
            "slackware glibc-i18n 2.44 aarch64 4 glibc-i18n-2.44-aarch64-4 ./x txz",
            False,
        ),
        (
            "gcc-g++",
            "slackware gcc-g++ 15.2.0 aarch64 1 gcc-g++-15.2.0-aarch64-1 ./d txz",
            True,
        ),
        (
            "python3.12",
            "slackware python3x12 3.12 aarch64 1 python3x12-3.12-aarch64-1 ./d txz",
            False,
        ),
    ),
)
def test_exact_pattern_selects_one_package(package_id, row, selected):
    """The pattern matches a row of the package list for its package alone.

    slackpkg passes the pattern to `grep -w`, whose basic regular expressions
    read `[[:space:]]` as Python does.
    """
    pattern = Slackpkg._exact_pattern(package_id)
    # Translate the two constructs of the basic expression that Python spells
    # otherwise.
    python_pattern = pattern.replace("[[:space:]]", r"\s").replace("+", r"\+")
    assert bool(re.search(python_pattern, row)) is selected


def test_install_passes_the_exact_pattern(capture_run_cli):
    manager = Slackpkg()
    calls = capture_run_cli(manager)
    manager.install("aha")
    assert calls == [("install", "aha-[^-]*-[^-]*-[^-]*[[:space:]]")]


def test_installed_reads_every_installed_version(stub_run_cli):
    manager = Slackpkg()
    stub_run_cli(manager, TWO_INSTALLED_VERSIONS)
    assert [(p.id, str(p.installed_version)) for p in manager.installed] == [
        ("kernel-generic", "6.18.33-1"),
        ("kernel-generic", "6.18.40-1"),
        ("ca-certificates", "20261118-1"),
    ]


def test_outdated_joins_the_arrow_line(stub_run_cli):
    manager = Slackpkg()
    stub_run_cli(manager, TWO_INSTALLED_VERSIONS)
    assert [
        (p.id, str(p.installed_version), str(p.latest_version))
        for p in manager.outdated
    ] == [
        ("kernel-generic", "6.18.33-1", "6.18.41-1"),
        ("kernel-generic", "6.18.40-1", "6.18.41-1"),
    ]


def test_concurrent_run_refusal_raises(stub_run_cli):
    manager = Slackpkg()
    stub_run_cli(manager, CONCURRENT_RUN_REFUSAL)
    with pytest.raises(CLIError):
        manager.remove("aha")
    assert len(manager.cli_errors) == 1
