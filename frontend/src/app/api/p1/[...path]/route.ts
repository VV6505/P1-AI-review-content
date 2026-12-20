const allowed = [
  /^products\/[0-9a-f-]+\/template-recommendations$/i,
  /^templates$/i,
  /^products\/by-url$/i,
  /^products(?:\/[0-9a-f-]+)?(?:\/(?:history|crawl|discovery\/preflight|login\/(?:browser|finish)|pkb\/\d+(?:\/(?:review|revise|research))?|scripts(?:\/generate|\/\d+(?:\/(?:review|design-suggest))?)?|modular-script|kinetic-script|stomp-script|swiss-script|composer-script|editorial-script\/(?:explainer-host|brand-ribbon|light-grunge)|music-mv-script|music-mv-audio|videos))?$/i,
  /^jobs\/[0-9a-f-]+(?:\/(?:video|cancel|assets\/\d+))?$/i,
];

function configuration() {
  const local = process.env.P1_LOCAL_MODE === "1";
  const cloud = process.env.P1_CLOUD_MODE === "1";
  if (local && cloud) throw new Error("P1 modes cannot be enabled together");
  if (!local && !cloud) throw new Error("P1 proxy is disabled");
  const base = process.env.P1_API_BASE_URL?.replace(/\/$/, "");
  if (!base) throw new Error("P1_API_BASE_URL is missing");
  if (cloud && new URL(base).protocol !== "https:") throw new Error("P1 cloud API must use HTTPS");
  return { base, service: process.env.P1_SERVICE_TOKEN ?? "", local };
}

function serviceOperation(method: string, path: string) {
  return method === "POST" && (
    /^products\/[0-9a-f-]+\/scripts\/generate$/i.test(path) ||
    /^products\/[0-9a-f-]+\/videos$/i.test(path)
  );
}

function isMediaGet(method: string, path: string) {
  return method === "GET" && /^jobs\/[0-9a-f-]+\/(?:video|assets\/\d+)$/i.test(path);
}

async function forward(request: Request, context: { params: Promise<{ path: string[] }> }) {
  try {
    const segments = (await context.params).path;
    const path = segments.join("/");
    if (!allowed.some(pattern => pattern.test(path))) return Response.json({ detail: "P1 path is not allowed" }, { status: 404 });
    const { base, service, local } = configuration();
    const headers = new Headers();
    const contentType = request.headers.get("content-type");
    if (contentType) headers.set("content-type", contentType);
    const range = request.headers.get("range");
    if (range) headers.set("range", range);

    const incomingUrl = new URL(request.url);
    const queryToken = local && isMediaGet(request.method, path) ? incomingUrl.searchParams.get("access_token")?.trim() : null;
    if (!local && incomingUrl.searchParams.has("access_token")) return Response.json({ detail: "Không hỗ trợ token trong URL ở chế độ cloud" }, { status: 400 });
    if (queryToken) incomingUrl.searchParams.delete("access_token");
    const incomingAuth = request.headers.get("authorization")?.trim() || (queryToken ? `Bearer ${queryToken}` : "");
    const hasRealUserJwt = Boolean(incomingAuth && !/^Bearer\s+local-demo$/i.test(incomingAuth));

    // Local P1 uses its isolated local database and the `local-demo` identity. Do not forward a
    // browser Supabase session here: it may belong to another local Supabase instance or be stale.
    if (local) {
      if (serviceOperation(request.method, path)) {
        if (!service) return Response.json({ detail: "P1_SERVICE_TOKEN is missing" }, { status: 503 });
        headers.set("x-service-token", service);
      } else {
        headers.set("authorization", "Bearer local-demo");
      }
    } else if (hasRealUserJwt) {
      headers.set("authorization", incomingAuth);
    } else if (!(request.method === "GET" && path === "templates")) {
      return Response.json({ detail: "Vui lòng đăng nhập để sử dụng P1" }, { status: 401 });
    }

    const body = ["GET", "HEAD"].includes(request.method) ? undefined : await request.arrayBuffer();
    const search = incomingUrl.search;
    const upstream = await fetch(`${base}/${path}${search}`, { method: request.method, headers, body, cache: "no-store" });
    const responseHeaders = new Headers();
    responseHeaders.set("cache-control", "no-store");
    for (const key of ["content-type", "content-disposition", "content-length", "content-range", "accept-ranges"]) {
      // fetch decodes compressed bodies, so their upstream byte length no longer applies.
      if (key === "content-length" && upstream.headers.get("content-encoding")) continue;
      const value = upstream.headers.get(key);
      if (value) responseHeaders.set(key, value);
    }
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch (error) {
    return Response.json({ detail: error instanceof Error ? error.message : "P1 proxy failed" }, { status: 503 });
  }
}

export const GET = forward;
export const POST = forward;
export const DELETE = forward;
