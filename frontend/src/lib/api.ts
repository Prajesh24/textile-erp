// Browser-side API client. All calls go through the Next.js BFF at /proxy/*,
// which attaches the JWT from the httpOnly cookie.

export class ApiError extends Error {
  constructor(
    public status: number,
    public data: unknown,
  ) {
    super(extractMessage(data) ?? `Request failed (${status})`);
  }
}

function extractMessage(data: unknown): string | undefined {
  if (!data || typeof data !== "object") return undefined;
  const d = data as Record<string, unknown>;
  if (typeof d.detail === "string") return d.detail;
  const found = firstLeaf(d);
  if (!found) return undefined;
  return found.path && found.path !== "non_field_errors"
    ? `${found.path}: ${found.msg}`
    : found.msg;
}

/** First error string in a (possibly nested) DRF error body, with its field name. */
function firstLeaf(v: unknown, path = ""): { path: string; msg: string } | undefined {
  if (typeof v === "string") return { path, msg: v };
  if (Array.isArray(v)) {
    for (const x of v) {
      const r = firstLeaf(x, path);
      if (r) return r;
    }
  } else if (v && typeof v === "object") {
    for (const [k, x] of Object.entries(v)) {
      const r = firstLeaf(x, /^\d+$/.test(k) ? path : k);
      if (r) return r;
    }
  }
  return undefined;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const res = await fetch(`/proxy/${path.replace(/^\/|\/$/g, "")}`, { ...init, headers });
  if (res.status === 401 && typeof window !== "undefined") {
    window.location.href = "/login";
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, data);
  return data as T;
}
