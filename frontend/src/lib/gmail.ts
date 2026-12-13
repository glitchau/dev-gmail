import { useQuery } from "@tanstack/react-query";

import { api, type GmailStatus } from "./api";

/** The Gmail connection and sync state; polls every 2 s while a sync runs or waits. */
export function useGmailStatus() {
  return useQuery({
    queryKey: ["gmail-status"],
    queryFn: () => api.get<GmailStatus>("/gmail/status"),
    refetchInterval: (query) =>
      query.state.data?.sync?.state === "running" || query.state.data?.sync_queued ? 2000 : false,
  });
}

/** Google refused the stored sign-in (revoked or expired): only connecting again helps. */
export function needsReconnect(status: GmailStatus): boolean {
  return status.sync?.state === "error" && /invalid_grant/.test(status.sync.error ?? "");
}
