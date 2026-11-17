import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, Clock, LoaderCircle } from "lucide-react";
import { Link } from "react-router";
import { useEffect, useState } from "react";

import { ProgressBar, StopButton } from "@/components/job-list";
import { Button, Input } from "@/components/ui";
import { Dialog } from "@/components/ui/dialog";
import { api, ApiError, type ArchiveMode } from "@/lib/api";
import { queuedText } from "@/lib/jobs";
import {
  useActionJob,
  type ActionJob,
  type ActionPreview,
  type MailAction,
  type Selection,
} from "@/lib/mail";
import { ARCHIVE_MODE_LABEL } from "@/lib/rules";
import { cn, formatBytes, formatNumber } from "@/lib/utils";

/** The kinds of one-off action offered, in order (D-028). */
export type Kind = "trash" | "archive" | "label" | "tidy";
const KINDS: { id: Kind; label: string; hint: string }[] = [
  { id: "trash", label: "Move to Bin", hint: "Gmail keeps them 30 days, then deletes them." },
  { id: "archive", label: "Archive", hint: "Save them on your server, then bin, keep or label." },
  { id: "label", label: "Add a label", hint: "Created in Gmail if it doesn't exist." },
  { id: "tidy", label: "Mark read / out of Inbox", hint: "Keep them, quieter." },
];

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Try again.";
}

function JobProgress({ job }: { job: ActionJob }) {
  const handled = job.done + job.failed + job.skipped;
  if (job.status === "queued") {
    return (
      <div className="flex flex-col gap-2" role="status">
        <p className="flex items-center gap-2 text-sm">
          <Clock className="size-4 text-muted-foreground" />
          {queuedText(job.ahead)}
        </p>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-muted-foreground">
            You can close this; it starts when its turn comes. Reorder or cancel it under{" "}
            <Link to="/activity#jobs" className="text-primary underline-offset-4 hover:underline">
              Activity
            </Link>
            .
          </p>
          <StopButton job={job} label="Cancel" />
        </div>
      </div>
    );
  }
  if (job.status === "cancelled") {
    return (
      <p className="flex items-center gap-2 text-sm" role="status">
        <CircleCheck className="size-4 text-muted-foreground" />
        Cancelled before it started: nothing was changed.
      </p>
    );
  }
  if (job.status === "running") {
    return (
      <div className="flex flex-col gap-2" role="status">
        <p className="flex items-center gap-2 text-sm">
          <LoaderCircle className="size-4 animate-spin" />
          Working… {formatNumber(handled)} of {formatNumber(job.requested)}
        </p>
        <ProgressBar share={handled / Math.max(1, job.requested)} label="Progress" />
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-muted-foreground">
            You can close this; it carries on. Follow it in the header or under{" "}
            <Link to="/activity#jobs" className="text-primary underline-offset-4 hover:underline">
              Activity
            </Link>
            .
          </p>
          <StopButton job={job} />
        </div>
      </div>
    );
  }
  return (
    <p className="flex items-start gap-2 text-sm" role="status">
      <CircleCheck
        className={cn(
          "mt-0.5 size-4 shrink-0",
          job.status === "done" ? "text-success" : "text-warning",
        )}
      />
      <span>
        {job.status === "stopped" ? "Stopped" : "Done"}: {formatNumber(job.done)} emails (
        {formatBytes(job.bytes)}).
        {job.skipped > 0 &&
          ` ${formatNumber(job.skipped)} left alone (starred, or no longer there).`}
        {job.failed > 0 && ` ${formatNumber(job.failed)} failed; try again later.`}
        {job.error && <span className="block text-danger">{job.error}</span>}
      </span>
    </p>
  );
}

/** Pick an action for a selection, see how many it touches, confirm, watch it run. */
export function ActionDialog({
  selection,
  title,
  initial = "trash",
  onClose,
  onDone,
}: {
  selection: Selection | null;
  title: string;
  initial?: Kind;
  onClose: () => void;
  onDone?: () => void;
}) {
  const queryClient = useQueryClient();
  const [kind, setKind] = useState<Kind>(initial);
  const [mode, setMode] = useState<ArchiveMode>("bin");
  const [label, setLabel] = useState("");
  const [read, setRead] = useState(true);
  const [inbox, setInbox] = useState(true);
  const [jobId, setJobId] = useState<number | null>(null);
  const job = useActionJob(jobId);

  const preview = useQuery({
    queryKey: ["action-preview", selection],
    queryFn: () => api.post<ActionPreview>("/mail/actions/preview", selection),
    enabled: selection !== null,
    gcTime: 0,
  });
  const actions: MailAction[] =
    kind === "tidy"
      ? ([read && "mark_read", inbox && "remove_inbox"].filter(Boolean) as MailAction[])
      : [kind];
  const start = useMutation({
    mutationFn: () =>
      api.post<ActionJob>("/mail/actions", {
        selection,
        actions,
        archive_mode: mode,
        label_name: kind === "label" || (kind === "archive" && mode === "label") ? label : "",
        expected_count: preview.data!.count,
      }),
    onSuccess: (started) => {
      setJobId(started.id);
      void queryClient.invalidateQueries({ queryKey: ["jobs"] });
    },
  });

  useEffect(() => {
    if (job.data && job.data.status !== "running" && job.data.status !== "queued") {
      void queryClient.invalidateQueries();
      onDone?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data?.status]);

  const close = () => {
    setJobId(null);
    start.reset();
    onClose();
  };
  const needsLabel = kind === "label" || (kind === "archive" && mode === "label");
  const ready =
    preview.data &&
    preview.data.count > 0 &&
    actions.length > 0 &&
    (!needsLabel || label.trim().length > 0);

  return (
    <Dialog
      open={selection !== null}
      onClose={close}
      title={title}
      className="w-[min(32rem,calc(100vw-2rem))]"
    >
      {job.data ? (
        <>
          <JobProgress job={job.data} />
          <div className="flex justify-end">
            <Button onClick={close}>
              {job.data.status === "running" || job.data.status === "queued" ? "Close" : "Done"}
            </Button>
          </div>
        </>
      ) : (
        <>
          <div role="radiogroup" aria-label="What to do" className="grid gap-2 sm:grid-cols-2">
            {KINDS.map((k) => (
              <button
                key={k.id}
                type="button"
                role="radio"
                aria-checked={kind === k.id}
                onClick={() => setKind(k.id)}
                className={cn(
                  "rounded-lg border p-2.5 text-left text-sm transition",
                  kind === k.id
                    ? "border-primary bg-accent text-accent-foreground"
                    : "hover:bg-muted",
                )}
              >
                <span className="font-medium">{k.label}</span>
                <span className="block text-xs text-muted-foreground">{k.hint}</span>
              </button>
            ))}
          </div>
          {kind === "archive" && (
            <div className="flex flex-wrap gap-4" role="radiogroup" aria-label="Then, in Gmail">
              {(Object.keys(ARCHIVE_MODE_LABEL) as ArchiveMode[]).map((m) => (
                <label key={m} className="flex items-center gap-2 text-sm">
                  <input
                    type="radio"
                    name="action-mode"
                    className="size-4 accent-[var(--primary)]"
                    checked={mode === m}
                    onChange={() => setMode(m)}
                  />
                  {ARCHIVE_MODE_LABEL[m]}
                </label>
              ))}
            </div>
          )}
          {needsLabel && (
            <Input
              aria-label="Label name"
              placeholder="Label name"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
            />
          )}
          {kind === "tidy" && (
            <div className="flex flex-wrap gap-4">
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 accent-[var(--primary)]"
                  checked={read}
                  onChange={(e) => setRead(e.target.checked)}
                />
                Mark read
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 accent-[var(--primary)]"
                  checked={inbox}
                  onChange={(e) => setInbox(e.target.checked)}
                />
                Take out of the Inbox
              </label>
            </div>
          )}
          {preview.data ? (
            <p className="text-sm">
              <span className="font-semibold tabular-nums">{formatNumber(preview.data.count)}</span>{" "}
              emails, {formatBytes(preview.data.bytes)}.
              {preview.data.starred_kept > 0 && (
                <span className="text-muted-foreground">
                  {" "}
                  {formatNumber(preview.data.starred_kept)} starred are left alone.
                </span>
              )}
            </p>
          ) : preview.isError ? (
            <p className="text-sm text-danger">{errorText(preview.error)}</p>
          ) : (
            <LoaderCircle className="size-5 animate-spin text-muted-foreground" />
          )}
          {start.isError && (
            <p role="alert" className="text-sm text-danger">
              {errorText(start.error)}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={close}>
              Cancel
            </Button>
            <Button
              variant={kind === "trash" ? "danger" : "primary"}
              disabled={!ready || start.isPending}
              onClick={() => start.mutate()}
            >
              {start.isPending && <LoaderCircle className="animate-spin" />}
              {KINDS.find((k) => k.id === kind)!.label}:{" "}
              {preview.data ? formatNumber(preview.data.count) : ""}
            </Button>
          </div>
        </>
      )}
    </Dialog>
  );
}
