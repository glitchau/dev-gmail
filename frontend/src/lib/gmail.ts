import { useQuery } from "@tanstack/react-query";

import { api, type GmailStatus } from "./api";

/** The Gmail connection and sync state; polls every 2 s while a sync runs. */
export function useGmailStatus() {
  return useQuery({
    queryKey: ["gmail-status"],
    queryFn: () => api.get<GmailStatus>("/gmail/status"),
    refetchInterval: (query) => (query.state.data?.sync?.state === "running" ? 2000 : false),
  });
}
