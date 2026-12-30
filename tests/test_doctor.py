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
"""Checks for the `doctor` operation and its dedicated contract.

Health comes from the diagnostic command's exit code alone, the report merges
`<stdout>` and `<stderr>`, and the diagnosis never inflates the end-of-run
error tally. The argv assertions monkeypatch the binary-resolution seams on the
pooled manager singletons, so they run identically on any host.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from meta_package_manager.capabilities import Operations, implements
from meta_package_manager.execution import CLIError
from meta_package_manager.pool import pool
from meta_package_manager.sudo import InstallRoot

from .fake_manager import FakeManager
from .test_sudo import only_escalator


@pytest.mark.parametrize(
    ("manager_id", "token"),
    (
        ("apt", "check"),
        ("brew", "doctor"),
        ("cask", "doctor"),
        ("composer", "diagnose"),
        ("dnf", "check"),
        ("flatpak", "--dry-run"),
        ("gem", "check"),
        ("mise", "doctor"),
        ("npm", "doctor"),
        ("pacman", "--check"),
        ("pip", "check"),
        ("pkg", "--checksums"),
        ("scoop", "checkup"),
        ("xbps", "--all"),
    ),
)
def test_doctor_cli_argv(monkeypatch, manager_id, token):
    """Each manager's diagnostic invocation carries its native verb."""
    manager = pool[manager_id]
    monkeypatch.setattr(
        manager, "cli_path", Path("/fake/bin") / manager.cli_names[0], raising=False
    )
    monkeypatch.setattr(manager, "which", lambda name: Path("/fake/bin") / name)
    monkeypatch.setattr(
        manager, "sibling_cli", lambda name, **kwargs: Path("/fake/bin") / name
    )
    tokens = tuple(str(arg) for arg in manager.doctor_cli())
    assert token in tokens


@pytest.mark.parametrize(
    "manager_id",
    ("apt", "brew", "cask", "dnf", "macports", "pacman", "pip", "tlmgr", "xbps"),
)
def test_doctor_supported(manager_id):
    assert implements(pool[manager_id], Operations.doctor) is True


@pytest.mark.parametrize("manager_id", ("cargo", "cave", "mas", "snap", "uv"))
def test_doctor_unsupported(manager_id):
    assert implements(pool[manager_id], Operations.doctor) is False


# Base orchestrator contract, driven through a stubbed run().


def _doctor_with_stubbed_run(monkeypatch, *, code, stdout, stderr, completed=True):
    """Run `doctor()` on a manager whose `run` mimics one executor outcome.

    Reproduces `run()`'s observable surface: sets `_last_run` on completion
    (or leaves it `None` for a spawn that never finished), applies the failure
    gate's default tolerance (a non-zero exit only accumulates a `CLIError`
    when `<stderr>` is non-empty), and returns `<stdout>`.
    """
    manager = pool["mise"]
    monkeypatch.setattr(manager, "doctor_cli", lambda: ("doctor",))
    monkeypatch.setattr(manager, "cli_errors", [])

    def fake_run(*args, **kwargs):
        manager._last_run = (code, stdout, stderr) if completed else None
        if completed and code and stderr:
            manager.cli_errors.append(CLIError(code, stdout, stderr))
        elif not completed:
            manager.cli_errors.append(CLIError(None, "", "Timed out."))
        return stdout

    monkeypatch.setattr(manager, "run", fake_run)
    return manager


@pytest.mark.parametrize(
    ("code", "stdout", "stderr", "verdict"),
    (
        # A healthy run merges both streams into the report.
        pytest.param(
            0,
            "All good.",
            "Note: chatter.",
            (True, "All good.\nNote: chatter."),
            id="healthy-merges-streams",
        ),
        # A non-zero exit with a silent `<stderr>`, the shape of `pip check`, passes
        # the failure gate but still reads as unhealthy: the exit code is the
        # verdict.
        pytest.param(
            1,
            "conflicting dependencies found",
            "",
            (False, "conflicting dependencies found"),
            id="unhealthy-from-stdout-only-exit",
        ),
        # The unhealthy exit is the diagnosis, not a plumbing error: the `CLIError`
        # of the gate is reclaimed, so the end-of-run summary is not inflated.
        pytest.param(
            1,
            "",
            "Warning: broken linkage.",
            (False, "Warning: broken linkage."),
            id="reclaims-failure-gate-entry",
        ),
    ),
)
def test_doctor_verdict(monkeypatch, code, stdout, stderr, verdict):
    """The exit code decides the health, and no run leaves a `CLIError` behind."""
    manager = _doctor_with_stubbed_run(
        monkeypatch, code=code, stdout=stdout, stderr=stderr
    )
    assert manager.doctor() == verdict
    assert manager.cli_errors == []


def test_doctor_incomplete_run_stays_an_error(monkeypatch):
    """A spawn that never completed is a plumbing error.

    A timeout or an interrupt is one: the manager is unhealthy, and its `CLIError` stays
    in the tally.
    """
    manager = _doctor_with_stubbed_run(
        monkeypatch, code=0, stdout="", stderr="", completed=False
    )
    assert manager.doctor() == (False, "")
    assert len(manager.cli_errors) == 1


def test_base_doctor_not_implemented():
    """A manager without a diagnostic verb propagates `NotImplementedError`."""
    with pytest.raises(NotImplementedError):
        pool["uv"].doctor()


# CLI plumbing, driven through deterministic fakes.


@pytest.fixture(autouse=True)
def _no_host_escalator():
    """Keep the escalation report of `mpm doctor` off the real host's escalator.

    Pretends the host carries none, so the report spends no probe.
    """
    with only_escalator(None):
        yield


class HealthyDoctorFakeManager(FakeManager):
    """Fake manager whose diagnosis succeeds with a report."""

    def doctor_cli(self) -> tuple[str, ...]:
        return ("doctor",)

    def doctor(self) -> tuple[bool, str]:
        return True, "Your system is ready."


class SickDoctorFakeManager(HealthyDoctorFakeManager):
    """Fake manager whose diagnosis reports problems."""

    def doctor(self) -> tuple[bool, str]:
        return False, "Broken linkage found."


class SilentDoctorFakeManager(HealthyDoctorFakeManager):
    """Fake manager whose diagnosis succeeds silently (the apt-get check shape)."""

    def doctor(self) -> tuple[bool, str]:
        return True, ""


class StuckDoctorFakeManager(HealthyDoctorFakeManager):
    """Fake manager whose diagnosis never completes, like one that times out."""

    def doctor(self) -> tuple[bool, str]:
        self.cli_errors.append(CLIError(None, "", "Timed out."))
        return False, ""


@pytest.fixture
def select_fakes(monkeypatch):
    """Return a function that makes `fakes` the only managers `mpm` can select.

    Unlike `patch_pool_with`, a selection by operation leaves out the fakes that do
    not implement it, as on a real host.
    """

    def install(*fakes):
        def select(*args, implements_operation=None, **kwargs):
            for fake in fakes:
                if implements_operation is None or implements(
                    fake, implements_operation
                ):
                    yield fake

        monkeypatch.setattr(pool, "_select_managers", select)

    return install


def test_doctor_healthy_relays_report(invoke, patch_pool_with):
    fake = patch_pool_with(HealthyDoctorFakeManager())
    result = invoke("doctor")
    assert result.exit_code == 0
    assert f"{fake.id}:" in result.stdout
    assert "Your system is ready." in result.stdout


def test_doctor_opens_on_the_escalation_report(invoke, patch_pool_with):
    """The escalation report comes first, and never changes the exit code."""
    patch_pool_with(HealthyDoctorFakeManager())
    result = invoke("doctor")
    assert result.exit_code == 0
    assert result.stdout.startswith("Privilege escalation:\nEscalator: none found")


def test_doctor_without_diagnostic_verb_still_reports(invoke, select_fakes):
    """Selected managers that all lack a diagnostic verb are no selection error.

    The escalation report is the whole diagnosis, as on SliTaz with `tazpkg`.
    """
    fake = FakeManager()
    assert not implements(fake, Operations.doctor)
    select_fakes(fake)
    result = invoke("doctor")
    assert result.exit_code == 0
    assert result.stdout.startswith("Privilege escalation:")
    assert "None of the selected managers has a diagnostic verb." in result.stderr


def test_doctor_with_no_manager_selected_fails_after_reporting(invoke, select_fakes):
    """No manager selected at all stays the usual error.

    It comes once the escalation report is out.
    """
    select_fakes()
    result = invoke("doctor")
    assert result.exit_code == 2
    assert result.stdout.startswith("Privilege escalation:")
    assert "No manager selected." in result.stderr


def test_doctor_unhealthy_exits_nonzero(invoke, patch_pool_with):
    fake = patch_pool_with(SickDoctorFakeManager())
    result = invoke("doctor")
    assert result.exit_code == 1
    assert "Broken linkage found." in result.stdout
    assert f"1 manager reported problems ({fake.id})." in result.stderr


@pytest.mark.parametrize("flag", ("--zero-exit", "-0"))
def test_doctor_zero_exit_opt_out(invoke, patch_pool_with, flag):
    """-0/--zero-exit keeps the exit code at 0.

    The critical summary stays as the durable record.
    """
    fake = patch_pool_with(SickDoctorFakeManager())
    result = invoke(flag, "doctor")
    assert result.exit_code == 0
    assert f"1 manager reported problems ({fake.id})." in result.stderr


def test_doctor_silent_healthy_prints_no_section(invoke, patch_pool_with):
    """A healthy manager with an empty report gets no stdout section.

    The trail already says everything.
    """
    fake = patch_pool_with(SilentDoctorFakeManager())
    result = invoke("doctor")
    assert result.exit_code == 0
    assert f"{fake.id}:" not in result.stdout


# The serialized report: one document on `<stdout>`, and the same exit codes.


@pytest.mark.parametrize(
    ("args", "exit_code"),
    (
        pytest.param((), 1, id="findings-gate-the-run"),
        pytest.param(("--zero-exit",), 0, id="zero-exit"),
    ),
)
def test_doctor_json_document(invoke, select_fakes, monkeypatch, args, exit_code):
    """An entry for the escalation, then one per selected manager, in order.

    A manager with no diagnostic verb gets one too, and only the managers that ran
    a diagnosis count for the exit code.
    """
    root = InstallRoot(path=Path("/fake/root"), owner_uid=0, owner_name="root")
    monkeypatch.setattr(
        "meta_package_manager.cli_maintenance.inspect_install_root",
        lambda manager: root if manager.id == "healthydoctorfakemanager" else None,
    )
    select_fakes(
        SickDoctorFakeManager(),
        FakeManager(),
        HealthyDoctorFakeManager(),
        StuckDoctorFakeManager(),
    )
    result = invoke(*args, "--table-format", "json", "doctor")

    # Nothing but the document is on <stdout>, or this fails to parse.
    document = json.loads(result.stdout)
    escalation = document.pop("escalation")
    assert escalation["escalator"] is None
    assert escalation["ready"] is False
    assert escalation["report"].startswith("Escalator: none found")
    assert list(document.values()) == [
        {
            "id": "sickdoctorfakemanager",
            "name": "SickDoctorFakeManager",
            "result": "failed",
            "output": "Broken linkage found.",
            "install_root": None,
            "errors": [],
        },
        {
            "id": "fakemanager",
            "name": "FakeManager",
            "result": "none",
            "output": "",
            "install_root": None,
            "errors": [],
        },
        {
            "id": "healthydoctorfakemanager",
            "name": "HealthyDoctorFakeManager",
            "result": "ok",
            "output": "Your system is ready.",
            "install_root": {"path": str(root.path), "owner": "root"},
            "errors": [],
        },
        {
            "id": "stuckdoctorfakemanager",
            "name": "StuckDoctorFakeManager",
            "result": "failed",
            "output": "",
            "install_root": None,
            "errors": ["Timed out."],
        },
    ]
    assert list(document) == [entry["id"] for entry in document.values()]
    assert result.exit_code == exit_code
    assert "2 managers reported problems" in result.stderr


def test_doctor_json_without_diagnostic_verb(invoke, select_fakes):
    """The document is still printed when no selected manager can diagnose itself."""
    select_fakes(FakeManager())
    result = invoke("--table-format", "json", "doctor")
    assert result.exit_code == 0
    document = json.loads(result.stdout)
    assert list(document) == ["escalation", "fakemanager"]
    assert document["fakemanager"]["result"] == "none"


def test_doctor_json_with_no_manager_selected(invoke, select_fakes):
    """An empty selection is a usage error, with no document, like in `outdated`."""
    select_fakes()
    result = invoke("--table-format", "json", "doctor")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "No manager selected." in result.stderr


def test_doctor_toml_document(invoke, select_fakes):
    """The other serialization formats carry the document too.

    TOML has no null, so a field with no value is left out there.
    """
    select_fakes(FakeManager())
    result = invoke("--table-format", "toml", "doctor")
    assert result.exit_code == 0
    document = tomllib.loads(result.stdout)
    assert "escalator" not in document["escalation"]
    assert document["escalation"]["ready"] is False
    assert document["fakemanager"] == {
        "id": "fakemanager",
        "name": "FakeManager",
        "result": "none",
        "output": "",
        "errors": [],
    }


@pytest.mark.parametrize("table_format", ("csv", "github"))
def test_doctor_other_table_formats_keep_the_text(
    invoke, patch_pool_with, table_format
):
    """The report holds no table, so the other formats have nothing to render."""
    patch_pool_with(HealthyDoctorFakeManager())
    result = invoke("--table-format", table_format, "doctor")
    assert result.exit_code == 0
    assert result.stdout.startswith("Privilege escalation:")
