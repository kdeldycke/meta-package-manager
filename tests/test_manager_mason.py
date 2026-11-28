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
"""mason mutations, run by a real headless Neovim against a stub of mason.

The stub is a plugin directory that the configuration puts on the runtime path.
Its `mason` module defines the user commands when it is required, which is how
lazy.nvim loads mason on demand. Its registry reads one marker file per
installed package. The stub commands change those files, or leave them alone to
stand for a command with no effect.

The tests run the exact argv the manager builds, and skip on a host with no
`nvim`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from meta_package_manager.managers.neovim import Mason

STUB_MASON = """\
local function marker(name)
  return vim.env.MASON_STUB_MARKERS .. "/" .. name
end
local works = vim.env.MASON_STUB_WORKS == "1"
vim.api.nvim_create_user_command("MasonInstall", function(opts)
  if works then vim.fn.writefile({}, marker(opts.args)) end
end, { nargs = "+" })
vim.api.nvim_create_user_command("MasonUninstall", function(opts)
  if works then vim.fn.delete(marker(opts.args)) end
end, { nargs = "+" })
vim.api.nvim_create_user_command("MasonUpdate", function() end, {})
return {}
"""
"""A `mason` module defining the user commands as it loads, like `setup()`."""

STUB_REGISTRY = """\
return {
  get_package = function(name)
    local path = vim.env.MASON_STUB_MARKERS .. "/" .. name
    return {
      is_installing = function() return false end,
      is_uninstalling = function() return false end,
      is_installed = function() return vim.fn.filereadable(path) == 1 end,
    }
  end,
}
"""
"""A `mason-registry` module answering from the marker files."""


@pytest.mark.parametrize(
    ("operation", "with_mason", "works", "installed_before", "exit_code", "error"),
    (
        pytest.param("install", True, True, False, 0, None, id="install"),
        pytest.param(
            "install",
            False,
            True,
            False,
            1,
            "mason is not loaded: Neovim has no MasonInstall command.",
            id="install-without-mason",
        ),
        pytest.param(
            "install",
            True,
            False,
            False,
            1,
            "stylua is not installed.",
            id="install-without-effect",
        ),
        pytest.param("remove", True, True, True, 0, None, id="remove"),
        pytest.param(
            "remove",
            True,
            False,
            True,
            1,
            "stylua is still installed.",
            id="remove-without-effect",
        ),
        pytest.param("sync", True, True, False, 0, None, id="sync"),
        pytest.param(
            "sync",
            False,
            True,
            False,
            1,
            "mason is not loaded: Neovim has no MasonUpdate command.",
            id="sync-without-mason",
        ),
    ),
)
def test_mutation_fails_when_mason_fails(
    tmp_path,
    monkeypatch,
    capture_run_cli,
    operation,
    with_mason,
    works,
    installed_before,
    exit_code,
    error,
):
    """A mutation that mason cannot run, or that changes nothing, exits non-zero.

    Neovim exits `0` through the `qall` of the command line, even after a failed
    command. On Omarchy `4.5.0`, whose LazyVim loads mason on `:Mason` alone,
    every mutation reported success that way and changed nothing.
    """
    nvim = shutil.which("nvim")
    if nvim is None:
        pytest.skip("nvim is not available on this host.")

    stub = tmp_path / "stub"
    (stub / "lua" / "mason").mkdir(parents=True)
    (stub / "lua" / "mason" / "init.lua").write_text(STUB_MASON, encoding="UTF-8")
    (stub / "lua" / "mason-registry.lua").write_text(STUB_REGISTRY, encoding="UTF-8")
    init = tmp_path / "init.lua"
    init.write_text(
        f"vim.opt.runtimepath:prepend([[{stub}]])\n" if with_mason else "",
        encoding="UTF-8",
    )
    markers = tmp_path / "markers"
    markers.mkdir()
    if installed_before:
        (markers / "stylua").touch()

    manager = Mason()
    monkeypatch.setattr(manager, "cli_path", Path(nvim), raising=False)
    calls = capture_run_cli(manager)
    if operation == "sync":
        manager.sync()
    else:
        getattr(manager, operation)("stylua")
    binary, *args = manager.build_cli(*calls[0])

    # Load the stub configuration alone, and keep Neovim's state out of the home.
    env = {
        **os.environ,
        "MASON_STUB_MARKERS": str(markers),
        "MASON_STUB_WORKS": "1" if works else "0",
    }
    for variable in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
        env[variable] = str(tmp_path / variable.lower())
    process = subprocess.run(
        (binary, "-u", str(init), "--noplugin", *args),
        capture_output=True,
        encoding="UTF-8",
        env=env,
        check=False,
        timeout=60,
    )

    assert process.returncode == exit_code, process.stderr
    if error:
        assert error in process.stderr
    if exit_code == 0 and operation != "sync":
        assert (markers / "stylua").exists() is (operation == "install")
