# {octicon}`globe` Infrastructure

Everything needed to rebuild the hosting of this documentation from nothing, and the reasoning behind each deviation from a stock setup. This site is the `/cli/` folder of `mpm.run`. [The infrastructure page of `mpm.run`](https://mpm.run/infrastructure/), which [mpm-app](https://github.com/kdeldycke/mpm-app) publishes, covers the rest of the host: its zone, its redirects and the landing page at its root. No account or zone identifier is recorded here: this repository is public, and every one of them is resolved at runtime from the credential instead. Find them with `wrangler whoami` or in any dashboard URL.

## What the site runs on

| Piece         | Where                                         | Notes                                                          |
| ------------- | --------------------------------------------- | -------------------------------------------------------------- |
| Address       | `mpm.run/cli/`                                | Everything this repository publishes lives under it            |
| Hosting       | Cloudflare Worker `meta-package-manager`      | Static assets alone: the Worker runs no code                   |
| Routes        | `mpm.run/cli` and `mpm.run/cli/*`             | Both send their requests to that Worker                        |
| Build         | GitHub Actions, `.github/workflows/docs.yaml` | Sphinx `dirhtml`, then `repomatic cloudflare-workers --deploy` |
| Deploy target | `[tool.repomatic] site.deploy`                | `cloudflare-workers`, selecting the job that publishes         |
| Folder        | `[tool.repomatic] site.path-prefix`           | `cli`, where the deploy moves the built tree                   |
| URL shape     | `/cli/managers/apk/`, no extension            | `sphinx.builder` is `dirhtml`                                  |

There are no KV namespaces and no D1 databases.

## The Worker is reached through two routes

`mpm.run` is a custom domain of the `mpm-app` Worker, which serves the root of the host and the documentation of mpm.app under `/app/`. A route runs before the Worker that a custom domain points at, so the two routes above take each request under `/cli/` away from it. No other path reaches this site.

A route forwards each path unchanged, so the Worker must serve `/cli/` itself. That is what `site.path-prefix` is for: the Docs workflow moves the built tree into a `cli` folder before the upload, and puts the paths of `docs/_headers` under it. Write that file as if the site had the host to itself.

The deploy token cannot edit a route. `repomatic cloudflare-workers --attach-domain mpm.run` adds both, run from this checkout in a `wrangler login` session.

## Cloudflare never builds this site

GitHub Actions renders it and uploads the finished tree: Cloudflare has no access to this repository and no build configuration capable of producing a usable site. The `deploy-docs-cloudflare` job of repomatic's shared `docs.yaml` runs `sphinx-build`, then `repomatic cloudflare-workers --deploy ./docs/_build`. That command writes the whole Wrangler config on each run, so this repository holds none.

One repository secret feeds it. `CLOUDFLARE_API_TOKEN` needs exactly one role, **Individual Workers → Editor**, scoped to the `meta-package-manager` Worker. An account-owned token resolves its own account. [The manual of repomatic](https://repomatic.net/cloudflare#the-token) says how to create and rotate it.

The token does need rotating: Cloudflare sends no expiry notice for account API tokens. Give it a TTL. Each deploy reads the expiry and warns a month ahead, and the monthly run of the Docs workflow fails on a lapsed token even when no page changed.

## GitHub Pages keeps the old links alive

GitHub Pages is still enabled on this repository, and should stay that way. With `mpm.run` configured there as the custom domain, `kdeldycke.github.io/meta-package-manager/…` answers `301` to `https://mpm.run/…` with the path preserved, and the redirects of mpm-app send that path to its page under `/cli/`. That is a decade of old links kept alive by a site nothing deploys to any more. Deleting that GitHub Pages site would turn every one of them into a `404`.

## What the edge serves, exactly

| Request                  | Answer                       | Why                                                           |
| ------------------------ | ---------------------------- | ------------------------------------------------------------- |
| `/cli/managers/apk/`     | `200`                        | The page                                                      |
| `/cli/managers/apk`      | `307` → `/cli/managers/apk/` | The Worker sends a directory to its trailing slash            |
| `/cli/managers/apk.html` | `307` → `/cli/managers/apk/` | The Worker resolves the extension on its own                  |
| `/cli`                   | `307` → `/cli/`              | The route without a splat                                     |
| `/cli/nope`              | `404`                        | `docs/404.html`                                               |
| `/managers/apk/`         | `301` → `/cli/managers/apk/` | `docs/_redirects` of mpm-app, for the former address          |
| `/managers/apk.html`     | `301` → `/cli/managers/apk/` | The same file, for the address before the switch to `dirhtml` |

Two findings sit behind that table:

- **Without `404.html`, an unmatched path gets an empty `404`.** `docs/404.html` is deliberately self-contained, with no stylesheet and no script, because it is reached from arbitrary depth and a relative asset path would break on half of them.
- **An extension-less URL resolves to a sibling `.html` file before the directory.** A redirect stub like `managers/apk.html`, which GitHub Pages needs, therefore *shadows* the page it points at. No such stub may come back.

To rename a page, send its old address to the new one with a permanent `301`. The rule goes in a `docs/_redirects` file of this repository, listed in the `html_extra_path` of `docs/conf.py`. Its paths start at the root of this site, like the ones of `docs/_headers`.

## The published tree carries only what it serves

Three things Sphinx writes into its output directory are not content, and none of them ship:

- **`.doctrees/`**, the pickled parse cache, was 118 MB of a 182 MB artifact. Repomatic's `docs.yaml` passes `-d` to send it to the runner's temp directory instead.
- **`_sources/`**, a copy of every document, is off via `html_copy_source`: no page this theme renders carries a source link, and the sources are the repository.
- **`.buildinfo`**, the incremental-build marker, has no setting to suppress it, so `docs/conf.py` deletes it once a CI build is over. A local build keeps it, because the next incremental build reads it to detect a configuration change.

A Worker takes no asset over 25 MiB, and the parse cache held a 20 MB pickle.

Some files of `/cli/_static/` go the other way, published for consumers that this repository does not hold:

| File                               | Consumer                                                               |
| ---------------------------------- | ---------------------------------------------------------------------- |
| `banner-social-dark.png`           | The `og:image` of every page here and of the landing page of `mpm.run` |
| `favicon.svg`, `logo-square-*.png` | The landing page                                                       |
| `icon.png`                         | The `<iconUrl>` of the Chocolatey nuspec                               |
| `mpm-outdated-cli.svg`             | The landing page                                                       |

The Chocolatey community repository refuses GitHub raw as an icon host and asks for a static CDN, and `mpm.run` is the only static CDN the project controls. These paths are public contracts rather than build artifacts, which `docs/conf.py` records beside the `html_static_path` entries that ship them.

One file comes from the root of the host: each page loads `/_static/app-banner.css`, which draws the banner of mpm.app. [mpm-app](https://github.com/kdeldycke/mpm-app) publishes it, with the pictures it shows, and has the same banner on its own pages. Change the `announcement` option in the `docs/conf.py` of both repositories together, and deploy mpm-app first.

## One declaration of the canonical URL

The address is declared once, as `[project.urls] Documentation` in `pyproject.toml`, because two consumers need it and only one of them can read that file:

| Consumer                                   | Reads it from             | Why                                                                       |
| ------------------------------------------ | ------------------------- | ------------------------------------------------------------------------- |
| `docs/conf.py`                             | `pyproject.toml` directly | Sets `html_baseurl`, which drives canonical tags and the sitemap          |
| `meta_package_manager._docs.DOCS_SITE_URL` | Repeats the literal       | Runtime code cannot read `pyproject.toml`: it is not shipped in the wheel |

`test_docs_site_url_matches_pyproject` fails when the two drift apart, or when the folder of that address is not the one of `site.path-prefix`.

## What crawlers get

`html_baseurl` makes every page emit a `<link rel="canonical">`, and `sphinx-sitemap` writes `sitemap.xml` from the same value. `sitemap_url_scheme` is `{link}`: the extension's default assumes a site publishing several languages or versions side by side, and anything but the bare link here produces entries that 404. A crawler reads `robots.txt` at the root of a host only, so mpm-app publishes the one that names `https://mpm.run/cli/sitemap.xml`.

The site answers on `mpm.run` alone: the deploy turns off the `*.workers.dev` host of the Worker, so no second copy competes with the canonical one.

## Rebuilding from nothing

1. Rebuild the host first, as [its own page](https://mpm.run/infrastructure/) says: a route needs a DNS record on `mpm.run`.
2. Create the Worker from a `wrangler login` session, with `repomatic cloudflare-workers --create`. It is named after the repository, unless `site.cloudflare-worker` says otherwise.
3. Create the API token and set `CLOUDFLARE_API_TOKEN` as a repository secret.
4. Push, or run the Docs workflow by hand, to produce the first deployment.
5. Add the two routes from the same session, with `repomatic cloudflare-workers --attach-domain mpm.run`.
