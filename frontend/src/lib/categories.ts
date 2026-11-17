import { useQuery } from "@tanstack/react-query";

import { api, type AiPause, type CategoryStatus } from "./api";
import { formatWhen } from "./utils";

/** The AI category list and the worker's progress (refreshed every 30 s). */
export function useCategories(enabled = true) {
  return useQuery({
    queryKey: ["categories"],
    queryFn: () => api.get<CategoryStatus>("/categories"),
    refetchInterval: 30_000,
    enabled,
  });
}

/** The next 07:00 in the browser's time zone, as an ISO moment. */
export function nextMorning(now = new Date()): string {
  const at = new Date(now);
  at.setHours(7, 0, 0, 0);
  if (at <= now) at.setDate(at.getDate() + 1);
  return at.toISOString();
}

export function browserZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}

/** One line on whether the worker gets emails now. */
export function pauseText(pause: AiPause): string {
  if (pause.paused === "paused") return "Paused until you resume.";
  if (pause.paused === "until" && pause.resumes_at)
    return `Paused until ${formatWhen(pause.resumes_at)}.`;
  if (pause.paused === "hours" && pause.resumes_at)
    return `Outside its hours: starts again ${formatWhen(pause.resumes_at)}.`;
  if (pause.hours_enabled)
    return `Running: inside its hours (${pause.hours_start} to ${pause.hours_end}).`;
  return "Running.";
}
