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

"""Tests of the notice that replaced the SwiftBar and Xbar plugin."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from meta_package_manager import bar_plugin


def test_moved_menu_links_to_the_new_plugin():
    """The title of the menu bar comes first, then the items, the last one a link."""
    title, separator, *items = bar_plugin.moved_menu().splitlines()
    assert "mpm" in title
    assert separator == "---"
    assert items
    assert items[-1].endswith(f" | href={bar_plugin.PLUGIN_DOCS_URL}")


def test_notice_imports_the_standard_library_only():
    """The `python3` of macOS runs the file, which has no package to import."""
    tree = ast.parse(Path(bar_plugin.__file__).read_text(encoding="UTF-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name.partition(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "A relative import needs the package."
            modules.add(str(node.module).partition(".")[0])
    assert modules <= sys.stdlib_module_names


@pytest.mark.parametrize("args", ((), ("--search-mpm",)))
def test_notice_runs_as_a_script(args):
    """A host runs the file itself, with no argument or one the old plugin took.

    `-I` keeps the folder of the file out of `sys.path`, like a symlink in the
    plugin folder of a host does. `-X utf8` makes the output UTF-8 on Windows too,
    where a pipe uses the code page of the locale.
    """
    result = subprocess.run(
        (sys.executable, "-I", "-X", "utf8", bar_plugin.__file__, *args),
        capture_output=True,
        encoding="UTF-8",
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout == f"{bar_plugin.moved_menu()}\n"
    assert not result.stderr
