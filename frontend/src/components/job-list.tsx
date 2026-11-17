/* Background jobs (D-032): what is running, with progress and Stop; the queue (D-034) with
   its order, Cancel and Pause; and what ran recently. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  CircleAlert,
  CircleCheck,
  ArrowDown,
  ArrowUp,
  ChevronsUp,
  CircleStop,
  Clock,
  LoaderCircle,
  Pause,
  Play,
  X,
  RefreshCw,
  Trash2,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import { createElement } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { formatDuration, progressOf, remainingSeconds, useJobs, type JobItem } from "@/lib/jobs";
import { cn, formatBytes, formatDateTime, formatNumber } from "@/lib/utils";

const STATUS: Record<string, string> = {
  queued: "Queued",
  cancelled: "Cancelled",
  running: "Running",
  done: "Done",
  partial: "Partly done",
  stopped: "Stopped",
  needs_approval: "Waiting for your approval",
  error: "Failed",
};

function iconOf(job: JobItem): LucideIcon {
  if (job.kind === "sync") return RefreshCw;
  if (job.kind === "rule") return Workflow;
  if (job.kind === "archive" || job.title.startsWith("Archive")) return Archive;
  if (job.title.startsWith("Move to Bin")) return Trash2;
  return Workflow;
}

/** "Moved to Bin" etc.: what the done count means for this job. */
function doneWord(job: JobItem): string {
  if (job.kind === "sync") return "synced";
  if (job.title.startsWith("Move to Bin")) return "moved to the Bin";
  if (job.title.startsWith("Archive")) return "archived";
  return "done";
}

export function ProgressBar({ share, label }: { share: number | null; label: string }) {
  return (
    <div
      className="h-2 overflow-hidden rounded-full bg-muted"
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={share === null ? undefined : Math.round(share * 100)}
    >
      <div
        className={cn(
          "h-full rounded-full bg-primary transition-all",
          share === null && "w-1/3 animate-pulse",
        )}
        style={share === null ? undefined : { width: `${Math.max(2, share * 100)}%` }}
      />
    </div>
  );
}

export function StopButton({
  job,
  label = "Stop",
}: {
  job: Pick<JobItem, "id" | "stop_requested">;
  label?: string;
}) {
  const queryClient = useQueryClient();
  const stop = useMutation({
    mutationFn: () => api.post(`/mail/jobs/${job.id}/stop`),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
      void queryClient.invalidateQueries({ queryKey: ["action-job", job.id] });
    },
  });
  if (job.stop_requested || stop.isSuccess)
    return <span className="text-xs text-muted-foreground">Stopping after this batch…</span>;
  return (
    <span className="flex items-center gap-2">
      <Button variant="secondary" size="sm" onClick={() => stop.mutate()} disabled={stop.isPending}>
        <CircleStop />
        {label}
      </Button>
      {stop.isError && (
        <span className="text-xs text-danger" role="alert">
          {stop.error instanceof ApiError ? stop.error.message : "Couldn't stop it."}
        </span>
      )}
    </span>
  );
}

function QueueButtons({ job, last }: { job: JobItem; last: boolean }) {
  const queryClient = useQueryClient();
  const act = useMutation({
    mutationFn: (what: "up" | "down" | "top" | "cancel") =>
      what === "cancel"
        ? api.post(`/queue/${job.queue_id}/cancel`)
        : api.post(`/queue/${job.queue_id}/move`, { to: what }),
    onSettled: () => void queryClient.invalidateQueries(),
  });
  const first = job.place === 1;
  return (
    <span className="flex flex-wrap items-center gap-1">
      <Button
        variant="ghost"
        size="sm"
        aria-label={`Move “${job.title}” to the front`}
        title="To the front"
        disabled={first || act.isPending}
        onClick={() => act.mutate("top")}
      >
        <ChevronsUp />
      </Button>
      <Button
        variant="ghost"
        size="sm"
        aria-label={`Move “${job.title}” up`}
        title="Up"
        disabled={first || act.isPending}
        onClick={() => act.mutate("up")}
      >
        <ArrowUp />
      </Button>
      <Button
        variant="ghost"
        size="sm"
        aria-label={`Move “${job.title}” down`}
        title="Down"
        disabled={last || act.isPending}
        onClick={() => act.mutate("down")}
      >
        <ArrowDown />
      </Button>
      <Button
        variant="secondary"
        size="sm"
        disabled={act.isPending}
        onClick={() => act.mutate("cancel")}
      >
        <X />
        Cancel
      </Button>
      {act.isError && (
        <span className="text-xs text-danger" role="alert">
          {act.error instanceof ApiError ? act.error.message : "Couldn't change the queue."}
        </span>
      )}
    </span>
  );
}

function QueuedRow({ job, last, paused }: { job: JobItem; last: boolean; paused: boolean }) {
  return (
    <li
      className="flex items-start gap-3 bg-muted/30 px-5 py-3"
      data-testid={`queued-${job.queue_id}`}
    >
      <span className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-lg bg-muted text-muted-foreground">
        <Clock className="size-3.5" />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3">
          <p className="text-sm font-medium">
            {job.title}
            {job.detail && (
              <span className="font-normal text-muted-foreground"> · {job.detail}</span>
            )}
          </p>
          <span className="text-xs text-muted-foreground tabular-nums">
            {paused ? "Queued (paused)" : `Queued · #${job.place}`}
          </span>
        </div>
        <p className="text-xs text-muted-foreground">
          {job.ahead ? `${job.ahead} ahead of it` : "Next"} · added {formatDateTime(job.started_at)}
        </p>
        <QueueButtons job={job} last={last} />
      </div>
    </li>
  );
}

function QueueBar({ paused, queued }: { paused: boolean; queued: number }) {
  const queryClient = useQueryClient();
  const toggle = useMutation({
    mutationFn: () => api.post(paused ? "/queue/resume" : "/queue/pause"),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["jobs"] }),
  });
  return (
    <div
      className={cn(
        "flex flex-wrap items-center justify-between gap-2 px-5 py-2.5 text-sm",
        paused && "bg-warning/10",
      )}
    >
      <span className={paused ? "text-warning" : "text-muted-foreground"}>
        {paused
          ? `The queue is paused: nothing new starts${queued ? ` (${queued} waiting)` : ""}.`
          : queued
            ? `${queued} waiting in the queue, one runs at a time.`
            : "The queue is empty. New tasks start straight away, one at a time."}
      </span>
      <Button
        variant="secondary"
        size="sm"
        disabled={toggle.isPending}
        onClick={() => toggle.mutate()}
      >
        {paused ? <Play /> : <Pause />}
        {paused ? "Resume the queue" : "Pause the queue"}
      </Button>
    </div>
  );
}

function JobRow({ job }: { job: JobItem }) {
  const running = job.status === "running";
  const share = progressOf(job);
  const left = running ? remainingSeconds(job) : null;
  const bad = job.status === "error";
  return (
    <li className="flex items-start gap-3 px-5 py-3" data-testid={`job-${job.kind}-${job.id}`}>
      <span
        className={cn(
          "mt-0.5 grid size-7 shrink-0 place-items-center rounded-lg",
          bad ? "bg-danger/15 text-danger" : "bg-accent text-accent-foreground",
        )}
      >
        {running ? (
          <LoaderCircle className="size-3.5 animate-spin" />
        ) : (
          createElement(iconOf(job), { className: "size-3.5" })
        )}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <div className="flex flex-wrap items-baseline justify-between gap-x-3">
          <p className="text-sm font-medium">
            {job.title}
            {job.detail && (
              <span className="font-normal text-muted-foreground"> · {job.detail}</span>
            )}
          </p>
          <span
            className={cn(
              "flex items-center gap-1 text-xs",
              bad
                ? "text-danger"
                : job.status === "done"
                  ? "text-success"
                  : "text-muted-foreground",
              (job.status === "partial" || job.status === "stopped") && "text-warning",
            )}
          >
            {!running &&
              (bad ? <CircleAlert className="size-3.5" /> : <CircleCheck className="size-3.5" />)}
            {STATUS[job.status] ?? job.status}
          </span>
        </div>
        {running && (
          <ProgressBar
            share={share}
            label={`${job.title}: ${share === null ? "working" : `${Math.round(share * 100)}%`}`}
          />
        )}
        <p className="text-xs text-muted-foreground tabular-nums">
          {formatNumber(job.done)}
          {job.total !== null && ` of ${formatNumber(job.total)}`} {doneWord(job)}
          {job.bytes > 0 && ` · ${formatBytes(job.bytes)}${job.frees_space ? " freed" : ""}`}
          {job.skipped > 0 && ` · ${formatNumber(job.skipped)} left alone`}
          {job.failed > 0 && ` · ${formatNumber(job.failed)} failed`}
          {left !== null && ` · ${formatDuration(left)} left`}
          {" · "}
          {running
            ? `started ${formatDateTime(job.started_at)}`
            : formatDateTime(job.finished_at ?? job.started_at)}
        </p>
        {job.error && <p className="text-xs text-danger">{job.error}</p>}
        {running && job.can_stop && (
          <div>
            <StopButton job={job} />
          </div>
        )}
      </div>
    </li>
  );
}

/** The jobs list: running ones first, then the queue in order, then the latest. */
export function JobList({ limit = 20 }: { limit?: number }) {
  const jobs = useJobs(limit);
  if (jobs.isPending)
    return <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />;
  if (jobs.isError) return <p className="p-5 text-sm text-danger">Couldn't load the jobs.</p>;
  const { jobs: items, queue_paused: paused, queued } = jobs.data;
  return (
    <div className="divide-y">
      <QueueBar paused={paused} queued={queued} />
      {items.length === 0 ? (
        <p className="p-5 text-sm text-muted-foreground">No background jobs yet.</p>
      ) : (
        <ul className="divide-y" aria-label="Background jobs">
          {items.map((job) =>
            job.status === "queued" ? (
              <QueuedRow
                key={`q-${job.queue_id}`}
                job={job}
                last={job.place === queued}
                paused={paused}
              />
            ) : (
              <JobRow key={`${job.kind}-${job.id}`} job={job} />
            ),
          )}
        </ul>
      )}
    </div>
  );
}

/** In the header on every page while a job runs: what it is and how far along, a link to it. */
export function JobsIndicator() {
  const jobs = useJobs();
  const running = jobs.data?.jobs.filter((j) => j.status === "running") ?? [];
  const first = running[0];
  const queued = jobs.data?.queued ?? 0;
  if (!first) {
    if (!queued) return null;
    const paused = jobs.data?.queue_paused;
    return (
      <Link
        to="/activity#jobs"
        className="flex min-w-0 items-center gap-2 rounded-full border bg-card px-3 py-1 text-xs transition hover:bg-muted"
        aria-label={`${queued} queued${paused ? ", the queue is paused" : ""}. Open the jobs`}
      >
        {paused ? (
          <Pause className="size-3.5 shrink-0 text-warning" />
        ) : (
          <Clock className="size-3.5 shrink-0 text-muted-foreground" />
        )}
        <span className="whitespace-nowrap">
          {queued} queued{paused ? " · paused" : ""}
        </span>
      </Link>
    );
  }
  const share = progressOf(first);
  return (
    <Link
      to="/activity#jobs"
      className="flex min-w-0 items-center gap-2 rounded-full border bg-card px-3 py-1 text-xs transition hover:bg-muted"
      aria-label={`${first.title} running${share === null ? "" : `, ${Math.round(share * 100)}%`}. Open the jobs`}
    >
      <LoaderCircle className="size-3.5 shrink-0 animate-spin text-primary" />
      <span className="truncate">{first.title}</span>
      {share !== null && (
        <span className="hidden whitespace-nowrap text-muted-foreground tabular-nums sm:inline">
          {formatNumber(first.done + first.skipped + first.failed)} /{" "}
          {formatNumber(first.total ?? 0)}
        </span>
      )}
      {queued > 0 && (
        <span className="hidden whitespace-nowrap text-muted-foreground sm:inline">
          +{queued} queued
        </span>
      )}
    </Link>
  );
}
