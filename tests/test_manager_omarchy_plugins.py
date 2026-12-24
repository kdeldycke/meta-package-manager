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
"""Tests for the inventory and the outdated check of the Omarchy shell plugins.

The plugin folder is laid out under a scratch home, so these tests neither need
`omarchy` nor touch the real machine. Each git checkout is a real clone of a
local repository, which `outdated` fetches with the `git` of the host. The
manifests are the ones the `ericvrp.bar-autohide` plugin carries at its `1.5.0`
and `1.6.0` commits.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from extra_platforms import is_any_windows

from meta_package_manager.managers.omarchy_plugins import Omarchy_Plugins

PLUGIN_ID = "ericvrp.bar-autohide"


def manifest(version: str) -> str:
    """The manifest of the `ericvrp.bar-autohide` plugin, at one of its versions."""
    return json.dumps(
        {
            "schemaVersion": 1,
            "id": PLUGIN_ID,
            "name": "Bar Autohide",
            "version": version,
            "author": "Eric van Riet Paap",
            "description": "Event-driven auto-hide for the Omarchy bar",
            "license": "MIT",
            "kinds": ["service"],
            "entryPoints": {"service": "Service.qml"},
        },
        indent=2,
    )


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A scratch home, with an empty git configuration.

    {meth}`pathlib.Path.home` reads `HOME` on POSIX and `USERPROFILE` on Windows.
    The git configuration of the host could sign each commit, or name another
    default branch, so `git` reads an empty one instead.
    """
    home = tmp_path / "home"
    home.mkdir()
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(home))
    git_config = tmp_path / "gitconfig"
    git_config.write_text("", encoding="UTF-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(git_config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return home


@pytest.fixture
def plugins_dir(home):
    path = home / ".config" / "omarchy" / "plugins"
    path.mkdir(parents=True)
    return path


@pytest.fixture
def git_binary():
    """The `git` of the host, which the checkouts of these tests need."""
    binary = shutil.which("git")
    if binary is None:
        pytest.skip("No git binary found.")
    return binary


def git(binary: str, folder: Path, *args: str) -> str:
    """Run `git` in a folder, and return its output."""
    return subprocess.run(
        (
            binary,
            "-C",
            str(folder),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            *args,
        ),
        check=True,
        capture_output=True,
        text=True,
        encoding="UTF-8",
    ).stdout.strip()


def commit(binary: str, repository: Path, files: dict[str, str]) -> str:
    """Write files into a repository, commit them, and return the commit."""
    for name, content in files.items():
        (repository / name).write_text(content, encoding="UTF-8")
    git(binary, repository, "add", "--all")
    git(binary, repository, "commit", "--quiet", "--message", "Update")
    return git(binary, repository, "rev-parse", "HEAD")


@pytest.fixture
def remote(tmp_path, git_binary, home):
    """The repository of the plugin, at its `1.5.0` commit."""
    path = tmp_path / "remote"
    path.mkdir()
    git(git_binary, path, "init", "--quiet", "--initial-branch=main")
    commit(git_binary, path, {"manifest.json": manifest("1.5.0")})
    return path


@pytest.fixture
def checkout(remote, plugins_dir, git_binary):
    """A clone of the plugin in the plugin folder, as `omarchy plugin add` makes."""
    path = plugins_dir / PLUGIN_ID
    git(git_binary, plugins_dir, "clone", "--quiet", str(remote), str(path))
    return path


def short(commit: str) -> str:
    return commit[:7]


def test_installed_reads_each_plugin_folder(plugins_dir, checkout, git_binary):
    head = git(git_binary, checkout, "rev-parse", "HEAD")
    # A folder with no readable manifest is still a plugin to remove.
    (plugins_dir / "apricot").mkdir()
    (plugins_dir / "apricot" / "manifest.json").write_text("{", encoding="UTF-8")
    # The backups that `omarchy plugin remove` keeps, and stray files, are not.
    (plugins_dir / ".apricot.bak.20261224120000").mkdir()
    (plugins_dir / "notes.txt").write_text("", encoding="UTF-8")

    packages = list(Omarchy_Plugins().installed)

    assert [(p.id, p.name, str(p.installed_version)) for p in packages] == [
        ("apricot", None, "None"),
        (PLUGIN_ID, "Bar Autohide", f"1.5.0+{short(head)}"),
    ]


@pytest.mark.skipif(is_any_windows(), reason="Symlinks need privileges on Windows.")
def test_installed_keys_a_link_on_its_folder_name(home, plugins_dir):
    target = home / "fig"
    target.mkdir()
    (target / "manifest.json").write_text(
        json.dumps({"id": "fig.panel", "name": "Fig Panel", "version": "2.0.1"}),
        encoding="UTF-8",
    )
    (plugins_dir / "fig-panel").symlink_to(target)

    packages = list(Omarchy_Plugins().installed)

    assert [(p.id, p.name, str(p.installed_version)) for p in packages] == [
        ("fig-panel", "Fig Panel", "2.0.1"),
    ]
    # A link is no git checkout, so Omarchy never updates it.
    assert list(Omarchy_Plugins().outdated) == []


def test_installed_without_plugin_folder(home):
    assert list(Omarchy_Plugins().installed) == []
    assert list(Omarchy_Plugins().outdated) == []


def test_outdated_reads_the_version_of_the_fetched_commit(remote, checkout, git_binary):
    head = git(git_binary, checkout, "rev-parse", "HEAD")
    fetched = commit(git_binary, remote, {"manifest.json": manifest("1.6.0")})
    manager = Omarchy_Plugins()

    outdated = list(manager.refiltered_outdated)

    assert [
        (p.id, p.name, str(p.installed_version), str(p.latest_version))
        for p in outdated
    ] == [
        (PLUGIN_ID, "Bar Autohide", f"1.5.0+{short(head)}", f"1.6.0+{short(fetched)}"),
    ]
    # The working tree did not move.
    assert git(git_binary, checkout, "rev-parse", "HEAD") == head
    # The inventory reports the version the outdated check starts from, which
    # is what lets an upgrade report tell the move.
    (installed,) = manager.installed
    assert installed.installed_version == outdated[0].installed_version


def test_outdated_tells_apart_two_commits_of_one_version(remote, checkout, git_binary):
    head = git(git_binary, checkout, "rev-parse", "HEAD")
    fetched = commit(git_binary, remote, {"Service.qml": "// Pause on hover.\n"})

    outdated = list(Omarchy_Plugins().refiltered_outdated)

    assert [
        (p.id, str(p.installed_version), str(p.latest_version)) for p in outdated
    ] == [
        (PLUGIN_ID, f"1.5.0+{short(head)}", f"1.5.0+{short(fetched)}"),
    ]


def test_outdated_skips_a_checkout_at_the_head_of_its_remote(checkout):
    assert list(Omarchy_Plugins().outdated) == []


def test_outdated_skips_a_checkout_whose_fetch_fails(remote, checkout):
    remote.rename(remote.with_name("moved"))
    manager = Omarchy_Plugins()

    assert list(manager.outdated) == []
    assert manager.cli_errors


def test_git_calls_ask_for_no_credential(plugins_dir, monkeypatch):
    (plugins_dir / PLUGIN_ID / ".git").mkdir(parents=True)
    manager = Omarchy_Plugins()
    monkeypatch.setattr(manager, "which", lambda cli_name: Path("/usr/bin") / cli_name)
    calls = []

    def record_run_cli(*args, **kwargs) -> str:
        calls.append((args, kwargs["override_extra_env"]))
        manager._last_run = (1, "", "fatal: unable to access")
        return ""

    monkeypatch.setattr(manager, "run_cli", record_run_cli)

    monkeypatch.delenv("GIT_SSH_COMMAND", raising=False)
    assert list(manager.outdated) == []
    monkeypatch.setenv("GIT_SSH_COMMAND", "ssh -i plum")
    assert list(manager.outdated) == []

    folder = plugins_dir / PLUGIN_ID
    fetch = ("-C", folder, "fetch", "--quiet", "origin", "HEAD")
    assert calls == [
        (fetch, {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -oBatchMode=yes"}),
        (fetch, {"GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -i plum"}),
    ]
