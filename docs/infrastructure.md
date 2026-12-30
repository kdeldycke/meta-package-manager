# {octicon}`globe` Infrastructure

Everything needed to rebuild the documentation site's hosting from nothing, and the reasoning behind each deviation from a stock setup. No account or zone identifier is recorded here: this repository is public, and every one of them is resolved at runtime from the credential instead. Find them with `wrangler whoami` or in any dashboard URL.

```{todo}
Move this site under `/cli/`, and hand the root of `mpm.run` to [mpm-app](https://github.com/kdeldycke/mpm-app), once `mpm.run` and `mpm.run/app/` both serve from their own Worker. [`site.path-prefix`](https://repomatic.net/cloudflare#serving-the-site-under-a-path-prefix) then serves this site under a folder of its host. [The todo-list of mpm-app](https://mpm.run/app/todolist/) holds the other half of the move. In this repository:

- Set `site.path-prefix = "cli"`, and rename `cli.md` to `index.md`, so the home of the CLI documentation stays at `/cli/`.
- Point `[project.urls] Documentation`, `DOCS_SITE_URL` and the absolute links of the readme at `https://mpm.run/cli/`.
- Prefix the links of `404.html` with `/cli/`, since it answers at every depth of the prefix.
- Point the `<iconUrl>` of the Chocolatey nuspec at `/cli/_static/icon.png`. mpm-app keeps serving the old path for the packages already published.
- Remove the landing page, with its rule in `AGENTS.md`, and `robots.txt`: mpm-app serves both at the root.
- Move the sections of this page about the zone and the root to mpm-app, and keep the ones about this site alone.
```

## What the site runs on

| Piece          | Where                                             | Notes                                                          |
| -------------- | ------------------------------------------------- | -------------------------------------------------------------- |
| Canonical host | `mpm.run`                                         | Everything the site publishes lives here                       |
| Hosting        | Cloudflare Worker `meta-package-manager`          | Static assets alone: the Worker runs no code                   |
| Build          | GitHub Actions, `.github/workflows/docs.yaml`     | Sphinx `dirhtml`, then `repomatic cloudflare-workers --deploy` |
| Deploy target  | `[tool.repomatic] site.deploy`                    | `cloudflare-workers`, selecting the job that publishes         |
| DNS            | Cloudflare                                        | Apex and the wildcard are **proxied**; nothing is DNS-only     |
| Redirects      | `docs/_redirects` for paths, zone rules for hosts | The file matches on path only, never on host                   |
| URL shape      | `/managers/apk/`, no extension                    | `sphinx.builder` is `dirhtml`                                  |
| Landing page   | `docs/index.html`, at `/`                         | Written by hand; the CLI docs open at `/cli/`                  |
| `/app/`        | Worker `mpm-app`, on two routes                   | Serves the mpm.app docs, see below                             |
| Certificates   | Cloudflare, for everything                        | Issued and renewed internally, no ACME, no token               |

The whole edge configuration is one custom domain, one DNS record, two redirect rules, the two routes of `/app/`, and two zone settings. There are no KV namespaces and no D1 databases.

## Cloudflare never builds this site

GitHub Actions renders it and uploads the finished tree: Cloudflare has no access to this repository and no build configuration capable of producing a usable site. The `deploy-docs-cloudflare` job of repomatic's shared `docs.yaml` runs `sphinx-build`, then `repomatic cloudflare-workers --deploy ./docs/_build`. That command writes the whole Wrangler config on each run, so this repository holds none.

One repository secret feeds it. `CLOUDFLARE_API_TOKEN` needs exactly one role, **Individual Workers → Editor**, scoped to the `meta-package-manager` Worker. An account-owned token resolves its own account. [The manual of repomatic](https://repomatic.net/cloudflare#the-token) says how to create and rotate it.

The token does need rotating: Cloudflare sends no expiry notice for account API tokens. Give it a TTL. Each deploy reads the expiry and warns a month ahead, and the monthly run of the Docs workflow fails on a lapsed token even when no page changed.

### Why this moved off GitHub Pages

GitHub Pages validates its Let's Encrypt renewal over HTTP against the domain, so putting Cloudflare's proxy in front of the apex broke that renewal months later, silently. The apex therefore had to stay DNS-only, and an unproxied apex is one no edge rule can touch: no redirects, no caching, no analytics, on the one hostname that matters.

Cloudflare issues the certificate for the custom domain of a Worker itself, so that constraint is gone. The apex is proxied now, and the redirects below exist because of it.

GitHub Pages is still enabled on the repository, and should stay that way: with `mpm.run` still configured there as the custom domain, `kdeldycke.github.io/meta-package-manager/…` answers `301` to `https://mpm.run/…` with the path preserved. That is a decade of old links kept alive by a site nothing deploys to any more. Deleting that GitHub Pages site would turn every one of them into a `404`.

## What the edge serves, exactly

| Request              | Answer                     | Why                                                    |
| -------------------- | -------------------------- | ------------------------------------------------------ |
| `/managers/apk/`     | `200`                      | The page                                               |
| `/managers/apk`      | `307` → `/managers/apk/`   | The Worker sends a directory to its trailing slash     |
| `/managers/apk.html` | `301` → `/managers/apk/`   | `docs/_redirects`, ahead of the Worker                 |
| `/usage.html`        | `301` → `/cli-parameters/` | `docs/_redirects`, for a page renamed twice since 2021 |
| `/index.html`        | `301` → `/`                | `docs/_redirects` again                                |
| `/nope`              | `404`                      | `docs/404.html`                                        |

Three findings sit behind that table:

- **The Worker resolves `.html` on its own, with a temporary redirect.** `/page.html` gets a `307` to `/page/` when the tree holds `page/index.html`, and no cache keeps a `307`. `docs/_redirects` therefore answers every pre-`dirhtml` URL first, with a permanent `301`.
- **Without `404.html`, an unmatched path gets an empty `404`.** `docs/404.html` is deliberately self-contained, with no stylesheet and no script, because it is reached from arbitrary depth and a relative asset path would break on half of them.
- **An extension-less URL resolves to a sibling `.html` file before the directory.** The redirect stubs that made GitHub Pages work therefore *shadowed* the pages they pointed at: `/managers/apk` served a 354-byte "Page moved" placeholder. They were deleted with the move, and must not come back.

## Hosts are canonicalized at the edge

Every hostname but `mpm.run` answers `301`, never `200`. Two rules in the zone's `http_request_dynamic_redirect` phase do it, and neither could live in `_redirects`: that file matches on path, never on host.

```
description: 301 <manager>.mpm.run to that manager's documentation page
expression:  ends_with(http.host, ".mpm.run") and http.host ne "www.mpm.run"
target:      concat("https://mpm.run/managers/", substring(http.host, 0, -8), "/")
             301, preserve_query_string

description: 301 www.mpm.run to the canonical host
expression:  (http.host eq "www.mpm.run")
target:      concat("https://mpm.run", http.request.uri.path)
             301, preserve_query_string
```

`substring(http.host, 0, -8)` trims the eight characters of `.mpm.run`, leaving the label. It was chosen over `regex_replace()` because it is core to the Rules language and works on the Free plan. The trailing `/` is the only thing that rule says about page layout, and it is edited by hand: it targeted `.html` paths until the site switched builders.

Both targets take the path from the expression and leave the query string to `preserve_query_string`. `http.request.uri` already carries the query, so concatenating *it* while the flag is set appends the query twice.

Three consequences worth keeping:

- **A manager added to the pool gets its vanity host for free.** Nothing here can drift from `meta_package_manager.pool`, because nothing here knows what a manager is.
- **An unknown label lands on the site's own 404**, not on an edge error. `wrong.mpm.run` redirects to `/managers/wrong/` and fails there, which is the friendlier of the two failures.
- **`www` names itself.** It is excluded from the wildcard rule and handled by its own, because its redirect used to come from GitHub Pages: the hostname `CNAME`d to `kdeldycke.github.io`, and GitHub answered the `301` on the strength of the custom domain configured there. That is a redirect this project did not control, and it would have died with the Pages site.

## DNS

Cloudflare writes the record of `mpm.run` itself, because the host is a custom domain of the Worker. One record is added by hand:

| Type | Name        | Content | Proxied |
| ---- | ----------- | ------- | ------- |
| AAAA | `*.mpm.run` | `100::` | yes     |

`www.mpm.run` has no record of its own: the wildcard covers it, and the rule above redirects it. `100::` is the IPv6 discard prefix, the documented placeholder for a hostname that exists only to be intercepted at the edge — a proxied hostname needs at least one record for Cloudflare to answer for it at all, and the wildcard's traffic never reaches an origin.

## Email Address Obfuscation is off

Cloudflare turns on Email Address Obfuscation for each new zone. The feature replaces each string shaped like an email address with an `[email protected]` link, and adds its `email-decode.min.js` script to the page, which puts the text back when JavaScript runs. The site publishes no email address, but two commands match the pattern: `git clone git@github.com:kdeldycke/meta-package-manager.git` on `/contributing/`, and `gext install mpm@kdeldycke.github.io` on the landing page. Without JavaScript, both commands showed `[email protected]`. The landing page has no script of its own, but it carried Cloudflare's.

The encoded value changes on each request, so with the feature on, the HTML of `/` never matched the committed `docs/index.html` byte for byte. A diff of the two showed only the rewritten UUID and the added script.

The switch is on the zone's Security **Settings** page, under the **Client side abuse** filter. The feature is off when the HTML of `/` holds no `/cdn-cgi/l/email-protection` link.

## Always Use HTTPS is on

The custom domain of a Worker answers plain HTTP with the page itself. The **Always Use HTTPS** switch, on the **Edge Certificates** page of **SSL/TLS**, sends each `http://` request of the zone to HTTPS with a `301` first.

## `/app/` is the mpm.app site

The documentation of [mpm.app](https://github.com/kdeldycke/mpm-app) lives under `/app/`, but this repository does not build it. The mpm-app repository deploys it to a Worker of its own, `mpm-app`, with the same `docs.yaml` job. Two routes of the zone point at that Worker:

| Route           | Answer                                             |
| --------------- | -------------------------------------------------- |
| `mpm.run/app`   | `307` → `/app/`                                    |
| `mpm.run/app/*` | The same path, in the tree of the `mpm-app` Worker |

A route runs before the Worker that a custom domain points at, so no request under `/app/` reaches this site: `docs/_redirects` and `docs/404.html` never apply there. A route forwards each path unchanged, so `[tool.repomatic] site.path-prefix` of mpm-app moves its built tree into an `app` folder. The deploy token cannot edit a route. `repomatic cloudflare-workers --attach-domain mpm.run` adds both, run from the mpm-app checkout in a `wrangler login` session.

The landing page at `/` shows three pictures from `/app/_static/`: the mpm.app panel, the menu of the GNOME Shell extension and the menu of the bar plugin. Each picture has a light and a dark file. mpm-app lists all six in its `html_static_path`, which keeps their URLs stable.

## The published tree carries only what it serves

Three things Sphinx writes into its output directory are not content, and none of them ship:

- **`.doctrees/`**, the pickled parse cache, was 118 MB of a 182 MB artifact. Repomatic's `docs.yaml` passes `-d` to send it to the runner's temp directory instead.
- **`_sources/`**, a copy of every document, is off via `html_copy_source`: no page this theme renders carries a source link, and the sources are the repository.
- **`.buildinfo`**, the incremental-build marker, has no setting to suppress it, so `docs/conf.py` deletes it once a CI build is over. A local build keeps it, because the next incremental build reads it to detect a configuration change.

That matters more here than it did on GitHub Pages, which simply refused to serve dot-prefixed paths: a Worker takes no asset over 25 MiB, and the parse cache held a 20 MB pickle.

Two files go the other way, published for consumers that never read a page: `_static/banner-social-dark.png`, the `og:image` a social crawler fetches when a link to any page here is pasted somewhere, and `_static/icon.png`, which the Chocolatey nuspec names as its `<iconUrl>`. That repository refuses GitHub raw as an icon host and asks for a static CDN, and this site is the only static CDN the project controls. Both paths are public contracts rather than build artifacts, which `docs/conf.py` records beside the `html_static_path` entries that ship them.

## One declaration of the canonical URL

The origin is declared once, as `[project.urls] Documentation` in `pyproject.toml`, because three consumers need it and only one of them can read that file:

| Consumer                                   | Reads it from             | Why                                                                       |
| ------------------------------------------ | ------------------------- | ------------------------------------------------------------------------- |
| `docs/conf.py`                             | `pyproject.toml` directly | Sets `html_baseurl`, which drives canonical tags and the sitemap          |
| `meta_package_manager._docs.DOCS_SITE_URL` | Repeats the literal       | Runtime code cannot read `pyproject.toml`: it is not shipped in the wheel |
| `docs/robots.txt`                          | Repeats the literal       | A static file with no templating                                          |

`test_docs_site_url_matches_pyproject` fails when the first two drift apart.

## What crawlers get

`html_baseurl` makes every page emit a `<link rel="canonical">`, and `sphinx-sitemap` writes `sitemap.xml` from the same value. `sitemap_url_scheme` is `{link}`: the extension's default assumes a site publishing several languages or versions side by side, and anything but the bare link here produces entries that 404.

The landing page at `/` is no Sphinx page. It declares its own canonical URL, and `sitemap.xml` does not list it: crawlers reach it as the root of the host.

The site answers on `mpm.run` alone: the deploy turns off the `*.workers.dev` host of the Worker, so no second copy competes with the canonical one.

## Rebuilding from nothing

1. Register the domain and point its nameservers at Cloudflare.
2. Create the Worker from a `wrangler login` session, with `repomatic cloudflare-workers --create`. It is named after the repository, unless `site.cloudflare-worker` says otherwise.
3. Create the API token and set `CLOUDFLARE_API_TOKEN` as a repository secret.
4. Push, or run the Docs workflow by hand, to produce the first deployment.
5. Attach the domain from the same session, with `repomatic cloudflare-workers --attach-domain mpm.run`, then add the proxied `*` `AAAA` at `100::`.
6. Add the two redirect rules.
7. Turn off Email Address Obfuscation, and turn on Always Use HTTPS.
8. Attach the two `/app/` routes from the mpm-app checkout, with the same command. They need the `mpm-app` Worker behind them.

A token for the record, the rules and the settings of steps 5 to 7 needs `Zone → Read`, `DNS → Edit`, `Dynamic URL Redirects → Edit` and `Zone Settings → Edit`, scoped to **this zone only**. The account carries other zones whose mail records cannot be reconstructed if damaged, so an all-zones token is the wrong instrument.

## Working with the API

Two things cost an afternoon each and are not written down anywhere obvious:

- **An account-owned token (the `cfat_` prefix) is rejected by `/user/tokens/verify`.** That endpoint is user-scoped, and answers `HTTP 401`, error `1000`, "Invalid API Token" — for a token that works perfectly on every zone and account call. Never gate a script on a verify step; prove the credential against the resource it is meant to touch.
- **Cloudflare answers `403` to urllib's default user agent.** Anything probing the live site from Python has to set one, or every check fails in a way that looks like the site is down.

Single Redirects live in the `rulesets` API, which accepts account-owned tokens: `GET /zones/{zone}/rulesets` finds the `http_request_dynamic_redirect` phase, and `PATCH …/rules/{rule}` edits one in place. The legacy `pagerules` endpoint is a different thing.

## Known gaps

- **Nothing reconciles the edge configuration.** The rules, the record, the zone settings and the `/app/` routes above are recorded here by hand; no script diffs them against the live zone, so this file can drift from reality without anything noticing.
- **The wildcard covers hostnames nobody registered.** `*.mpm.run` answers for every label, so a typo becomes a redirect into the site's 404 rather than a DNS failure. That is the friendlier failure, and it is deliberate, but it does mean the zone answers for names the project never chose.
- **The Read the Docs era cannot be redirected from here.** The site published to `meta-package-manager.readthedocs.io` between 2016-12-25 and 2021-10-08, and that project was deleted: its host answers `404` to every path, including the root, so nothing can be handed back to this one. The rules `docs/_redirects` carries for those paths are inert until somebody reclaims the project and points it here, which is also the reason to reclaim it: the subdomain is unclaimed, and a name that once served this documentation is a name worth not leaving to someone else. The GitHub Pages site still holds `mpm.run` as its custom domain and `301`s each request onto it.

## Keeping this current

The Cloudflare dashboard is not the source of truth for *why*: this file is. When the two disagree about *what*, reconcile deliberately rather than editing this file to match whatever is live.

Record what was checked and how, not just the conclusion, so a later reader can tell a verified fact from a plausible assumption. Every measurement in the tables above was taken against a real deployment, which is the only reason they contradict the vendor documentation in three places.
