import { useQuery } from "@tanstack/react-query";
import {
  Archive,
  ChevronLeft,
  ChevronRight,
  Download,
  LoaderCircle,
  Paperclip,
  Plus,
  Search,
} from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { selectClass } from "@/components/condition-fields";
import { SavedViews } from "@/components/saved-views";
import {
  Badge,
  Button,
  Card,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
} from "@/components/ui";
import { api, type ArchivedPage, type ArchiveJob, type ArchiveSummary } from "@/lib/api";
import { filterParams, GMAIL_ACTION_LABEL, NO_FILTERS, type ArchiveFilters } from "@/lib/archive";
import { formatBytes, formatDate, formatDateTime, formatNumber } from "@/lib/utils";

function Stats({ summary }: { summary: ArchiveSummary | undefined }) {
  const low = summary ? summary.disk_free < summary.min_free * 2 : false;
  const items = [
    { label: "Archived emails", value: summary ? formatNumber(summary.messages) : "…" },
    { label: "Space on the server", value: summary ? formatBytes(summary.bytes) : "…" },
    { label: "Attachments", value: summary ? formatNumber(summary.attachments) : "…" },
    {
      label: "Disk free",
      value: summary ? formatBytes(summary.disk_free) : "…",
      warn: low,
    },
  ];
  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
      {items.map((item) => (
        <Card key={item.label} className="p-4">
          <p className="text-xs text-muted-foreground">{item.label}</p>
          <p
            className={`mt-1 text-xl font-semibold tabular-nums ${item.warn ? "text-warning" : ""}`}
          >
            {item.value}
          </p>
        </Card>
      ))}
    </div>
  );
}

const JOB_STATUS: Record<ArchiveJob["status"], string> = {
  queued: "Queued",
  cancelled: "Cancelled",
  running: "Running",
  done: "Done",
  partial: "Partly done",
  error: "Failed",
};

function RecentJobs() {
  const jobs = useQuery({
    queryKey: ["archive-jobs"],
    queryFn: () => api.get<ArchiveJob[]>("/archive/jobs?limit=5"),
    refetchInterval: (query) =>
      query.state.data?.some((j) => j.status === "running") ? 2000 : false,
  });
  if (!jobs.data?.length) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Recent archiving</CardTitle>
        <CardDescription>
          Picked by hand. Rules&apos; runs are on each rule and in Activity.
        </CardDescription>
      </CardHeader>
      <ul className="divide-y border-t text-sm">
        {jobs.data.map((job) => (
          <li key={job.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-2.5">
            <span className="tabular-nums text-muted-foreground">
              {formatDateTime(job.started_at)}
            </span>
            <Badge
              tone={
                job.status === "done" ? "success" : job.status === "running" ? "accent" : "warning"
              }
            >
              {job.status === "running" && <LoaderCircle className="size-3 animate-spin" />}
              {JOB_STATUS[job.status]}
            </Badge>
            <span>
              {formatNumber(job.done)} of {formatNumber(job.requested)} archived
              {job.failed > 0 && `, ${job.failed} failed`}
              {job.skipped > 0 && `, ${job.skipped} no longer in Gmail`}
            </span>
            {job.error && <span className="text-danger">{job.error}</span>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Filters({
  value,
  onChange,
  labels,
}: {
  value: ArchiveFilters;
  onChange: (f: ArchiveFilters) => void;
  labels: string[];
}) {
  const set = <K extends keyof ArchiveFilters>(key: K, v: ArchiveFilters[K]) =>
    onChange({ ...value, [key]: v });
  return (
    <div className="flex flex-wrap items-end gap-3 p-4">
      <div className="relative w-full max-w-xs">
        <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          aria-label="Search sender and subject"
          data-shortcut="search"
          placeholder="Search sender and subject"
          className="pl-9"
          value={value.q}
          onChange={(e) => set("q", e.target.value)}
        />
      </div>
      <select
        aria-label="Label"
        className={`${selectClass} w-auto`}
        value={value.label}
        onChange={(e) => set("label", e.target.value)}
      >
        <option value="">Any label</option>
        {labels.map((l) => (
          <option key={l} value={l}>
            {l}
          </option>
        ))}
      </select>
      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        From
        <Input
          type="date"
          aria-label="Received from"
          className="w-auto"
          value={value.from}
          onChange={(e) => set("from", e.target.value)}
        />
      </label>
      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        To
        <Input
          type="date"
          aria-label="Received to"
          className="w-auto"
          value={value.to}
          onChange={(e) => set("to", e.target.value)}
        />
      </label>
      <select
        aria-label="Attachments"
        className={`${selectClass} w-auto`}
        value={value.attachments}
        onChange={(e) => set("attachments", e.target.value as ArchiveFilters["attachments"])}
      >
        <option value="">With or without attachments</option>
        <option value="yes">With attachments</option>
        <option value="no">Without attachments</option>
      </select>
    </div>
  );
}

export function ArchivePage() {
  const navigate = useNavigate();
  const [filters, setFilters] = useState<ArchiveFilters>(NO_FILTERS);
  const [page, setPage] = useState(1);
  const params = filterParams(filters);
  const summary = useQuery({
    queryKey: ["archive", "summary"],
    queryFn: () => api.get<ArchiveSummary>("/archive/summary"),
  });
  const labels = useQuery({
    queryKey: ["archive", "labels"],
    queryFn: () => api.get<string[]>("/archive/labels"),
  });
  const rows = useQuery({
    queryKey: ["archive", "messages", params.toString(), page],
    queryFn: () => api.get<ArchivedPage>(`/archive/messages?${params}&page=${page}`),
    placeholderData: (previous) => previous,
  });
  const data = rows.data;
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">Archive</h2>
          <p className="text-sm text-muted-foreground">
            Emails saved on your server as their original .eml, checked before Gmail was touched.
          </p>
        </div>
        <Link
          to="/archive/new"
          className="inline-flex h-10 items-center gap-2 rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground shadow-sm hover:brightness-110"
        >
          <Plus className="size-4" />
          Archive emails
        </Link>
      </div>
      <Stats summary={summary.data} />
      <RecentJobs />
      <Card>
        <Filters
          value={filters}
          onChange={(f) => {
            setFilters(f);
            setPage(1);
          }}
          labels={labels.data ?? []}
        />
        <div className="px-4 pb-3">
          <SavedViews
            kind="archive"
            current={filters}
            onOpen={(params) => {
              setFilters({ ...NO_FILTERS, ...params } as ArchiveFilters);
              setPage(1);
            }}
          />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t px-5 py-3 text-sm">
          <span className="text-muted-foreground">
            {data ? `${formatNumber(data.total)} emails` : "…"}
          </span>
          {data && data.total > 0 && (
            <a
              href={`/api/archive/export?${params}`}
              download
              className="inline-flex h-8 items-center gap-2 rounded-lg border bg-card px-3 text-sm hover:bg-muted"
            >
              <Download className="size-4" />
              Download these as a zip
            </a>
          )}
        </div>
        {!data ? (
          <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />
        ) : data.total === 0 ? (
          <div className="flex flex-col items-center gap-3 border-t px-6 py-12 text-center">
            <span className="grid size-12 place-items-center rounded-2xl bg-accent text-accent-foreground">
              <Archive className="size-6" />
            </span>
            <p className="max-w-md text-sm text-muted-foreground">
              {summary.data?.messages
                ? "Nothing matches these filters."
                : "Nothing archived yet. Pick emails with Archive emails, or give a rule the Archive action."}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto border-t">
            <table className="w-full min-w-[44rem] text-sm">
              <thead className="text-left text-xs text-muted-foreground">
                <tr className="border-b">
                  <th className="px-5 py-2 font-medium">Email</th>
                  <th className="px-3 py-2 font-medium">From</th>
                  <th className="px-3 py-2 font-medium">Date</th>
                  <th className="px-3 py-2 font-medium">In Gmail</th>
                  <th className="px-5 py-2 text-right font-medium">Size</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((row) => (
                  <tr
                    key={row.id}
                    data-row
                    tabIndex={-1}
                    className="cursor-pointer border-b last:border-0 outline-none hover:bg-muted/40 focus:bg-accent"
                    onClick={() => navigate(`/archive/${row.id}`)}
                  >
                    <td className="max-w-96 px-5 py-2.5">
                      <Link
                        to={`/archive/${row.id}`}
                        className="flex items-center gap-2 hover:underline"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {row.has_attachments && (
                          <Paperclip
                            className="size-3.5 shrink-0 text-muted-foreground"
                            aria-label="Has attachments"
                          />
                        )}
                        <span className="truncate">{row.subject || "(no subject)"}</span>
                      </Link>
                    </td>
                    <td className="max-w-56 truncate px-3 py-2.5 text-muted-foreground">
                      {row.from_name || row.from_email}
                    </td>
                    <td className="px-3 py-2.5 tabular-nums">{formatDate(row.received_at)}</td>
                    <td className="px-3 py-2.5 text-xs text-muted-foreground">
                      {row.restored_at ? "Put back" : GMAIL_ACTION_LABEL[row.gmail_action]}
                    </td>
                    <td className="px-5 py-2.5 text-right tabular-nums">
                      {formatBytes(row.size_bytes)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && pages > 1 && (
          <div className="flex items-center justify-end gap-2 border-t px-5 py-3 text-sm">
            <Button
              variant="ghost"
              size="sm"
              disabled={page <= 1}
              onClick={() => setPage((p) => p - 1)}
              aria-label="Previous page"
            >
              <ChevronLeft />
            </Button>
            <span className="tabular-nums">
              Page {page} of {pages}
            </span>
            <Button
              variant="ghost"
              size="sm"
              disabled={page >= pages}
              onClick={() => setPage((p) => p + 1)}
              aria-label="Next page"
            >
              <ChevronRight />
            </Button>
          </div>
        )}
      </Card>
    </div>
  );
}
