const DEFAULT_UPSTREAM_ORIGIN = 'https://tokenrouter.soloapi.cloud'

type PagesEnv = {
  SOLOAPI_UPSTREAM_ORIGIN?: string
}

type PagesContext = {
  request: Request
  env: PagesEnv
}

function upstreamOrigin(env: PagesEnv): string {
  return (env.SOLOAPI_UPSTREAM_ORIGIN || DEFAULT_UPSTREAM_ORIGIN).trim().replace(/\/+$/, '')
}

function entryHost(request: Request): string {
  const url = new URL(request.url)
  return request.headers.get('host') || url.host
}

function proxyHeaders(request: Request, upstream: URL): Headers {
  const headers = new Headers(request.headers)
  const host = entryHost(request)

  headers.delete('Host')
  headers.set('X-SoloAPI-Entry-Host', host)
  headers.set('X-Forwarded-Host', host)
  headers.set('X-Forwarded-Proto', 'https')
  headers.set('X-Forwarded-Server', upstream.host)

  return headers
}

export function proxyToSoloAPI(context: PagesContext): Promise<Response> {
  const upstream = new URL(context.request.url)
  const origin = new URL(upstreamOrigin(context.env))
  upstream.protocol = origin.protocol
  upstream.host = origin.host

  return fetch(new Request(upstream.toString(), {
    method: context.request.method,
    headers: proxyHeaders(context.request, upstream),
    body: context.request.body,
    redirect: 'manual',
  }))
}
