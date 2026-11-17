import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArrowLeft,
  CircleCheck,
  Clock,
  LoaderCircle,
  Paperclip,
  Search,
  Star,
} from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";

import { ConditionFields, Field, type ConditionValue } from "@/components/condition-fields";
import { NeedsGmail } from "@/components/needs-gmail";
import { SavedViews } from "@/components/saved-views";
import {
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
} from "@/components/ui";
import { api, ApiError, type ArchiveJob, type ArchiveMode, type ArchiveSearch } from "@/lib/api";
import { GMAIL_ACTION_LABEL, useArchiveJob } from "@/lib/archive";
import { queuedText } from "@/lib/jobs";
import { ARCHIVE_MODE_LABEL, emptyDefinition } from "@/lib/rules";
import { formatBytes, formatDate, formatNumber } from "@/lib/utils";

const MODE_HINT: Record<ArchiveMode, string> = {
  bin: "Gmail keeps it 30 days, then deletes it. Starred emails stay in Gmail.",
  keep: "Gmail is not changed.",
  label: "The label is created in Gmail if it doesn't exist.",
};

function errorText(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Try again.";
}

function BuildSearch({ onUse }: { onUse: (query: string) => void }) {
  const initial = emptyDefinition();
  const [value, setValue] = useState<ConditionValue>({
    conditions: initial.conditions,
    extra_query: "",
  });
  const build = useMutation({
    mutationFn: () =>
      api.post<{ query: string | null; error: string | null }>("/archive/query", value),
    onSuccess: (answer) => {
      if (answer.query) onUse(answer.query);
    },
  });
  return (
    <details className="rounded-lg border p-4">
      <summary className="cursor-pointer text-sm font-medium text-muted-foreground hover:text-foreground">
        Build the search from conditions
      </summary>
      <div className="mt-4 grid gap-4 md:grid-cols-2">
        <ConditionFields value={value} onChange={setValue} idPrefix="pick-" />
        <div className="flex flex-wrap items-center gap-3 md:col-span-2">
          <Button variant="secondary" onClick={() => build.mutate()} disabled={build.isPending}>
            Use these conditions
          </Button>
          {build.data?.error && <p className="text-sm text-warning">{build.data.error}</p>}
        </div>
      </div>
    </details>
  );
}

function Progress({ job }: { job: ArchiveJob }) {
  const handled = job.done + job.failed + job.skipped;
  const share = job.requested ? Math.min(1, handled / job.requested) : 0;
  if (job.status === "queued") {
    return (
      <p className="flex items-center gap-2 text-sm" role="status">
        <Clock className="size-4 text-muted-foreground" />
        {queuedText(job.ahead)} You can leave this page; Activity shows the queue.
      </p>
    );
  }
  if (job.status === "cancelled") {
    return (
      <p className="text-sm" role="status">
        Cancelled before it started: nothing was archived.
      </p>
    );
  }
  if (job.status === "running") {
    return (
      <div className="flex flex-col gap-2" role="status">
        <p className="flex items-center gap-2 text-sm">
          <LoaderCircle className="size-4 animate-spin" />
          Archiving… {formatNumber(job.done)} of {formatNumber(job.requested)} saved
        </p>
        <div className="h-2 overflow-hidden rounded-full bg-muted">
          <div className="h-full bg-primary transition-all" style={{ width: `${share * 100}%` }} />
        </div>
        <p className="text-xs text-muted-foreground">
          You can leave this page; it carries on, and the Archive page shows how it went.
        </p>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-2" role="status">
      <p className="flex items-center gap-2 text-sm">
        <CircleCheck
          className={job.status === "done" ? "size-4 text-success" : "size-4 text-warning"}
        />
        {formatNumber(job.done)} emails archived ({formatBytes(job.bytes)})
        {job.mode === "bin" && ", then moved to the Bin"}
        {job.mode === "label" && `, then labelled "${job.label_name}"`}.
        {job.skipped > 0 && ` ${job.skipped} were no longer in Gmail.`}
      </p>
      {job.error && <p className="text-sm text-danger">{job.error}</p>}
      {job.failures.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-danger">{job.failed} failed</summary>
          <ul className="mt-2 list-disc pl-5 text-muted-foreground">
            {job.failures.map((f) => (
              <li key={f.gmail_id}>{f.error}</li>
            ))}
          </ul>
        </details>
      )}
      <Link to="/archive" className="text-sm text-primary underline-offset-4 hover:underline">
        See the archive
      </Link>
    </div>
  );
}

export function ArchiveNewPage() {
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const [query, setQuery] = useState(params.get("q") ?? "");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [mode, setMode] = useState<ArchiveMode>("bin");
  const [labelName, setLabelName] = useState("Archived");
  const [jobId, setJobId] = useState<number | null>(null);
  const job = useArchiveJob(jobId);

  const search = useMutation({
    mutationFn: (body: { query?: string; ids?: string[] }) =>
      api.post<ArchiveSearch>("/archive/search", body),
    onSuccess: (found) => {
      setSelected(new Set(found.items.filter((i) => !i.archived).map((i) => i.gmail_id)));
      setJobId(null);
    },
  });
  const start = useMutation({
    mutationFn: () =>
      api.post<ArchiveJob>("/archive/jobs", {
        ids: found!.items.filter((i) => selected.has(i.gmail_id)).map((i) => i.gmail_id),
        mode,
        label_name: mode === "label" ? labelName : "",
        query: found!.query,
      }),
    onSuccess: (started) => setJobId(started.id),
  });

  useEffect(() => {
    if (job.data && job.data.status !== "running" && job.data.status !== "queued")
      void queryClient.invalidateQueries();
  }, [job.data, queryClient]);

  useEffect(() => {
    const ids = params.get("ids");
    if (ids) search.mutate({ ids: ids.split(",").filter(Boolean) });
    else if (params.get("q")) search.mutate({ query: params.get("q")! });
    // Only when the page opens with a search in its address.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const found = search.data;
  const items = found?.items ?? [];
  const selectedBytes = items
    .filter((i) => selected.has(i.gmail_id))
    .reduce((sum, i) => sum + i.size_bytes, 0);
  const allSelected = items.length > 0 && items.every((i) => selected.has(i.gmail_id));
  const toggle = (id: string) =>
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (query.trim()) search.mutate({ query });
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Link
          to="/archive"
          className="mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-4" /> Archive
        </Link>
        <h2 className="text-2xl font-semibold tracking-tight">Archive emails</h2>
        <p className="text-sm text-muted-foreground">
          Find them with a Gmail search, tick the ones to keep on your server, then choose what
          happens to the Gmail copy. Up to {formatNumber(500)} at a time.
        </p>
      </div>
      <NeedsGmail>
        <Card>
          <CardContent className="flex flex-col gap-4 pt-5">
            <form onSubmit={submit} className="flex flex-wrap gap-2">
              <div className="relative min-w-64 flex-1">
                <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input
                  aria-label="Gmail search"
                  data-shortcut="search"
                  placeholder="from:shop.example older_than:1y has:attachment"
                  className="pl-9 font-mono"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </div>
              <Button type="submit" disabled={search.isPending || !query.trim()}>
                {search.isPending ? <LoaderCircle className="animate-spin" /> : <Search />}
                Search Gmail
              </Button>
            </form>
            <SavedViews
              kind="search"
              current={{ query }}
              onOpen={(params) => {
                const saved = params.query ?? "";
                setQuery(saved);
                if (saved) search.mutate({ query: saved });
              }}
            />
            <BuildSearch
              onUse={(q) => {
                setQuery(q);
                search.mutate({ query: q });
              }}
            />
            {search.isError && (
              <p role="alert" className="text-sm text-danger">
                {errorText(search.error)}
              </p>
            )}
          </CardContent>
        </Card>

        {found && (
          <Card>
            <CardHeader>
              <CardTitle>
                {formatNumber(found.total)}
                {found.more && "+"} {found.total === 1 ? "email matches" : "emails match"}
              </CardTitle>
              <CardDescription>
                {found.total > items.length
                  ? `The newest ${formatNumber(items.length)} are below. Archive them, then search again for the rest, or make a rule with the Archive action.`
                  : "Spam and Bin are never included."}
              </CardDescription>
            </CardHeader>
            {items.length > 0 && (
              <div className="max-h-[28rem] overflow-auto border-t">
                <table className="w-full min-w-[40rem] text-sm">
                  <thead className="sticky top-0 bg-card text-left text-xs text-muted-foreground">
                    <tr className="border-b">
                      <th className="w-10 px-5 py-2">
                        <input
                          type="checkbox"
                          aria-label="Select all"
                          className="size-4 accent-[var(--primary)]"
                          checked={allSelected}
                          onChange={() =>
                            setSelected(
                              allSelected ? new Set() : new Set(items.map((i) => i.gmail_id)),
                            )
                          }
                        />
                      </th>
                      <th className="px-3 py-2 font-medium">Email</th>
                      <th className="px-3 py-2 font-medium">From</th>
                      <th className="px-3 py-2 font-medium">Date</th>
                      <th className="px-5 py-2 text-right font-medium">Size</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item) => (
                      <tr key={item.gmail_id} className="border-b last:border-0 hover:bg-muted/40">
                        <td className="px-5 py-2">
                          <input
                            type="checkbox"
                            aria-label={`Select ${item.subject || "(no subject)"}`}
                            className="size-4 accent-[var(--primary)]"
                            checked={selected.has(item.gmail_id)}
                            onChange={() => toggle(item.gmail_id)}
                          />
                        </td>
                        <td className="max-w-80 px-3 py-2">
                          <div className="flex items-center gap-2">
                            {item.is_starred && (
                              <Star
                                className="size-3.5 shrink-0 text-warning"
                                aria-label="Starred"
                              />
                            )}
                            {item.has_attachments && (
                              <Paperclip
                                className="size-3.5 shrink-0 text-muted-foreground"
                                aria-label="Has attachments"
                              />
                            )}
                            <span className="truncate">{item.subject || "(no subject)"}</span>
                            {item.archived && (
                              <Badge tone="success" className="shrink-0">
                                Archived
                                {item.gmail_action && ` · ${GMAIL_ACTION_LABEL[item.gmail_action]}`}
                              </Badge>
                            )}
                          </div>
                        </td>
                        <td className="max-w-48 truncate px-3 py-2 text-muted-foreground">
                          {item.from_name || item.from_email}
                        </td>
                        <td className="px-3 py-2 tabular-nums">{formatDate(item.received_at)}</td>
                        <td className="px-5 py-2 text-right tabular-nums">
                          {formatBytes(item.size_bytes)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {items.length > 0 && (
              <CardContent className="flex flex-col gap-4 border-t pt-5">
                <div role="radiogroup" aria-label="Then, in Gmail" className="flex flex-col gap-2">
                  <p className="text-sm font-medium">Once each saved copy is checked, in Gmail:</p>
                  {(Object.keys(ARCHIVE_MODE_LABEL) as ArchiveMode[]).map((m) => (
                    <label key={m} className="flex items-start gap-2 text-sm">
                      <input
                        type="radio"
                        name="mode"
                        className="mt-0.5 size-4 accent-[var(--primary)]"
                        checked={mode === m}
                        onChange={() => setMode(m)}
                      />
                      <span>
                        {ARCHIVE_MODE_LABEL[m]}
                        <span className="block text-xs text-muted-foreground">{MODE_HINT[m]}</span>
                      </span>
                    </label>
                  ))}
                  {mode === "label" && (
                    <div className="max-w-xs pl-6">
                      <Field id="pick-label-name" label="Label">
                        <Input
                          id="pick-label-name"
                          value={labelName}
                          onChange={(e) => setLabelName(e.target.value)}
                        />
                      </Field>
                    </div>
                  )}
                </div>
                {job.data ? (
                  <Progress job={job.data} />
                ) : (
                  <div className="flex flex-wrap items-center gap-3">
                    <Button
                      onClick={() => start.mutate()}
                      disabled={
                        selected.size === 0 ||
                        start.isPending ||
                        (mode === "label" && !labelName.trim())
                      }
                    >
                      {start.isPending ? <LoaderCircle className="animate-spin" /> : <Archive />}
                      Archive {formatNumber(selected.size)} ({formatBytes(selectedBytes)})
                    </Button>
                    {start.isError && (
                      <p role="alert" className="text-sm text-danger">
                        {errorText(start.error)}
                      </p>
                    )}
                  </div>
                )}
              </CardContent>
            )}
          </Card>
        )}
      </NeedsGmail>
    </div>
  );
}
