import type { NextRequest } from "next/server";

/**
 * Passes requests on to the API server.
 *
 * The key stays here, on the server: it comes from ARL_API_KEY and never reaches a browser. So
 * whoever can open this dashboard has the rights of that key. Keep it on your own computer, or
 * put a login in front of it.
 */

export const dynamic = "force-dynamic";

const API = (process.env.ARL_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");
const HOSTS = (process.env.ARL_DASHBOARD_HOSTS || "localhost,127.0.0.1,[::1]")
  .split(",")
  .map((host) => host.trim())
  .filter(Boolean);
const PASSED_BACK = ["content-type", "cache-control"];

function refusal(request: NextRequest): string | null {
  const host = request.headers.get("host") ?? "";
  // A website can point its own name at this computer. Then its Host gives it away.
  if (!HOSTS.includes(host.replace(/:\d+$/, ""))) return `Add ${host} to ARL_DASHBOARD_HOSTS`;
  const origin = request.headers.get("origin");
  if (origin && new URL(origin).host !== host) return `${origin} may not use this dashboard`;
  return null;
}

async function pass(request: NextRequest): Promise<Response> {
  const problem = refusal(request);
  if (problem) return Response.json({ detail: problem }, { status: 403 });

  const { pathname, search } = request.nextUrl;
  const headers = new Headers({ "Content-Type": "application/json" });
  if (process.env.ARL_API_KEY) headers.set("X-API-Key", process.env.ARL_API_KEY);
  const withBody = !["GET", "HEAD"].includes(request.method);
  let response: Response;
  try {
    response = await fetch(`${API}${pathname}${search}`, {
      method: request.method,
      headers,
      body: withBody ? await request.text() : undefined,
      cache: "no-store",
      redirect: "manual",
      signal: request.signal,
    });
  } catch {
    return Response.json({ detail: `There is no answer from ${API}` }, { status: 502 });
  }
  const back = new Headers();
  for (const name of PASSED_BACK) {
    const value = response.headers.get(name);
    if (value) back.set(name, value);
  }
  return new Response(response.status === 204 ? null : response.body, {
    status: response.status,
    headers: back,
  });
}

export { pass as GET, pass as POST, pass as PATCH, pass as DELETE };
