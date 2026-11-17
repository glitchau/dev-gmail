/* Background jobs (D-032): what is running, with progress and Stop, and what ran recently. */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  CircleAlert,
  CircleCheck,
  CircleStop,
  LoaderCircle,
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

export function StopButton({ job }: { job: Pick<JobItem, "id" | "stop_requested"> }) {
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
        Stop
      </Button>
      {stop.isError && (
        <span className="text-xs text-danger" role="alert">
          {stop.error instanceof ApiError ? stop.error.message : "Couldn't stop it."}
        </span>
      )}
    </span>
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

/** The jobs list: running ones first, then the latest. */
export function JobList({ limit = 20 }: { limit?: number }) {
  const jobs = useJobs(limit);
  if (jobs.isPending)
    return <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />;
  if (jobs.isError) return <p className="p-5 text-sm text-danger">Couldn't load the jobs.</p>;
  if (jobs.data.jobs.length === 0)
    return <p className="p-5 text-sm text-muted-foreground">No background jobs yet.</p>;
  return (
    <ul className="divide-y" aria-label="Background jobs">
      {jobs.data.jobs.map((job) => (
        <JobRow key={`${job.kind}-${job.id}`} job={job} />
      ))}
    </ul>
  );
}

/** In the header on every page while a job runs: what it is and how far along, a link to it. */
export function JobsIndicator() {
  const jobs = useJobs();
  const running = jobs.data?.jobs.filter((j) => j.status === "running") ?? [];
  const first = running[0];
  if (!first) return null;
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
      {running.length > 1 && <span className="text-muted-foreground">+{running.length - 1}</span>}
    </Link>
  );
}
