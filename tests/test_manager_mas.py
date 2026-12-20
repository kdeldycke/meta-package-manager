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
"""Mac App Store tests.

They answer every `mas` call with canned output: they invoke no `mas` and are
platform-agnostic.
"""

from __future__ import annotations

import sys
from functools import cached_property
from pathlib import Path

import pytest

from meta_package_manager.managers.mas import MAS


class CannedMAS(MAS):
    """`mas` found on any host."""

    @cached_property
    def cli_path(self) -> Path:  # ty: ignore[incompatible-mutable-override]
        return Path(sys.executable)


def _app_store(args, *_, **__):
    """Answer `mas` like an App Store whose search matches app names alone.

    `111111111` is the ID of `Plum`, and `365` is the name of `222222222`.
    """
    command, *operands = args[1:]
    if command == "lookup":
        if operands[0] == "111111111":
            return 0, '{"adamID": 111111111, "name": "Plum", "version": "1.0"}', ""
        return 1, "", f"Error: No apps found in the App Store for ADAM ID {operands[0]}"
    if command == "search":
        if operands[0] == "365":
            return 0, '{"adamID": 222222222, "name": "365", "version": "2.0"}', ""
        message = "Error: No apps found in the App Store for search term: "
        return 1, "", message + operands[0]
    return 0, "", ""


@pytest.mark.parametrize(
    ("query", "exact", "found"),
    (
        pytest.param("111111111", True, ["111111111"], id="adam-id"),
        pytest.param("111111111", False, ["111111111"], id="adam-id-fuzzy"),
        pytest.param("365", True, ["222222222"], id="name-made-of-digits"),
        pytest.param("999999999", True, [], id="unlisted"),
    ),
)
def test_search_by_adam_id(monkeypatch, query, exact, found):
    """A search finds an app by its adamID, which `mas search` cannot."""
    manager = CannedMAS()
    monkeypatch.setattr(manager, "_spawn", _app_store)

    with manager.new_errors() as errors:
        matches = manager.refiltered_search(query, extended=False, exact=exact)
        assert [package.id for package in matches] == found

    # A name made of digits is no failed lookup to report.
    if found:
        assert not errors


def test_install_by_adam_id(invoke, patch_pool_with, monkeypatch):
    manager = patch_pool_with(CannedMAS())
    monkeypatch.setattr(manager, "_spawn", _app_store)

    result = invoke("--plan", "install", "111111111", color=False)

    assert result.exit_code == 0, result.stderr
    assert "install 111111111" in result.stdout


@pytest.mark.parametrize(
    ("output", "expected"),
    (
        pytest.param("", [], id="empty"),
        pytest.param("   \n\t\n", [], id="whitespace_only"),
        pytest.param(
            '{"adamID":1,"name":"Foo"}\n{"adamID":2,"name":"Bar"}\n',
            [{"adamID": 1, "name": "Foo"}, {"adamID": 2, "name": "Bar"}],
            id="newline_separated",
        ),
        pytest.param(
            '{"adamID":1,"name":"Foo"}{"adamID":2,"name":"Bar"}',
            [{"adamID": 1, "name": "Foo"}, {"adamID": 2, "name": "Bar"}],
            id="no_separator",
        ),
        pytest.param(
            '\n\n{"adamID":1,"name":"Foo"}\n\n\n{"adamID":2,"name":"Bar"}\n\n',
            [{"adamID": 1, "name": "Foo"}, {"adamID": 2, "name": "Bar"}],
            id="extra_whitespace",
        ),
        # Regression: `mas` does not escape literal newlines inside string
        # fields, so the previous `splitlines()`-based parser raised
        # `JSONDecodeError: Unterminated string` on records like this one.
        pytest.param(
            '{"adamID":1,"name":"Multi\nLine","version":"1.0"}\n'
            '{"adamID":2,"name":"Bar","version":"2.0"}',
            [
                {"adamID": 1, "name": "Multi\nLine", "version": "1.0"},
                {"adamID": 2, "name": "Bar", "version": "2.0"},
            ],
            id="embedded_newline_in_string",
        ),
        pytest.param(
            '{"adamID":1,"name":"Has \\"quotes\\" and {braces}"}',
            [{"adamID": 1, "name": 'Has "quotes" and {braces}'}],
            id="escaped_quotes_and_braces_in_string",
        ),
    ),
)
def test_parse_json_stream(output, expected):
    assert list(MAS._parse_json_stream(output)) == expected
