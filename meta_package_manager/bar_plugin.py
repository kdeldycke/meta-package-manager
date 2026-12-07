#!/usr/bin/env python3
# <xbar.title>Meta Package Manager</xbar.title>
# <xbar.author>Kevin Deldycke</xbar.author>
# <xbar.author.github>kdeldycke</xbar.author.github>
# <xbar.desc>The plugin moved to mpm.app: this menu links to its new home.</xbar.desc>
# <xbar.abouturl>https://mpm.run/app/bar-plugin/</xbar.abouturl>
"""Notice that the SwiftBar and Xbar plugin moved to the mpm.app repository.

The plugin lives in the
[`bar-plugin/`](https://github.com/kdeldycke/mpm-app/tree/main/bar-plugin) folder of
[kdeldycke/mpm-app](https://github.com/kdeldycke/mpm-app) now, and renders its menu
from `mpm --table-format json outdated`. This file stays in the package for the
plugin folders that hold a symlink to it, the path that `mpm --bar-plugin-path`
prints: their host shows {func}`moved_menu`, which links to the installation
instructions of the plugin, instead of an error.

The module has no dependency, so the `python3` of macOS runs it.

```{todo}
Delete this module, `mpm --bar-plugin-path` and `mpm outdated --plugin-output` in
`mpm` `9.0.0`, as the changelog of `8.4.0` announces.
```
"""

from __future__ import annotations

PLUGIN_DOCS_URL = "https://mpm.run/app/bar-plugin/"
"""Installation instructions of the plugin, on the documentation site of mpm.app."""


def moved_menu() -> str:
    """Return the menu that tells where the plugin moved.

    The first line is the title in the menu bar, and each line after the `---`
    separator is an item of the menu that opens under it. `mpm outdated
    --plugin-output` prints the same menu, for an older copy of the plugin that
    calls it to render its own.
    """
    return "\n".join((
        "⚠️ mpm",
        "---",
        "The mpm menu bar plugin moved to the mpm.app project.",
        f"Install the new plugin | href={PLUGIN_DOCS_URL}",
    ))


if __name__ == "__main__":
    print(moved_menu())
