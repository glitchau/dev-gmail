/* Pausing the AI categories (D-036): for a while, until resumed, or outside set hours. The
   worker on the PC keeps asking; the server just gives it nothing while paused. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LoaderCircle, Pause, Play } from "lucide-react";
import { useState } from "react";

import { Button, Input } from "@/components/ui";
import { api, ApiError, type AiPause, type CategoryStatus } from "@/lib/api";
import { browserZone, nextMorning, pauseText } from "@/lib/categories";

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Try again.";
}

export function AiPauseControls({ pause }: { pause: AiPause }) {
  const queryClient = useQueryClient();
  const [start, setStart] = useState(pause.hours_start);
  const [end, setEnd] = useState(pause.hours_end);
  const done = (status: CategoryStatus) => queryClient.setQueryData(["categories"], status);

  const pauseFor = useMutation({
    mutationFn: (body: { until: string } | { indefinitely: true }) =>
      api.post<CategoryStatus>("/categories/pause", body),
    onSuccess: done,
  });
  const resume = useMutation({
    mutationFn: () => api.post<CategoryStatus>("/categories/resume"),
    onSuccess: done,
  });
  const hours = useMutation({
    mutationFn: (enabled: boolean) =>
      api.put<CategoryStatus>("/categories/hours", { enabled, start, end, tz: browserZone() }),
    onSuccess: done,
  });
  const busy = pauseFor.isPending || resume.isPending || hours.isPending;
  const error = pauseFor.error ?? resume.error ?? hours.error;
  const manuallyPaused = pause.paused === "paused" || pause.paused === "until";
  const zoneNote =
    pause.hours_enabled && pause.hours_tz !== browserZone() ? ` (${pause.hours_tz} time)` : "";

  return (
    <div className="flex flex-col gap-3 rounded-lg border p-4" aria-label="Pause">
      <p className="text-sm font-medium">
        {pause.paused ? (
          <Pause className="mr-1.5 inline size-4 text-warning" />
        ) : (
          <Play className="mr-1.5 inline size-4 text-success" />
        )}
        {pauseText(pause)}
      </p>
      <div className="flex flex-wrap gap-2">
        {manuallyPaused ? (
          <Button size="sm" onClick={() => resume.mutate()} disabled={busy}>
            {resume.isPending ? <LoaderCircle className="animate-spin" /> : <Play />}
            Resume
          </Button>
        ) : null}
        <Button
          variant="secondary"
          size="sm"
          disabled={busy}
          onClick={() => pauseFor.mutate({ until: new Date(Date.now() + 3_600_000).toISOString() })}
        >
          Pause 1 hour
        </Button>
        <Button
          variant="secondary"
          size="sm"
          disabled={busy}
          onClick={() => pauseFor.mutate({ until: nextMorning() })}
        >
          Pause until 7:00
        </Button>
        <Button
          variant="secondary"
          size="sm"
          disabled={busy || pause.paused === "paused"}
          onClick={() => pauseFor.mutate({ indefinitely: true })}
        >
          Pause until I resume
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            className="size-4 accent-[var(--primary)]"
            checked={pause.hours_enabled}
            disabled={busy}
            onChange={(e) => hours.mutate(e.target.checked)}
          />
          Only run between
        </label>
        <Input
          type="time"
          aria-label="From"
          className="h-8 w-36"
          value={start}
          onChange={(e) => setStart(e.target.value)}
        />
        and
        <Input
          type="time"
          aria-label="Until"
          className="h-8 w-36"
          value={end}
          onChange={(e) => setEnd(e.target.value)}
        />
        {zoneNote && <span className="text-muted-foreground">{zoneNote}</span>}
        {(start !== pause.hours_start || end !== pause.hours_end) && (
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => hours.mutate(true)}>
            Save hours
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        For example 22:00 to 07:00 keeps your PC&apos;s GPU free during the day. A pause comes on
        top of the hours.
      </p>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {errorText(error)}
        </p>
      )}
    </div>
  );
}
