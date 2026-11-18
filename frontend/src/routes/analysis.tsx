import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ExternalLink,
  LoaderCircle,
  MailX,
  Paperclip,
  Search,
  ListFilter,
  Trash2,
  Workflow,
} from "lucide-react";
import { Link, useNavigate } from "react-router";
import { useState } from "react";

import { ActionDialog } from "@/components/action-dialog";
import { ExceptDialog } from "@/components/except-dialog";
import { Bar, BarList } from "@/components/bars";
import { NeedsGmail } from "@/components/needs-gmail";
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
import {
  api,
  ApiError,
  type CategoryBucket,
  type UnsubscribeResult,
  type LargeRow,
  type SenderRow,
  type Summary,
} from "@/lib/api";
import { draftFrom, mailLink, type Idea, type Keep } from "@/lib/mail";
import { ChartsTab } from "./analysis-charts";
import { NoRuleTab } from "./analysis-norule";
import { SentTab } from "./analysis-sent";

type CategoryDetail = {
  key: string;
  name: string;
  count: number;
  bytes: number;
  senders: { key: string; name: string; count: number; bytes: number; unread_share: number }[];
  words: { word: string; count: number }[];
  ideas: Idea[];
};
import {
  cn,
  formatBytes,
  formatDate,
  formatNumber,
  formatPercent,
  gmailSearchUrl,
} from "@/lib/utils";

type Tab =
  | "senders"
  | "no-rule"
  | "domains"
  | "space"
  | "charts"
  | "largest"
  | "unsubscribe"
  | "categories"
  | "sent";
const TABS: { id: Tab; label: string }[] = [
  { id: "senders", label: "Senders" },
  { id: "no-rule", label: "No rule" },
  { id: "domains", label: "Domains" },
  { id: "space", label: "Space" },
  { id: "charts", label: "Charts" },
  { id: "largest", label: "Largest" },
  { id: "unsubscribe", label: "Unsubscribe" },
  { id: "categories", label: "AI categories" },
  { id: "sent", label: "Sent" },
];
const CATEGORY_LABEL: Record<string, string> = {
  primary: "Primary",
  social: "Social",
  promotions: "Promotions",
  updates: "Updates",
  forums: "Forums",
};

function useSummary() {
  return useQuery({
    queryKey: ["analysis", "summary"],
    queryFn: () => api.get<Summary>("/analysis/summary"),
  });
}

function Headline() {
  const summary = useSummary().data;
  const items = [
    { label: "Emails", value: summary ? formatNumber(summary.messages) : "…" },
    { label: "Space used", value: summary ? formatBytes(summary.bytes) : "…" },
    { label: "Unread", value: summary ? formatNumber(summary.unread) : "…" },
    { label: "With attachments", value: summary ? formatNumber(summary.with_attachments) : "…" },
  ];
  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
      {items.map((item) => (
        <Card key={item.label} className="p-4">
          <p className="text-xs text-muted-foreground">{item.label}</p>
          <p className="mt-1 text-xl font-semibold tabular-nums">{item.value}</p>
        </Card>
      ))}
    </div>
  );
}

function UnsubscribeButton({ row }: { row: SenderRow }) {
  const queryClient = useQueryClient();
  const go = useMutation({
    mutationFn: () => api.post<UnsubscribeResult>("/actions/unsubscribe", { from_email: row.key }),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["analysis"] }),
  });

  function start() {
    // Opened on the click itself, so the browser allows it; filled in or closed once the server
    // has answered (it tries one-click first).
    const tab = window.open("about:blank", "_blank");
    if (tab) tab.opener = null;
    go.mutate(undefined, {
      onSuccess: (answer) => {
        if (answer.url && answer.method !== "mailto" && tab) tab.location.href = answer.url;
        else tab?.close();
        if (answer.url && answer.method === "mailto") window.location.href = answer.url;
      },
      onError: () => tab?.close(),
    });
  }

  if (row.unsubscribe_status === "done" || row.unsubscribe_status === "opened") {
    return (
      <span className="inline-flex items-center gap-1">
        <Badge tone={row.sent_since > 0 ? "warning" : "success"}>
          {row.sent_since > 0
            ? `Still sending: ${formatNumber(row.sent_since)}`
            : row.unsubscribe_status === "done"
              ? `Unsubscribed ${formatDate(row.unsubscribed_at)}`
              : `Page opened ${formatDate(row.unsubscribed_at)}`}
        </Badge>
        {row.sent_since > 0 && (
          <Link
            to={`/rules/new?sender=${encodeURIComponent(row.key)}`}
            className="text-xs text-primary underline-offset-4 hover:underline"
          >
            Make a rule
          </Link>
        )}
        <Button
          variant="ghost"
          size="sm"
          aria-label={`Unsubscribe from ${row.key} again`}
          onClick={start}
          disabled={go.isPending}
        >
          Again
        </Button>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1">
      <Button
        variant="ghost"
        size="sm"
        title="Ask the sender to stop sending"
        aria-label={`Unsubscribe from ${row.key}`}
        onClick={start}
        disabled={go.isPending}
      >
        {go.isPending ? <LoaderCircle className="animate-spin" /> : <MailX />}
        Unsubscribe
      </Button>
      {go.data?.status === "failed" && (
        <span className="text-xs text-danger" role="alert">
          {go.data.detail}
        </span>
      )}
      {go.isError && (
        <span className="text-xs text-danger" role="alert">
          {go.error instanceof ApiError ? go.error.message : "It didn't work."}
        </span>
      )}
    </span>
  );
}

function CategoryPanel({ categoryKey }: { categoryKey: string }) {
  const navigate = useNavigate();
  const detail = useQuery({
    queryKey: ["analysis", "category", categoryKey],
    queryFn: () => api.get<CategoryDetail>(`/analysis/categories/${categoryKey}`),
  });
  const d = detail.data;
  if (!d) return <LoaderCircle className="size-5 animate-spin text-muted-foreground" />;
  return (
    <div className="mt-2 grid gap-4 rounded-lg border p-4 md:grid-cols-2">
      <div>
        <p className="mb-2 text-xs font-medium text-muted-foreground">Who sends it</p>
        <ul className="flex flex-col gap-1 text-sm">
          {d.senders.map((s) => (
            <li key={s.key} className="flex items-center justify-between gap-2">
              <Link
                to={mailLink({ ai: d.key, sender: s.key })}
                className="truncate hover:underline"
              >
                {s.name || s.key}
              </Link>
              <span className="shrink-0 text-xs tabular-nums text-muted-foreground">
                {formatNumber(s.count)} · {formatPercent(s.unread_share)} unread
              </span>
            </li>
          ))}
        </ul>
        {d.words.length > 0 && (
          <>
            <p className="mt-3 mb-2 text-xs font-medium text-muted-foreground">
              Common subject words
            </p>
            <div className="flex flex-wrap gap-1.5">
              {d.words.map((w) => (
                <Link key={w.word} to={mailLink({ ai: d.key, subject: w.word })}>
                  <Badge>
                    {w.word}{" "}
                    <span className="tabular-nums opacity-70">{formatNumber(w.count)}</span>
                  </Badge>
                </Link>
              ))}
            </div>
          </>
        )}
      </div>
      <div>
        <p className="mb-2 text-xs font-medium text-muted-foreground">Rules it suggests</p>
        <ul className="flex flex-col gap-2 text-sm">
          {d.ideas.map((idea) => (
            <li key={idea.title} className="rounded-lg border p-2.5">
              <p>{idea.title}</p>
              <p className="text-xs text-muted-foreground">
                {formatNumber(idea.count)} emails, {formatBytes(idea.bytes)} ·{" "}
                {idea.actions.includes("archive") ? "archive" : "move to Bin"}
              </p>
              <div className="mt-1.5 flex gap-3">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => navigate("/rules/new", { state: { draft: draftFrom(idea) } })}
                >
                  <Workflow /> Make this rule
                </Button>
                <Link
                  to={mailLink(idea.mail_filter)}
                  className="self-center text-xs text-primary underline-offset-4 hover:underline"
                >
                  See them
                </Link>
              </div>
            </li>
          ))}
          <li>
            <Link
              to={mailLink({ ai: d.key })}
              className="text-xs text-primary underline-offset-4 hover:underline"
            >
              See all {formatNumber(d.count)} in Mail
            </Link>
          </li>
        </ul>
      </div>
    </div>
  );
}

function CategoriesTab() {
  const [open, setOpen] = useState<string | null>(null);
  const buckets = useQuery({
    queryKey: ["analysis", "categories"],
    queryFn: () => api.get<CategoryBucket[]>("/analysis/categories"),
  });
  if (!buckets.data) return <LoaderCircle className="size-5 animate-spin text-muted-foreground" />;
  const sorted = buckets.data.filter((b) => b.key !== "__none__");
  const waiting = buckets.data.find((b) => b.key === "__none__");
  return (
    <Card>
      <CardHeader>
        <CardTitle>AI categories</CardTitle>
        <CardDescription>
          Sorted by the model on your PC.{" "}
          {waiting && waiting.count > 0 && `${formatNumber(waiting.count)} not sorted yet. `}
          Set it up and edit the list in{" "}
          <Link to="/settings" className="text-primary underline-offset-4 hover:underline">
            Settings
          </Link>
          .
        </CardDescription>
      </CardHeader>
      <CardContent>
        {sorted.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nothing has been sorted yet.</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {sorted.map((b) => (
              <li key={b.key} className="flex flex-wrap items-center gap-3 text-sm">
                <button
                  type="button"
                  className={cn(
                    "w-40 truncate text-left font-medium hover:text-primary",
                    open === b.key && "text-primary",
                  )}
                  aria-expanded={open === b.key}
                  onClick={() => setOpen(open === b.key ? null : b.key)}
                >
                  {b.name}
                </button>
                <Bar
                  value={b.count}
                  max={Math.max(...sorted.map((s) => s.count))}
                  label={`${b.name}: ${formatNumber(b.count)} emails`}
                />
                <span className="w-36 text-right tabular-nums text-muted-foreground">
                  {formatNumber(b.count)} · {formatBytes(b.bytes)}
                </span>
                {b.key !== "other" && (
                  <Link
                    to={`/rules/new?ai=${encodeURIComponent(b.key)}&ai_name=${encodeURIComponent(b.name)}`}
                    className="text-xs text-primary underline-offset-4 hover:underline"
                  >
                    Make a rule
                  </Link>
                )}
                {open === b.key && (
                  <div className="w-full">
                    <CategoryPanel categoryKey={b.key} />
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function SenderTable({
  rows,
  group,
  onAct,
  onExcept,
  unsubscribe = false,
}: {
  rows: SenderRow[];
  group: "sender" | "domain";
  onAct?: (row: SenderRow, group: "sender" | "domain") => void;
  /** "All except" (D-040): only on the Senders tab. */
  onExcept?: (row: SenderRow) => void;
  /** The Unsubscribe button: only on the Unsubscribe tab (D-042). */
  unsubscribe?: boolean;
}) {
  if (rows.length === 0) return <p className="p-5 text-sm text-muted-foreground">Nothing here.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[46rem] text-sm">
        <thead className="text-left text-xs text-muted-foreground">
          <tr className="border-b">
            <th className="px-5 py-2 font-medium">{group === "sender" ? "Sender" : "Domain"}</th>
            <th className="px-3 py-2 text-right font-medium">Emails</th>
            <th className="px-3 py-2 text-right font-medium">Space</th>
            <th className="w-40 px-3 py-2 font-medium">Unread</th>
            <th className="px-3 py-2 font-medium">Latest</th>
            <th className="px-3 py-2 font-medium">Last read</th>
            <th className="px-5 py-2 text-right font-medium">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className="border-b last:border-0 hover:bg-muted/40">
              <td className="max-w-72 px-5 py-2.5">
                <p className="truncate font-medium">{row.name || row.key}</p>
                {row.name && <p className="truncate text-xs text-muted-foreground">{row.key}</p>}
              </td>
              <td className="px-3 py-2.5 text-right tabular-nums">{formatNumber(row.count)}</td>
              <td className="px-3 py-2.5 text-right whitespace-nowrap tabular-nums">
                {formatBytes(row.bytes)}
              </td>
              <td className="px-3 py-2.5">
                <div className="flex items-center gap-2">
                  <Bar
                    value={row.unread_share}
                    max={1}
                    label={`${formatPercent(row.unread_share)} unread (${row.unread} of ${row.count})`}
                  />
                  <span className="w-9 text-right text-xs tabular-nums">
                    {formatPercent(row.unread_share)}
                  </span>
                </div>
              </td>
              <td className="px-3 py-2.5 tabular-nums">{formatDate(row.last_received)}</td>
              <td className="px-3 py-2.5 tabular-nums text-muted-foreground">
                {formatDate(row.last_read)}
              </td>
              <td className="px-5 py-2.5">
                <div className="flex justify-end gap-1">
                  {unsubscribe && row.unsubscribe_url && group === "sender" && (
                    <UnsubscribeButton row={row} />
                  )}
                  <a
                    href={gmailSearchUrl(
                      group === "sender" ? `from:${row.key}` : `from:@${row.key}`,
                    )}
                    target="_blank"
                    rel="noopener noreferrer"
                    title="See them in Gmail"
                    aria-label={`See ${row.key} in Gmail`}
                    className="inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
                  >
                    <ExternalLink className="size-4" />
                  </a>
                  <Link
                    to={`/archive/new?q=${encodeURIComponent(
                      group === "sender" ? `from:${row.key}` : `from:@${row.key}`,
                    )}`}
                    title="Archive their emails"
                    aria-label={`Archive emails from ${row.key}`}
                    className="inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
                  >
                    <Archive className="size-4" />
                  </Link>
                  <Link
                    to={`/rules/new?sender=${encodeURIComponent(row.key)}`}
                    title="Make a rule for this sender"
                    aria-label={`Make a rule for ${row.key}`}
                    className="inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
                  >
                    <Workflow className="size-4" />
                  </Link>
                  {onAct && (
                    <Button
                      variant="ghost"
                      size="icon"
                      className="size-8 text-muted-foreground"
                      onClick={() => onAct(row, group)}
                      title="Bin or archive all their mail"
                      aria-label={`Act on all mail from ${row.key}`}
                    >
                      <Trash2 />
                    </Button>
                  )}
                  {onExcept && (
                    <Button
                      variant="ghost"
                      size="icon"
                      className="size-8 text-muted-foreground"
                      onClick={() => onExcept(row)}
                      title="Bin or archive all their mail except what you keep"
                      aria-label={`Choose what to keep from ${row.key}, then act on the rest`}
                    >
                      <ListFilter />
                    </Button>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SendersTab({
  group,
  onAct,
  onExcept,
}: {
  group: "sender" | "domain";
  onAct: (row: SenderRow, group: "sender" | "domain") => void;
  onExcept?: (row: SenderRow) => void;
}) {
  const [sort, setSort] = useState<"count" | "bytes" | "unread">("count");
  const [search, setSearch] = useState("");
  const rows = useQuery({
    queryKey: ["analysis", "senders", group, sort, search],
    queryFn: () =>
      api.get<SenderRow[]>(
        `/analysis/senders?${new URLSearchParams({ group, sort, q: search, limit: "100" })}`,
      ),
  });
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-3 p-4">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            aria-label="Search senders"
            data-shortcut="search"
            placeholder="Search name or address"
            className="pl-9"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <div className="inline-flex rounded-lg border p-1" role="radiogroup" aria-label="Sort by">
          {(["count", "bytes", "unread"] as const).map((value) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={sort === value}
              onClick={() => setSort(value)}
              className={cn(
                "rounded-md px-3 py-1 text-sm transition",
                sort === value
                  ? "bg-accent text-accent-foreground"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {value === "count" ? "Most emails" : value === "bytes" ? "Most space" : "Most unread"}
            </button>
          ))}
        </div>
      </div>
      {rows.data ? (
        <SenderTable rows={rows.data} group={group} onAct={onAct} onExcept={onExcept} />
      ) : (
        <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />
      )}
    </Card>
  );
}

function SpaceTab() {
  const summary = useSummary().data;
  if (!summary) return <LoaderCircle className="size-5 animate-spin text-muted-foreground" />;
  const detail = (b: { count: number; bytes: number }) =>
    `${formatBytes(b.bytes)} · ${formatNumber(b.count)}`;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>Space by year</CardTitle>
          <CardDescription>
            When the email arrived. Oldest: {formatDate(summary.oldest)}.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <BarList
            caption="Space used by year"
            rows={summary.by_year.map((b) => ({
              key: b.key,
              label: b.key,
              value: b.bytes,
              detail: detail(b),
            }))}
          />
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Space by category</CardTitle>
          <CardDescription>Gmail&apos;s inbox tabs.</CardDescription>
        </CardHeader>
        <CardContent>
          <BarList
            caption="Space used by Gmail category"
            rows={summary.by_category.map((b) => ({
              key: b.key,
              label: CATEGORY_LABEL[b.key] ?? b.key,
              value: b.bytes,
              detail: detail(b),
            }))}
          />
        </CardContent>
      </Card>
    </div>
  );
}

function LargestTab() {
  const rows = useQuery({
    queryKey: ["analysis", "largest"],
    queryFn: () => api.get<LargeRow[]>("/analysis/largest?limit=100"),
  });
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3 p-4">
        <p className="text-sm text-muted-foreground">
          Big emails are usually attachments: archive them to keep a copy and free the space.
        </p>
        <Link
          to={`/archive/new?q=${encodeURIComponent("larger:10M")}`}
          className="inline-flex h-8 items-center gap-2 rounded-lg border bg-card px-3 text-sm hover:bg-muted"
        >
          <Archive className="size-4" />
          Archive emails over 10 MB
        </Link>
      </div>
      {rows.data ? (
        <div className="overflow-x-auto border-t">
          <table className="w-full min-w-[40rem] text-sm">
            <thead className="text-left text-xs text-muted-foreground">
              <tr className="border-b">
                <th className="px-5 py-2 font-medium">Email</th>
                <th className="px-3 py-2 font-medium">From</th>
                <th className="px-3 py-2 font-medium">Date</th>
                <th className="px-3 py-2 text-right font-medium">Size</th>
                <th className="px-5 py-2">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.data.map((row) => (
                <tr key={row.gmail_id} className="border-b last:border-0 hover:bg-muted/40">
                  <td className="max-w-96 px-5 py-2.5">
                    <a
                      href={`https://mail.google.com/mail/u/0/#all/${row.gmail_id}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="flex items-center gap-2 hover:underline"
                    >
                      {row.has_attachments && (
                        <Paperclip
                          className="size-3.5 shrink-0 text-muted-foreground"
                          aria-label="Has attachments"
                        />
                      )}
                      <span className="truncate">{row.subject || "(no subject)"}</span>
                    </a>
                  </td>
                  <td className="max-w-56 truncate px-3 py-2.5 text-muted-foreground">
                    {row.from_name || row.from_email}
                  </td>
                  <td className="px-3 py-2.5 tabular-nums">{formatDate(row.received_at)}</td>
                  <td className="px-3 py-2.5 text-right font-medium tabular-nums">
                    {formatBytes(row.size_bytes)}
                  </td>
                  <td className="px-5 py-2.5 text-right">
                    <Link
                      to={`/archive/new?ids=${row.gmail_id}`}
                      title="Archive this email"
                      aria-label={`Archive ${row.subject || "this email"}`}
                      className="inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <Archive className="size-4" />
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />
      )}
    </Card>
  );
}

function UnsubscribeTab({
  onAct,
}: {
  onAct: (row: SenderRow, group: "sender" | "domain") => void;
}) {
  const rows = useQuery({
    queryKey: ["analysis", "unsubscribe"],
    queryFn: () => api.get<SenderRow[]>("/analysis/unsubscribe?limit=100"),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Unsubscribe candidates</CardTitle>
        <CardDescription>
          Senders with an unsubscribe link who sent at least 5 emails, 80% or more still unread.
          Unsubscribe asks the sender to stop straight from your server where they allow it (one
          click, no page), otherwise it opens their page. Senders still sending two days later are
          flagged, with a rule to bin the rest.
        </CardDescription>
      </CardHeader>
      {rows.data ? (
        <SenderTable rows={rows.data} group="sender" onAct={onAct} unsubscribe />
      ) : (
        <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />
      )}
    </Card>
  );
}

export function AnalysisPage() {
  const [tab, setTab] = useState<Tab>("senders");
  const [acting, setActing] = useState<{
    row: SenderRow;
    group: "sender" | "domain";
    keep?: Keep;
    keepText?: string;
  } | null>(null);
  const [excepting, setExcepting] = useState<SenderRow | null>(null);
  const onAct = (row: SenderRow, group: "sender" | "domain") => setActing({ row, group });

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h2 className="text-2xl font-semibold tracking-tight">Analysis</h2>
        <p className="text-sm text-muted-foreground">
          Everything except Spam and Bin, from the last sync. Senders, Domains and Unsubscribe count
          mail you received; Sent is what you sent. &quot;Unread&quot; is how much of a
          sender&apos;s mail you never opened.
        </p>
      </div>
      <NeedsGmail>
        <Headline />
        <div
          className="flex gap-1 overflow-x-auto border-b"
          role="tablist"
          aria-label="Analysis views"
        >
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => setTab(t.id)}
              className={cn(
                "-mb-px border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap transition",
                tab === t.id
                  ? "border-primary text-foreground"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
            >
              {t.label}
            </button>
          ))}
        </div>
        <div role="tabpanel">
          {tab === "senders" && <SendersTab group="sender" onAct={onAct} onExcept={setExcepting} />}
          {tab === "no-rule" && <NoRuleTab />}
          {tab === "domains" && <SendersTab group="domain" onAct={onAct} />}
          {tab === "space" && <SpaceTab />}
          {tab === "charts" && <ChartsTab />}
          {tab === "largest" && <LargestTab />}
          {tab === "unsubscribe" && <UnsubscribeTab onAct={onAct} />}
          {tab === "categories" && <CategoriesTab />}
          {tab === "sent" && <SentTab />}
        </div>
        <ExceptDialog
          key={excepting ? `except-${excepting.key}` : "except-closed"}
          sender={excepting?.key ?? null}
          onClose={() => setExcepting(null)}
          onContinue={(keep, keepText) => {
            if (excepting) setActing({ row: excepting, group: "sender", keep, keepText });
            setExcepting(null);
          }}
        />
        <ActionDialog
          key={acting ? `${acting.group}-${acting.row.key}-${acting.keepText ?? ""}` : "closed"}
          selection={
            acting
              ? acting.group === "sender"
                ? acting.keep
                  ? { sender: acting.row.key, keep: acting.keep }
                  : { sender: acting.row.key }
                : { domain: acting.row.key }
              : null
          }
          title={
            acting
              ? `All mail from ${acting.group === "domain" ? "@" : ""}${acting.row.key}` +
                (acting.keepText ? `, except ${acting.keepText}` : "")
              : ""
          }
          onClose={() => setActing(null)}
        />
      </NeedsGmail>
    </div>
  );
}
