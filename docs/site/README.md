# Tutr documentation site

This Astro/Starlight site builds the Markdown guides in `docs/` for `https://docs.tutr.dev`.
It is a static site, with client-side Pagefind search and no backend or hosted search service.

## Work locally

Use Node **22.23.5** (pinned in `.node-version`) and npm.
Astro needs a newer Node patch than the SDK's check tools; the Python gate's Node pin stays unchanged.
From this directory:

```bash
npm ci
npm run dev
```

The development server prints its address and port.
For another port, pass `-- --port PORT`.
Search is indexed during the production build, so use the built preview to check real search results:

```bash
npm run check
npm run build
npm run preview
```

The build also checks local links and heading anchors in the generated HTML.
CI runs these checks separately from the unchanged root `make check` gate and uploads `tutr-docs` as a build artifact.
No workflow publishes the site or changes DNS.

## Edit the docs

The content loader reads `../*.md` and `../*.mdx` directly.
There is one copy of each guide, shared by GitHub and the site.
Use `title` and `description` frontmatter; the site supplies the page's H1 from `title`.
Navigation is explicit in `astro.config.mjs`.

In Markdown, keep guide links relative, such as `[CLI](cli.md)`.
The remark plugin turns these into site routes at build time, preserving heading fragments.
Links beginning `../` point to repository material on GitHub instead.
Run the build after changing links or headings.

## Brand provenance

The theme follows Tutr's Done design system: warm paper, deep green and one lime "done" moment.
`src/styles/brand.css` copies the system's colour, type and radius tokens and maps them into Starlight variables.
The favicon is the Done app icon, copied verbatim.
The logo is the Done lockup: the mark's exact paths beside the lowercase wordmark, outlined from Bricolage Grotesque 700.
Bricolage Grotesque and DM Mono are self-hosted through pinned Fontsource packages.
The site is paper only, with no dark theme or theme selector, and does not request fonts from Google.
The home hero carries the system's one tick underline, under the word "doing".
Keep these assets and values aligned when the brand changes.
The docs build does not depend on access to the design system.

## Hosting at docs.tutr.dev

The owner must approve publication before connecting a production host or DNS.
This change prepares the build only.

For a static host such as Cloudflare Pages, configure:

| Setting | Value |
| --- | --- |
| Root directory | `docs/site` |
| Node version | `22.23.5` |
| Install command | `npm ci` |
| Build command | `npm run check && npm run build` |
| Output directory | `dist` |
| Custom domain, after approval | `docs.tutr.dev` |

Serve `404.html` as the not-found page; do not use an SPA fallback.
Keep the `_astro/` and `pagefind/` directories in the published output.
The canonical site URL and sitemap use `https://docs.tutr.dev`.
For a separately indexed staging site, change `site` in the Astro config before building.

## Published schemas

The build copies each schema Tutr ships, from `src/tutr/resources/tutr/schemas/`, to the path its `$id` names.
For example, `https://tutr.dev/schemas/cli/0.1/cli.schema.json` is built to `dist/schemas/cli/0.1/cli.schema.json`.
The build fails if a schema's `$id` is not under `https://tutr.dev/schemas/` or does not end in its file name.
`public/_headers` serves them as `application/schema+json` that any origin can fetch.

The identifiers name `tutr.dev`, which `tutr-dev/platform` serves, not this site.
For them to resolve, tutr.dev must redirect `/schemas/*` to `https://docs.tutr.dev/schemas/*` with a 301.
On Cloudflare, that is one redirect rule. Published schema files never change; a new schema version gets a new path.
