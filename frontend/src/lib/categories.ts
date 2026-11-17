import { useQuery } from "@tanstack/react-query";

import { api, type CategoryStatus } from "./api";

/** The AI category list and the worker's progress (refreshed every 30 s). */
export function useCategories(enabled = true) {
  return useQuery({
    queryKey: ["categories"],
    queryFn: () => api.get<CategoryStatus>("/categories"),
    refetchInterval: 30_000,
    enabled,
  });
}
