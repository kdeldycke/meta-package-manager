from __future__ import annotations

import re
import tomllib
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from click_extra.sphinx.announcement import years_since
from docutils import nodes
from extra_platforms import is_github_ci
from sphinx.util import logging

from meta_package_manager._docs import changelog_releases

TYPE_CHECKING = False
if TYPE_CHECKING:
    from docutils.parsers.rst.states import Inliner
    from sphinx.application import Sphinx

ROOT_RELATIVE_URL = re.compile(r'(?:href|src)="(/(?!/)[^"]*)"')
"""A link or an image of a page body that starts at the root of the host."""

logger = logging.getLogger(__name__)

project_path = Path(__file__).parent.parent.resolve()

# Fetch general information about the project from pyproject.toml.
toml_path = project_path / "pyproject.toml"
toml_config = tomllib.loads(toml_path.read_text(encoding="UTF-8"))

# Redistribute pyproject.toml config to Sphinx.
project_id = toml_config["project"]["name"]
version = release = toml_config["project"]["version"]
author = ", ".join(author["name"] for author in toml_config["project"]["authors"])

# Canonical address of the published site, read from the one place that declares
# it. mpm.run serves this tree under `/cli/`, beside the landing page and the
# mpm.app documentation that kdeldycke/mpm-app publishes. Sphinx wants a
# trailing slash: it joins page paths onto this verbatim to build the
# <link rel="canonical"> of every page, and sphinx-sitemap builds the sitemap
# URLs the same way.
docs_site_url = toml_config["project"]["urls"]["Documentation"].rstrip("/") + "/"

# The folder of that address on its host, `/cli/`: a link that starts at the root
# of the host stays on this site only under it.
docs_site_path = urlsplit(docs_site_url).path

# Title-case each word of the project ID.
project = " ".join(word.title() for word in project_id.split("-"))

# GitHub account owning the project. Factored out so a rename touches one line
# instead of every URL built from it below (repository, sponsors, social card).
github_user = "kdeldycke"

# Whole years since `1.0.0` (2016-07-05), the oldest entry of the changelog, for
# the announcement banner below.
maintained_years = years_since(date(2016, 7, 5))

# Addons.
extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.autosectionlabel",
    "sphinx.ext.intersphinx",
    "sphinx.ext.todo",
    "sphinx.ext.viewcode",
    # Adds a copy button to code blocks.
    "sphinx_copybutton",
    "sphinx_design",
    # Emits sitemap.xml from html_baseurl, so crawlers get every manager page as
    # a list instead of having to discover them by following links.
    "sphinx_sitemap",
    "sphinxext.opengraph",
    "myst_parser",
    # Docstrings are written in MyST markdown, transparently converted back to
    # reST at build time so sphinx.ext.autodoc and sphinx_autodoc_typehints
    # keep working unmodified. Must be listed before sphinx_autodoc_typehints:
    # both hook autodoc-process-docstring, and the conversion must run first.
    "click_extra.sphinx.myst_docstrings",
    "sphinx_autodoc_typehints",
    "click_extra.sphinx",
    "sphinxcontrib.mermaid",
    # jQuery must be listed explicitly: sphinx-datatables only activates it
    # from a html-page-context callback, too late for the jquery.js static
    # file to be registered and copied, leaving `$` undefined at runtime.
    "sphinxcontrib.jquery",
    "sphinx_datatables",
]

# https://myst-parser.readthedocs.io/en/latest/syntax/optional.html
myst_enable_extensions = [
    # Render GitHub-style alerts (`> [!NOTE]`, `> [!WARNING]`, ...) as
    # admonitions. myst-parser 5.1 added this extension.
    "alert",
    "attrs_inline",
    # No source file holds a definition list: `manager_card()` in
    # meta_package_manager/_docs.py writes one per manager page at build time.
    "deflist",
    "replacements",
    "smartquotes",
]
# Allow ```mermaid``` directive to be used without curly braces (```{mermaid}```), see:
# https://github.com/mgaitan/sphinxcontrib-mermaid/issues/99#issuecomment-2339587001
myst_fence_as_directive = ["mermaid"]

# Register every heading as a resolvable cross-reference target so in-page
# `[text](#anchor)` links resolve (and broken ones warn) at build time, making
# Sphinx the authority for internal anchors. The slug function is myst-parser's
# `docutils` preset, which returns the IDs of docutils' `make_id`, so MyST
# anchors match the section IDs docutils already emits, keeping existing anchor
# URLs stable. Mirrors the upstream repomatic docs configuration. `make_id`
# leaves nothing of a changelog release heading: `click_extra_release_anchors`
# below gives each one an anchor made from its version.
myst_heading_anchors = 6
myst_heading_slug_func = "docutils"

# Fail the build on three warnings even when `sphinx-build` runs without
# `--fail-on-warning`, as a local build does. The Docs workflow passes that flag
# (`[tool.repomatic] sphinx.fail-on-warning`), so CI fails on every warning.
# click-extra logs a `click_extra.config_docstring_heading` warning for a Markdown
# heading in a docstring of `MpmConfig`, which the `click:config` reference
# renders as a section of its own, and a `click_extra.todo_unrendered` warning
# for a docstring `{todo}` that no page renders, which the todolist page then
# cannot list. myst-parser logs a `myst.xref_missing` warning for a
# `[text](#anchor)` or `[text](page.md#anchor)` link it cannot place, and ships
# the link as written anyway. The last two entries mirror the upstream repomatic
# docs configuration.
click_extra_fail_on_warnings = [
    "click_extra.config_docstring_heading",
    "click_extra.todo_unrendered",
    "myst.xref_missing",
]

# Anchor each changelog release on its version, like `#v8-1-0`, in place of a
# positional `#idN`. See click-extra's click_extra/sphinx/changelog.py.
click_extra_release_anchors = True

mermaid_d3_zoom = True

# Applies to every table carrying the (default) `sphinx-datatable` class:
# currently only the binaries catalog. An empty `order` preserves the CSV's
# newest-first row order on load instead of DataTables' default first-column
# ascending sort; the page length accommodates one release's worth of
# binaries per page with room to spare. The render callback appends a
# relative hint ("9 days ago") to the Released column (index 2 in
# repomatic.release.binaries_page.CSV_HEADERS) at display time only, so sorting and
# searching keep operating on the raw ISO dates and the generated CSV stays
# free of hints that would go stale between releases. Passed as a raw JS
# string because a JSON dict cannot carry the function. Raw string: the JS
# regex's backslashes are not Python escapes.
datatables_options = r"""
{
    "order": [],
    "pageLength": 25,
    "columnDefs": [
        {
            "targets": 2,
            "render": function (data, type, row) {
                if (type !== "display" || !data) {
                    return data;
                }
                // Cells arrive as rendered HTML (<p>2026-07-02</p>), so
                // extract the date instead of parsing the markup.
                const match = /\d{4}-\d{2}-\d{2}/.exec(data);
                if (!match) {
                    return data;
                }
                const days = Math.floor(
                    (Date.now() - Date.parse(match[0])) / 86400000);
                if (!isFinite(days)) {
                    return data;
                }
                let hint;
                if (days <= 0) {
                    hint = "today";
                } else if (days === 1) {
                    hint = "a day ago";
                } else if (days < 30) {
                    hint = days + " days ago";
                } else if (days < 350) {
                    const months = Math.round(days / 30.44);
                    hint = months === 1 ? "a month ago" : months + " months ago";
                } else {
                    const years = Math.round(days / 365.25);
                    hint = years === 1 ? "a year ago" : years + " years ago";
                }
                // Inject inside the paragraph so the hint stays on the
                // same line as the date.
                const label = " (" + hint + ")";
                return data.includes("</p>")
                    ? data.replace("</p>", label + "</p>")
                    : data + label;
            }
        }
    ]
}
"""

exclude_patterns = ["_build", "_linkcheck", "html", "Thumbs.db", ".DS_Store"]

# An unresolved cross-reference reports as a warning, and the build never fails
# on one. A move of an attribute between classes or modules breaks each
# `` {attr}`x <old.path>` `` that names its old home: grep the whole tree for
# the old dotted path after the move. When docstrings gain a new rendering
# surface, one malformed fence or stale reference found calls for a sweep of
# the whole corpus for that defect class, not for a spot fix.
nitpicky = True

# One category with no fix on this side of the build. Every other warning the
# build emits is this project's to act on, which is the point of keeping the list
# this short.
suppress_warnings = [
    # "Document headings start at H2, not H1". `index.md` includes `readme.md`,
    # which opens at `## ` because GitHub supplies the H1 from the repository
    # name. Starting it at H1 would put a second title on the CLI home page.
    "myst.header",
]

# `sphinx_autodoc_typehints` renders every annotation as a cross-reference, using
# the name exactly as the source spells it. The entry below is unresolvable by
# construction rather than by mistake. It reports as `<unknown>:1`, carrying no
# source location, which is the tell that autodoc rather than a docstring
# produced it.
nitpick_ignore = [
    # The SPDX document type that meta_package_manager/sbom/spdx.py annotates.
    # spdx-tools publishes no objects.inv, so there is nothing to link to.
    ("py:class", "spdx_tools.spdx.model.document.Document"),
]

# Concatenates the docstrings of the class and the __init__ method.
autoclass_content = "both"
# Keep the same ordering as in original source code.
autodoc_member_order = "bysource"

autodoc_default_options = {
    "members": True,
    "undoc-members": True,
    "show-inheritance": True,
}

# If true, `todo` and `todoList` produce output, else they produce nothing.
todo_include_todos = True

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "click": ("https://click.palletsprojects.com", None),
    "click-extra": ("https://kdeldycke.github.io/click-extra", None),
    # Platform and group types surface all over the manager API, in every
    # `platforms` declaration and every `{class}` ref naming one. Without the
    # mapping each of those is an unresolved reference under `nitpicky`.
    "extra-platforms": ("https://kdeldycke.github.io/extra-platforms", None),
    # The SBOM layer's document and component types, and the `tmp_path_factory`
    # fixture the test-suite docstrings name. Both publish an inventory; the
    # other SBOM libraries (`packageurl`, `spdx-tools`) publish none, so their
    # types are named as code spans instead of linked.
    "cyclonedx": ("https://cyclonedx-python-library.readthedocs.io/en/latest", None),
    "pytest": ("https://docs.pytest.org/en/stable", None),
}

# Prefix document path to section labels, to use:
# `path/to/file:heading` instead of just `heading`
autosectionlabel_prefix_document = True
# Label the top-level sections alone. The document prefix above only
# separates pages, so two `###` headings sharing a title inside one page
# still collide: `upstream.md` reports the same project under `Code
# contributed upstream`, `Upstreamed from meta-package-manager` and `Open
# upstream`, which is the page working as intended. Nothing cross-
# references a subsection this way (the three `{ref}` roles in the tree
# all target explicit `(anchor)=` labels), and `myst_heading_anchors`
# still gives every heading a markdown anchor to link.
autosectionlabel_maxdepth = 2

# Theme config.
html_theme = "furo"
html_title = project
# Browser-tab icon: the icon-only, tight-cropped favicon (no wordmark).
html_favicon = "assets/favicon.svg"
# Emits <link rel="canonical"> on every page, and is what sphinx-sitemap builds
# its URLs from. Without it each manager page is reachable at both the
# github.io origin and the custom domain with nothing telling crawlers which
# one counts, and the vanity `<manager>.mpm.run` redirects would land on pages
# that fail to name their own canonical.
html_baseurl = docs_site_url
# Absolute base URL for OpenGraph. sphinxext.opengraph resolves og:image
# against it, so social crawlers can follow the image instead of a relative
# path they cannot resolve.
ogp_site_url = docs_site_url
# Social-card image (og:image), named as a path relative to the site root:
# sphinxext.opengraph joins it onto ogp_site_url, so every page emits the same
# absolute URL whatever its depth. The card is the site's own copy rather than a
# GitHub raw hotlink, which keeps one origin and refreshes it on every deploy.
ogp_image = "_static/banner-social-dark.png"
html_theme_options = {
    # Sidebar logo. Furo renders this pair as .only-light/.only-dark images
    # driven by its own theme state, so the logo follows the toggle. A single
    # html_logo cannot: assets/logo-square.svg is light-only by convention, and
    # its dark navy wordmark drops to a 1.35:1 contrast ratio on the dark theme.
    # Both files are 640x640 exports of that SVG, so the swap holds geometry.
    # Furo resolves them against _static/, hence their html_static_path entries.
    "light_logo": "logo-square-light.png",
    "dark_logo": "logo-square-dark.png",
    "sidebar_hide_name": True,
    # Activates edit links.
    "source_repository": f"https://github.com/{github_user}/{project_id}",
    "source_branch": "main",
    "source_directory": "docs/",
    # Sits atop every page, so it stays a single line and leads with the track
    # record rather than pleading scarcity: how thin the maintenance is says
    # nothing to a reader who has not yet decided the project is worth funding.
    # The age is recomputed at build time, so the claim never goes stale. Each
    # call to action opens on its emoji, which gives the eye two markers to land
    # on in a line that is otherwise unbroken prose.
    "announcement": (
        f"{project} has been maintained for {maintained_years}+ years, and is "
        "free to use. You can help if you "
        "<strong><a class='reference external' "
        f"href='https://github.com/sponsors/{github_user}'>"
        "🤝 purchase business support</a></strong> or "
        "<strong><a class='reference external' "
        f"href='https://github.com/sponsors/{github_user}'>"
        "🫶 sponsor the project</a></strong>."
    ),
}

# GitHub renders issue comments, README tab and heading anchors, blob line
# anchors and commit-diff anchors with JavaScript, and GitLab renders its blob
# line anchors the same way, so the linkcheck builder cannot find them in the
# static HTML: skip anchor checks for each host instead of stacking per-anchor
# patterns. The manager docstrings link source lines on gitlab.com and
# salsa.debian.org.
linkcheck_anchors_ignore_for_url = [
    r"https://github\.com/.+",
    r"https://gitlab\.com/",
    r"https://salsa\.debian\.org/",
]

linkcheck_ignore = [
    # The status codes below are what the linkcheck builder of Sphinx `9.2.0`
    # gets from a GitHub-hosted runner.
    # crates.io returns 404 to bots on its crate pages but is valid.
    r"https://crates\.io/crates/",
    # git.yoctoproject.org returns 403 to bots but is valid.
    r"https://git\.yoctoproject\.org/",
    # gitlab.alpinelinux.org returns 418 to bots but is valid.
    r"https://gitlab\.alpinelinux\.org/",
    # guix.gnu.org returns 403 to bots but is valid.
    r"https://guix\.gnu\.org",
    # medium.com returns 403 to bots but is valid.
    r"https://medium\.com/",
    # archive.org throttles crawlers with a 429. The `sage` section links a
    # capture because the project it cites was deleted along with its owner,
    # so the snapshot is the only thing left to point at.
    r"https://web\.archive\.org/",
    # www.gnu.org is intermittently unreachable from CI.
    r"https://www\.gnu\.org/software/",
    # npmjs.com returns 403 to bots but is valid.
    r"https://www\.npmjs\.com",
    # The unversioned `releases/latest/download/<file>` aliases of the readme's
    # Executables table. The release engine uploads one beside every versioned
    # artifact, so each resolves for as long as the newest release carried that
    # platform. A release is allowed to ship short, and the repair is the next
    # release rather than a held one, so a missing cell must not paint the docs
    # deploy red for a whole cycle. The versioned URLs of the binaries catalog
    # stay checked, and those are the ones that can never change.
    r"https://github\.com/kdeldycke/meta-package-manager/releases/latest/download/.*",
    # The per-manager source links generated into the benchmark and augmentations
    # tables, one `blob/main` link per manager. lychee checks them authenticated
    # in this same CI job, and the table-render tests hold their shape, so a
    # second crawl of the set buys no coverage the job does not already have.
    r"https://github\.com/kdeldycke/meta-package-manager/blob/",
    # The tracker search each manager card links its label to. A label search
    # always answers 200, empty or not, so there is nothing to catch here.
    r"https://github\.com/kdeldycke/meta-package-manager/issues\?q=",
    # The upstream badges of the manager pages: a dozen per page over a hundred
    # pages, all served by shields.io, which answers an image to any query it
    # understands. A broken badge is a wrong forge path rather than a dead link,
    # which is what the badge catalogue tests check instead.
    r"https://img\.shields\.io/",
    # The readme's operation matrix links every manager to its own page on this
    # very site, absolutely: the readme renders on GitHub and PyPI, where a
    # relative Sphinx link cannot resolve. Both ends are generated from the same
    # pool, so a link here can only break by the site being down or by a URL
    # shape moving, and the crawl of a hundred-odd of them would eat a budget
    # already throttled by the hosts above.
    r"https://mpm\.run/cli/managers/",
]

# Retry transiently-unreachable hosts before reporting them broken, so a flaky
# but valid link stays checked instead of being moved to linkcheck_ignore.
linkcheck_retries = 3

# click_extra.sphinx signs the github.com requests with the `GITHUB_TOKEN` that
# docs.yaml exposes on the linkcheck step, release downloads excepted: see
# click-extra's click_extra/sphinx/linkcheck.py. The binaries page links one
# download per binary ever released, and checking that many anonymously stays
# affordable: the endpoint answers a CDN redirect, not a rendered page, and a
# burst of them draws no throttling.

# Footer content.
html_last_updated_fmt = "%Y-%m-%d"
copyright = f"{author} and contributors"
html_show_sphinx = False

# Do not publish a copy of every source document under `_sources/`. Nothing links
# to it: no page this theme renders carries a source link, so the copy was 1.1 MB
# of tree that only a hand-typed URL could reach. The sources themselves are not
# lost, they are the repository. Both settings are named because they gate
# different halves of the feature, `html_copy_source` the files and
# `html_show_sourcelink` the link, and a theme reading only the second would
# otherwise offer a link to files that are no longer there.
html_copy_source = False
html_show_sourcelink = False

# Individual files are copied to the root of _static/, which is where Furo looks
# for the light_logo/dark_logo pair. The landing page of https://mpm.run/, built
# by kdeldycke/mpm-app, loads the same pair from `/cli/_static/`, with the
# favicon and the `mpm outdated` capture. The other two entries are read by no
# theme and shown on no page: `banner-social-dark.png` is the og:image social
# crawlers fetch, and `icon.png` is where the Chocolatey nuspec points its
# `<iconUrl>`, that community repository refusing GitHub raw as an icon host and
# asking for a static CDN (CPMR0033). Each is a URL published outside this
# repository, so dropping an entry breaks one. Listing docs/assets/ wholesale
# would drag the other screenshots, the dependency graph and the binary scan
# reports along.
html_static_path = [
    "_static",
    "assets/banner-social-dark.png",
    "assets/icon.png",
    "assets/logo-square-dark.png",
    "assets/logo-square-light.png",
    "assets/mpm-outdated-cli.svg",
]
# Copied verbatim to the root of the build: `html_static_path` would bury them
# under `_static/`. The Docs workflow then moves the tree into a `cli` folder, as
# `site.path-prefix` asks, and `_headers` back to the root of the upload, the only
# place Cloudflare reads it. The Worker answers an unmatched path under `/cli/`
# with `404.html`. A crawler reads `robots.txt` at the root of the host alone, so
# kdeldycke/mpm-app publishes it, and it names the sitemap of this site.
html_extra_path = ["404.html", "_headers"]
# sphinx-sitemap defaults to a `{lang}{version}{link}` layout meant for sites
# publishing several translations or versions side by side. This one publishes a
# single tree, so anything but the bare link yields sitemap entries that 404.
sitemap_url_scheme = "{link}"
# The generated navigation pages hold no content a crawler should index. The
# patterns match the links sphinx-sitemap records, which the `dirhtml` builder
# ends with a slash instead of `.html`.
sitemap_excludes = ["genindex/", "py-modindex/", "search/"]
html_css_files = ["custom.css", "manager-index.css", "table-crosshair.css"]
html_js_files = ["manager-index.js", "table-crosshair.js"]

# Copy the commands of a session block alone, without their prompt: `$ ` for a
# shell, `>>> ` and `... ` for Python, and `> ` for PowerShell and for the
# continuation line of a shell command. Pygments classes cannot select them: the
# ANSI lexer of a `{click:run}` block marks no output line `.go`.
copybutton_prompt_text = r"\$ |>>> |\.\.\. |> "
copybutton_prompt_is_regexp = True
# Also copy the line after a trailing backslash, which continues the command. When
# the docs indent that line with no prompt, the pattern above alone drops it.
copybutton_line_continuation_character = "\\"

# Opt into click_extra.sphinx's executable directives: the `click:tree` block of
# docs/cli-parameters.md, the `click:config` and `click:run` blocks of
# docs/configuration.md, and the `python:render` blocks that generate sections of
# several other pages. They import mpm's CLI and package at build time to render
# live --help, schema, --params and --export-config output. These directives
# execute Python during the build; mpm's own docs are the only trusted source, so
# the opt-in stays scoped to this project.
click_extra_enable_exec_directives = True

# Render the mpm Click command tree as roff .1 pages alongside the HTML build.
# Picked up by click_extra.sphinx, which writes one page per (sub)command into
# <outdir>/man/, and (when mandoc or groff is on PATH) a browser-viewable
# .html sibling next to each .1. See
# https://mpm.run/cli/man/.
click_extra_manpages = [
    {"script": "meta_package_manager.cli:mpm", "prog_name": "mpm"},
]

# Wire Sphinx's standard manpage role to the HTML siblings generated above, so
# a `{manpage}` reference resolves to one. The `{click-extra-manpages}` index of
# `man.md` does not go through it: that directive builds its own links from each
# entry's `output_dir`.
#
# Rooted, not relative: this template is emitted verbatim into the page, with
# none of the per-page rewriting Sphinx gives a link between two documents. A
# relative `man/…` resolves against the page's own URL, which the `dirhtml`
# builder ends in a directory, so a reference from `/cli/cli-parameters/` would
# reach for `/cli/cli-parameters/man/…`. The template therefore opens on the
# folder of the host that serves this site.
manpages_url = f"{docs_site_path}man/{{page}}.{{section}}.html"


def mpm_release_role(
    name: str,
    rawtext: str,
    text: str,
    lineno: int,
    inliner: Inliner,
    options: dict[str, object] | None = None,
    content: list[str] | None = None,
) -> tuple[list[nodes.Node], list[nodes.system_message]]:
    """Render a version as a link to its changelog release, followed by its date.

    `{mpm-release}`8.0.0`` becomes the linked code span `8.0.0` trailed by
    `(2026-09-10)`, or by `(unreleased)` while that release is in preparation.
    The same shape `scope_changelog()` gives each release it lists, so a version
    reads the same wherever the documentation states one.

    The target is the comparison URL the release heading carries.

    Both halves are resolved at build time. A date written into a page starts
    ageing immediately, and the release in preparation has none to write yet.

    Used by the verdict sections of `unsupported.md`, one per declined tool.
    """
    release = changelog_releases().get(text)
    if release is None:
        message = inliner.reporter.error(
            f"{text!r} names no release of changelog.md", line=lineno
        )
        return [inliner.problematic(rawtext, rawtext, message)], [message]
    release_date, url = release
    reference = nodes.reference("", "", nodes.literal(text=text), refuri=url)
    return [reference, nodes.Text(f" ({release_date})")], []


def open_external_sidebar_links(
    app: Sphinx,
    pagename: str,
    templatename: str,
    context: dict[str, object],
    doctree: nodes.document | None,
) -> None:
    """Open the external entries of the sidebar in a new tab.

    A toctree entry naming a URL renders as a plain link, which Sphinx gives no
    `target`. Furo renders the sidebar in its own `html-page-context` handler, at
    the default priority, so this one runs after it and edits the HTML it leaves
    in `furo_navigation_tree`. `rel="noopener"` keeps the opened page from
    reaching back to this one. `custom.css` ends the same links on an
    external-link icon.
    """
    tree = context.get("furo_navigation_tree")
    if tree:
        context["furo_navigation_tree"] = str(tree).replace(
            'class="reference external"',
            'class="reference external" target="_blank" rel="noopener"',
        )


def reject_urls_outside_the_site(
    app: Sphinx,
    pagename: str,
    templatename: str,
    context: dict[str, object],
    doctree: nodes.document | None,
) -> None:
    """Warn on each URL of a page body that starts at the root of the host.

    mpm.run serves this site under `/cli/`, so `/_images/…` lands on the site of
    mpm.app instead of on an image of this one. Write such a link relative to the
    page, like `../_images/…`. The build runs with warnings as errors, so the
    warning fails it. A URL that opens on `/cli/` stays on this site, like the
    ones of `manpages_url`.
    """
    body = context.get("body")
    if not isinstance(body, str):
        return
    for url in sorted(set(ROOT_RELATIVE_URL.findall(body))):
        if not url.startswith(docs_site_path):
            logger.warning(
                "%s starts at the root of mpm.run, which serves this site under %s.",
                url,
                docs_site_path,
                location=pagename,
            )


def prune_build_artifacts(app: Sphinx, exception: Exception | None) -> None:
    """Delete what Sphinx leaves in the output tree that is not content.

    `.buildinfo` records the configuration hash an incremental build compares
    against, and `.buildinfo.bak` is the copy Sphinx keeps when that comparison
    fails. Neither is content, and no setting suppresses them: the HTML builder
    writes `.buildinfo` from a finish task unconditionally, so the only way to
    keep them out of a published tree is to remove them once it has. The
    Cloudflare deploy of this site would carry them: `wrangler deploy` uploads
    dot files like any other asset.

    `_sources/` is created unconditionally too, before `html_copy_source` is
    ever consulted, so switching that off empties the directory without
    removing it. It is deleted here only while empty, which keeps this from
    quietly discarding the sources of a build that does want to publish them.

    Only a GitHub Actions build removes the markers. That build starts from an
    empty output directory, and its tree is the one that gets published. A
    local incremental build needs `.buildinfo`: when the file is missing,
    Sphinx `9.2.0` skips the configuration comparison and compares file times
    only, so a changed html-only setting like `html_title` leaves every page as
    it was.
    """
    if exception:
        return
    outdir = Path(app.outdir)
    if is_github_ci():
        for marker in (".buildinfo", ".buildinfo.bak"):
            (outdir / marker).unlink(missing_ok=True)
    sources = outdir / "_sources"
    if sources.is_dir() and not any(sources.iterdir()):
        sources.rmdir()


def setup(app: Sphinx) -> None:
    """Sphinx extension entry point.

    Registers the `mpm-release` role, opens the external entries of the sidebar
    in a new tab with `open_external_sidebar_links`, warns on each URL that leaves
    the folder of the site with `reject_urls_outside_the_site`, and removes what
    the build leaves in the output tree that is not content, with
    `prune_build_artifacts`.
    """
    app.add_role("mpm-release", mpm_release_role)
    # After Furo's own handler, which runs at the default priority of 500.
    app.connect("html-page-context", open_external_sidebar_links, priority=900)
    app.connect("html-page-context", reject_urls_outside_the_site)
    app.connect("build-finished", prune_build_artifacts)
