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

import re
import subprocess
from typing import ClassVar

from extra_platforms import WINDOWS

from ..manager import PackageManager

TYPE_CHECKING = False
if TYPE_CHECKING:
    from collections.abc import Generator, Iterator

    from ..package import Package


class WinGet(PackageManager):
    """Microsoft's official Windows package manager.

    mpm reads inventory from `winget list --details`, whose `Key: Value`
    blocks carry the installed version and an `Available Upgrades` section.

    ```{note}
    No operation is marked `sudo`, and escalating would be wrong. winget runs
    unelevated; a package whose installer wants administrator rights raises its
    own UAC prompt, which winget announces before handing over. Wrapping the
    call would instead decide the *scope* of every package: an EXE installer
    commonly picks user or machine by testing whether the caller is an
    administrator, and an MSIX registers per user and is
    [unsupported in the system context](https://learn.microsoft.com/en-us/windows/package-manager/winget/troubleshooting).

    What that costs is a package needing elevation from a session with no
    interactive desktop to answer the prompt. Measured on winget `1.29.290`,
    installing `7zip.7zip` from a medium-integrity shell reaches `Installer
    failed with exit code: 1` and winget exits `6`, where the same command
    succeeds elevated. Chocolatey is the opposite case and is escalated: it
    owns an administrator-locked tree of its own, so nothing there turns on
    which package is asked for.
    ```

    ```{note}
    `installed` and `outdated` read every application the `winget` catalog
    matches, whether winget installed it or not, like a vendor's own MSI:
    `winget update --all` upgrades those too. An application no source
    matches, or only `msstore` does, is left out.
    ```
    """

    # Search is read from winget's fixed-width column table. Store entries
    # still surface in `search`, but their real version cannot be queried
    # through `winget`, so mpm tags them with an `msstore` sentinel version
    # and sorts them below winget-native ones.
    #
    # Two Windows-only, process-level workarounds keep winget from taking
    # the calling process down with it:
    #
    # - winget is spawned with `DETACHED_PROCESS`. Its COM server and
    #   installer children call `GenerateConsoleCtrlEvent` as they shut
    #   down, broadcasting a `CTRL_C_EVENT` to every process sharing their
    #   console: detaching removes winget from that console, so the signal
    #   never reaches the caller.
    # - `WindowsPackageManagerServer.exe` is killed by image name after
    #   each call. This COM server is activated out-of-process, so it never
    #   inherits mpm's pipes and is never reaped by `communicate()`.
    operation_notes: ClassVar = {
        "installed": (
            "Every application the catalog matches is reported, whether the "
            "tool installed it or not, like a vendor's own MSI."
        ),
        "outdated": (
            "Every application the catalog matches is reported, whether the "
            "tool installed it or not, like a vendor's own MSI."
        ),
        "search": (
            "Store (`msstore`) entries cannot be queried for a real "
            "version, so they carry a sentinel version sorted below native "
            "ones."
        ),
    }

    documentation_url = "https://learn.microsoft.com/en-us/windows/package-manager/"
    repository_url = "https://github.com/microsoft/winget-cli"
    wikipedia_url = "https://en.wikipedia.org/wiki/Windows_Package_Manager"

    # No `logo`, and there never will be: Simple Icons dropped every Microsoft mark
    # in its `13.0.0`, after Microsoft's legal team restricted them to four approved
    # sources, usable without edits. Re-requests are auto-closed as duplicates of
    # the removal, so do not file one, and do not vendor the mark by hand:
    # https://github.com/simple-icons/simple-icons/issues/11236

    brewfile_entry_type = "winget"

    platforms = WINDOWS

    requirement = ">=1.29.280"
    """[`1.29.280`](https://github.com/microsoft/winget-cli/releases/tag/v1.29.280)
    is the first stable release shipping the `--no-progress` common argument that
    `post_args` passes on every invocation
    ([microsoft/winget-cli#6049](https://github.com/microsoft/winget-cli/pull/6049)),
    and the first whose `list --source` drops the packages that source does not
    match, which `installed` relies on
    ([microsoft/winget-cli#6159](https://github.com/microsoft/winget-cli/pull/6159)).
    """

    post_args = (
        "--accept-source-agreements",
        "--disable-interactivity",
        "--no-progress",
    )
    """
    `--accept-source-agreements`:
        Used to accept the source license agreement, and avoid the following prompt:

        ```{code-block} console

        > winget list
        The "msstore' source requires that you view the following agreements before using.
        Terms of Transaction: https://aka.ms/microsoft-store-terms-of-transaction
        The source requires the current machine's 2-letter geographic region to be sent to the backend service to function prope rly (ex. "US").

        Do you agree to all the source agreements terms?
        [Y] Yes [N] No:
        ```

    `--disable-interactivity`:
        Disable interactive prompts.

    `--no-progress`:
        Disable progress bar rendering, keeping spinner characters out of the
        output `mpm` captures.
    """

    version_regexes = (r"v(?P<version>\S+)",)
    """
    ```{code-block} pwsh-session

    > winget --version
    v1.29.290
    ```
    """

    start_failure_code = 0x8A150001
    """The code of a `winget` that started in the same millisecond as another one.

    winget opens its log file [before it reads its
    arguments](https://github.com/microsoft/winget-cli/blob/4e875302f931552ca1314c38b14ed66814d6206b/src/AppInstallerCLICore/Core.cpp#L119-L146).
    The name of that file ends on the millisecond of the start, and [no second
    process can write to
    it](https://github.com/microsoft/winget-cli/blob/4e875302f931552ca1314c38b14ed66814d6206b/src/AppInstallerCommonCore/FileLogger.cpp#L168-L188).
    So the second `winget` [exits with `APPINSTALLER_CLI_ERROR_INTERNAL_ERROR` and
    prints
    nothing](https://github.com/microsoft/winget-cli/blob/4e875302f931552ca1314c38b14ed66814d6206b/src/AppInstallerCLICore/Core.cpp#L206-L211).

    ```{todo}
    Drop this code once the `requirement` floor rises to a release that fixes
    [microsoft/winget-cli#6794](https://github.com/microsoft/winget-cli/issues/6794).
    ```
    """

    windows_creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0)
    """Detach winget from the calling process's console.

    When winget runs, the Windows COM infrastructure activates
    `WindowsPackageManagerServer.exe` as a separate process. Installer EXEs
    launched by `winget upgrade` or `winget install` are also spawned as
    grandchildren. Both the COM server and any installer EXEs call
    `GenerateConsoleCtrlEvent(0)` during their own shutdown, which broadcasts
    a `CTRL_C_EVENT` to every process sharing the same console — including the
    Python test runner — causing it to exit with code 1 even after all tests
    pass.

    `DETACHED_PROCESS` breaks the shared-console link: winget has no console,
    so neither the COM server nor any installer EXE can broadcast console events
    that reach us. Output is still captured because stdout and stderr are
    redirected to pipes, which are independent of console attachment.
    """

    windows_processes_to_cleanup = ("WindowsPackageManagerServer.exe",)
    """Kill winget's COM server after each call.

    `WindowsPackageManagerServer.exe` is activated by the Windows COM
    infrastructure when winget runs, not as a direct child process. It therefore
    does not inherit our pipe handles and is not reaped by `communicate()`.
    Kill it by image name after each call to avoid accumulating orphan COM
    server processes.
    """

    # Microsoft Store IDs are either 12-char product IDs or 14-char extension
    # IDs prefixed with `XP` (like `XP99BNH2JZBBQR`).
    _store_id_re = re.compile(r"^(?:[0-9A-Z]{12}|XP[0-9A-Z]{12})$")

    # Header line pattern. The `(N/M)` prefix is present only when multiple
    # packages are listed; a single result omits it.
    _header_re = re.compile(
        r"^(?:\(\d+/\d+\)\s+)?(.+)\s+\[([^\]]+)\]\s*$",
    )

    def _parse_details(
        self, output: str
    ) -> Iterator[tuple[str, str, str, dict[str, str]]]:
        """Parse `--details` output from `winget list`.

        Each package block starts with a header line and is followed by
        `Key: Value` metadata lines:

        ```{code-block} text

        (N/M) <Name> [<Id>]
        Version: <version>
        Publisher: <publisher>
        Origin Source: winget
        Available Upgrades:
          winget [<latest_version>]
        ```

        Each block yields its name, ID, installed version and the newest version
        each source offers. winget prints `Origin Source` only for a package it
        installed from a source, and `Available Upgrades` for any package a source
        holds a newer version of, however that package was installed: see
        [`WorkflowBase.cpp`](https://github.com/microsoft/winget-cli/blob/5b62860167520b1503b3880d5a026809eb07c6f4/src/AppInstallerCLICore/Workflows/WorkflowBase.cpp#L435-L458).
        """
        # Split output into per-package blocks on the header line.
        # The \S anchor after the optional (N/M) prefix prevents the split from
        # firing on indented upgrade lines like `  winget [1.2.3]`, which also
        # end with a bracketed token but are not package headers.
        blocks = re.split(
            r"(?=^(?:\(\d+/\d+\)\s+)?\S.+\[[^\]]+\]\s*$)",
            output,
            flags=re.MULTILINE,
        )

        for block in blocks:
            block = block.strip()
            if not block:
                continue

            lines = block.splitlines()
            header_match = self._header_re.match(lines[0])
            if not header_match:
                continue

            name = header_match.group(1).strip()
            package_id = header_match.group(2).strip()

            # Collect key:value fields from the remaining lines.
            fields: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    key, _, value = line.partition(":")
                    fields[key.strip()] = value.strip()

            version = fields.get("Version")
            if not version:
                continue

            # The "Available Upgrades" section closes the block, one indented
            # `<source> [<version>]` line per source.
            upgrades: dict[str, str] = {}
            section = re.split(
                r"^Available Upgrades:\s*$", block, maxsplit=1, flags=re.MULTILINE
            )
            if len(section) == 2:
                upgrades = dict(
                    re.findall(
                        r"^\s+(\S+)\s+\[([^\]]+)\]\s*$",
                        section[1],
                        flags=re.MULTILINE,
                    )
                )

            yield name, package_id, version, upgrades

    def _parse_table(self, output: str) -> Iterator[Generator[str, None, None]]:
        """Parse a table from the output of a winget command, as generators of cells."""
        # Extract table.
        table_start = "Name "
        if table_start not in output:
            return
        assert output.count(table_start) == 1, (
            f"{table_start!r} not unique in:\n{output}"
        )
        table = output[output.index(table_start) :]

        # Check table format.
        lines = table.splitlines()
        assert re.match(r"^-+$", lines[1]), (
            f"Table headers not followed by expected separator:\n{table}"
        )
        # Use the separator line as the authoritative table width; winget may
        # omit trailing spaces from the header line, making it one character
        # shorter than the dashes.
        table_width = len(lines[1])
        assert all(len(line) <= table_width for line in lines[2:]), (
            f"Table lines with different width:\n{table}"
        )

        # Guess column positions.
        headers = []
        col_str = ""
        for char in lines[0]:
            if col_str and char != " " and " " in col_str:
                headers.append(col_str)
                col_str = ""
            col_str += char
        if col_str:
            headers.append(col_str)

        col_ranges = []
        for header in headers:
            start = lines[0].index(header)
            end = start + len(header)
            col_ranges.append((start, end))

        for line in lines[2:]:
            yield (line[start:end].strip() for start, end in col_ranges)

    def _build_package(self, name: str, package_id: str, version: str) -> Package:
        """Build a {class}`Package` from a search result row.

        Microsoft Store packages have their `latest_version` set to the
        `msstore` sentinel because their real version cannot be queried via
        `winget`. The sentinel is later used by {meth}`search` to push Store
        results below winget-native ones.
        """
        if self._store_id_re.match(package_id):
            return self.package(id=package_id, name=name, latest_version="msstore")
        return self.package(id=package_id, name=name, latest_version=version)

    @property
    def installed(self) -> Iterator[Package]:
        r"""Fetch installed packages.

        ```{code-block} pwsh-session

        > winget list --source winget --details --accept-source-agreements --disable-interactivity --no-progress
        (1/53) 7-Zip 26.03 (x64) [7zip.7zip]
        Version: 26.03
        Publisher: Igor Pavlov
        Local Identifier: ARP\Machine\X64\7-Zip
        Product Code: 7-zip
        Installer Category: exe
        Installed Scope: Machine
        Installed Location: C:\Program Files\7-Zip\
        (10/53) hyperfine [sharkdp.hyperfine]
        Version: 1.20.0
        Publisher: David Peter
        Local Identifier: ARP\User\X64\sharkdp.hyperfine_Microsoft.Winget.Source_8wekyb3d8bbwe
        Product Code: sharkdp.hyperfine_microsoft.winget.source_8wekyb3d8bbwe
        Installer Category: portable
        Installed Scope: User
        Installed Architecture: X64
        Installed Location: C:\Users\runneradmin\AppData\Local\Microsoft\WinGet\Packages\sharkdp.hyperfine_Microsoft.Winget.Source_8wekyb3d8bbwe
        Origin Source: winget
        ```

        `--source winget` lists every installed package the `winget` catalog
        matches, whatever installed it, and leaves out the others.
        """
        output = self.run_cli("list", "--source", "winget", "--details")

        for name, package_id, installed_version, _ in self._parse_details(output):
            yield self.package(
                id=package_id,
                name=name,
                installed_version=installed_version,
            )

    @property
    def outdated(self) -> Iterator[Package]:
        """Fetch outdated packages.

        ```{code-block} pwsh-session

        > winget list --upgrade-available --details --accept-source-agreements --disable-interactivity --no-progress
        (1/4) Git [Git.Git]
        Version: 2.37.3
        Publisher: The Git Development Community
        Origin Source: winget
        Available Upgrades:
          winget [2.45.1]

        (2/4) Microsoft Edge [Microsoft.Edge]
        Version: 109.0.1518.70
        Publisher: Microsoft
        Origin Source: winget
        Available Upgrades:
          winget [125.0.2535.51]
        ```

        Returns every package with an upgrade from the `winget` source, whatever
        installed it: `winget update --all` upgrades all of them. A package only
        `msstore` offers an upgrade for is left out.
        """
        output = self.run_cli("list", "--upgrade-available", "--details")

        for name, package_id, installed_version, upgrades in self._parse_details(
            output
        ):
            latest_version = upgrades.get("winget")
            if latest_version is None:
                continue
            yield self.package(
                id=package_id,
                name=name,
                installed_version=installed_version,
                latest_version=latest_version,
            )

    def search(self, query: str, extended: bool, exact: bool) -> Iterator[Package]:
        """Fetch matching packages.

        ```{code-block} pwsh-session

        > winget search --query vscode --accept-source-agreements --disable-interactivity --no-progress
        Name                             Id                               Version      Match               Source
        ---------------------------------------------------------------------------------------------------------
        Microsoft Visual Studio Code     Microsoft.VisualStudioCode       1.89.1       Moniker: vscode     winget
        MrCode                           zokugun.MrCode                   1.82.0.23253 Tag: vscode         winget
        VSCodium Insiders                VSCodium.VSCodium.Insiders       1.88.0.24095 Tag: vscode         winget
        VSCodium                         VSCodium.VSCodium                1.89.1.24130 Tag: vscode         winget
        Upgit                            pluveto.Upgit                    0.2.18       Tag: vscode         winget
        vscli                            michidk.vscli                    0.3.0        Tag: vscode         winget
        Huawei QuickApp IDE              Huawei.QuickAppIde               14.0.1       Tag: vscode         winget
        TheiaBlueprint                   EclipseFoundation.TheiaBlueprint 1.44.0       Tag: vscode         winget
        Codium                           Alex313031.Codium                1.86.2.24053 Tag: vscode         winget
        Cursor Editor                    CursorAI,Inc.Cursor              latest       Tag: vscode         winget
        Microsoft Visual Studio Code CLI Microsoft.VisualStudioCode.CLI   1.89.1       Moniker: vscode-cli winget
        ```

        ```{code-block} pwsh-session

        > winget search --query vscode --exact --accept-source-agreements --disable-interactivity --no-progress
        Name                         Id                               Version      Match           Source
        -------------------------------------------------------------------------------------------------
        Microsoft Visual Studio Code Microsoft.VisualStudioCode       1.89.1       Moniker: vscode winget
        MrCode                       zokugun.MrCode                   1.82.0.23253 Tag: vscode     winget
        VSCodium Insiders            VSCodium.VSCodium.Insiders       1.88.0.24095 Tag: vscode     winget
        VSCodium                     VSCodium.VSCodium                1.89.1.24130 Tag: vscode     winget
        Upgit                        pluveto.Upgit                    0.2.18       Tag: vscode     winget
        vscli                        michidk.vscli                    0.3.0        Tag: vscode     winget
        Huawei QuickApp IDE          Huawei.QuickAppIde               14.0.1       Tag: vscode     winget
        TheiaBlueprint               EclipseFoundation.TheiaBlueprint 1.44.0       Tag: vscode     winget
        Codium                       Alex313031.Codium                1.86.2.24053 Tag: vscode     winget
        Cursor Editor                CursorAI,Inc.Cursor              latest       Tag: vscode     winget
        ```

        ```{code-block} pwsh-session

        > winget search --id VSCodium.VSCodium --accept-source-agreements --disable-interactivity --no-progress
        Name              Id                         Version      Source
        ----------------------------------------------------------------
        VSCodium Insiders VSCodium.VSCodium.Insiders 1.88.0.24095 winget
        VSCodium          VSCodium.VSCodium          1.89.1.24130 winget
        ```

        ```{code-block} pwsh-session

        > winget search --name Codium --accept-source-agreements --disable-interactivity --no-progress
        Name              Id                         Version      Source
        ----------------------------------------------------------------
        Codium            Alex313031.Codium          1.86.2.24053 winget
        VSCodium Insiders VSCodium.VSCodium.Insiders 1.88.0.24095 winget
        VSCodium          VSCodium.VSCodium          1.89.1.24130 winget
        ```

        ```{code-block} pwsh-session

        > winget search --id VSCodium.VSCodium --exact --accept-source-agreements --disable-interactivity --no-progress
        Name     Id                Version      Source
        ----------------------------------------------
        VSCodium VSCodium.VSCodium 1.89.1.24130 winget
        ```

        ```{code-block} pwsh-session

        > winget search --name Codium --exact --accept-source-agreements --disable-interactivity --no-progress
        Name   Id                Version      Source
        --------------------------------------------
        Codium Alex313031.Codium 1.86.2.24053 winget
        ```
        """
        results: list[Package] = []

        # Default search is extended to all metadata: id, name, moniker and tag.
        if extended:
            args = ["search", "--query", query]
            # Exact search deactivates substring search.
            if exact:
                args.append("--exact")
            output = self.run_cli(args, auto_extra_args=True)
            for name, package_id, version, _, _ in self._parse_table(output):
                results.append(self._build_package(name, package_id, version))

        # For non-extended search, we need to perform 2 queries, one for id and
        # one for name.
        else:
            for field in "--id", "--name":
                output = self.run_cli(
                    "search",
                    field,
                    query,
                    "--exact" if exact else None,
                    auto_extra_args=True,
                )
                for name, package_id, version, _ in self._parse_table(output):
                    results.append(self._build_package(name, package_id, version))

        # Yield winget-native packages first, Microsoft Store packages last.
        yield from sorted(results, key=lambda p: bool(self._store_id_re.match(p.id)))

    def install(self, package_id: str, version: str | None = None) -> str:
        """Install one package.

        ```{code-block} pwsh-session

        > winget install --id Microsoft.PowerToys --accept-package-agreements --accept-source-agreements --disable-interactivity --no-progress
        Found Power Toys [Microsoft.PowerToys] Version 0.15.2
        This application is licensed to you by its owner.
        Microsoft is not responsible for, nor does it grant any licenses to, third-party packages.
        Successfully verified installer hash
        Starting package install...
          ██████████████████████████████  100%
        Successfully installed
        ```
        """
        args = ["install", "--id", package_id, "--accept-package-agreements"]
        if version:
            args += ["--version", version]
        return self.run_cli(args)

    def upgrade_all_cli(self) -> tuple[str, ...]:
        """Generates the CLI to upgrade all outdated packages.

        ```{code-block} pwsh-session

        > winget update --all --accept-package-agreements --accept-source-agreements --disable-interactivity --no-progress
        Name                            Id                            Version       Available     Source
        ------------------------------------------------------------------------------------------------
        Microsoft Edge                  Microsoft.Edge                109.0.1518.70 125.0.2535.51 winget
        Microsoft Edge WebView2 Runtime Microsoft.EdgeWebView2Runtime 109.0.1518.70 125.0.2535.51 winget
        Python Launcher                 Python.Launchez               < 3.12.0      3.12.0        winget
        Microsoft Visual C++ (x86)...   Microsoft.VCRedist.2015+.X86  14.34.31931.0 14.38.33135.0 winget
        4 upgrades available.

        Installing dependencies:
        This package requires the following dependencies:
          - Packages
              Microsoft.UI.Xaml.2.8 [>= 8.2306.22001.0]
        (1/3) Found Microsoft Edge WebView2 Runtime [Microsoft.EdgeWebView2Runtime] Version 125. 0.2535.51
        This application is licensed to you by its owner.
        Microsoft is not responsible for, nor does it grant any licenses to, third-party packages.
        Downloading https://msedge.sf.dl.delivery.mp.microsoft.com/filestreamingservice/files/e5dd841e-17ff-43b7-a2c0-ff759f55c202/MicrosoftEdgeWebView2RuntimeInstallerARM64.exe
          ██████████████████████████████  166 MB /  166 MB
        Successfully verified installer hash
        Starting package install...
        Successfully installed

        (...)
        ```
        """
        return self.build_cli("update", "--all", "--accept-package-agreements")

    def upgrade_one_cli(
        self, package_id: str, version: str | None = None
    ) -> tuple[str, ...]:
        """Generates the CLI to upgrade the provided package.

        ```{code-block} pwsh-session

        > winget install --id Git.Git --accept-package-agreements --accept-source-agreements --disable-interactivity --no-progress
        Found Git [Git.Git] Version 2.45.1
        This application is licensed to you by its owner.
        Microsoft is not responsible for, nor does it grant any licenses to, third-party packages.
        Downloading https://github.com/git-for-windows/git/releases/download/v2.45.1.windows.1/Git-2.45.1-64-bit.exe
          ██████████████████████████████  64.7 MB / 64.7 MB
        Successfully verified installer hash
        Starting package install...
        Successfully installed
        ```

        ````{todo}

        Automatically uninstall the package if the technology is different:

        ```{code-block} console

        > winget upgrade --id Microsoft.Edge
        A newer version was found, but the install technology is different from the current version installed. Please uninstall the package and install the newer version.
        ```
        ````
        """
        args = ["install", "--id", package_id, "--accept-package-agreements"]
        if version:
            args += ["--version", version]
        return self.build_cli(args)

    def remove(self, package_id: str) -> str:
        """Remove one package.

        ```{code-block} pwsh-session

        > winget uninstall --id Microsoft.PowerToys --source winget --accept-source-agreements --disable-interactivity --no-progress
        Found PowerToys (Preview) [Microsoft.PowerToys]
        Starting package uninstall...
          ██████████████████████████████  100%
        Successfully uninstalled
        ```
        """
        return self.run_cli("uninstall", "--id", package_id, "--source", "winget")

    def sync(self) -> None:
        """Sync package metadata from remote sources.

        ```{code-block} pwsh-session

        > winget source update --accept-source-agreements --disable-interactivity --no-progress
        ```
        """
        self.run_cli("source", "update")
