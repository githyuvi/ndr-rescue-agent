export type Area = "chat" | "console";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly fields: Record<string, string | number> = {},
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export interface RequestOptions { body?: unknown; headers?: Record<string, string> }
type Fetch = (input: string, init: RequestInit) => Promise<Response>;

export function createApi(fetcher: Fetch, onUnauthorized: (area: Area) => void) {
  async function request<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
    if (options.body !== undefined) headers["Content-Type"] = "application/json";
    let response: Response;
    try {
      response = await fetcher(path, {
        method,
        headers,
        credentials: "same-origin",
        body: options.body === undefined ? undefined : JSON.stringify(options.body),
      });
    } catch {
      throw new ApiError(0, "NETWORK", "Cannot reach the server. Check your connection.");
    }
    const text = await response.text();
    let data: unknown;
    try {
      data = text ? JSON.parse(text) : undefined;
    } catch {
      data = undefined;
    }
    if (!response.ok) {
      const error = (data as { error?: { code?: string; message?: string; fields?: Record<string, string> } })
        ?.error;
      // A failed login is also a 401, but the user is already on the login screen.
      if (response.status === 401 && !path.endsWith("/login")) {
        onUnauthorized(path.startsWith("/api/chat") ? "chat" : "console");
      }
      throw new ApiError(
        response.status,
        error?.code ?? "HTTP_" + response.status,
        error?.message ?? `The request failed (${response.status}).`,
        error?.fields ?? {},
      );
    }
    return data as T;
  }

  return {
    get: <T>(path: string) => request<T>("GET", path),
    post: <T>(path: string, body?: unknown, headers?: Record<string, string>) =>
      request<T>("POST", path, { body, headers }),
    put: <T>(path: string, body: unknown) => request<T>("PUT", path, { body }),
  };
}

let unauthorized: (area: Area) => void = () => {};
export function setUnauthorizedHandler(handler: (area: Area) => void) {
  unauthorized = handler;
}
export const api = createApi(
  (input, init) => fetch(input, init),
  (area) => unauthorized(area),
);

export function takeover(client: Pick<typeof api, "post">, id: string, version: number) {
  return client.post<{ mode: string; assigned_to: number; version: number }>(
    `/api/conversations/${encodeURIComponent(id)}/takeover`,
    undefined,
    { "If-Match": `"${version}"` },
  );
}

/** Follows next_cursor until the last page. ``path`` has no cursor parameter yet. */
export async function fetchAllPages<T>(
  get: (path: string) => Promise<{ items: T[]; next_cursor: string | null }>,
  path: string,
  param: string,
): Promise<T[]> {
  const items: T[] = [];
  let cursor: string | null = null;
  do {
    const separator = path.includes("?") ? "&" : "?";
    const page: { items: T[]; next_cursor: string | null } = await get(
      cursor ? `${path}${separator}${param}=${encodeURIComponent(cursor)}` : path,
    );
    items.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return items;
}
