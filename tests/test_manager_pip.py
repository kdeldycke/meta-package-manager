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
"""Pip-specific tests for bundled-app detection, interpreter discovery and metadata."""

from __future__ import annotations

import email
import importlib.metadata
import os
import subprocess
import sys
import sysconfig
import venv
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from meta_package_manager.execution import CLIExecutor
from meta_package_manager.managers.pip import (
    _PIP_PROBE_MARKER,
    Pip,
    _package_folders,
    _split_dep_spec,
)
from meta_package_manager.package import (
    EMPTY_METADATA,
    Dependency,
    DependencyScope,
    Originator,
    PackageMetadata,
    Supplier,
)

PATCH_COMPILED = "meta_package_manager.managers.pip.__compiled__"
PATCH_DIST = "meta_package_manager.managers.pip.importlib.metadata.distribution"
PATCH_PREFIX = "meta_package_manager.managers.pip.sys.prefix"
PATCH_EXEC = "meta_package_manager.managers.pip.sys.executable"
PATCH_RUN = "meta_package_manager.managers.pip.subprocess.run"

PYTHON = Path("/usr/bin/python3")
USER_SITE = Path("/home/user/.local/lib/python3.14/site-packages")

READ_ONLY = (
    "Defaulting to user installation because normal site-packages is not writeable"
)
"""What pip prints when the user cannot write to the `site-packages` of its Python."""

WRITABLE = "Non-user install because site-packages writeable"
"""What pip prints when the user can."""

USER_LIST = '[{"name": "papaya", "version": "1.0"}]'
"""A `pip list --user`, whose user directory holds `papaya` alone."""

OUTDATED = (
    '[{"name": "mango", "version": "2.0", "latest_version": "2.1"},'
    ' {"name": "papaya", "version": "1.0", "latest_version": "1.1"}]'
)
"""A `pip list --outdated` with a package of the system and one of the user."""


def _installer_dist(installer):
    """Mock distribution exposing the given `INSTALLER` dist-info record."""
    dist = MagicMock()
    dist.read_text = lambda name: f"{installer}\n" if name == "INSTALLER" else None
    return dist


# --- Guard one: mpm's own distributor-managed bundle. ------------------------


@pytest.mark.parametrize(
    ("prefix", "distribution", "bundled"),
    (
        # A `sys.prefix` under a Homebrew Cellar is conclusive on its own: the
        # `INSTALLER` lookup must not even be consulted.
        pytest.param(
            "/opt/homebrew/Cellar/meta-package-manager/7.0.0/libexec",
            {"side_effect": AssertionError("must not be called")},
            True,
            id="cellar-prefix",
        ),
        # Outside Cellar, an `INSTALLER` of `brew` still flags the bundle.
        *(
            pytest.param(
                prefix,
                {"return_value": _installer_dist("brew")},
                True,
                id=f"brew-installer-in-{label}",
            )
            for label, prefix in (
                ("system", "/usr"),
                ("venv", "/home/kde/.venv"),
                ("homebrew", "/opt/homebrew"),
                ("homebrew-python", "/opt/homebrew/opt/python@3.14"),
            )
        ),
        # The `INSTALLER` tag is matched case- and whitespace-insensitively.
        pytest.param(
            "/usr",
            {"return_value": _installer_dist("  Brew  ")},
            True,
            id="brew-installer-in-any-case",
        ),
        # A user-managed install outside Cellar is not a bundle.
        *(
            pytest.param(
                "/home/kde/project/.venv",
                {"return_value": _installer_dist(installer)},
                False,
                id=f"{installer or 'empty'}-installer",
            )
            for installer in ("pip", "uv", "poetry", "")
        ),
        # Running from source, with `mpm` not installed, is not a bundle.
        pytest.param(
            "/home/kde/project/.venv",
            {"side_effect": importlib.metadata.PackageNotFoundError("x")},
            False,
            id="mpm-not-installed",
        ),
    ),
)
def test_running_from_bundled_app(prefix, distribution, bundled):
    """A bundle is told by its `sys.prefix` and the `INSTALLER` record of `mpm`."""
    with patch(PATCH_PREFIX, prefix), patch(PATCH_DIST, **distribution):
        assert Pip._running_from_bundled_app() is bundled


def test_running_from_compiled_binary():
    """A binary that Nuitka compiled is a bundle, whatever its prefix and metadata.

    Nuitka defines `__compiled__` in the globals of each module it compiles, which
    is conclusive on its own: the `INSTALLER` lookup must not even be consulted.
    """
    with (
        patch(PATCH_COMPILED, object(), create=True),
        patch(PATCH_PREFIX, "/home/kde/project/.venv"),
        patch(PATCH_DIST, side_effect=AssertionError("must not be called")),
    ):
        assert Pip._running_from_bundled_app() is True


# --- Guard two: PEP 668 externally-managed, non-virtualenv interpreters. ------


def _completed(stdout, returncode=0):
    """Mock a `subprocess.run` result carrying the given stdout and exit code."""
    result = MagicMock()
    result.stdout = stdout
    result.returncode = returncode
    return result


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [("1\n", True), ("1", True), ("0\n", False), ("", False), ("oops", False)],
)
def test_pip_install_blocked_parses_probe(stdout, expected):
    """The probe's `1`/`0` output maps to blocked/not-blocked."""
    candidate = Path("/usr/bin/python3")
    with patch(PATCH_RUN, return_value=_completed(stdout)) as run:
        assert Pip()._pip_install_blocked(candidate) is expected
    # The candidate interpreter runs the externally-managed one-liner. Compare
    # against the same str() conversion the probe applies, so the expectation
    # holds on Windows where the path stringifies with backslashes.
    command = run.call_args.args[0]
    assert command[0] == str(candidate)
    assert command[1] == "-c"
    assert "EXTERNALLY-MANAGED" in command[2]


@pytest.mark.parametrize(
    "probe",
    (
        # Guard two then reads as not blocked.
        pytest.param("_pip_install_blocked", id="externally-managed-probe"),
        # Guard three then reads as pip being present.
        pytest.param("_pip_module_missing", id="pip-module-probe"),
    ),
)
@pytest.mark.parametrize(
    "error",
    (
        pytest.param(OSError("not a python"), id="not-a-python"),
        pytest.param(subprocess.TimeoutExpired("python", 1), id="timeout"),
    ),
)
def test_probe_keeps_candidate_on_error(probe, error):
    """A failed probe must not hide a candidate: both probes answer `False`."""
    with patch(PATCH_RUN, side_effect=error):
        assert getattr(Pip(), probe)(Path("/usr/bin/python3")) is False


# --- Discovery: both guards composed in search_all_cli. -----------------------


def _fake_base_search(self, cli_names, env=None):
    """Stand-in for the base `PATH` search yielding two fixed interpreters."""
    yield Path("/usr/bin/python3")
    yield Path("/usr/local/bin/python3")


def test_search_prepends_current_interpreter_for_user_install():
    """A normal install probes the running interpreter first."""
    fake_exec = "/home/kde/project/.venv/bin/python"
    with (
        patch(PATCH_EXEC, fake_exec),
        patch.object(Pip, "_running_from_bundled_app", return_value=False),
        patch.object(Pip, "_pip_install_blocked", return_value=False),
        patch.object(Pip, "_pip_module_missing", return_value=False),
        patch.object(CLIExecutor, "search_all_cli", _fake_base_search),
    ):
        found = list(Pip().search_all_cli(("python3", "python")))
    assert found == [
        Path(fake_exec),
        Path("/usr/bin/python3"),
        Path("/usr/local/bin/python3"),
    ]


def test_search_skips_bundled_interpreter():
    """A distributor bundle skips the running interpreter and falls back to PATH."""
    fake_exec = "/opt/homebrew/Cellar/meta-package-manager/7.0.0/libexec/bin/python"
    with (
        patch(PATCH_EXEC, fake_exec),
        patch.object(Pip, "_running_from_bundled_app", return_value=True),
        patch.object(Pip, "_pip_install_blocked", return_value=False),
        patch.object(Pip, "_pip_module_missing", return_value=False),
        patch.object(CLIExecutor, "search_all_cli", _fake_base_search),
    ):
        found = list(Pip().search_all_cli(("python3", "python")))
    assert Path(fake_exec) not in found
    assert found == [Path("/usr/bin/python3"), Path("/usr/local/bin/python3")]


def test_search_skips_compiled_binary_interpreter():
    """A compiled binary falls back to `PATH`, past an interpreter that is not there.

    In the onefile binaries of the releases, `sys.executable` names a `python`
    file that the extraction folder does not hold. Neither the prefix nor the
    metadata of that run flags a bundle, so only `__compiled__` skips it.
    """
    fake_exec = "/tmp/onefile_1234_5678_orchard/python"
    with (
        patch(PATCH_COMPILED, object(), create=True),
        patch(PATCH_EXEC, fake_exec),
        patch(PATCH_PREFIX, "/tmp/onefile_1234_5678_orchard"),
        patch(PATCH_DIST, side_effect=importlib.metadata.PackageNotFoundError("x")),
        patch.object(Pip, "_pip_install_blocked", return_value=False),
        patch.object(Pip, "_pip_module_missing", return_value=False),
        patch.object(CLIExecutor, "search_all_cli", _fake_base_search),
    ):
        found = list(Pip().search_all_cli(("python3", "python")))
    assert found == [Path("/usr/bin/python3"), Path("/usr/local/bin/python3")]


def test_search_skips_pep668_blocked_candidate():
    """Externally-managed, non-virtualenv interpreters (PEP 668) are dropped."""
    fake_exec = "/home/kde/project/.venv/bin/python"
    blocked = Path("/usr/bin/python3")
    with (
        patch(PATCH_EXEC, fake_exec),
        patch.object(Pip, "_running_from_bundled_app", return_value=False),
        patch.object(
            Pip, "_pip_install_blocked", side_effect=lambda path: path == blocked
        ),
        patch.object(Pip, "_pip_module_missing", return_value=False),
        patch.object(CLIExecutor, "search_all_cli", _fake_base_search),
    ):
        found = list(Pip().search_all_cli(("python3", "python")))
    assert blocked not in found
    assert found == [Path(fake_exec), Path("/usr/local/bin/python3")]


def test_search_unavailable_when_all_candidates_blocked():
    """With every interpreter blocked, discovery yields nothing (pip unavailable)."""
    fake_exec = "/opt/homebrew/bin/python3"
    with (
        patch(PATCH_EXEC, fake_exec),
        patch.object(Pip, "_running_from_bundled_app", return_value=False),
        patch.object(Pip, "_pip_install_blocked", return_value=True),
        patch.object(Pip, "_pip_module_missing", return_value=False),
        patch.object(CLIExecutor, "search_all_cli", _fake_base_search),
    ):
        found = list(Pip().search_all_cli(("python3", "python")))
    assert found == []


# --- Guard three: interpreters carrying no pip to drive. ----------------------


@pytest.mark.parametrize(
    ("stdout", "returncode", "expected"),
    [
        pytest.param(f"{_PIP_PROBE_MARKER} 0\n", 0, True, id="no-pip"),
        pytest.param(f"{_PIP_PROBE_MARKER} 1\n", 0, False, id="pip-present"),
        # A candidate free to print before the probe answers still answers.
        pytest.param(
            f"warming up\n{_PIP_PROBE_MARKER} 1\n", 0, False, id="noisy-preamble"
        ),
        # Windows keeps `python3.exe` on PATH with no Python behind it: the advert
        # goes to stderr, stdout stays empty and it exits 9009. Measured on
        # Windows 11 24H2. Read as a Python, it shadowed every real interpreter.
        pytest.param("", 9009, True, id="app-execution-alias"),
        # Unexplained rather than refuted: it ran, said nothing we asked for, and
        # still succeeded, so discovery is left alone.
        pytest.param("oops", 0, False, id="unexpected-but-successful"),
        pytest.param("", 0, False, id="silent-but-successful"),
    ],
)
def test_pip_module_missing_parses_probe(stdout, returncode, expected):
    """The marked answer decides, and a failure without one drops the candidate."""
    candidate = Path("/usr/bin/python3")
    with patch(PATCH_RUN, return_value=_completed(stdout, returncode)) as run:
        assert Pip()._pip_module_missing(candidate) is expected
    # The candidate interpreter runs the pip-module one-liner. Compare against the
    # same str() conversion the probe applies, so the expectation holds on Windows
    # where the path stringifies with backslashes.
    command = run.call_args.args[0]
    assert command[0] == str(candidate)
    assert command[1] == "-c"
    assert "find_spec" in command[2]


def test_pip_module_missing_reads_past_undecodable_output():
    """An answer behind bytes that are no UTF-8 still decides.

    The candidate is the running interpreter, which prints a Latin-1 `Köln`
    before the marked answer.
    """
    probe = f"import sys; sys.stdout.buffer.write(b'K\\xf6ln {_PIP_PROBE_MARKER} 1\\n')"
    with patch("meta_package_manager.managers.pip._PIP_MODULE_PROBE", probe):
        assert Pip()._pip_module_missing(Path(sys.executable)) is False


# --- Package folders: what schedules pip beside a distribution's manager. -----


def test_package_folders_of_the_running_interpreter():
    """The probe names the install folder of a Python, and not its standard library.

    A virtual environment reads the standard library of its base Python, often
    under `/usr/lib`: naming it would put every such `pip` on the lane of the
    distribution's manager.
    """
    folders = _package_folders(Path(sys.executable), None)
    assert Path(os.path.realpath(sysconfig.get_path("purelib"))) in folders
    assert Path(os.path.realpath(sysconfig.get_path("stdlib"))) not in folders


@pytest.mark.parametrize(
    ("stdout", "returncode", "expected"),
    (
        pytest.param(
            '["/usr/lib/python3.14/site-packages"]\n',
            0,
            (Path("/usr/lib/python3.14/site-packages"),),
            id="one-folder",
        ),
        pytest.param(
            'warming up\n["/srv/one", "/srv/two"]\n',
            0,
            (Path("/srv/one"), Path("/srv/two")),
            id="noisy-preamble",
        ),
        pytest.param("not a list\n", 0, (), id="unexpected-answer"),
        pytest.param('{"folder": "/srv/one"}\n', 0, (), id="not-a-list"),
        pytest.param("[1, 2]\n", 0, (), id="not-paths"),
        pytest.param("", 0, (), id="silent"),
        pytest.param('["/srv/one"]\n', 1, (), id="failed-probe"),
    ),
)
def test_package_folders_parse_the_probe(stdout, returncode, expected):
    """Only a list of paths on the last line names folders: anything else names none."""
    candidate = Path("/usr/bin/python3")
    with patch(PATCH_RUN, return_value=_completed(stdout, returncode)) as run:
        assert _package_folders(candidate, None) == expected
    command = run.call_args.args[0]
    assert command[:2] == (str(candidate), "-c")
    assert "getsitepackages" in command[2]


@pytest.mark.parametrize(
    "error", (OSError("no python"), subprocess.TimeoutExpired("python", 1))
)
def test_package_folders_name_none_when_the_probe_cannot_run(error):
    """A Python that cannot answer leaves `pip` on a lane of its own."""
    with patch(PATCH_RUN, side_effect=error):
        assert _package_folders(Path("/usr/bin/python3"), None) == ()


def test_package_folders_probe_the_driven_python(monkeypatch):
    """The manager asks the Python it drives, and asks nothing without one."""
    manager = Pip()
    monkeypatch.setattr(manager, "cli_path", None, raising=False)
    with patch(PATCH_RUN) as run:
        assert manager.package_folders == ()
    run.assert_not_called()

    manager = Pip()
    python = Path("/usr/bin/python3")
    monkeypatch.setattr(manager, "cli_path", python, raising=False)
    answer = _completed('["/usr/lib/python3.14/site-packages"]\n')
    with patch(PATCH_RUN, return_value=answer) as run:
        assert manager.package_folders == (Path("/usr/lib/python3.14/site-packages"),)
    assert run.call_args.args[0][0] == str(python)


def test_search_skips_running_interpreter_without_pip():
    """A standalone-app virtualenv carries no pip, so discovery falls through.

    `uv tool install` and `pipx` build `mpm` its own virtualenv and seed no pip
    into it. Selecting that interpreter would leave every `python -m pip` call
    failing against an environment the user never asked mpm to manage.
    """
    fake_exec = "/home/kde/.local/share/uv/tools/meta-package-manager/bin/python"
    missing = Path(fake_exec)
    with (
        patch(PATCH_EXEC, fake_exec),
        patch.object(Pip, "_running_from_bundled_app", return_value=False),
        patch.object(Pip, "_pip_install_blocked", return_value=False),
        patch.object(
            Pip, "_pip_module_missing", side_effect=lambda path: path == missing
        ),
        patch.object(CLIExecutor, "search_all_cli", _fake_base_search),
    ):
        found = list(Pip().search_all_cli(("python3", "python")))
    assert Path(fake_exec) not in found
    assert found == [Path("/usr/bin/python3"), Path("/usr/local/bin/python3")]


# --- User directory: the only packages that a full upgrade changes. -----------


@pytest.fixture
def new_pip(monkeypatch):
    """Build a new `pip` manager whose commands answer from a table.

    The table maps an option (`--dry-run`, `--user-site`, `--user`, `--outdated`)
    to the output of the command that carries it. The builder returns the manager
    and the list of the options answered.
    """

    def build(answers):
        manager = Pip()
        # A new instance takes a stand-in for its interpreter, so the tests never
        # run the Python of the host.
        vars(manager)["cli_path"] = PYTHON
        answered = []

        def run_cli(*args, **kwargs):
            option = next(option for option in answers if option in args)
            answered.append(option)
            return answers[option]

        monkeypatch.setattr(manager, "run_cli", run_cli)
        return manager, answered

    return build


def test_outdated_keeps_the_packages_of_the_user_directory(new_pip):
    """A package of the system leaves the listing, one of the user directory stays."""
    manager, answered = new_pip({
        "--dry-run": READ_ONLY,
        "--user-site": f"{USER_SITE}\n",
        "--user": USER_LIST,
        "--outdated": OUTDATED,
    })
    packages = list(manager.refiltered_outdated)
    assert [
        (p.id, str(p.installed_version), str(p.latest_version)) for p in packages
    ] == [("papaya", "1.0", "1.1")]
    assert answered == ["--dry-run", "--user-site", "--user", "--outdated"]
    assert manager.user_install_dir == USER_SITE


def test_outdated_queries_no_index_without_a_package_in_the_user_directory(new_pip):
    """With an empty user directory, pip asks PyPI about no package of the system."""
    manager, answered = new_pip({
        "--dry-run": READ_ONLY,
        "--user-site": f"{USER_SITE}\n",
        "--user": "[]",
        "--outdated": OUTDATED,
    })
    assert list(manager.refiltered_outdated) == []
    assert "--outdated" not in answered


def test_outdated_lists_every_package_of_a_writable_python(new_pip):
    """A Python that the user can write to, like a virtual environment, keeps all."""
    manager, answered = new_pip({"--dry-run": WRITABLE, "--outdated": OUTDATED})
    assert [p.id for p in manager.refiltered_outdated] == ["mango", "papaya"]
    assert answered == ["--dry-run", "--outdated"]


@pytest.mark.parametrize(
    ("decision", "user_install"),
    (
        pytest.param(READ_ONLY, True, id="read-only-site-packages"),
        pytest.param("User install by explicit request", True, id="user-setting"),
        pytest.param(WRITABLE, False, id="writable-site-packages"),
        pytest.param("Non-user install by explicit request", False, id="no-user"),
        pytest.param(
            "Non-user install due to --prefix or --target option", False, id="target"
        ),
        pytest.param(
            "Non-user install because user site-packages disabled",
            False,
            id="virtual-environment",
        ),
        pytest.param("", False, id="failed-dry-run"),
    ),
)
def test_the_dry_run_of_pip_decides(new_pip, decision, user_install):
    """Each answer of pip `26.3.1`, between the lines that surround it."""
    manager, _ = new_pip({
        "--dry-run": (
            "Using pip 26.3.1 from /usr/lib/python3.14/site-packages/pip (python 3.14)\n"
            f"{decision}\n"
            "Ignoring indexes: https://pypi.org/simple\n"
        ),
        "--user-site": f"{USER_SITE}\n",
    })
    assert (manager.user_install_dir == USER_SITE) is user_install


@pytest.mark.parametrize(
    ("decision", "upgraded"),
    (
        pytest.param(READ_ONLY, ("papaya",), id="user-directory"),
        pytest.param(WRITABLE, ("mango", "papaya"), id="writable-python"),
    ),
)
def test_upgrade_all_upgrades_what_outdated_keeps(
    new_pip, monkeypatch, decision, upgraded
):
    """A full upgrade copies no package of the system into the user directory."""
    manager, _ = new_pip({
        "--dry-run": decision,
        "--user-site": f"{USER_SITE}\n",
        "--user": USER_LIST,
        "--outdated": OUTDATED,
    })
    commands = []

    def run(*args, **kwargs):
        commands.append(args[0])
        return ""

    monkeypatch.setattr(manager, "run", run)
    manager.upgrade()
    assert commands == [
        (str(PYTHON), "-m", "pip", "--no-color", "install", "--upgrade", package_id)
        for package_id in upgraded
    ]


def test_a_real_pip_names_its_user_directory(monkeypatch, tmp_path):
    """The bundled pip of the running Python, as pip documents none of its answers.

    A virtual environment that reads the packages of its base Python leaves the
    user directory on, where a plain one turns it off.
    """
    pytest.importorskip("ensurepip")
    environment = tmp_path / "venv"
    windows = os.name == "nt"
    venv.create(
        environment, system_site_packages=True, symlinks=not windows, with_pip=True
    )
    monkeypatch.setenv("PIP_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("PYTHONUSERBASE", str(tmp_path / "user"))

    def pip():
        manager = Pip()
        vars(manager)["cli_path"] = (
            environment / "Scripts" / "python.exe"
            if windows
            else environment / "bin" / "python"
        )
        return manager

    monkeypatch.setenv("PIP_USER", "0")
    assert pip().user_install_dir is None

    monkeypatch.setenv("PIP_USER", "1")
    manager = pip()
    user_dir = manager.user_install_dir
    assert user_dir is not None
    assert user_dir.is_relative_to(tmp_path / "user")
    assert manager._packages_in(user_dir) == frozenset()

    metadata = user_dir / "papaya-1.0.dist-info" / "METADATA"
    metadata.parent.mkdir(parents=True)
    metadata.write_text(
        "Metadata-Version: 2.1\nName: papaya\nVersion: 1.0\n", encoding="UTF-8"
    )
    assert manager._packages_in(user_dir) == {"papaya"}
    assert manager.cli_errors == []


# --- Metadata: the core metadata of each installed distribution. --------------

# METADATA headers of real distributions, trimmed to the fields the extractor reads
# and to a few classifiers at most. Every kept line is verbatim.

SEMANTIC_VERSION_METADATA = """\
Metadata-Version: 2.1
Name: semantic-version
Version: 2.10.0
Summary: A library implementing the 'SemVer' scheme.
Home-page: https://github.com/rbarrois/python-semanticversion
Author: Raphaël Barrois
Author-email: raphael.barrois+semver@polytechnique.org
License: BSD
Keywords: semantic version,versioning,version
Classifier: Development Status :: 5 - Production/Stable
Classifier: Intended Audience :: Developers
Classifier: License :: OSI Approved :: BSD License
Requires-Dist: Django (>=1.11) ; extra == 'dev'
Requires-Dist: nose2 ; extra == 'dev'
Requires-Dist: tox ; extra == 'dev'
Requires-Dist: check-manifest ; extra == 'dev'
Requires-Dist: coverage ; extra == 'dev'
Requires-Dist: flake8 ; extra == 'dev'
Requires-Dist: wheel ; extra == 'dev'
Requires-Dist: zest.releaser[recommended] ; extra == 'dev'
Requires-Dist: readme-renderer (<25.0) ; (python_version == "3.4") and extra == 'dev'
Requires-Dist: colorama (<=0.4.1) ; (python_version == "3.4") and extra == 'dev'
Requires-Dist: Sphinx ; extra == 'doc'
Requires-Dist: sphinx-rtd-theme ; extra == 'doc'
"""

PYYAML_METADATA = """\
Metadata-Version: 2.4
Name: PyYAML
Version: 6.0.3
Summary: YAML parser and emitter for Python
Home-page: https://pyyaml.org/
Download-URL: https://pypi.org/project/PyYAML/
Author: Kirill Simonov
Author-email: xi@resolvent.net
License: MIT
Project-URL: Bug Tracker, https://github.com/yaml/pyyaml/issues
Project-URL: CI, https://github.com/yaml/pyyaml/actions
Project-URL: Documentation, https://pyyaml.org/wiki/PyYAMLDocumentation
Project-URL: Mailing lists, http://lists.sourceforge.net/lists/listinfo/yaml-core
Project-URL: Source Code, https://github.com/yaml/pyyaml
Classifier: Development Status :: 5 - Production/Stable
"""

ALABASTER_METADATA = """\
Metadata-Version: 2.1
Name: alabaster
Version: 1.0.0
Summary: A light, configurable Sphinx theme
Maintainer: Adam Turner
Maintainer-email: Jeff Forcier <jeff@bitprophet.org>
Classifier: Framework :: Sphinx :: Theme
Project-URL: Changelog, https://alabaster.readthedocs.io/en/latest/changelog.html
Project-URL: Documentation, https://alabaster.readthedocs.io/
Project-URL: Download, https://pypi.org/project/alabaster/
Project-URL: Homepage, https://alabaster.readthedocs.io/
Project-URL: Issue tracker, https://github.com/sphinx-doc/alabaster/issues
Project-URL: Source, https://github.com/sphinx-doc/alabaster
"""

# The `License` header of this one holds the license text, of which the first
# paragraph is kept.
SETUPTOOLS_SCM_METADATA = """\
Metadata-Version: 2.4
Name: setuptools-scm
Version: 9.2.2
Summary: the blessed package to manage your versions by scm tags
Author-email: Ronny Pfannschmidt <opensource@ronnypfannschmidt.de>
License: Permission is hereby granted, free of charge, to any person obtaining a copy
        of this software and associated documentation files (the "Software"), to deal
        in the Software without restriction, including without limitation the rights
        to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
        copies of the Software, and to permit persons to whom the Software is
        furnished to do so, subject to the following conditions:
Project-URL: documentation, https://setuptools-scm.readthedocs.io/
Project-URL: repository, https://github.com/pypa/setuptools-scm/
Classifier: License :: OSI Approved :: MIT License
Requires-Dist: packaging>=20
Requires-Dist: setuptools
Requires-Dist: tomli>=1; python_version < "3.11"
Requires-Dist: typing-extensions; python_version < "3.10"
"""

PACKAGING_METADATA = """\
Metadata-Version: 2.4
Name: packaging
Version: 26.3
Summary: Core utilities for Python packages
Author-email: Donald Stufft <donald@stufft.io>
License-Expression: Apache-2.0 OR BSD-2-Clause
Classifier: Development Status :: 5 - Production/Stable
Classifier: Typing :: Typed
Project-URL: Documentation, https://packaging.pypa.io/
Project-URL: Source, https://github.com/pypa/packaging
"""

SPHINX_LINT_METADATA = """\
Metadata-Version: 2.4
Name: sphinx-lint
Version: 1.0.2
Project-URL: Changelog, https://github.com/sphinx-contrib/sphinx-lint/releases
Project-URL: Repository, https://github.com/sphinx-contrib/sphinx-lint
Author-email: Georg Brandl <georg@python.org>, Julien Palard <julien@palard.fr>
License-Expression: PSF-2.0
Classifier: Topic :: Documentation :: Sphinx
Requires-Dist: polib
Requires-Dist: regex
Requires-Dist: pytest; extra == 'tests'
Requires-Dist: pytest-cov; extra == 'tests'
"""

WEBCOLORS_METADATA = """\
Metadata-Version: 2.1
Name: webcolors
Version: 25.10.0
Summary: A library for working with the color formats defined by HTML and CSS.
Keywords: color,css,html,web
Author: James Bennett
License: BSD-3-Clause
Project-URL: Documentation, https://webcolors.readthedocs.io
Project-URL: Source Code, https://github.com/ubernostrum/webcolors
"""

PYPI_SUPPLIER = Supplier(name="PyPI", url="https://pypi.org")


def _dist_info(
    tmp_path: Path, metadata: str, encoding: str = "UTF-8"
) -> importlib.metadata.PathDistribution:
    """Install `metadata` as the `METADATA` file of a `.dist-info` directory.

    The directory is named after the `Name` and `Version` headers, the way an
    installer lays it out.
    """
    headers = email.message_from_string(metadata)
    dist_info = tmp_path / f"{headers['Name']}-{headers['Version']}.dist-info"
    dist_info.mkdir()
    (dist_info / "METADATA").write_bytes(metadata.encode(encoding))
    return importlib.metadata.PathDistribution(dist_info)


@pytest.mark.parametrize(
    ("spec", "expected"),
    (
        # The example of the docstring.
        ("cryptography[ssh]>=42", ("cryptography", "[ssh]", ">=42")),
        # From click-extra 9.4.1.
        ("tabulate[widechars]>=0.9", ("tabulate", "[widechars]", ">=0.9")),
        # From semantic-version 2.10.0, as left before its `;` marker.
        ("Django (>=1.11) ", ("Django", "", "(>=1.11)")),
        ("zest.releaser[recommended] ", ("zest.releaser", "[recommended]", "")),
        # From setuptools-scm 9.2.2.
        ("setuptools", ("setuptools", "", "")),
        ("", ("", "", "")),
    ),
)
def test_split_dep_spec(spec, expected):
    """A requirement splits into its name, its extras and its version constraint."""
    assert _split_dep_spec(spec) == expected


@pytest.mark.parametrize(
    ("metadata", "expected"),
    (
        pytest.param(
            SEMANTIC_VERSION_METADATA,
            PackageMetadata(
                homepage="https://github.com/rbarrois/python-semanticversion",
                license_declared="BSD",
                license_concluded="BSD",
                supplier=PYPI_SUPPLIER,
                originator=Originator(
                    name="Raphaël Barrois",
                    email="raphael.barrois+semver@polytechnique.org",
                ),
                summary="A library implementing the 'SemVer' scheme.",
                description="A library implementing the 'SemVer' scheme.",
                dependencies=(
                    Dependency("Django", DependencyScope.OPTIONAL, "(>=1.11)"),
                    Dependency("nose2", DependencyScope.OPTIONAL),
                    Dependency("tox", DependencyScope.OPTIONAL),
                    Dependency("check-manifest", DependencyScope.OPTIONAL),
                    Dependency("coverage", DependencyScope.OPTIONAL),
                    Dependency("flake8", DependencyScope.OPTIONAL),
                    Dependency("wheel", DependencyScope.OPTIONAL),
                    Dependency("zest.releaser", DependencyScope.OPTIONAL),
                    Dependency("readme-renderer", DependencyScope.OPTIONAL, "(<25.0)"),
                    Dependency("colorama", DependencyScope.OPTIONAL, "(<=0.4.1)"),
                    Dependency("Sphinx", DependencyScope.OPTIONAL),
                    Dependency("sphinx-rtd-theme", DependencyScope.OPTIONAL),
                ),
                extras={
                    "pip.keywords": "semantic version,versioning,version",
                    "pip.classifiers": [
                        "Development Status :: 5 - Production/Stable",
                        "Intended Audience :: Developers",
                        "License :: OSI Approved :: BSD License",
                    ],
                },
            ),
            id="author-keywords-and-markers",
        ),
        pytest.param(
            PYYAML_METADATA,
            PackageMetadata(
                download_url="https://pypi.org/project/PyYAML/",
                homepage="https://pyyaml.org/",
                vcs_url="https://github.com/yaml/pyyaml",
                issue_tracker_url="https://github.com/yaml/pyyaml/issues",
                license_declared="MIT",
                license_concluded="MIT",
                supplier=PYPI_SUPPLIER,
                originator=Originator(name="Kirill Simonov", email="xi@resolvent.net"),
                summary="YAML parser and emitter for Python",
                description="YAML parser and emitter for Python",
                extras={
                    "pip.classifiers": ["Development Status :: 5 - Production/Stable"]
                },
            ),
            id="home-page-over-project-urls",
        ),
        pytest.param(
            ALABASTER_METADATA,
            PackageMetadata(
                homepage="https://alabaster.readthedocs.io/",
                vcs_url="https://github.com/sphinx-doc/alabaster",
                issue_tracker_url="https://github.com/sphinx-doc/alabaster/issues",
                supplier=PYPI_SUPPLIER,
                originator=Originator(name="Adam Turner", email="jeff@bitprophet.org"),
                summary="A light, configurable Sphinx theme",
                description="A light, configurable Sphinx theme",
                extras={"pip.classifiers": ["Framework :: Sphinx :: Theme"]},
            ),
            id="maintainer-fallback",
        ),
        pytest.param(
            SETUPTOOLS_SCM_METADATA,
            PackageMetadata(
                homepage="https://setuptools-scm.readthedocs.io/",
                vcs_url="https://github.com/pypa/setuptools-scm/",
                license_declared=(
                    "Permission is hereby granted, free of charge, to any person "
                    "obtaining a copy"
                ),
                license_concluded=(
                    "Permission is hereby granted, free of charge, to any person "
                    "obtaining a copy"
                ),
                supplier=PYPI_SUPPLIER,
                originator=Originator(
                    name="Ronny Pfannschmidt",
                    email="opensource@ronnypfannschmidt.de",
                ),
                summary="the blessed package to manage your versions by scm tags",
                description="the blessed package to manage your versions by scm tags",
                dependencies=(
                    Dependency("packaging", version_constraint=">=20"),
                    Dependency("setuptools"),
                    Dependency("tomli", version_constraint=">=1"),
                    Dependency("typing-extensions"),
                ),
                extras={"pip.classifiers": ["License :: OSI Approved :: MIT License"]},
            ),
            id="license-text-and-author-in-address",
        ),
        pytest.param(
            PACKAGING_METADATA,
            PackageMetadata(
                homepage="https://packaging.pypa.io/",
                vcs_url="https://github.com/pypa/packaging",
                license_declared="Apache-2.0 OR BSD-2-Clause",
                license_concluded="Apache-2.0 OR BSD-2-Clause",
                supplier=PYPI_SUPPLIER,
                originator=Originator(name="Donald Stufft", email="donald@stufft.io"),
                summary="Core utilities for Python packages",
                description="Core utilities for Python packages",
                extras={
                    "pip.classifiers": [
                        "Development Status :: 5 - Production/Stable",
                        "Typing :: Typed",
                    ]
                },
            ),
            id="license-expression",
        ),
        pytest.param(
            SPHINX_LINT_METADATA,
            PackageMetadata(
                vcs_url="https://github.com/sphinx-contrib/sphinx-lint",
                license_declared="PSF-2.0",
                license_concluded="PSF-2.0",
                supplier=PYPI_SUPPLIER,
                originator=Originator(name="Georg Brandl", email="georg@python.org"),
                dependencies=(
                    Dependency("polib"),
                    Dependency("regex"),
                    Dependency("pytest", DependencyScope.OPTIONAL),
                    Dependency("pytest-cov", DependencyScope.OPTIONAL),
                ),
                extras={"pip.classifiers": ["Topic :: Documentation :: Sphinx"]},
            ),
            id="two-authors-in-address",
        ),
        pytest.param(
            WEBCOLORS_METADATA,
            PackageMetadata(
                homepage="https://webcolors.readthedocs.io",
                vcs_url="https://github.com/ubernostrum/webcolors",
                license_declared="BSD-3-Clause",
                license_concluded="BSD-3-Clause",
                supplier=PYPI_SUPPLIER,
                originator=Originator(name="James Bennett"),
                summary=(
                    "A library for working with the color formats defined by HTML "
                    "and CSS."
                ),
                description=(
                    "A library for working with the color formats defined by HTML "
                    "and CSS."
                ),
                extras={"pip.keywords": "color,css,html,web"},
            ),
            id="author-without-address",
        ),
    ),
)
def test_distribution_metadata(tmp_path, metadata, expected):
    """The core metadata of a distribution fills the portable fields.

    A `Home-page` header wins over every `Project-URL`, whose labels otherwise
    pick the homepage, the repository and the tracker. The license comes from
    `License-Expression`, else from `License`, of which a text keeps its first
    line. The maintainer stands in for a missing author, then the name of the
    first entry of the address field, whose address is kept alone. A
    requirement keeps its name and its constraint, but not its extras, and is
    optional when its environment marker names an extra.
    """
    assert Pip._distribution_metadata(_dist_info(tmp_path, metadata)) == expected


def test_package_metadata_batch_skips_an_empty_inventory():
    """No package to enrich means no distribution lookup."""
    with patch(PATCH_DIST, side_effect=AssertionError("looked up")) as distribution:
        assert list(Pip().package_metadata_batch([])) == []
    distribution.assert_not_called()


@pytest.mark.parametrize(
    ("encoding", "enriched"),
    (
        pytest.param("UTF-8", True, id="decodable"),
        pytest.param("latin-1", False, id="undecodable"),
    ),
)
def test_package_metadata_batch_enriches_each_package_alone(
    tmp_path, encoding, enriched
):
    """A package whose metadata cannot be read stays bare beside the others.

    One package is unknown to the environment. In the second case, the
    `METADATA` file of the other one is no valid UTF-8, like the file of an old
    installer that wrote in the platform encoding.
    """
    distributions = {
        "semantic-version": _dist_info(tmp_path, SEMANTIC_VERSION_METADATA, encoding)
    }

    def distribution(name):
        if name not in distributions:
            raise importlib.metadata.PackageNotFoundError(name)
        return distributions[name]

    manager = Pip()
    packages = [
        manager.package(id="semantic-version"),
        manager.package(id="requests"),
    ]
    with patch(PATCH_DIST, side_effect=distribution):
        results = list(manager.package_metadata_batch(packages))

    assert [package.id for package, _ in results] == ["semantic-version", "requests"]
    (_, semantic_version), (_, requests) = results
    assert (semantic_version is EMPTY_METADATA) is not enriched
    assert semantic_version.summary == (
        "A library implementing the 'SemVer' scheme." if enriched else None
    )
    assert requests is EMPTY_METADATA
