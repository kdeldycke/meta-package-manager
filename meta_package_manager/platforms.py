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
"""Top-level platform classification shared across `mpm`.

Defines {data}`MAIN_PLATFORMS`, the curated platform groups (BSD, Linux, macOS,
Unix, Windows) used to label managers in the CLI `managers` matrix, in the GitHub
issue/PR platform labels, and in the documentation tables. Also defines
{data}`UNSUPPORTED_PLATFORMS`, the platforms no manager can run on, and
{data}`DISTRIBUTION_FOLDERS`, the folders the packages of a Linux distribution
install into.
"""

from __future__ import annotations

from extra_platforms import (
    ALL_WINDOWS,
    BSD_WITHOUT_DARWIN,
    EMSCRIPTEN,
    IOS,
    LINUX_LIKE,
    MACOS,
    UNIX_WITHOUT_DARWIN,
    Group,
)

TYPE_CHECKING = False
if TYPE_CHECKING:
    from extra_platforms import Platform


UNSUPPORTED_PLATFORMS: frozenset[Platform] = frozenset((EMSCRIPTEN, IOS))
"""Platforms that no manager can run on.

CPython cannot start a subprocess on Emscripten or iOS, so `mpm` cannot call any
package manager there. The manager metaclass removes these platforms from the
platforms each manager declares. No column of {data}`MAIN_PLATFORMS` holds them
either, so a manager that declares `ALL_PLATFORMS` still covers every column.
"""


MAIN_PLATFORMS: tuple[Group | Platform, ...] = (
    BSD_WITHOUT_DARWIN.copy(id="bsd", name="BSD", icon="🅱️"),
    LINUX_LIKE.copy(id="linux", name="Linux", icon="🐧"),
    MACOS,
    UNIX_WITHOUT_DARWIN.copy(
        id="unix",
        name="Unix",
        icon="⨂",
        members=tuple(
            UNIX_WITHOUT_DARWIN
            - BSD_WITHOUT_DARWIN
            - LINUX_LIKE
            - UNSUPPORTED_PLATFORMS
        ),
    ),
    ALL_WINDOWS.copy(id="windows", name="Windows"),
)
"""Top-level classification of platforms.

This is the local reference used to classify the execution targets of `mpm`.

Each entry of this list will have its own dedicated column in the matrix. This list is
manually maintained with tweaked IDs and names to minimize the matrix verbosity and
make it readable both in CLI and documentation.

The order of this list determine the order of the resulting columns.
"""


DISTRIBUTION_FOLDERS: tuple[str, ...] = (
    "/usr/bin",
    "/usr/games",
    "/usr/include",
    "/usr/lib",
    "/usr/lib32",
    "/usr/lib64",
    "/usr/libexec",
    "/usr/sbin",
    "/usr/share",
    "/usr/src",
)
"""The folders of `/usr` that the packages of a Linux distribution install into.

Every subfolder that [`hier(7)`](https://man7.org/linux/man-pages/man7/hier.7.html)
lists under `/usr`, except `/usr/local`, which it keeps for the programs local to
the site, and the legacy folders it marks as such. A library of another ecosystem
that the distribution packages lands in one of them, like the Python packages of
Fedora in `/usr/lib/python3.14/site-packages`. A language manager that lists that
folder then sees the packages of the distribution.

The lock families of the distributions' backends, the managers of the other
distributions and the definitions name them: see
{attr}`~meta_package_manager.manager.PackageManager.fixed_package_folders`.
"""
