import { apiUrl, authHeaders, buildWsUrl, initDesktop } from "./desktop";

async function request(path: string, method: string, body?: unknown) {
  await initDesktop();
  const headers: Record<string, string> = { ...authHeaders() };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const r = await fetch(apiUrl(path), {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await r.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!r.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? (data as { detail: unknown }).detail
        : null;
    throw Error(
      typeof detail === "string"
        ? detail
        : detail != null
          ? JSON.stringify(detail)
          : text.trim().slice(0, 300) || r.statusText,
    );
  }
  return { data, text };
}

export async function api<T = unknown>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  return (await request(path, method, body)).data as T;
}

/** For endpoints that return a file rather than JSON. */
export async function apiText(path: string): Promise<string> {
  return (await request(path, "GET")).text;
}

/** The live event stream. Call initDesktop first so the URL carries the token. */
export const openSocket = () => new WebSocket(buildWsUrl());
