# SoloAPI Frontend

This Vue/Vite app is shared by the SoloAPI platform and built-in products.
The current entry host decides whether the backend resolves a platform context
or a product context.

## Cloudflare Pages

Build command:

```sh
npm ci
npm run build
```

Build output directory:

```text
dist
```

Pages Functions in `functions/` proxy backend routes to SoloAPI while preserving
the public entry domain:

```text
https://www.jiuge.ai/api/* -> https://tokenrouter.soloapi.cloud/api/*
X-SoloAPI-Entry-Host: www.jiuge.ai
```

Set this Cloudflare Pages environment variable when the backend origin is not
`https://tokenrouter.soloapi.cloud`:

```text
SOLOAPI_UPSTREAM_ORIGIN=https://tokenrouter.soloapi.cloud
```

`public/_redirects` keeps Vue Router routes working on refresh by falling back
to `index.html`; Pages Functions still handle backend routes such as `/api/*`,
`/auth/*`, `/v1/*`, `/v1beta/*`, `/health`, `/docs/*`, and `/openapi.json`.

