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
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  delete: <T>(path: string) => request<T>("DELETE", path),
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
  gmail_email: string | null;
  mailbox_messages: number;
  mailbox_bytes: number;
  mailbox_unread: number;
  last_sync_at: string | null;
  archive: { messages: number; bytes: number };
  active_rules: number;
  version: string;
};

export type SyncState = {
  state: "idle" | "running" | "error";
  kind: "full" | "incremental" | null;
  done: number;
  total: number | null;
  error: string | null;
  started_at: string | null;
  last_sync_at: string | null;
  last_full_sync_at: string | null;
};

export type GmailStatus = {
  configured: boolean;
  connected: boolean;
  email: string | null;
  connected_at: string | null;
  messages: number;
  sync_interval_hours: number;
  sync: SyncState | null;
};

export type Bucket = { key: string; count: number; bytes: number };

export type Summary = {
  messages: number;
  bytes: number;
  unread: number;
  with_attachments: number;
  oldest: string | null;
  newest: string | null;
  by_category: Bucket[];
  by_year: Bucket[];
};

export type SenderRow = {
  key: string;
  name: string;
  count: number;
  bytes: number;
  unread: number;
  unread_share: number;
  last_received: string;
  last_read: string | null;
  unsubscribe_url: string | null;
};

export type LargeRow = {
  gmail_id: string;
  from_name: string;
  from_email: string;
  subject: string;
  received_at: string;
  size_bytes: number;
  has_attachments: boolean;
};

export type BinPreview = { count: number; bytes: number; starred_kept: number };
export type BinResult = { binned: number; bytes: number; failed: number };

export type RuleAction = "trash" | "label" | "mark_read" | "remove_inbox";
export type Category = "primary" | "social" | "promotions" | "updates" | "forums";

export type RuleConditions = {
  senders: string[];
  subject: string;
  words: string;
  category: Category | null;
  label: string;
  older_than_days: number | null;
  larger_than_mb: number | null;
  has_attachment: boolean;
  unread: boolean | null;
};

export type RuleDefinition = {
  conditions: RuleConditions;
  extra_query: string;
  actions: RuleAction[];
  label_name: string;
  include_important: boolean;
};

export type RunStatus = "running" | "preview" | "done" | "partial" | "needs_approval" | "error";

export type Rule = {
  id: number;
  name: string;
  enabled: boolean;
  definition: RuleDefinition;
  query: string;
  approved: boolean;
  approved_at: string | null;
  pending_count: number | null;
  created_at: string;
  updated_at: string;
  last_run_at: string | null;
  last_run_status: RunStatus | null;
  stats: { runs: number; acted: number; bytes: number };
};

export type RuleRun = {
  id: number;
  rule_id: number;
  trigger: "preview" | "manual" | "schedule";
  status: RunStatus;
  query: string;
  started_at: string;
  finished_at: string | null;
  matched: number;
  acted: number;
  failed: number;
  skipped: number;
  bytes: number;
  error: string | null;
  current: boolean;
  cap: number;
};

export type RunItem = {
  gmail_id: string;
  from_email: string;
  subject: string;
  received_at: string | null;
  size_bytes: number;
  outcome: "sample" | "done" | "failed" | "skipped";
};

export type RuleDetail = Rule & { runs: RuleRun[] };
export type RunDetail = RuleRun & { items: RunItem[] };
export type RuleTemplate = { id: string; name: string; definition: RuleDefinition };
export type RunStart = { started: boolean; over_cap: boolean; matched: number | null; cap: number };

export type ActivityEvent = {
  id: number;
  created_at: string;
  actor: string | null;
  action: string;
  detail: Record<string, unknown>;
};
