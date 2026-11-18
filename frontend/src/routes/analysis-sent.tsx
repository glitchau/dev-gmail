import { useQuery } from "@tanstack/react-query";
import { Archive, Info, LoaderCircle, MailOpen, Paperclip, Search, Trash2 } from "lucide-react";
import { Link } from "react-router";
import { useState } from "react";

import { ActionDialog, type Kind } from "@/components/action-dialog";
import { BarList } from "@/components/bars";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Input,
} from "@/components/ui";
import { api, type LargeRow, type RecipientRow, type SentSummary } from "@/lib/api";
import { mailLink, toText, type Selection } from "@/lib/mail";
import { cn, formatBytes, formatDate, formatNumber } from "@/lib/utils";

type Group = "recipient" | "domain";
type Acting = { selection: Selection; title: string; kind: Kind };

const iconLink =
  "inline-flex size-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-muted hover:text-foreground";

function Toggle<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { id: T; label: string }[];
  onChange: (v: T) => void;
}) {
  return (
    <div className="inline-flex rounded-lg border p-1" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.id}
          type="button"
          role="radio"
          aria-checked={value === o.id}
          onClick={() => onChange(o.id)}
          className={cn(
            "rounded-md px-3 py-1 text-sm transition",
            value === o.id
              ? "bg-accent text-accent-foreground"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Open, Archive and Move to Bin for a set of sent emails. */
function ActButtons({
  name,
  filter,
  selection,
  title,
  onAct,
}: {
  name: string;
  filter?: Record<string, string | boolean>;
  selection: Selection;
  title: string;
  onAct: (a: Acting) => void;
}) {
  return (
    <div className="flex justify-end gap-1">
      {filter && (
        <Link
          to={mailLink(filter)}
          title="Open them in Mail"
          aria-label={`Open ${name} in Mail`}
          className={iconLink}
        >
          <MailOpen className="size-4" />
        </Link>
      )}
      <Button
        variant="ghost"
        size="sm"
        title="Archive"
        aria-label={`Archive ${name}`}
        onClick={() => onAct({ selection, title, kind: "archive" })}
      >
        <Archive />
      </Button>
      <Button
        variant="ghost"
        size="sm"
        title="Move to Bin"
        aria-label={`Move ${name} to the Bin`}
        onClick={() => onAct({ selection, title, kind: "trash" })}
      >
        <Trash2 />
      </Button>
    </div>
  );
}

function Recipients({ onAct }: { onAct: (a: Acting) => void }) {
  const [group, setGroup] = useState<Group>("recipient");
  const [sort, setSort] = useState<"count" | "bytes">("count");
  const [search, setSearch] = useState("");
  const rows = useQuery({
    queryKey: ["analysis", "sent", "recipients", group, sort, search],
    queryFn: () =>
      api.get<RecipientRow[]>(
        `/analysis/sent/recipients?${new URLSearchParams({ group, sort, q: search, limit: "100" })}`,
      ),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Who you write to</CardTitle>
        <CardDescription>
          To, Cc and Bcc. An email to three people counts once for each of them.
        </CardDescription>
      </CardHeader>
      <div className="flex flex-wrap items-center gap-3 px-4 pb-4">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            aria-label="Search recipients"
            placeholder="Search address or domain"
            className="pl-9"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <Toggle
          label="Group by"
          value={group}
          onChange={setGroup}
          options={[
            { id: "recipient", label: "People" },
            { id: "domain", label: "Domains" },
          ]}
        />
        <Toggle
          label="Sort by"
          value={sort}
          onChange={setSort}
          options={[
            { id: "count", label: "Most emails" },
            { id: "bytes", label: "Most space" },
          ]}
        />
      </div>
      {!rows.data ? (
        <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />
      ) : rows.data.length === 0 ? (
        <p className="p-5 text-sm text-muted-foreground">Nothing here.</p>
      ) : (
        <div className="overflow-x-auto border-t">
          <table className="w-full min-w-[40rem] text-sm">
            <thead className="text-left text-xs text-muted-foreground">
              <tr className="border-b">
                <th className="px-5 py-2 font-medium">{group === "domain" ? "Domain" : "To"}</th>
                <th className="px-3 py-2 text-right font-medium">Emails</th>
                <th className="px-3 py-2 text-right font-medium">Space</th>
                <th className="px-3 py-2 font-medium">First</th>
                <th className="px-3 py-2 font-medium">Latest</th>
                <th className="px-5 py-2">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.data.map((row) => {
                const filter: Record<string, string | boolean> =
                  group === "domain"
                    ? { sent: true, to_domain: row.key }
                    : { sent: true, to: row.key };
                const who = group === "domain" ? `@${row.key}` : row.key;
                return (
                  <tr key={row.key} className="border-b last:border-0 hover:bg-muted/40">
                    <td className="max-w-80 truncate px-5 py-2.5 font-medium">{who}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums">
                      {formatNumber(row.count)}
                    </td>
                    <td className="px-3 py-2.5 text-right tabular-nums">
                      {formatBytes(row.bytes)}
                    </td>
                    <td className="px-3 py-2.5 tabular-nums text-muted-foreground">
                      {formatDate(row.first_sent)}
                    </td>
                    <td className="px-3 py-2.5 tabular-nums">{formatDate(row.last_sent)}</td>
                    <td className="px-5 py-2.5">
                      <ActButtons
                        name={`emails sent to ${who}`}
                        filter={filter}
                        selection={{ filter }}
                        title={`Everything you sent to ${who}`}
                        onAct={onAct}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function LargestSent({ onAct }: { onAct: (a: Acting) => void }) {
  const rows = useQuery({
    queryKey: ["analysis", "largest", "sent"],
    queryFn: () => api.get<LargeRow[]>("/analysis/largest?limit=50&sent=true"),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Largest sent emails</CardTitle>
        <CardDescription>
          Usually attachments you sent: archive them to keep a copy on your server and free the
          space.
        </CardDescription>
      </CardHeader>
      {!rows.data ? (
        <LoaderCircle className="m-5 size-5 animate-spin text-muted-foreground" />
      ) : rows.data.length === 0 ? (
        <p className="p-5 text-sm text-muted-foreground">Nothing sent yet.</p>
      ) : (
        <div className="overflow-x-auto border-t">
          <table className="w-full min-w-[40rem] text-sm">
            <thead className="text-left text-xs text-muted-foreground">
              <tr className="border-b">
                <th className="px-5 py-2 font-medium">Email</th>
                <th className="px-3 py-2 font-medium">To</th>
                <th className="px-3 py-2 font-medium">Sent</th>
                <th className="px-3 py-2 text-right font-medium">Size</th>
                <th className="px-5 py-2">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.data.map((row) => {
                const subject = row.subject || "(no subject)";
                return (
                  <tr key={row.gmail_id} className="border-b last:border-0 hover:bg-muted/40">
                    <td className="max-w-96 px-5 py-2.5">
                      <Link
                        to={`/mail/${row.gmail_id}`}
                        className="flex items-center gap-2 hover:underline"
                      >
                        {row.has_attachments && (
                          <Paperclip
                            className="size-3.5 shrink-0 text-muted-foreground"
                            aria-label="Has attachments"
                          />
                        )}
                        <span className="truncate">{subject}</span>
                      </Link>
                    </td>
                    <td
                      className="max-w-56 truncate px-3 py-2.5 text-muted-foreground"
                      title={row.recipients.join(", ")}
                    >
                      {toText(row.recipients).replace(/^To /, "")}
                    </td>
                    <td className="px-3 py-2.5 tabular-nums">{formatDate(row.received_at)}</td>
                    <td className="px-3 py-2.5 text-right font-medium tabular-nums">
                      {formatBytes(row.size_bytes)}
                    </td>
                    <td className="px-5 py-2.5">
                      <ActButtons
                        name={subject}
                        selection={{ ids: [row.gmail_id] }}
                        title={subject}
                        onAct={onAct}
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

/** The Sent tab of the analysis (D-038): what you sent, to whom, and the biggest. */
export function SentTab() {
  const [acting, setActing] = useState<Acting | null>(null);
  const summary = useQuery({
    queryKey: ["analysis", "sent", "summary"],
    queryFn: () => api.get<SentSummary>("/analysis/sent"),
  }).data;
  const items = [
    { label: "Sent emails", value: summary ? formatNumber(summary.messages) : "…" },
    { label: "Space used", value: summary ? formatBytes(summary.bytes) : "…" },
    { label: "People written to", value: summary ? formatNumber(summary.recipients) : "…" },
    { label: "With attachments", value: summary ? formatNumber(summary.with_attachments) : "…" },
  ];
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          Mail you sent (Gmail&apos;s Sent label)
          {summary?.oldest ? `, since ${formatDate(summary.oldest)}` : ""}. The other tabs count
          only mail you received.
        </p>
        <Link
          to={mailLink({ sent: true })}
          className="inline-flex h-8 items-center gap-2 rounded-lg border bg-card px-3 text-sm hover:bg-muted"
        >
          <MailOpen className="size-4" />
          All sent mail
        </Link>
      </div>
      {summary && summary.recipients_missing > 0 && (
        <p className="flex items-start gap-2 rounded-lg border bg-muted/40 p-3 text-sm">
          <Info className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
          {formatNumber(summary.recipients_missing)} sent emails were synced before recipients were
          kept. The next sync reads them again; until then they aren&apos;t in &quot;Who you write
          to&quot;.
        </p>
      )}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {items.map((item) => (
          <Card key={item.label} className="p-4">
            <p className="text-xs text-muted-foreground">{item.label}</p>
            <p className="mt-1 text-xl font-semibold tabular-nums">{item.value}</p>
          </Card>
        ))}
      </div>
      <Recipients onAct={setActing} />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_2fr]">
        <Card>
          <CardHeader>
            <CardTitle>Sent by year</CardTitle>
            <CardDescription>Space, and how many emails.</CardDescription>
          </CardHeader>
          <CardContent>
            {summary ? (
              summary.by_year.length ? (
                <BarList
                  caption="Space used by sent mail, by year"
                  labelClassName="w-14"
                  rows={summary.by_year.map((b) => ({
                    key: b.key,
                    label: b.key,
                    value: b.bytes,
                    detail: `${formatBytes(b.bytes)} · ${formatNumber(b.count)}`,
                  }))}
                />
              ) : (
                <p className="text-sm text-muted-foreground">Nothing sent yet.</p>
              )
            ) : (
              <LoaderCircle className="size-5 animate-spin text-muted-foreground" />
            )}
          </CardContent>
        </Card>
        <LargestSent onAct={setActing} />
      </div>
      <ActionDialog
        key={acting ? JSON.stringify(acting) : "closed"}
        selection={acting?.selection ?? null}
        title={acting?.title ?? ""}
        initial={acting?.kind}
        onClose={() => setActing(null)}
      />
    </div>
  );
}
