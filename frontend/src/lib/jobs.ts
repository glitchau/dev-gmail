import { useQuery } from "@tanstack/react-query";

import { api } from "./api";

/** A background job of any kind (D-032), as /api/jobs lists it. */
export type JobItem = {
  kind: "action" | "archive" | "rule" | "sync";
  id: number;
  title: string;
  detail: string;
  status:
    | "queued"
    | "running"
    | "done"
    | "partial"
    | "stopped"
    | "cancelled"
    | "needs_approval"
    | "error"
    | "preview";
  total: number | null;
  done: number;
  skipped: number;
  failed: number;
  bytes: number;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  can_stop: boolean;
  stop_requested: boolean;
  frees_space: boolean;
  /** While it waits (D-034): its queue entry, place (1 = next), how many run before it. */
  queue_id: number | null;
  place: number | null;
  ahead: number | null;
};

export type JobsOut = { running: boolean; queue_paused: boolean; queued: number; jobs: JobItem[] };

/** "Queued: 2 ahead of it" etc. */
export function queuedText(ahead: number | null | undefined): string {
  if (!ahead) return "Queued: it starts next.";
  return `Queued: ${ahead} ${ahead === 1 ? "task" : "tasks"} ahead of it.`;
}

/** Every background job; polls every 2 s while one runs, else every 30 s. */
export function useJobs(limit = 20) {
  return useQuery({
    queryKey: ["jobs", limit],
    queryFn: () => api.get<JobsOut>(`/jobs?limit=${limit}`),
    refetchInterval: (query) =>
      query.state.data?.running || query.state.data?.queued ? 2000 : 30_000,
  });
}

/** How far along a job is, 0..1, or null when its total isn't known yet. */
export function progressOf(job: Pick<JobItem, "total" | "done" | "skipped" | "failed">) {
  if (!job.total) return null;
  return Math.min(1, (job.done + job.skipped + job.failed) / job.total);
}

/** Roughly how long is left, from the pace so far; null until there is a pace. */
export function remainingSeconds(job: JobItem, now = Date.now()): number | null {
  const share = progressOf(job);
  if (share === null || share <= 0 || share >= 1 || !job.started_at) return null;
  const spent = (now - new Date(job.started_at).getTime()) / 1000;
  if (spent < 5) return null;
  return (spent / share) * (1 - share);
}

export function formatDuration(seconds: number): string {
  if (seconds < 60) return "under a minute";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `about ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return `about ${hours} h ${minutes % 60} min`;
}

type Amount = { emails: number; bytes: number };

/** What the app has done so far (D-033), as /api/stats gives it. */
export type Stats = {
  since: string | null;
  binned: Amount;
  binned_by: { rules: Amount; one_off: Amount; archived: Amount };
  freed: Amount;
  in_bin_bytes: number;
  archive: {
    emails: number;
    bytes: number;
    attachments: number;
    attachment_bytes: number;
    by_rules: number;
    restored: number;
  };
  tidied: { labelled: number; marked_read: number; out_of_inbox: number };
  rules: {
    runs: number;
    automatic_runs: number;
    top: { id: number; name: string; runs: number; emails: number; bytes: number }[];
  };
  unsubscribed: number;
  biggest: { what: string; emails: number; bytes: number; at: string } | null;
  mailbox: Amount;
  cleared_share: number;
  months: { month: string; binned: number; archived: number; freed_bytes: number }[];
};

export function useStats() {
  return useQuery({ queryKey: ["stats"], queryFn: () => api.get<Stats>("/stats") });
}
