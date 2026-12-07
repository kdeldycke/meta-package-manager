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


from __future__ import annotations

import pytest

from meta_package_manager import bar_plugin, cli_explore
from meta_package_manager.cli import BAR_PLUGIN_DEPRECATION
from meta_package_manager.tables import OUTDATED_COLUMNS

from .test_cli import (
    CLIQueryTests,
    CLITableTests,
    check_filtered_ids,
    check_packages_payload,
)


@pytest.fixture
def subcmd():
    return "outdated"


class TestOutdated(CLITableTests, CLIQueryTests):
    columns_registry = OUTDATED_COLUMNS

    def test_json_parsing(self, invoke, subcmd):
        result = invoke("--table-format", "json", subcmd)
        check_packages_payload(result, optional_keys=frozenset({"upgrade_all_cli"}))

    def test_plugin_output_prints_the_notice(self, invoke, subcmd, monkeypatch):
        """The deprecated option prints the notice of the moved plugin.

        An older copy of the plugin renders its menu through the option, so the
        menu says where the plugin moved, and no manager runs to build it.
        """

        def collect(*args, **kwargs):
            raise AssertionError("--plugin-output queried the managers.")

        monkeypatch.setattr(cli_explore, "_collect_manager_data", collect)
        result = invoke(subcmd, "--plugin-output")
        assert result.exit_code == 0
        assert result.stdout == f"{bar_plugin.moved_menu()}\n"
        assert (
            "DeprecationWarning: The option '--plugin-output' is deprecated. "
            f"{BAR_PLUGIN_DEPRECATION}"
        ) in result.stderr

    @pytest.mark.parametrize(
        ("args", "expected_ids"),
        (
            # No query: every outdated package is listed.
            ((), {"fake-pkg-alpha"}),
            # Fuzzy query narrows the listing to matching IDs.
            (("alpha",), {"fake-pkg-alpha"}),
            # fake-pkg-beta is installed but not outdated, so it never surfaces.
            (("beta",), set()),
            (("absent",), set()),
            # Exact query requires a verbatim ID or name match.
            (("--exact", "fake-pkg-alpha"), {"fake-pkg-alpha"}),
            (("--exact", "alpha"), set()),
        ),
    )
    def test_query_filter(self, invoke, fake_pool, args, expected_ids):
        result = invoke("--table-format", "json", "outdated", *args)
        check_filtered_ids(result, expected_ids)
