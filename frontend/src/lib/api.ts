/** The only way the app talks to the API: same origin, cookie session, CSRF header on writes. */

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers["X-CSRF-Token"] = csrfToken;
  const response = await fetch(`/api${path}`, {
    method,
    headers,
    credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try {
      const data = (await response.json()) as { detail?: unknown };
      if (typeof data.detail === "string") message = data.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, message);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
};

export type Me = {
  authenticated: boolean;
  stage: "password" | "full" | null;
  username: string | null;
  csrf_token: string | null;
  totp_enabled: boolean;
};

export type LoginResult = { next: "totp" | "totp_setup"; csrf_token: string };

export type TotpSetup = { secret: string; otpauth_uri: string; qr_code: string };

export type Overview = {
  gmail_connected: boolean;
  archive: { messages: number; bytes: number };
  active_rules: number;
  version: string;
};
