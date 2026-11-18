import { useQuery } from "@tanstack/react-query";

import { api, type ArchiveMode, type RuleConditions } from "./api";

export type MailRow = {
  gmail_id: string;
  thread_id: string;
  from_name: string;
  from_email: string;
  subject: string;
  received_at: string;
  size_bytes: number;
  is_unread: boolean;
  is_starred: boolean;
  has_attachments: boolean;
  category: string;
  ai_category: string | null;
  archived: boolean;
  is_sent: boolean;
  recipients: string[];
  thread_count: number;
};

export type MailPage = {
  total: number;
  page: number;
  page_size: number;
  threads: boolean;
  items: MailRow[];
};

export type MailAttachment = {
  id: number;
  filename: string;
  content_type: string;
  size_bytes: number;
  inline: boolean;
};

export type MailRead = {
  gmail_id: string;
  thread_id: string;
  from_name: string;
  from_email: string;
  to_addrs: string;
  cc_addrs: string;
  subject: string;
  received_at: string | null;
  size_bytes: number;
  label_ids: string[];
  label_names: string[];
  is_unread: boolean;
  is_starred: boolean;
  ai_category: string | null;
  ai_confidence: number | null;
  archived_id: number | null;
  has_html: boolean;
  text: string | null;
  text_cut: boolean;
  attachments: MailAttachment[];
  thread: string[];
};

/** A group of similar emails, ready to become a rule (D-029, D-030). */
export type Idea = {
  title: string;
  count: number;
  bytes: number;
  conditions: Partial<RuleConditions>;
  mail_filter: Record<string, string | boolean>;
  actions: string[];
  reason: string;
};

export type MailLabel = { id: string; name: string };

export type Selection =
  | { ids: string[] }
  | { threads: string[] }
  | { sender: string; keep?: Keep }
  | { domain: string }
  | { filter: Record<string, string | boolean> };

/** "All except" for a sender (D-040): an email matching any of these is left alone. */
export type Keep = {
  categories?: string[];
  ai?: string[];
  unclassified?: boolean;
  after?: string;
  before?: string;
};

export type SenderBreakdown = {
  sender: string;
  count: number;
  bytes: number;
  starred: number;
  oldest: string | null;
  newest: string | null;
  categories: { key: string; name: string; count: number; bytes: number }[];
  ai: { key: string; name: string; count: number; bytes: number }[];
  unclassified: number;
};

export type MailAction = "trash" | "archive" | "label" | "mark_read" | "remove_inbox";

export type ActionPreview = { count: number; bytes: number; starred_kept: number };

export type ActionJob = {
  id: number;
  status: "queued" | "running" | "done" | "partial" | "stopped" | "cancelled" | "error";
  ahead: number | null;
  actions: MailAction[];
  archive_mode: ArchiveMode;
  label_name: string;
  scope: string;
  requested: number;
  done: number;
  skipped: number;
  failed: number;
  bytes: number;
  error: string | null;
  stop_requested: boolean;
  started_at: string;
  finished_at: string | null;
};

/** "To mum@example.com +2" for a sent email; `first`: the address (or @domain) to name. */
export function toText(recipients: string[], first = ""): string {
  if (recipients.length === 0) return "To (unknown until the next sync)";
  const shown = recipients.find((r) => first && r.endsWith(first)) ?? recipients[0];
  const more = recipients.length > 1 ? ` +${recipients.length - 1}` : "";
  return `To ${shown}${more}`;
}

/** The Mail page's filters, as kept in its address. */
export const FILTER_KEYS = [
  "q",
  "subject",
  "sender",
  "domain",
  "sent",
  "to",
  "to_domain",
  "category",
  "ai",
  "label",
  "unread",
  "starred",
  "attachments",
  "after",
  "before",
] as const;

export type FilterKey = (typeof FILTER_KEYS)[number];

export function filtersFrom(params: URLSearchParams): Record<string, string> {
  const out: Record<string, string> = {};
  for (const key of FILTER_KEYS) {
    const value = params.get(key);
    if (value) out[key] = value;
  }
  return out;
}

/** A link to the Mail page showing these emails. */
export function mailLink(filter: Record<string, string | boolean>): string {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(filter)) if (v !== "" && v !== null) params.set(k, String(v));
  return `/mail?${params}`;
}

export function useMailLabels() {
  return useQuery({
    queryKey: ["mail-labels"],
    queryFn: () => api.get<MailLabel[]>("/mail/labels"),
    staleTime: 5 * 60 * 1000,
  });
}

/** One action job; polls every 1.5 s while it runs. */
export function useActionJob(id: number | null) {
  return useQuery({
    queryKey: ["action-job", id],
    queryFn: () => api.get<ActionJob>(`/mail/jobs/${id}`),
    enabled: id !== null,
    refetchInterval: (query) =>
      query.state.data?.status === "running" || query.state.data?.status === "queued"
        ? 1500
        : false,
  });
}

/** State for the rule editor's "new rule" page, from an idea. */
export type RuleDraft = { name: string; conditions: Partial<RuleConditions>; actions: string[] };

export function draftFrom(idea: Idea): RuleDraft {
  return { name: idea.title, conditions: idea.conditions, actions: idea.actions };
}
