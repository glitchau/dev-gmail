import { useQuery } from "@tanstack/react-query";

import { api, type ArchiveJob, type GmailAction } from "./api";

export const GMAIL_ACTION_LABEL: Record<GmailAction, string> = {
  binned: "Binned in Gmail",
  labelled: "Labelled in Gmail",
  kept: "Still in Gmail",
  kept_starred: "Kept in Gmail (starred)",
};

export type ArchiveFilters = {
  q: string;
  label: string;
  from: string; // yyyy-mm-dd, the owner's own day
  to: string;
  attachments: "" | "yes" | "no";
};

export const NO_FILTERS: ArchiveFilters = { q: "", label: "", from: "", to: "", attachments: "" };

/** Local midnight of a yyyy-mm-dd date, plus `days`, as an ISO moment. */
function localMidnight(day: string, days = 0): string {
  const [y = 1970, m = 1, d = 1] = day.split("-").map(Number);
  return new Date(y, m - 1, d + days).toISOString();
}

/** The filters as the API's query string (dates follow this browser's time zone). */
export function filterParams(f: ArchiveFilters): URLSearchParams {
  const params = new URLSearchParams();
  if (f.q.trim()) params.set("q", f.q.trim());
  if (f.label) params.set("label", f.label);
  if (f.from) params.set("after", localMidnight(f.from));
  if (f.to) params.set("before", localMidnight(f.to, 1));
  if (f.attachments) params.set("attachments", f.attachments === "yes" ? "true" : "false");
  return params;
}

/** One archive job; polls every 1.5 s while it runs. */
export function useArchiveJob(id: number | null) {
  return useQuery({
    queryKey: ["archive-job", id],
    queryFn: () => api.get<ArchiveJob>(`/archive/jobs/${id}`),
    enabled: id !== null,
    refetchInterval: (query) =>
      query.state.data?.status === "running" || query.state.data?.status === "queued"
        ? 1500
        : false,
  });
}
