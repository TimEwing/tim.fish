# tim.fish

Tim Ewing's personal website: plain HTML, CSS, and a little vanilla JS. There are no frameworks and no build step, and all third-party code is vendored under `js/vendor/` (js-yaml and Pyodide), so nothing loads from a CDN. Every file is served exactly as it is in the repo.

## Layout

```
index.html              Home: profile + project cards. Sends first-time visitors (per session) to /welcome/.
about/index.html        About / contact page.
ai/index.html           AI usage notes: sitemap tree + a note per page. The page list (SITEMAP) and
                        the notes (<template id="notes">) are both in this file.
welcome/index.html      Typewriter "console" intro; its script lives in a <template> on the page.
projects/<name>/        One page per project (vanity, livecoding, omnichrome, kepler, nh-convert, swri).
                        swri/ is unlisted: still served, but not linked from home or /ai/.
screening/index.html    Unlisted and noindexed: links to password-protected video on mcp.tim.fish/movies/.
                        Deliberately left out of SITEMAP in ai/index.html and off every other page.
resume/                 Resume as data: master.yaml + variants/*.yaml, rendered by index.html.
                        Served live at /resume/ (there is no static PDF). See resume/README.md.
server/index.html       Live status of the pandaemonium-alpha server: project map + attack tracking. All data comes
                        from https://mcp.tim.fish/status.json, built every 10 min by /opt/fleet/collect.py on the
                        server (the map's nodes and edges are defined there, not here).
404.html                Not-found page (GitHub Pages serves it automatically). Also redirects old URLs,
                        like the retired /assets/resume_tim_ewing.pdf, to their new homes.

css/site.css            The only stylesheet. Colors are CSS variables at the top.
js/typewriter.js        Drives the /welcome/ animation. Conventions are documented in the file header.
js/vendor/              Vendored third-party JS: js-yaml (resume page) and pyodide/ (Python-in-WebAssembly
                        runtime for the /omni/ and /kepler/ playgrounds; see its README).

assets/                 Static media: images/, videos/, and PDFs (papers).
favicon.ico/.png
CNAME                   Custom domain for GitHub Pages.
.nojekyll               Tells GitHub Pages to serve files as-is instead of running Jekyll.
```

URLs map directly to folders: `projects/kepler/index.html` is served at `/projects/kepler/`.

## Conventions

- Every page is a complete HTML document. The masthead (`<header class="masthead">`) is copied into each page instead of being templated. If you change the nav, update every `*.html` (`grep -rl masthead --include=*.html .`).
- Use root-relative links (`/assets/...`, `/projects/...`).
- **Adding a page:** add it to the `SITEMAP` list in `ai/index.html` so it shows up on the AI usage notes page.
- **Adding a project:** copy an existing `projects/<name>/index.html`, then add a card for it in `index.html`. Cards are in a hand-picked order, not by date.

## Local preview

Any static file server from the repo root works:

```sh
python3 -m http.server 8000   # then open http://localhost:8000
```

## Deploying

GitHub Pages serves this repo directly from `master` (repo root), with the custom domain set by `CNAME`. Since there's no build step, pushing to `master` publishes the site, usually within a minute.

(Before 2026 the site was built with Jekyll and the output pushed to a separate `TimEwing.github.io` repo. That repo is archived.)
